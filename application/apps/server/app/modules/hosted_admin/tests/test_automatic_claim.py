from uuid import uuid4
import pytest
from sqlalchemy import text
from app.modules.hosted_admin.tests.test_admin_control import env as env, actor
from app.modules.hosted_admin.tests.test_mail_dispatch import setup
from app.modules.hosted_admin.infrastructure.invitation_delivery import reissue
from app.modules.hosted_admin.application.errors import AdminConflictError
from app.modules.hosted_access.infrastructure.automatic_claim import (
    CLOSED,
    Claims,
    VerifiedClaim,
    Receipt,
    WAIT,
)
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from dataclasses import replace

pytestmark = pytest.mark.parametrize("env", ["epm.local"], indirect=True)


class Source:
    count = 0
    outcome = None
    lost = False

    def bind(self, row):
        self.count += 1
        self.outcome = Receipt(row.claim_id, row.claim_hash, False, 2, "source:claim")
        if self.lost:
            raise TimeoutError
        return self.outcome

    def original(self, row):
        return self.outcome

    def activate(self, row):
        return Receipt(row.claim_id, row.claim_hash, True, 3, "source:enable")


@pytest.fixture
def fixture(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    assert w.once()
    r = read()
    return (
        Claims(w.engine, w.clock, Source()),
        read,
        VerifiedClaim(
            r.invitation, r.token_hash, r.operator, r.issuer, "verified-user", r.email, r.profile
        ),
    )


def test_reconcile(fixture, env):
    service, read, proof = fixture
    service.source.lost = True
    assert service.start(proof) == WAIT
    row = read()
    assert row.claim_phase == "unknown" and row.subject is None and row.lifecycle == "sent"
    with pytest.raises(ProviderDenied):
        service.start(replace(proof, subject="different"))
    with pytest.raises(AdminConflictError):
        reissue(
            env["service"],
            actor(),
            row.operator,
            dict(expectedRevision=row.rev, idempotencyKey=str(uuid4())),
        )
    assert service.start(proof)["result_id"] == row.invitation
    assert read().setup_state == "active" and read().lifecycle == "claimed"
    assert service.start(proof)["result_id"] == row.invitation
    assert service.source.count == 1


def test_disable(fixture):
    service, read, proof = fixture
    bind = service.source.bind

    def disable(row):
        with service.engine.begin() as db:
            db.execute(text("UPDATE operators SET desired_access='disabled'"))
        return bind(row)

    service.source.bind = disable
    assert service.start(proof) == CLOSED
    assert read().subject is None and read().claim_phase == "attention"


def test_competing(fixture):
    service, read, proof = fixture

    def bind(row):
        assert read().subject is None
        with pytest.raises(ProviderDenied):
            service.start(replace(proof, subject="competitor"))
        assert service.start(proof) == WAIT
        return Receipt(row.claim_id, row.claim_hash, False, 2, "source:claim")

    service.source.bind = bind
    assert service.start(proof)["result_id"] == proof.invitation


def test_interrupted_activation_resumes_only_matching_profile(fixture):
    service, read, proof = fixture
    activate = service.source.activate
    attempts = []

    def lost(row):
        attempts.append(row.claim_id)
        raise TimeoutError

    service.source.activate = lost
    assert service.start(proof) == WAIT
    committed = read()
    assert committed.claim_phase == "committed" and committed.lifecycle == "claimed"
    assert committed.setup_state == "ready_for_claim"
    restarted = Claims(service.engine, service.clock, service.source)
    restarted.reconcile("unrelated")
    assert attempts == [committed.claim_id]
    restarted.source.activate = activate
    restarted.reconcile(committed.profile)
    assert read().claim_phase == "active"
    assert read().claim_id == committed.claim_id and restarted.source.count == 1


def test_unknown_without_evidence_does_not_repeat_binding(fixture):
    service, read, proof = fixture
    service.source.lost = True
    assert service.start(proof) == WAIT
    service.source.outcome = None
    assert service.start(proof) == WAIT
    assert read().subject is None and service.source.count == 1


def test_wrong_receipt_never_publishes_subject(fixture):
    service, read, proof = fixture
    bind = service.source.bind
    service.source.bind = lambda row: replace(bind(row), fingerprint="f" * 64)
    assert service.start(proof) == {"state": "claim_unavailable"}
    assert read().claim_phase == "attention"
    assert read().subject is None and read().lifecycle == "sent"


def test_atomic_claim_rollback_reuses_bound_receipt(fixture, monkeypatch):
    from app.modules.hosted_access.infrastructure import automatic_claim as module

    service, read, proof = fixture
    original = module.transition

    def interrupt(db, row, phase, *args):
        if phase == "committed":
            raise RuntimeError("interrupt")
        original(db, row, phase, *args)

    with monkeypatch.context() as patch:
        patch.setattr(module, "transition", interrupt)
        with pytest.raises(RuntimeError, match="interrupt"):
            service.start(proof)
    assert read().claim_phase == "bound" and read().lifecycle == "sent" and read().subject is None
    service.reconcile(read().profile)
    assert read().claim_phase == "active" and service.source.count == 1


def test_expiry_before_dispatch_invalidates_generation(fixture, env):
    from app.modules.hosted_access.infrastructure.automatic_claim import reserve
    from app.platform.sqlite_engine import immediate_transaction

    service, read, proof = fixture
    with immediate_transaction(service.engine) as db:
        row = reserve(db, proof, service.clock())
    env["clock"].value = row.expires
    service.reconcile(row.profile)
    assert read().claim_phase == read().lifecycle == "expired"
    assert service.source.count == 0


def test_enable_race_cannot_publish_active(fixture):
    service, read, proof = fixture
    activate = service.source.activate

    def disable(row):
        with service.engine.begin() as db:
            db.execute(text("UPDATE operators SET desired_access='disabled'"))
        return activate(row)

    service.source.activate = disable
    assert service.start(proof) == CLOSED
    assert read().claim_phase == "attention"
    assert read().setup_state != "active"


def test_wrong_invitation_proof_never_reserves(fixture):
    service, read, proof = fixture
    for change in (dict(issuer="other"), dict(email_key="not-invited"), dict(token_hash="0" * 64)):
        with pytest.raises(ProviderDenied):
            service.start(replace(proof, **change))
    assert read().claim_id is None and service.source.count == 0


def test_simultaneous_subjects_have_one_winner(fixture):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    service, read, proof = fixture
    barrier = Barrier(2)

    def attempt(subject):
        barrier.wait(timeout=5)
        try:
            service.start(replace(proof, subject=subject))
            return subject
        except ProviderDenied:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["first", "second"]))
    assert results.count(None) == 1
    assert read().subject in results and read().claim_phase == "active"
    assert service.source.count == 1


def test_local_browser_challenge_is_single_use_and_host_bound(env, tmp_path, monkeypatch):
    sender, read = setup(env, tmp_path, monkeypatch)
    import local_mail
    from local_login import Login, LOGIN

    assert sender.once()
    login = Login(sender, local_mail.redeem)
    row = read()
    host = row.slug + ".localhost:18803"
    link = local_mail.issue_link(row, sender.clock())["url"]
    start = login.begin(host, {"code": link.split("=")[1]})
    request = dict(ticket=start["ticket"], account="invited")
    callback = login.callback(LOGIN, request)
    with pytest.raises(KeyError):
        login.callback(LOGIN, request)
    with pytest.raises(ValueError):
        login.complete("other.localhost:18803", dict(callback, nonce=start["nonce"]))
    with pytest.raises(ValueError):
        login.complete(host, dict(callback, nonce="wrong"))
    assert read().claim_id is None


def test_refusal_before_dispatch_can_be_reviewed_after_recovery(fixture):
    from app.modules.hosted_access.infrastructure.automatic_claim import reserve
    from app.modules.hosted_admin.infrastructure.invitation_delivery import summary
    from app.platform.sqlite_engine import immediate_transaction

    service, read, proof = fixture
    with immediate_transaction(service.engine) as db:
        row = reserve(db, proof, service.clock())
        db.execute(
            text("UPDATE workspace_recovery_status SET dirty_since=:now"), dict(now=service.clock())
        )
    service.reconcile(row.profile)
    assert read().claim_phase == "refused" and read().lifecycle == "revoked"
    assert not summary(read(), service.clock())["reissue"]
    with service.engine.begin() as db:
        db.execute(text("UPDATE workspace_recovery_status SET dirty_since=NULL"))
    assert summary(read(), service.clock())["reissue"]
    assert service.start(proof) == {"state": "claim_unavailable"}
    assert service.source.count == 0


@pytest.mark.parametrize("bound", [True, False])
def test_interrupted_dispatch_expiry(fixture, env, bound, monkeypatch):
    import local_claim
    from dataclasses import asdict

    service, read, proof = fixture

    def crash(row):
        if bound:
            Source.bind(service.source, row)
        raise RuntimeError("worker lost")

    service.source.bind = crash
    with pytest.raises(RuntimeError, match="worker lost"):
        service.start(proof)
    row = read()
    env["clock"].value = row.expires

    def offline(row):
        raise TimeoutError

    service.source.lookup = offline
    service.reconcile(row.profile)
    assert read().claim_phase == "dispatching"
    source = service.source

    def probe(saved, action):
        assert action == "original" and saved.claim_id == row.claim_id
        return asdict(source.outcome) if bound else None

    monkeypatch.setattr(local_claim, "probe", probe)
    service = Claims(service.engine, service.clock, local_claim.LocalSource())
    service.reconcile(row.profile)
    assert read().claim_phase == ("attention" if bound else "expired")
    assert source.count == int(bound)
    if not bound:
        reissue(
            env["service"],
            actor(mfa_verified_at=service.clock()),
            row.operator,
            dict(expectedRevision=row.rev, idempotencyKey=str(uuid4())),
        )
        assert read().generation == 2


def test_local_background_claim_recovers_without_browser(fixture, monkeypatch):
    import local_mail

    service, read, proof = fixture
    service.source.lost = True
    ticks = []

    class Finished(Exception):
        pass

    def tick(seconds):
        assert seconds == 3
        ticks.append(read().claim_phase)
        if len(ticks) == 1:
            assert service.start(proof) == WAIT
        elif len(ticks) == 2:
            raise Finished

    monkeypatch.setattr(local_mail, "sleep", tick)
    with pytest.raises(Finished):
        local_mail.reconcile_claims(service)
    assert ticks == [None, "active"]
    assert service.source.count == 1
