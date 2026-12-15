"""Fresh copies exercise the real control-restore switch without touching the original."""

from contextlib import closing
import sqlite3

import pytest
from app.modules.hosted_admin.tests.test_automatic_claim import fixture as fixture
from app.modules.hosted_access.infrastructure.automatic_claim import Claims
from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.admin_recovery import _invalidate_restored_sessions
from app.modules.hosted_admin.infrastructure.provision_worker import Worker
from app.modules.hosted_admin.tests.test_admin_control import env as env
from app.modules.hosted_admin.tests.test_mail_dispatch import setup
from app.modules.hosted_admin.tests.test_provision_worker import setup_job
from app.platform.sqlite_engine import create_sqlite_engine

pytestmark = pytest.mark.parametrize("env", ["epm.local"], indirect=True)


def restored_copy(engine, path, clock):
    with engine.connect() as db, closing(sqlite3.connect(path)) as copy:
        db.connection.driver_connection.backup(copy)
    restored = create_sqlite_engine(path)
    _invalidate_restored_sessions(clock(), restored)
    return restored


def test_restore_fences_running_worker_and_stale_qualification(env, tmp_path):
    worker, op = setup_job(env)
    job = worker.claim()
    restored = restored_copy(worker.engine, tmp_path / "restored.sqlite", worker.clock)
    try:
        with restored.connect() as db:
            row = db.execute(
                text("SELECT state,last_reason,fence,lease_owner FROM provisioning_jobs")
            ).one()
            assert row == ("needs_attention", "control_restore_hold", job.effect.fence + 1, None)
            assert db.scalar(text("SELECT count(*) FROM capacity_commitments")) == 1
            q = env["service"].qualification
            assert not q.available(q.deployment, worker.clock(), db)
            identifier = db.scalar(
                text("SELECT audit_id FROM admin_audit WHERE action='provisioning_restore_hold'")
            )
            assert q.model_copy(update={"reviewed_restore_id": identifier}).available(
                q.deployment, worker.clock(), db
            )
        assert Worker(restored, worker.host, worker.adapter, worker.clock).claim() is None
        with worker.engine.connect() as db:
            assert db.scalar(text("SELECT state FROM provisioning_jobs")) == "running"
    finally:
        restored.dispose()


@pytest.mark.parametrize("accepted", [False, True])
def test_restore_invalidates_pending_and_sent_generations(env, tmp_path, monkeypatch, accepted):
    sender, read = setup(env, tmp_path, monkeypatch)
    if accepted:
        assert sender.once()
    restored = restored_copy(sender.engine, tmp_path / "restored.sqlite", sender.clock)
    try:
        with restored.connect() as db:
            assert db.scalar(text("SELECT state FROM invitations")) == "revoked"
            assert db.execute(text("SELECT state,sealed_payload FROM invitation_outbox")).one() == (
                "suppressed",
                None,
            )
            assert db.scalar(text("SELECT state FROM provisioning_jobs")) == "needs_attention"
            assert db.scalar(text("SELECT count(*) FROM provisioning_receipts")) > 0
        assert read().lifecycle == ("sent" if accepted else "pending_delivery")
    finally:
        restored.dispose()


@pytest.mark.parametrize("interrupted", [False, True])
def test_restore_preserves_claim_without_replaying_activation(fixture, tmp_path, interrupted):
    service, read, proof = fixture
    attempts = []

    def lost(row):
        attempts.append(row.claim_id)
        raise TimeoutError

    if interrupted:
        service.source.activate = lost
    service.start(proof)
    original = read()
    assert original.claim_phase == ("committed" if interrupted else "active")
    restored = restored_copy(service.engine, tmp_path / "claimed.sqlite", service.clock)
    try:
        Claims(restored, service.clock, service.source).reconcile(original.profile)
        assert len(attempts) == int(interrupted)
        with restored.connect() as db:
            assert db.scalar(text("SELECT claim_phase FROM invitation_outbox")) == (
                "attention" if interrupted else "active"
            )
            assert db.scalar(text("SELECT state FROM provisioning_jobs")) == (
                "needs_attention" if interrupted else "succeeded"
            )
            assert db.scalar(text("SELECT state FROM invitations")) == "claimed"
            assert db.scalar(text("SELECT count(*) FROM capacity_commitments")) == 1
    finally:
        restored.dispose()


def test_pre_ready_restore_after_delivery(env, tmp_path, monkeypatch):
    from app.modules.hosted_admin.tests import test_mail_dispatch as mail
    from app.modules.hosted_admin.tests.test_admin_control import actor
    from app.modules.hosted_admin.infrastructure.mail_dispatch import Journal
    from app.modules.hosted_recovery.infrastructure.r2_store import LocalDirectoryObjectStore

    original = mail.protection_job
    path = tmp_path / "before-ready.sqlite"

    def checkpoint(context):
        worker, job, receipt = original(context)
        with worker.engine.connect() as db, closing(sqlite3.connect(path)) as copy:
            db.connection.driver_connection.backup(copy)
        return worker, job, receipt

    monkeypatch.setattr(mail, "protection_job", checkpoint)
    sender, read = setup(env, tmp_path, monkeypatch)
    import local_mail

    assert sender.once()
    row = read()
    link = local_mail.handoff(env["service"], actor(), row.operator, dict(generation=1))
    journal = Journal(LocalDirectoryObjectStore(tmp_path / "journal"), mail.DEPLOYMENT_ID)
    journal.reconcile(sender.engine)
    restored = create_sqlite_engine(path)
    try:
        _invalidate_restored_sessions(sender.clock(), restored)
        sender.engine = restored
        with pytest.raises(ValueError, match="Dispatch history needs review"):
            journal.reconcile(restored)
        with pytest.raises(ValueError):
            local_mail.redeem(sender, "oak.localhost:18803", link["url"].split("=")[1])
        assert not sender.once()
        with restored.connect() as db:
            assert db.scalar(text("SELECT COUNT(*) FROM invitations")) == 0
            assert db.scalar(text("SELECT state FROM provisioning_jobs")) == "needs_attention"
            assert db.scalar(text("SELECT count(*) FROM capacity_commitments")) == 1
    finally:
        restored.dispose()
