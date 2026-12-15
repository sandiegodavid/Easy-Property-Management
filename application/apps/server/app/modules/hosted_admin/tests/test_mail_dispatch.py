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
    assert "Daily limit" in summary(read(), w.clock())["status"]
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
    assert not w.once()
    assert read().sealed_payload is None and read().lifecycle == "expired"


def test_gate(env, tmp_path, monkeypatch):
    w, read = setup(env, tmp_path, monkeypatch)
    w.protection.ready = lambda row: False
    assert not w.once()
    assert read().reserved_at is None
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
    with w.engine.begin() as db:
        db.execute(text("UPDATE invitation_outbox SET state='sending'"))
    with pytest.raises(ValueError, match="outcome"):
        w.journal.reconcile(w.engine)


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

    monkeypatch.setattr(invitation_delivery, "_queue", fail)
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
