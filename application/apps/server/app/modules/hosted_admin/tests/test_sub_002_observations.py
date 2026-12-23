"""SUB-002 Admin projection and offline refresh against real paired stores."""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.modules.hosted_access.application.handoff_channel import UnitReport
from app.modules.hosted_admin.infrastructure.admin_control import AdminControlService
from app.modules.hosted_admin.infrastructure.unit_observations import (
    save_observation,
    STALE_MS,
    REFRESH_MS,
)
from app.modules.hosted_admin.infrastructure.unit_refresh import UnitRefreshWorker
from app.modules.hosted_admin.tests.test_sub_001_slice2 import (
    _setup_stores,
    inspect_assignment,
    NOW,
    ISSUER,
    APPLICATION,
)
from app.platform.hosted_contracts.authority import ObservationQuery
from app.platform.hosted_contracts.values import DeploymentScope
from app.platform.sqlite_engine import immediate_transaction


@pytest.fixture
def context(tmp_path):
    env = _setup_stores(tmp_path)
    engine = env["admin_engine"]
    binding = env["binding"]
    clock = Mock(return_value=NOW + 1000)
    source = Mock()
    ctx = SimpleNamespace(
        engine=engine,
        actor=env["admin_actor"],
        binding=binding,
        receipt=inspect_assignment(env).policy_receipt,
        clock=clock,
        source=source,
        worker=UnitRefreshWorker(engine, source, clock),
        service=AdminControlService(
            engine,
            issuer=ISSUER,
            clock=clock,
            application_directory=APPLICATION,
            source_inspector=source,
        ),
    )
    try:
        yield ctx
    finally:
        engine.dispose()
        env["access_engine"].dispose()


def reading(c, count, *, generation=1, revision=1):
    binding = c.binding.model_copy(update=dict(resource_generation=generation))
    return SimpleNamespace(
        binding=binding,
        source_revision=revision,
        observed_at=c.clock(),
        effective_enabled=True,
        usage_bytes=42,
        units=UnitReport(
            binding_id=binding.binding_id,
            resource_generation=generation,
            policy_revision=1,
            policy_receipt=c.receipt,
            active_units=count,
            measured_at=c.clock() if count is not None else None,
        ),
    )


def save(c, report):
    with immediate_transaction(c.engine) as db:
        return save_observation(
            db, scope=c.binding.scope, access_epoch=1, reading=report, window=(c.clock(), c.clock())
        )


def page(c):
    return c.service.list_operators(
        c.actor,
        ObservationQuery(deployment_id=c.actor.deployment_id, scope=DeploymentScope(), limit=1),
    )


def test_coverage_snapshot_no_fanout_and_age(context):
    c = context
    assert page(c).unit_totals.unavailable == 1
    assert save(c, reading(c, None)) == "known"
    assert page(c).unit_totals.active_units is None
    c.clock.return_value += 1
    assert save(c, reading(c, 0)) == "known"
    captured = c.clock()
    p = page(c)
    assert p.unit_totals.known == 1 and p.unit_totals.active_units == 0
    assert p.directory.data.items[0].units.state == "known"
    c.clock.return_value += 1
    save(c, reading(c, None))
    p = page(c)
    assert p.unit_totals.stale == 1 and p.unit_totals.active_units is None
    detail = c.service.detail_operator(c.actor, c.binding.scope.operator_id)
    assert detail.operator.units == p.directory.data.items[0].units
    assert detail.operator.units.measured_at == captured and detail.operator.units.active_units == 0
    c.clock.return_value += 1
    save(c, reading(c, 5))
    c.clock.return_value += STALE_MS
    p = page(c)
    assert p.unit_totals.stale == 1 and p.directory.data.items[0].units.state == "stale"
    c.source.assert_not_called()


def test_order_scope_and_new_generation(context):
    c = context
    original = reading(c, 3, revision=4)
    assert save(c, original) == "known"
    assert save(c, original) == "ignored"
    c.clock.return_value += 100
    for field, value in (
        ("access_epoch", 2),
        ("deployment_id", str(uuid4())),
        ("binding_id", str(uuid4())),
        ("scope", c.binding.scope.model_copy(update={"workspace_id": str(uuid4())})),
    ):
        bad = reading(c, 19, revision=5)
        bad.binding = bad.binding.model_copy(update={field: value})
        assert save(c, bad) == "ignored"
    for field, value in (
        ("policy_revision", 2),
        ("policy_receipt", str(uuid4())),
        ("measured_at", NOW),
    ):
        bad = reading(c, 19, revision=5)
        bad.units = bad.units.model_copy(update={field: value})
        assert save(c, bad) == "ignored"
    assert save(c, reading(c, 19, revision=2)) == "ignored"
    assert page(c).unit_totals.active_units == 3
    assert save(c, reading(c, 6, generation=2)) == "known"
    c.clock.return_value += 10
    assert save(c, reading(c, 21, revision=7)) == "ignored"
    assert page(c).unit_totals.active_units == 6
    with pytest.raises(IntegrityError), immediate_transaction(c.engine) as db:
        db.execute(text("UPDATE operator_source_observations SET unit_measured_at=NULL"))
    with immediate_transaction(c.engine) as db:
        db.execute(text("UPDATE operators SET access_epoch=2"))
    assert page(c).unit_totals.unavailable == 1
    assert save(c, reading(c, 7, generation=2)) == "ignored"


def test_coalesced_refresh_outage_and_restart(context):
    c = context
    op = c.binding.scope.operator_id
    c.source.return_value = reading(c, 4)
    c.worker.run_once()
    assert page(c).unit_totals.active_units == 4
    c.clock.return_value += 100
    c.source.side_effect = OSError()
    for _ in range(10):
        c.worker.request(op)
    c.worker.run_once()
    c.worker.run_once()
    assert c.source.call_count == 2
    assert page(c).unit_totals.stale == 1
    c.clock.return_value += REFRESH_MS
    c.source.side_effect = None
    c.source.return_value = reading(c, 9)
    c.worker.run_once()
    assert page(c).unit_totals.active_units == 9
    c.clock.return_value += 1
    c.source.return_value = reading(c, 2, generation=2)
    UnitRefreshWorker(c.engine, c.source, c.clock).run_once()
    assert page(c).unit_totals.active_units == 2


def test_new_epoch_recounts_after_adoption_and_never_carries_old_units(context):
    c = context
    original = reading(c, 7, revision=9)
    save(c, original)
    with immediate_transaction(c.engine) as db:
        db.execute(text("UPDATE operators SET access_epoch=2"))
    c.binding = c.binding.model_copy(update=dict(access_epoch=2))
    c.clock.return_value += 100
    c.source.return_value = reading(c, None)
    c.worker.run_once()
    assert page(c).unit_totals.unavailable == 1
    c.clock.return_value += 100
    c.source.return_value = reading(c, 1)
    c.worker.request(c.binding.scope.operator_id)
    c.worker.run_once()
    assert page(c).unit_totals.active_units == 1
    c.clock.return_value += 100
    c.source.return_value = original
    c.worker.request(c.binding.scope.operator_id)
    c.worker.run_once()
    assert page(c).unit_totals.active_units == 1


def test_rollback_and_late_failed_refresh_leave_newer_measurement(context):
    c = context
    with pytest.raises(RuntimeError), immediate_transaction(c.engine) as db:
        save_observation(
            db,
            scope=c.binding.scope,
            access_epoch=1,
            reading=reading(c, 6),
            window=(c.clock(), c.clock()),
        )
        raise RuntimeError("rollback")
    assert page(c).unit_totals.unavailable == 1

    def delayed_failure(*args):
        c.clock.return_value += 10
        save(c, reading(c, 3))
        raise OSError()

    c.source.side_effect = delayed_failure
    c.worker.run_once()
    assert page(c).unit_totals.active_units == 3
