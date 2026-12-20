"""Focused tests for H07 alerting, deduplication, recovery notices, metrics, and Ready upsert."""

import pytest
from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.h07_alerts import H07AlertTracker
from app.modules.hosted_admin.tests.test_admin_control import DEPLOYMENT_ID, env as env
from app.modules.hosted_admin.tests.test_provision_worker import protection_job
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

pytestmark = pytest.mark.parametrize("env", ["epm.local"], indirect=True)


def test_provision_ready_upserts_existing_observations_and_recovery(env):
    w, j, r = protection_job(env)
    key = X25519PrivateKey.generate()
    w.sender_key = key.public_key()
    with w.engine.begin() as db:
        db.execute(
            text("""INSERT INTO operator_source_observations(
                operator_id,workspace_id,access_epoch,effective_enabled,usage_bytes,usable_bytes,
                source_revision,observed_at,checked_at,freshness_state,revision
            ) VALUES(:op,:ws,1,0,10,100,1,1,1,'stale',1)"""),
            dict(op=j.row.operator_id, ws=j.row.workspace_id),
        )
        db.execute(
            text("""INSERT INTO workspace_recovery_status(
                operator_id,workspace_id,source_epoch,source_revision,latest_point_ref,
                captured_at,verified_at,checked_at,observed_at,dirty_since,protection_state,revision
            ) VALUES(:op,:ws,1,1,'old',1,1,1,1,1,'unknown',1)"""),
            dict(op=j.row.operator_id, ws=j.row.workspace_id),
        )
    assert w.publish(j, r)
    with w.engine.connect() as db:
        obs = db.execute(
            text(
                "SELECT freshness_state, revision FROM operator_source_observations "
                "WHERE operator_id=:op"
            ),
            dict(op=j.row.operator_id),
        ).one()
        rec = db.execute(
            text(
                "SELECT protection_state, dirty_since, revision FROM workspace_recovery_status "
                "WHERE operator_id=:op"
            ),
            dict(op=j.row.operator_id),
        ).one()
    assert obs.freshness_state == "known" and obs.revision == 2
    assert rec.protection_state == "healthy" and rec.dirty_since is None and rec.revision == 2


def test_h07_alert_tracker_deduplicates_and_emits_recovery_and_metrics(env):
    w, j, r = protection_job(env)
    key = X25519PrivateKey.generate()
    w.sender_key = key.public_key()
    tracker = H07AlertTracker()

    # Stale worker lease triggers alert once and deduplicates on repeat evaluation.
    first = tracker.evaluate(
        w.engine, deployment_id=DEPLOYMENT_ID, profile="local_docker", now=w.clock() + 1_000_000
    )
    assert len(first.new_alerts) == 1
    assert first.new_alerts[0].kind == "stale_worker"
    second = tracker.evaluate(
        w.engine, deployment_id=DEPLOYMENT_ID, profile="local_docker", now=w.clock() + 1_000_000
    )
    assert second.new_alerts == ()
    assert len(second.active) == 1

    # Publishing Ready clears the alert, emits a recovery notice, and reports readiness vs claim timing.
    assert w.publish(j, r)
    third = tracker.evaluate(
        w.engine, deployment_id=DEPLOYMENT_ID, profile="local_docker", now=w.clock() + 5_000
    )
    assert third.active == ()
    assert len(third.recovered) == 1
    assert third.recovered[0].previous_kind == "stale_worker"
    assert len(third.metrics) == 1
    assert third.metrics[0].time_to_readiness_ms is not None
    assert third.metrics[0].time_waiting_for_claim_ms == 5_000


def test_h07_alert_tracker_emits_same_stage_escalation(env):
    w, j, _r = protection_job(env)
    tracker = H07AlertTracker()

    with w.engine.begin() as db:
        db.execute(
            text(
                "UPDATE provisioning_jobs SET state='pending', lease_owner=NULL, lease_until=NULL, "
                "revision=revision+1 WHERE operation_id=:op"
            ),
            dict(op=j.row.operation_id),
        )
    queued = tracker.evaluate(
        w.engine, deployment_id=DEPLOYMENT_ID, profile="local_docker", now=w.clock() + 1_000_000
    )
    assert [a.kind for a in queued.new_alerts] == ["queue_age"]

    with w.engine.begin() as db:
        db.execute(
            text(
                "UPDATE provisioning_jobs SET state='running', lease_owner='w', lease_until=1, "
                "fence=fence+1, revision=revision+1 WHERE operation_id=:op"
            ),
            dict(op=j.row.operation_id),
        )
    escalated = tracker.evaluate(
        w.engine, deployment_id=DEPLOYMENT_ID, profile="local_docker", now=w.clock() + 1_000_000
    )
    assert [a.kind for a in escalated.new_alerts] == ["stale_worker"]


def test_h07_alert_tracker_emits_both_uncertain_delivery_and_protection_gap(env):
    w, j, r = protection_job(env)
    key = X25519PrivateKey.generate()
    w.sender_key = key.public_key()
    tracker = H07AlertTracker()

    assert w.publish(j, r)
    with w.engine.begin() as db:
        db.execute(
            text(
                "UPDATE invitation_outbox SET state='uncertain', reserved_at=:now, "
                "checkpoint_ref='pt:1', sealed_payload=NULL, revision=revision+1 "
                "WHERE operation_id=:op"
            ),
            dict(now=w.clock(), op=j.row.operation_id),
        )
        db.execute(
            text(
                "UPDATE workspace_recovery_status SET protection_state='unknown', "
                "revision=revision+1 WHERE operator_id=:op"
            ),
            dict(op=j.row.operator_id),
        )
    both = tracker.evaluate(
        w.engine, deployment_id=DEPLOYMENT_ID, profile="local_docker", now=w.clock() + 5_000
    )
    assert {a.kind for a in both.active} == {"uncertain_delivery", "protection_gap"}


def test_evaluate_alerts_logs_activation_and_recovery(env, caplog):
    from app.modules.hosted_admin.infrastructure.provision_service import evaluate_alerts

    w, j, r = protection_job(env)
    key = X25519PrivateKey.generate()
    w.sender_key = key.public_key()
    tracker = H07AlertTracker()

    with caplog.at_level("INFO"):
        env["clock"].value += 1_000_000
        first = evaluate_alerts(w, tracker)
        assert [a.kind for a in first.new_alerts] == ["stale_worker"]

        env["clock"].value -= 1_000_000
        assert w.publish(j, r)
        second = evaluate_alerts(w, tracker)
        assert [n.previous_kind for n in second.recovered] == ["stale_worker"]

    assert any("H07 alert stale_worker" in rec.message for rec in caplog.records)
    assert any("H07 alert recovered stale_worker" in rec.message for rec in caplog.records)


def test_supervisor_samples_expired_lease_before_takeover(env, caplog, monkeypatch):
    from app.modules.hosted_admin.infrastructure.provision_service import supervise

    worker, _, _ = protection_job(env)
    env["clock"].value += 1_000_000

    def takeover():
        assert "H07 alert stale_worker" in caplog.text
        assert worker.claim()
        raise InterruptedError

    monkeypatch.setattr(worker, "once", takeover)
    with pytest.raises(InterruptedError):
        supervise(worker)


def test_alert_monitor_continues_while_worker_is_blocked(env, monkeypatch):
    from threading import Event
    from app.modules.hosted_admin.infrastructure import provision_service

    worker, _, _ = protection_job(env)
    blocked = Event()
    sampled = Event()

    def evaluate(worker, tracker):
        if blocked.is_set():
            sampled.set()

    def once():
        blocked.set()
        assert sampled.wait(5)
        raise InterruptedError

    monkeypatch.setattr(provision_service, "evaluate_alerts", evaluate)
    monkeypatch.setattr(worker, "once", once)
    with pytest.raises(InterruptedError):
        provision_service.supervise(worker)
