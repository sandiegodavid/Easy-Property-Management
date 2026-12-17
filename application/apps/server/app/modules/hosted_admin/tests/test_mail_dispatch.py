import json
import hmac
from base64 import b64encode
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from app.modules.hosted_admin.tests.test_admin_control import (
    APPLICATION,
    DEPLOYMENT_ID,
    actor,
    env as env,
)
from app.modules.hosted_admin.tests.test_provision_worker import protection_job
from app.modules.hosted_admin.infrastructure.mail_dispatch import (
    Sender,
    Journal,
    Policy,
    DAY,
    RECHECK,
)
from app.modules.hosted_admin.infrastructure.mail_provider import Resend
from app.modules.hosted_admin.infrastructure.invitation_delivery import latest, reissue, summary
from app.modules.hosted_admin.application.errors import AdminConflictError
from app.modules.hosted_recovery.infrastructure.r2_store import LocalDirectoryObjectStore

pytestmark = pytest.mark.parametrize("env", ["epm.local"], indirect=True)


def setup(env, tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(APPLICATION / "deploy/hosted-mvp/local-test"))
    import local_mail

    w, j, r = protection_job(env)
    key = X25519PrivateKey.generate()
    env["service"].sender_key = w.sender_key = key.public_key()
    assert w.publish(j, r)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(local_mail, "INBOX", inbox)
    gate = local_mail.LocalCheckpoint(w.engine, tmp_path)
    gate.ready = lambda row: True
    worker = Sender(
        w.engine,
        local_mail.Inbox(inbox),
        gate,
        Journal(LocalDirectoryObjectStore(tmp_path / "journal"), DEPLOYMENT_ID),
        Policy(key, w.clock, 1),
    )

    def read():
        with w.engine.connect() as db:
            return latest(db, j.effect.operation_id)

    return worker, read


def test_delivery(env, tmp_path, monkeypatch):
    import importlib

    w, read = setup(env, tmp_path, monkeypatch)
    local = importlib.import_module("local_mail")
    assert w.once()
    row = read()
    assert row.state == "delivered" and row.sealed_payload is None
    assert not w.once()
    control = env["service"]
    link = local.handoff(control, actor(), row.operator, dict(generation=1))
    assert link["url"].startswith("http://oak.localhost:18803/auth/start#handoff=")
    host = "oak.localhost:18803"
    code = link["url"].split("=")[1]
    assert local.redeem(w, host, code)
    with pytest.raises(FileNotFoundError):
        local.redeem(w, host, code)
    old = local.handoff(control, actor(), row.operator, dict(generation=1))["url"].split("=")[1]
    data = dict(expectedRevision=row.rev, idempotencyKey=str(uuid4()))
    reissue(control, actor(), row.operator, data)
    reissue(control, actor(), row.operator, data)
    assert read().generation == 2
    with pytest.raises(ValueError):
        local.redeem(w, host, old)
    with pytest.raises(AdminConflictError):
        local.handoff(control, actor(), row.operator, dict(generation=1))
    assert not w.once()
    assert read().reserved_at is None
    assert "Waiting to retry" in summary(read(), w.clock())["status"]
    env["clock"].value += RECHECK
    w.budget = 2
    assert w.once()
    assert read().state == "delivered"


def test_uncertain(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    calls = []

    def lost(row, token):
        calls.append(row.provider_key)
        raise TimeoutError

    w.provider.submit = lost
    assert w.once() and read().state == "uncertain"
    assert not summary(read(), w.clock())["reissue"]
    env["clock"].value += RECHECK
    assert w.once() and calls == [read().provider_key] * 2
    env["clock"].value += DAY
    assert not w.once()
    assert len(calls) == 2
    env["clock"].value += 7 * DAY
    old = read()
    assert summary(old, w.clock())["reissue"]
    data = dict(expectedRevision=old.rev, idempotencyKey=str(uuid4()))
    for _ in range(2):
        reissue(env["service"], actor(mfa_verified_at=w.clock()), old.operator, data)
    assert read().generation == 2 and read().provider_key != old.provider_key
    with w.engine.connect() as db:
        assert db.execute(
            text("SELECT state,sealed_payload FROM invitation_outbox WHERE generation=1")
        ).one() == ("suppressed", None)
    assert len(calls) == 2


def test_gate(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    w.protection.ready = lambda row: False
    assert not w.once()
    assert read().reserved_at is None and read().retry_at == w.clock() + RECHECK
    env["clock"].value += RECHECK
    w.protection.ready = lambda row: True
    w.protection.checkpoint = lambda row: None
    assert not w.once()
    assert read().state == "pending"


def test_resend(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    secret = b"test-secret-123456789"
    sent = []

    def post(path, **kwargs):
        sent.append(kwargs["headers"]["Idempotency-Key"])
        if len(sent) == 1:
            raise TimeoutError
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: dict(id="message"))

    w.provider = Resend(
        SimpleNamespace(post=post), "sender@example.invalid", b64encode(secret).decode()
    )
    w.provider.profile = "local_docker"
    assert w.once()
    env["clock"].value += RECHECK
    assert w.once()
    assert sent == [read().provider_key] * 2 and read().state == "accepted"
    stamp = str(w.clock() // 1000)
    data = json.dumps(
        dict(
            type="email.bounced",
            data=dict(email_id="message", tags=dict(dispatch=read().provider_key)),
        )
    ).encode()
    headers = {
        "svix-timestamp": stamp,
        "svix-id": "event",
        "svix-signature": "v1,"
        + b64encode(hmac.digest(secret, f"event.{stamp}.".encode() + data, "sha256")).decode(),
    }
    with pytest.raises(ValueError):
        w.callback(headers, data + b" ")
    w.callback(headers, data)
    w.callback(headers, data)
    assert read().state == "bounced"
    from app.modules.hosted_admin.application.ui_contracts import AdminFilters
    from app.platform.hosted_contracts.authority import ObservationQuery
    from app.platform.hosted_contracts.values import DeploymentScope

    page = (
        env["service"]
        .list_operators(
            actor(),
            ObservationQuery(deployment_id=DEPLOYMENT_ID, scope=DeploymentScope(), limit=10),
            AdminFilters(setup_state="needs_attention"),
        )
        .directory.data
    )
    assert page.items[0].invitation_delivery == "Bounced"
    assert page.items[0].setup_state == "ready_for_claim"
    assert not summary(read(), w.clock())["reissue"]
    with w.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM admin_audit WHERE action='mail_bounced'")) == 1


def test_restore_requires_complete_journal(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    assert w.once()
    w.journal.reconcile(w.engine)
    empty = Journal(LocalDirectoryObjectStore(tmp_path / "empty"), DEPLOYMENT_ID)
    with pytest.raises(ValueError, match="Incomplete"):
        empty.reconcile(w.engine)
    # Crash window 2: row still 'sending' while journal has matching outcome -> adopts cleanly.
    with w.engine.begin() as db:
        db.execute(text("UPDATE invitation_outbox SET state='sending', provider_id=NULL"))
    w.journal.reconcile(w.engine, clock=w.clock)
    assert read().state == "delivered"
    # Conflicting provider_id still fails loudly for review.
    with w.engine.begin() as db:
        db.execute(text("UPDATE invitation_outbox SET provider_id='conflicting-id'"))
    with pytest.raises(ValueError, match="outcome"):
        w.journal.reconcile(w.engine)


def test_crash_window_before_intent_reconciles_cleanly(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    row = read()
    with w.engine.begin() as db:
        db.execute(
            text(
                "UPDATE invitation_outbox SET state='sending', reserved_at=:now, "
                "checkpoint_ref='pt-1', provider_id=NULL WHERE invitation_id=:id"
            ),
            dict(now=w.clock(), id=row.invitation),
        )
    w.journal.reconcile(w.engine, clock=w.clock)
    assert w.once()
    assert read().state == "delivered"


def test_epmdemo_projection_blocks_dispatch(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    with w.engine.begin() as db:
        db.execute(
            text(
                "UPDATE control_meta SET public_base_domain='epmdemo.xyz', "
                "login_origin='https://login.epmdemo.xyz' WHERE id=1"
            )
        )
    assert not read().eligible
    assert not w.once()
    assert read().reserved_at is None
    # Explicit candidate hosted_domain allows hosted automatic claim while local_docker stays epm.local.
    from app.modules.hosted_admin.infrastructure.invitation_delivery import mail_query

    with w.engine.connect() as db:
        row = db.execute(text(mail_query("epmdemo.xyz"))).mappings().one()
    assert row["eligible"] == (1 if row["profile"] == "hosted" else 0)
    assert row["origin"] == "https://oak.epmdemo.xyz"


def test_unseal_error_fails_loudly(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    w.key = X25519PrivateKey.generate()
    with pytest.raises(Exception):
        w.once()
    assert read().state == "sending"


def test_4xx_provider_rejection_marks_failed(env, tmp_path, monkeypatch):
    w2, read2 = setup(env, tmp_path, monkeypatch)
    w2.provider = Resend(
        SimpleNamespace(
            post=lambda path, **kw: SimpleNamespace(
                status_code=422,
                raise_for_status=lambda: (_ for _ in ()).throw(RuntimeError("422")),
                json=lambda: {},
            )
        ),
        "sender@example.invalid",
        b64encode(b"test-secret-123456789").decode(),
    )
    w2.provider.profile = "local_docker"
    assert w2.once()
    assert read2().state == "failed"


def test_resend_callback_handles_case_multisig_and_non_terminal(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    secret = b"test-secret-123456789"
    w.provider = Resend(
        SimpleNamespace(
            post=lambda path, **kw: SimpleNamespace(
                status_code=200, raise_for_status=lambda: None, json=lambda: dict(id="msg-1")
            )
        ),
        "sender@example.invalid",
        b64encode(secret).decode(),
    )
    w.provider.profile = "local_docker"
    assert w.once()
    stamp = str(w.clock() // 1000)

    def signed_headers(event_id, payload):
        sig = b64encode(
            hmac.digest(secret, f"{event_id}.{stamp}.".encode() + payload, "sha256")
        ).decode()
        return {
            "Svix-Timestamp": stamp,
            "Svix-Id": event_id,
            "Svix-Signature": f"v1,!!!not-base64!!! v1,{sig}",
        }

    # Non-terminal event is ignored cleanly.
    opened = json.dumps(
        dict(
            type="email.opened",
            data=dict(email_id="msg-1", tags=dict(dispatch=read().provider_key)),
        )
    ).encode()
    w.callback(signed_headers("ev-open", opened), opened)
    assert read().state == "accepted"

    # Unknown dispatch key raises ValueError instead of NoResultFound.
    unknown = json.dumps(
        dict(type="email.delivered", data=dict(email_id="msg-1", tags=dict(dispatch="missing-key")))
    ).encode()
    with pytest.raises(ValueError, match="Unknown provider receipt"):
        w.callback(signed_headers("ev-unk", unknown), unknown)


def test_reissue_audit_idempotency_conflict_and_rate_limit(env, tmp_path, monkeypatch):
    from app.modules.hosted_admin.application.errors import AdminControlError

    w, read = setup(env, tmp_path, monkeypatch)
    assert w.once()
    row = read()
    control = env["service"]
    key = str(uuid4())
    reissue(control, actor(), row.operator, dict(expectedRevision=row.rev, idempotencyKey=key))
    # Reusing the same idempotencyKey with a different expectedRevision raises conflict.
    with pytest.raises(AdminConflictError):
        reissue(
            control, actor(), row.operator, dict(expectedRevision=row.rev + 1, idempotencyKey=key)
        )
    # Audit records admin:<principal_id> and new generation (2).
    with w.engine.connect() as db:
        audit_row = db.execute(
            text(
                "SELECT actor_ref, safe_facts_json FROM admin_audit "
                "WHERE action='invitation_reissued' ORDER BY recorded_at DESC LIMIT 1"
            )
        ).first()
    assert audit_row.actor_ref == f"admin:{actor().principal_id}"
    assert json.loads(audit_row.safe_facts_json)["generation"] == 2
    # Rate limit returns HTTP 429.
    w.budget = 2
    assert w.once()
    row2 = read()
    with pytest.raises(AdminControlError) as exc_info:
        reissue(
            control,
            actor(),
            row2.operator,
            dict(expectedRevision=row2.rev, idempotencyKey=str(uuid4())),
        )
    assert exc_info.value.status == 429


def test_reissue_requires_recent_authority_and_rolls_back(env, tmp_path, monkeypatch):
    from app.modules.hosted_admin.application.errors import AdminDeniedError
    from app.modules.hosted_admin.infrastructure import invitation_delivery

    w, read = setup(env, tmp_path, monkeypatch)
    assert w.once()
    original = read()
    control = env["service"]
    data = dict(expectedRevision=original.rev, idempotencyKey=str(uuid4()))
    with pytest.raises(AdminDeniedError):
        reissue(control, actor(mfa_verified_at=1), original.operator, data)

    def fail(*args):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(invitation_delivery, "queue_invitation", fail)
    with pytest.raises(RuntimeError, match="unavailable"):
        reissue(control, actor(), original.operator, data)
    assert read() == original
    assert not w.once()


def test_local_exchange_is_host_bound_and_single_use(env, tmp_path, monkeypatch):
    import importlib
    from socketserver import UnixStreamServer
    from threading import Thread
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from contextlib import closing
    from http import HTTPStatus

    w, read = setup(env, tmp_path, monkeypatch)
    local = importlib.import_module("local_mail")
    assert w.once()

    def issue():
        result = local.handoff(env["service"], actor(), read().operator, dict(generation=1))
        return result["url"].split("=")[1]

    with TemporaryDirectory(dir="/tmp") as root:
        path = str(Path(root) / "test.sock")
        with UnixStreamServer(path, local.Exchange) as server:
            server.worker = w
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def post(host, code):
                with closing(local.UnixConnection(path)) as conn:
                    conn.request("POST", "/auth/start", body=code, headers={"Host": host})
                    return conn.getresponse().status

            try:
                assert post("ash.localhost:18803", issue()) == HTTPStatus.FORBIDDEN
                code = issue()
                assert post("oak.localhost:18803", code) == HTTPStatus.NO_CONTENT
                assert post("oak.localhost:18803", code) == HTTPStatus.FORBIDDEN
                expired = issue()
                env["clock"].value += RECHECK
                assert post("oak.localhost:18803", expired) == HTTPStatus.FORBIDDEN
                assert read().lifecycle == "sent"
            finally:
                server.shutdown()
                thread.join()


def test_blocked_head_yields_to_ready_invitation(env, tmp_path, monkeypatch):
    worker, read = setup(env, tmp_path, monkeypatch)
    head = read()
    second = SimpleNamespace(invitation="next")
    queue = iter([head, second])
    worker._next = lambda now: next(queue)
    worker.protection.checkpoint = lambda row: "point"

    def readiness(row):
        if row is head:
            raise TimeoutError
        return row is second

    worker.protection.ready = readiness
    worker._reserve = lambda row, point: row
    assert worker._ready() is second
    assert read().retry_at == worker.clock() + RECHECK
    assert read().reserved_at is None


@pytest.mark.parametrize("ambiguous", [False, True])
def test_revoked_before_intent(env, tmp_path, monkeypatch, ambiguous):
    worker, read = setup(env, tmp_path, monkeypatch)
    held = worker._reserve(read(), "point")
    if ambiguous:
        worker.journal.append(
            held, "uncertain", point="point", status="uncertain", provider_id=None
        )
    with worker.engine.begin() as db:
        db.execute(
            text("UPDATE invitations SET state='revoked' WHERE invitation_id=:id"),
            {"id": held.invitation},
        )
    if ambiguous:
        with pytest.raises(ValueError, match="Incomplete"):
            worker.once()
        return
    assert not worker.once()
    worker.journal.reconcile(worker.engine)
    assert read().state == "suppressed" and read().sealed_payload is None
    assert [r["event"] for r in worker.journal.records()] == ["intent"]


def test_sender_does_not_expire_invitation_with_active_claim(env, tmp_path, monkeypatch):
    worker, read = setup(env, tmp_path, monkeypatch)
    assert worker.once()
    row = read()
    with worker.engine.begin() as db:
        db.execute(
            text(
                "UPDATE invitation_outbox SET claim_phase='dispatching', claim_id=:cid, "
                "claim_hash=:h, claim_subject='sub-1', revision=revision+1 WHERE invitation_id=:id"
            ),
            {"id": row.invitation, "cid": str(uuid4()), "h": "a" * 64},
        )
    env["clock"].value = row.expires + 1000
    assert not worker.once()
    assert read().lifecycle == "sent"


def test_resend_callback_rejects_malformed_or_unrelated_payloads(env):
    del env
    import base64
    import hashlib
    import hmac

    from app.modules.hosted_admin.infrastructure.mail_provider import Resend

    raw_secret = b"0123456789abcdef0123456789abcdef"
    secret = "whsec_" + base64.b64encode(raw_secret).decode()
    provider = Resend(None, "from@example.invalid", secret)
    now = 1_700_000_000_000
    ts = str(now // 1000)

    def sign(body: bytes) -> dict[str, str]:
        msg = f"msg_1.{ts}.".encode() + body
        sig = base64.b64encode(hmac.new(raw_secret, msg, hashlib.sha256).digest()).decode()
        return {"svix-id": "msg_1", "svix-timestamp": ts, "svix-signature": f"v1,{sig}"}

    for bad_body in (
        b"{not-json",
        b"[]",
        b'{"type":123}',
        b'{"type":"email.delivered","data":null}',
        b'{"type":"email.delivered","data":{"email_id":"e1","tags":[]}}',
        b'{"type":"email.delivered","data":{"email_id":"e1","tags":{"dispatch":""}}}',
        b'{"type":"email.delivered","data":{"email_id":123,"tags":{"dispatch":"d1"}}}',
    ):
        with pytest.raises(ValueError, match="Invalid notification"):
            provider.callback(sign(bad_body), bad_body, now)
