"""Slice A2 tests: exports.sqlite schema, state machine, audit, fences, reconciliation & retention."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import stat
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.exports.application.registry import ExportRegistry
from app.modules.exports.domain.lifecycle import (
    ARTIFACT_LIFETIME_MS,
    AUDIT_RETENTION_MS,
    DETAIL_RETENTION_MS,
    ROLLING_HOUR_MS,
    ArtifactState,
    DatasetExecutionStatus,
    ExportActorKind,
    ExportEventType,
    ExportJobState,
    ExportStage,
    ExportStoreError,
)
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.exports.infrastructure.store import ExportsStore
from app.modules.exports.infrastructure.store_models import (
    AdmitOperationRequest,
    DatasetOutcomeUpdate,
    ExportActor,
    PublishOperationRequest,
    SecurityAuditEventRequest,
)
from app.platform.hosted_schema import (
    HostedSchemaError,
    InitializationResult,
    initialize_store,
    validate_schema,
)
from app.platform.product_migrations import initialize_latest_schema
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine
from app.workspace_audit import audit_hosted_assignment

APPLICATION = Path(__file__).resolve().parents[6]
WS_ID = "11111111-1111-4111-8111-111111111111"
MEMBER_A = "22222222-2222-4222-8222-222222222222"
MEMBER_B = "33333333-3333-4333-8333-333333333333"
BASE_MS = 1_767_000_000_000


def _private_db(tmp_path: Path, name: str = "exports.sqlite") -> Path:
    private_dir = tmp_path / "private_exports"
    private_dir.mkdir(mode=0o700, exist_ok=True)
    os.chmod(private_dir, 0o700)
    return private_dir / name


def _make_store(tmp_path: Path) -> tuple[ExportsStore, Path]:
    db_path = _private_db(tmp_path)
    store = ExportsStore(db_path, application_directory=APPLICATION)
    store.ensure_binding(WS_ID, now_ms=BASE_MS)
    return store, db_path


def _plan(datasets: list[str] | None = None, *, disclosures: DisclosureOptions | None = None):
    reg = ExportRegistry()
    return reg.plan_selection(
        datasets or ["portfolio/properties"],
        disclosures=disclosures,
    )


def _admit(
    store: ExportsStore,
    *,
    key: str,
    member_id: str = MEMBER_A,
    generation: int = 1,
    datasets: list[str] | None = None,
    disclosures: DisclosureOptions | None = None,
    now_ms: int = BASE_MS,
    reserved_bytes: int = 4096,
):
    return store.admit_operation(
        AdmitOperationRequest(
            workspace_id=WS_ID,
            workspace_generation=generation,
            initiating_member_id=member_id,
            authority_revision=1,
            raw_request_key=key,
            plan=_plan(datasets, disclosures=disclosures),
            reserved_bytes=reserved_bytes,
            actor_kind=ExportActorKind.PRIMARY,
            session_id="sess-1",
        ),
        now_ms=now_ms,
    )


def _publish(
    store: ExportsStore,
    operation_id: str,
    *,
    generation: int = 1,
    handle: str = "art-001",
    is_partial: bool = False,
    now_ms: int = BASE_MS + 1000,
    updates: tuple[DatasetOutcomeUpdate, ...] | None = None,
):
    store.mark_started(
        WS_ID,
        operation_id,
        snapshot_at_utc="2026-12-29T20:00:00Z",
        now_ms=now_ms - 500,
    )
    store.mark_validating(WS_ID, operation_id, now_ms=now_ms - 200)
    return store.publish_result(
        WS_ID,
        PublishOperationRequest(
            operation_id=operation_id,
            expected_workspace_generation=generation,
            expected_authority_revision=1,
            is_partial=is_partial,
            artifact_handle=handle,
            artifact_sha256="a" * 64,
            package_bytes=1024,
            total_rows=12,
            dataset_updates=updates
            or (
                DatasetOutcomeUpdate(
                    dataset_key="portfolio/properties",
                    outcome_status=DatasetExecutionStatus.INCLUDED,
                    row_count=12,
                ),
            ),
            encrypted_summary_blob=b"0123456789abcdef",
            summary_nonce=b"0123456789ab",
            reason_code="money_reconciliation_failed" if is_partial else None,
        ),
        now_ms=now_ms,
    )


def test_exports_store_initializes_privately_and_revalidates_read_only(tmp_path: Path) -> None:
    db_path = _private_db(tmp_path)
    first = initialize_store(HostedStore.EXPORTS, db_path, application_directory=APPLICATION)
    second = initialize_store(HostedStore.EXPORTS, db_path, application_directory=APPLICATION)
    assert first == InitializationResult.INITIALIZED
    assert second == InitializationResult.ALREADY_INITIALIZED
    assert stat.S_IMODE(db_path.stat().st_mode) == 0o600

    engine = create_sqlite_engine(db_path)
    try:
        with engine.begin() as conn:
            fp = validate_schema(conn, HostedStore.EXPORTS, application_directory=APPLICATION)
            assert len(fp) == 64
    finally:
        engine.dispose()


def test_happy_path_idempotent_replay_and_key_conflict(tmp_path: Path) -> None:
    store, _ = _make_store(tmp_path)
    try:
        first = _admit(store, key="req-key-alpha", now_ms=BASE_MS)
        assert first.replayed is False
        assert first.operation.lifecycle_state == ExportJobState.QUEUED
        assert first.operation.stage == ExportStage.QUEUED

        # Identical replay returns original operation without consuming another active slot.
        replay = _admit(store, key="req-key-alpha", now_ms=BASE_MS + 10)
        assert replay.replayed is True
        assert replay.operation.operation_id == first.operation.operation_id

        # Same key with changed selection is a 409 conflict.
        with pytest.raises(ExportStoreError) as exc_conflict:
            _admit(store, key="req-key-alpha", datasets=["people/parties"], now_ms=BASE_MS + 20)
        assert exc_conflict.value.code == "request_key_conflict"

        # Different key while active is blocked by single-active-per-workspace limit.
        with pytest.raises(ExportStoreError) as exc_active:
            _admit(store, key="req-key-beta", now_ms=BASE_MS + 30)
        assert exc_active.value.code == "active_operation_exists"

        # Complete publication atomically updates counts, transient result and audit events.
        published = _publish(store, first.operation.operation_id, now_ms=BASE_MS + 2000)
        assert published.lifecycle_state == ExportJobState.COMPLETE
        assert published.artifact_state == ArtifactState.AVAILABLE
        assert published.expires_at == BASE_MS + 2000 + ARTIFACT_LIFETIME_MS
        assert published.reserved_bytes == 1024
        assert published.included_dataset_count == 1

        # Late replay after expiry still returns retained outcome, never creates a new job.
        expired_now = published.expires_at + 1
        late_replay = _admit(store, key="req-key-alpha", now_ms=expired_now)
        assert late_replay.replayed is True
        assert late_replay.operation.operation_id == published.operation_id
        assert late_replay.operation.artifact_state == ArtifactState.EXPIRED

        events = store.list_events(WS_ID, operation_id=published.operation_id)
        assert [e.event_type for e in events] == [
            ExportEventType.OPERATION_ADMITTED,
            ExportEventType.OPERATION_STARTED,
            ExportEventType.OPERATION_COMPLETED,
            ExportEventType.ARTIFACT_EXPIRED,
        ]
        assert [e.sequence_no for e in events] == [1, 2, 3, 4]
    finally:
        store.close()


def test_archive_slot_limit_rolling_quotas_and_failed_runs_exempt(tmp_path: Path) -> None:
    store, _ = _make_store(tmp_path)
    try:
        # 2 available archives fill the workspace archive slots.
        op1 = _admit(store, key="k1", now_ms=BASE_MS).operation.operation_id
        _publish(store, op1, handle="h1", now_ms=BASE_MS + 1_000)
        op2 = _admit(store, key="k2", now_ms=BASE_MS + 2_000).operation.operation_id
        _publish(store, op2, handle="h2", now_ms=BASE_MS + 3_000)

        with pytest.raises(ExportStoreError) as exc_slots:
            _admit(store, key="k3", now_ms=BASE_MS + 4_000)
        assert exc_slots.value.code == "archive_slots_full"

        # Deleting one frees a slot immediately without evicting the other unexpired archive.
        actor = ExportActor(ExportActorKind.PRIMARY, MEMBER_A)
        deleted = store.delete_artifact(WS_ID, op1, actor=actor, now_ms=BASE_MS + 5_000)
        assert deleted.artifact_state == ArtifactState.DELETED
        assert deleted.reserved_bytes == 0
        # Idempotent retry of delete is safe.
        assert (
            store.delete_artifact(WS_ID, op1, actor=actor, now_ms=BASE_MS + 5_100).artifact_state
            == ArtifactState.DELETED
        )

        # Failed runs do NOT consume the 5/hour success quota.
        op_fail = _admit(store, key="kfail", now_ms=BASE_MS + 6_000).operation.operation_id
        store.finalize_failed(WS_ID, op_fail, reason_code="snapshot_lost", now_ms=BASE_MS + 7_000)

        # Complete 3 more (total 5 completed/partial in rolling hour).
        for idx in range(3, 6):
            t = BASE_MS + idx * 10_000
            op_id = _admit(store, key=f"k{idx}", now_ms=t).operation.operation_id
            _publish(store, op_id, handle=f"h{idx}", is_partial=(idx == 5), now_ms=t + 1_000)
            store.delete_artifact(WS_ID, op_id, actor=actor, now_ms=t + 2_000)

        # 6th attempt inside rolling hour hits quota_exceeded with retry_after_ms.
        with pytest.raises(ExportStoreError) as exc_quota:
            _admit(store, key="k6", now_ms=BASE_MS + 100_000)
        assert exc_quota.value.code == "quota_exceeded"
        assert exc_quota.value.retry_after_ms is not None
        assert exc_quota.value.retry_after_ms > 0

        # Once the oldest completion rolls past 1 hour, admission succeeds again.
        after_hour = BASE_MS + 1_000 + ROLLING_HOUR_MS + 1
        admitted = _admit(store, key="k6", now_ms=after_hour)
        assert admitted.replayed is False
    finally:
        store.close()


def test_db_triggers_enforce_terminal_immutability_expiry_and_append_only_audit(
    tmp_path: Path,
) -> None:
    store, db_path = _make_store(tmp_path)
    try:
        op_id = _admit(store, key="imm-1", now_ms=BASE_MS).operation.operation_id
        published = _publish(store, op_id, handle="h-imm", now_ms=BASE_MS + 1_000)
        assert published.expires_at is not None
    finally:
        store.close()

    engine = create_sqlite_engine(db_path)
    try:
        # 1. Cannot mutate terminal lifecycle_state.
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "UPDATE main.export_operations SET lifecycle_state='failed', revision=revision+1 "
                    "WHERE operation_id=?",
                    (op_id,),
                )
        # 2. Cannot extend absolute expires_at.
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "UPDATE main.export_operations SET expires_at=expires_at+60000, revision=revision+1 "
                    "WHERE operation_id=?",
                    (op_id,),
                )
        # 3. Cannot mutate export_datasets after terminal state.
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "UPDATE main.export_datasets SET row_count=99 WHERE operation_id=?",
                    (op_id,),
                )
        # 4. Cannot update export_events (strictly append-only).
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql("UPDATE main.export_events SET reason_code='tampered'")
        # 5. Cannot resurrect available after expired.
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "DELETE FROM main.export_transient_results WHERE operation_id=?",
                (op_id,),
            )
            conn.exec_driver_sql(
                "UPDATE main.export_operations SET artifact_state='expired', revision=revision+1 "
                "WHERE operation_id=?",
                (op_id,),
            )
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "UPDATE main.export_operations SET artifact_state='available', revision=revision+1 "
                    "WHERE operation_id=?",
                    (op_id,),
                )
    finally:
        engine.dispose()


def test_fences_suspension_reconciliation_retention_and_member_isolation(tmp_path: Path) -> None:
    store, _ = _make_store(tmp_path)
    try:
        # Reusable selection strips opt-in provider datasets and isolates per initiating member.
        res = _admit(
            store,
            key="reuse-1",
            member_id=MEMBER_A,
            datasets=["portfolio/properties", "people/provider_references"],
            disclosures=DisclosureOptions(include_provider_references=True),
            now_ms=BASE_MS,
        )
        assert res.operation.reusable_selected_datasets == ("portfolio/properties",)
        assert store.get_latest_reusable_selection(WS_ID, MEMBER_A, now_ms=BASE_MS + 10) == (
            "portfolio/properties",
        )
        assert store.get_latest_reusable_selection(WS_ID, MEMBER_B, now_ms=BASE_MS + 10) is None
        assert len(store.list_recent_for_member(WS_ID, MEMBER_A, now_ms=BASE_MS + 10)) == 1
        assert store.list_recent_for_member(WS_ID, MEMBER_B, now_ms=BASE_MS + 10) == ()

        # Fence member A: interrupts pending job immediately.
        interrupted, invalidated = store.fence_member_authority(
            WS_ID,
            MEMBER_A,
            reason_code="primary_transferred",
            now_ms=BASE_MS + 100,
        )
        assert interrupted == (res.operation.operation_id,)
        assert invalidated == ()

        # Publish an artifact for member B, then advance workspace generation (e.g. restore).
        op_b = _admit(
            store, key="b-1", member_id=MEMBER_B, now_ms=BASE_MS + 200
        ).operation.operation_id
        _publish(store, op_b, handle="h-b1", now_ms=BASE_MS + 1_200)
        new_gen, int_gen, inv_gen = store.advance_workspace_generation(
            WS_ID,
            reason_code="workspace_restored",
            now_ms=BASE_MS + 2_000,
        )
        assert new_gen == 2
        assert int_gen == ()
        assert inv_gen == (op_b,)
        op_b_after = store.get_operation(WS_ID, op_b, now_ms=BASE_MS + 2_100)
        assert op_b_after is not None
        assert op_b_after.artifact_state == ArtifactState.INVALIDATED

        # Suspension blocks new admission without blocking cleanup.
        store.set_admissions_suspended(
            WS_ID,
            suspended=True,
            reason_code="incident_containment",
            actor_id="admin-1",
            now_ms=BASE_MS + 2_500,
        )
        with pytest.raises(ExportStoreError) as exc_susp:
            _admit(store, key="blocked-by-susp", generation=2, now_ms=BASE_MS + 2_600)
        assert exc_susp.value.code == "exports_suspended"
        store.mark_artifact_cleaned(WS_ID, op_b, now_ms=BASE_MS + 2_700)
        store.set_admissions_suspended(
            WS_ID,
            suspended=False,
            reason_code=None,
            actor_id="admin-1",
            now_ms=BASE_MS + 2_800,
        )

        # Startup reconciliation: one surviving valid handle, one abandoned job, one orphan disk file;
        # then a second reconcile verifying missing-on-disk handle becomes unavailable while preserving history.
        op_ok = _admit(
            store, key="ok-2", generation=2, now_ms=BASE_MS + 3_000
        ).operation.operation_id
        _publish(store, op_ok, generation=2, handle="h-keep", now_ms=BASE_MS + 4_000)
        op_pending = _admit(
            store, key="pend-2", generation=2, now_ms=BASE_MS + 5_000
        ).operation.operation_id

        report = store.reconcile_on_startup(
            WS_ID,
            current_generation=2,
            existing_handles=["h-keep", "h-orphan-junk"],
            now_ms=BASE_MS + 6_000,
        )
        assert report.interrupted_operation_ids == (op_pending,)
        assert report.unavailable_operation_ids == ()
        assert report.orphan_artifact_handles == ("h-orphan-junk",)
        assert (
            store.get_operation(WS_ID, op_ok, now_ms=BASE_MS + 6_100).artifact_state
            == ArtifactState.AVAILABLE
        )

        op_missing = _admit(
            store, key="miss-2", generation=2, now_ms=BASE_MS + 6_500
        ).operation.operation_id
        _publish(store, op_missing, generation=2, handle="h-gone", now_ms=BASE_MS + 7_000)
        report_missing = store.reconcile_on_startup(
            WS_ID,
            current_generation=2,
            existing_handles=["h-keep"],
            now_ms=BASE_MS + 8_000,
        )
        assert report_missing.unavailable_operation_ids == (op_missing,)
        assert (
            store.get_operation(WS_ID, op_missing, now_ms=BASE_MS + 8_100).artifact_state
            == ArtifactState.UNAVAILABLE
        )

        # Legal hold protects op_ok while 30-day compaction & 12-month purge clean older non-held ops.
        store.delete_artifact(
            WS_ID,
            op_ok,
            actor=ExportActor(ExportActorKind.PRIMARY, MEMBER_A),
            now_ms=BASE_MS + 9_000,
        )
        store.set_legal_hold(WS_ID, op_ok, legal_hold=True, now_ms=BASE_MS + 9_100)

        # At 31 days: compaction clears reusable_selection_json and disclosures_json.
        at_31d = BASE_MS + DETAIL_RETENTION_MS + 100_000
        compact_report = store.run_retention_maintenance(WS_ID, now_ms=at_31d)
        assert op_ok in compact_report.compacted_operation_ids
        assert store.get_operation(WS_ID, op_ok, now_ms=at_31d).reusable_selected_datasets is None
        assert store.get_operation(WS_ID, op_ok, now_ms=at_31d).disclosures is None

        # At 13 months: non-held ops are purged, legal_hold op_ok survives!
        at_13m = BASE_MS + AUDIT_RETENTION_MS + 100_000
        purge_report = store.run_retention_maintenance(WS_ID, now_ms=at_13m)
        assert op_b in purge_report.purged_operation_ids
        assert op_ok not in purge_report.purged_operation_ids
        assert store.get_operation(WS_ID, op_ok, now_ms=at_13m) is not None
        assert store.get_operation(WS_ID, op_b, now_ms=at_13m) is None
    finally:
        store.close()


def test_forbidden_metadata_keys_are_rejected_and_workspace_audit_validates_exports_db(
    tmp_path: Path,
) -> None:
    store, exports_db = _make_store(tmp_path)
    try:
        with pytest.raises(ExportStoreError) as exc_forbid:
            store.record_security_event(
                SecurityAuditEventRequest(
                    workspace_id=WS_ID,
                    workspace_generation=1,
                    event_type=ExportEventType.OPERATION_COMPLETED,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:worker",
                    correlation_id="corr-1",
                    measurements={"financial_totals": {"money_in": "100.00"}},
                ),
                now_ms=BASE_MS,
            )
        assert exc_forbid.value.code == "forbidden_metadata_key"
    finally:
        store.close()

    # Build matching business workspace SQLite with WS_ID to exercise workspace_audit.
    biz_dir = tmp_path / "biz"
    biz_dir.mkdir()
    biz_db = biz_dir / "workspace.sqlite"
    initialize_latest_schema(biz_db)
    biz_engine = create_sqlite_engine(biz_db)
    try:
        with biz_engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
                "VALUES (1, ?, 1, '2026-12-29T00:00:00Z')",
                (WS_ID,),
            )
    finally:
        biz_engine.dispose()

    checks = audit_hosted_assignment(
        biz_db,
        exports_db=exports_db,
        application_directory=APPLICATION,
    )
    exports_check = next(c for c in checks if c.name == "exports_store")
    assert exports_check.status == "passed"

    # Injecting a forbidden telemetry key directly into SQLite must fail validate_schema & workspace_audit!
    raw = sqlite3.connect(exports_db)
    try:
        raw.execute(
            "INSERT INTO export_events ("
            "event_id, workspace_id, workspace_generation, operation_id, sequence_no, "
            "correlation_id, event_type, actor_kind, actor_id, session_id, occurred_at, "
            "reason_code, measurements_json, retain_until"
            ") VALUES (?,?,1,NULL,99,'c','operation_completed','system','system:test',NULL,?,NULL,?,?)",
            (
                str(uuid.uuid4()),
                WS_ID,
                BASE_MS,
                '{"money_in":"999.00"}',
                BASE_MS + AUDIT_RETENTION_MS,
            ),
        )
        raw.commit()
    finally:
        raw.close()

    failed_checks = audit_hosted_assignment(
        biz_db,
        exports_db=exports_db,
        application_directory=APPLICATION,
    )
    failed_exports = next(c for c in failed_checks if c.name == "exports_store")
    assert failed_exports.status == "failed"
    assert failed_exports.reason == "incompatible_schema_or_records"

    exp_engine = create_sqlite_engine(exports_db)
    try:
        with exp_engine.begin() as conn:
            with pytest.raises(HostedSchemaError):
                validate_schema(conn, HostedStore.EXPORTS, application_directory=APPLICATION)
    finally:
        exp_engine.dispose()
