"""SUB-002 Admin projection and offline refresh against real paired stores."""

import asyncio
from fastapi import FastAPI
from app.modules.hosted_admin.application.pilot_contracts import AdminCommand, RefreshSource
from app.platform.hosted_contracts.operations import CommandIntent, OperationState
from app.platform.hosted_contracts.semantic import semantic_hash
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
            db, scope=c.binding.scope, access_epoch=1, reading=report, window=(None, c.clock())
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
    item = p.directory.data.items[0]
    assert item.effective_plan_code == "pilot" and item.effective_lifecycle == "active"
    assert item.effective_max_units is None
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
    assert save(c, original) == "superseded"
    c.clock.return_value += 100
    for field, value in (
        ("access_epoch", 2),
        ("deployment_id", str(uuid4())),
        ("binding_id", str(uuid4())),
        ("scope", c.binding.scope.model_copy(update={"workspace_id": str(uuid4())})),
    ):
        bad = reading(c, 19, revision=5)
        bad.binding = bad.binding.model_copy(update={field: value})
        assert save(c, bad) == "conflict"
    for field, value in (
        ("policy_revision", 2),
        ("policy_receipt", str(uuid4())),
        ("measured_at", NOW),
    ):
        bad = reading(c, 19, revision=5)
        bad.units = bad.units.model_copy(update={field: value})
        assert save(c, bad) == ("superseded" if field == "measured_at" else "conflict")
    assert save(c, reading(c, 19, revision=2)) == "superseded"
    assert page(c).unit_totals.active_units == 3
    assert save(c, reading(c, 6, generation=2)) == "known"
    c.clock.return_value += 10
    assert save(c, reading(c, 21, revision=7)) == "superseded"
    assert page(c).unit_totals.active_units == 6
    with pytest.raises(IntegrityError), immediate_transaction(c.engine) as db:
        db.execute(text("UPDATE operator_source_observations SET unit_measured_at=NULL"))
    with immediate_transaction(c.engine) as db:
        db.execute(text("UPDATE operators SET access_epoch=2"))
    assert page(c).unit_totals.unavailable == 1
    assert save(c, reading(c, 7, generation=2)) == "conflict"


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
            window=(None, c.clock()),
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


@pytest.mark.parametrize("count", [3, 99])
def test_retry_after_outage(context, count):
    c = context
    report = reading(c, 3)
    save(c, report)
    c.source.side_effect = OSError()
    c.worker.run_once()
    c.clock.return_value += 1
    report.observed_at = c.clock()
    report.units = report.units.model_copy(update=dict(active_units=count))
    assert save(c, report) == ("known" if count == 3 else "conflict")
    units = page(c).directory.data.items[0].units
    assert units.active_units == 3
    assert units.state == ("known" if count == 3 else "stale")


def manual(c):
    with c.engine.connect() as db:
        assignment = db.execute(
            text("SELECT component_deployment_id FROM component_deployments WHERE operator_id=:op"),
            dict(op=c.binding.scope.operator_id),
        ).scalar_one()
        revision = db.execute(text("SELECT revision FROM operators")).scalar_one()
    intent = CommandIntent[RefreshSource](
        deployment_id=c.actor.deployment_id,
        scope=c.binding.scope,
        kind="refresh_source",
        expected_revision=revision,
        access_epoch=1,
        payload=RefreshSource(assignment_id=assignment),
    )
    return c.service.execute(
        c.actor,
        AdminCommand(
            operation_id=str(uuid4()),
            idempotency_key=str(uuid4()),
            intent=intent,
            request_hash=semantic_hash(intent),
        ),
    )


@pytest.mark.parametrize("existing", [True, False])
@pytest.mark.parametrize("scheduled", [True, False])
def test_fixed_tick_failure_preserves_concurrent_success(context, existing, scheduled):
    c = context
    if existing:
        save(c, reading(c, 2))
        c.clock.return_value += 1

    def fail(*args):
        save(c, reading(c, 4))
        raise OSError()

    c.source.side_effect = fail
    if scheduled:
        c.worker.run_once()
    else:
        assert manual(c).state == OperationState.SUCCEEDED
    assert page(c).unit_totals.active_units == 4
    with c.engine.connect() as db:
        assert db.execute(
            text("SELECT effective_enabled,usage_bytes FROM operator_source_observations")
        ).one() == (1, 42)


def test_scheduled_refresh_overtakes_manual(context):
    c = context

    def delayed(*args):
        original = reading(c, 2)
        c.clock.return_value += 1
        c.worker.inspector = Mock(return_value=reading(c, 5))
        c.worker.run_once()
        return original

    c.source.side_effect = delayed
    result = manual(c)
    assert result.state == OperationState.SUCCEEDED and result.error_code is None
    assert page(c).unit_totals.active_units == 5


def test_sweep_pause_starts_after_inspection(context):
    c = context

    def slow(*args):
        c.clock.return_value += 5000
        return reading(c, 3)

    c.source.side_effect = slow
    c.worker.run_once()
    deadline = c.clock() + REFRESH_MS
    c.worker.request(c.binding.scope.operator_id)
    c.worker.run_once()
    c.clock.return_value = deadline - 1
    c.worker.run_once()
    assert c.source.call_count == 2
    c.clock.return_value = deadline
    c.worker.run_once()
    assert c.source.call_count == 3


def test_private_poll_reloads_idle_operator(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(APPLICATION / "deploy/hosted-mvp/local-test"))
    import operator_server as server

    ref = Mock(return_value="old")
    monkeypatch.setattr(server, "read_active_business_ref", ref)
    snapshot = Mock(side_effect=lambda access, engine: engine.count)
    monkeypatch.setattr(server.local_observation, "snapshot", snapshot)

    def build(path):
        return (
            FastAPI(),
            SimpleNamespace(count={"old": 2, "new": 7}[path.name], dispose=Mock()),
            Mock(),
        )

    app = server._ReloadableOperatorApp(
        rec_engine=Mock(),
        data_dir=tmp_path,
        ws_config=tmp_path / "config.json",
        initial_ref="old",
        build_app=build,
    )

    async def exercise():
        messages = asyncio.Queue()
        replies = asyncio.Queue()
        task = asyncio.create_task(app._handle_lifespan(messages.get, replies.put))
        await messages.put({"type": "lifespan.startup"})
        assert (await replies.get())["type"] == "lifespan.startup.complete"
        assert await asyncio.to_thread(app.observation, None) == 2
        ref.return_value = "new"
        assert await asyncio.to_thread(app.observation, None) == 7

        def switch_again(*args):
            ref.return_value = "old"
            return 7

        snapshot.side_effect = switch_again
        with pytest.raises(ValueError, match="Workspace changed"):
            await asyncio.to_thread(app.observation, None)
        await messages.put({"type": "lifespan.shutdown"})
        await task

    asyncio.run(exercise())


def test_manual_duplicate_and_conflicting_count(context):
    c = context
    report = reading(c, 3)
    save(c, report)
    c.source.return_value = report
    assert manual(c).state == OperationState.SUCCEEDED
    c.clock.return_value += 1
    report.observed_at = c.clock()
    report.units = report.units.model_copy(update=dict(active_units=99))
    result = manual(c)
    assert result.state == OperationState.NEEDS_ATTENTION
    assert result.error_code == "source_conflict"
    assert page(c).unit_totals.active_units == 3


@pytest.mark.parametrize("scheduled", [False, True])
def test_overlapping_failures_never_claim_success(context, scheduled):
    c = context
    if scheduled:
        save(c, reading(c, 4))

    def fail_after_competitor(*args):
        c.source.side_effect = OSError()
        if scheduled:
            c.worker.run_once()
        else:
            inner = manual(c)
            assert inner.state == OperationState.NEEDS_ATTENTION
            assert inner.error_code == "source_unreachable"
        raise OSError()

    c.source.side_effect = fail_after_competitor
    outer = manual(c)
    assert outer.state == OperationState.NEEDS_ATTENTION
    assert outer.error_code == "source_unreachable"
    with c.engine.connect() as db:
        row = db.execute(
            text(
                "SELECT revision, freshness_state, unit_state, active_units FROM operator_source_observations"
            )
        ).one()
    assert row == ((2, "known", "stale", 4) if scheduled else (1, "unavailable", None, None))


@pytest.mark.parametrize("cached", [False, True])
def test_partial_success_overtakes_manual_failure(context, cached):
    c = context
    if cached:
        save(c, reading(c, 3))
    measured = c.clock()
    c.clock.return_value += 1

    def delayed_failure(*args):
        c.worker.inspector = Mock(return_value=reading(c, None))
        c.worker.run_once()
        raise OSError()

    c.source.side_effect = delayed_failure
    result = manual(c)
    assert result.state == OperationState.SUCCEEDED and result.error_code is None
    units = page(c).directory.data.items[0].units
    assert units.state == ("stale" if cached else "unavailable")
    assert units.active_units == (3 if cached else None)
    assert units.measured_at == (measured if cached else None)
    with c.engine.connect() as db:
        assert db.execute(
            text(
                "SELECT effective_enabled, usage_bytes, observed_at FROM operator_source_observations"
            )
        ).one() == (1, 42, c.clock())


def test_later_page_expires_units_at_server_time(context):
    from app.modules.hosted_admin.application.ui_contracts import AdminFilters
    from app.platform.hosted_contracts.reads import ContinuationCursor, CursorContext

    c = context
    save(c, reading(c, 3))
    first = page(c)
    assert first.unit_totals.expires_in_ms == STALE_MS
    assert first.directory.data.items[0].units.expires_in_ms == STALE_MS
    cursor = ContinuationCursor(
        context=CursorContext(
            deployment_id=c.actor.deployment_id,
            scope=DeploymentScope(),
            endpoint="admin_operators",
            filter_hash=semantic_hash(AdminFilters()),
            as_of=c.clock(),
            source_revision=first.directory.data.freshness.source_revision,
            ordering_version=2,
        ),
        position=("1", str(uuid4()), "0"),
        limit=1,
    )
    c.clock.return_value += STALE_MS
    later = c.service.list_operators(
        c.actor,
        ObservationQuery(
            deployment_id=c.actor.deployment_id, scope=DeploymentScope(), limit=1, cursor=cursor
        ),
    )
    assert later.unit_totals.stale == 1 and later.unit_totals.active_units is None
    assert later.directory.data.items[0].units.state == "stale"
    assert later.unit_totals.expires_in_ms is None
    c.source.assert_not_called()


def test_review_requires_thirty_days_of_current_excess(context):
    from app.modules.hosted_admin.infrastructure.unit_observations import observation

    c = context
    report = reading(c, 12)
    start = c.clock() - 30 * 86400000
    report.units = report.units.model_copy(update={"overage_since": start})
    assert save(c, report) == "known"
    with c.engine.connect() as db:
        row = dict(db.execute(text("SELECT * FROM operator_source_observations")).mappings().one())
    assert row["unit_overage_since"] == start
    row.update(
        effective_max_units=10,
        effective_policy_revision=1,
        effective_lifecycle="trial",
        effective_starts_at=c.clock() + 1,
        effective_expires_at=c.clock() + 2,
    )
    assert not observation(row, c.clock() - 1).review_required
    assert not observation(row, c.clock()).review_required
    assert observation(row, c.clock() + 1).review_required
    assert not observation(row, c.clock() + 2).review_required
    row.update(effective_starts_at=start, effective_expires_at=None)
    assert observation(row, c.clock()).review_required
    assert not observation(row, c.clock() + STALE_MS).review_required
    row["effective_lifecycle"] = "expired"
    assert not observation(row, c.clock()).review_required
