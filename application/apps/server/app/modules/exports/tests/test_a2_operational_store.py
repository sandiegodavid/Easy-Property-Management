"""Slice A2 tests: exports.sqlite schema, state machine, audit, fences, reconciliation & retention."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import stat
import uuid

import pytest
from sqlalchemy import event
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
    FailOperationRequest,
    LegalHoldRequest,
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


def _plan(
    datasets: list[str] | None = None,
    *,
    disclosures: DisclosureOptions | None = None,
    read_blocked_modules: frozenset[str] = frozenset(),
):
    reg = ExportRegistry()
    return reg.plan_selection(
        datasets or ["portfolio/properties"],
        disclosures=disclosures,
        read_blocked_modules=read_blocked_modules,
    )


def _admit(
    store: ExportsStore,
    *,
    key: str,
    member_id: str = MEMBER_A,
    generation: int = 1,
    datasets: list[str] | None = None,
    disclosures: DisclosureOptions | None = None,
    read_blocked_modules: frozenset[str] = frozenset(),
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
            plan=_plan(
                datasets,
                disclosures=disclosures,
                read_blocked_modules=read_blocked_modules,
            ),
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


def test_happy_path_idempotent_replay_key_conflict_and_read_only_status_queries(
    tmp_path: Path,
) -> None:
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

        # A2-06: non-expired read queries do NOT open BEGIN IMMEDIATE write transactions.
        seen_sql: list[str] = []
        event.listen(store._engine, "before_cursor_execute", lambda *args: seen_sql.append(args[2]))
        assert store.get_operation(WS_ID, published.operation_id, now_ms=BASE_MS + 3000) is not None
        assert (
            store.get_by_request_key(
                WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                raw_request_key="req-key-alpha",
                now_ms=BASE_MS + 3000,
            )
            is not None
        )
        assert len(store.list_recent_for_member(WS_ID, MEMBER_A, now_ms=BASE_MS + 3000)) == 1
        assert not any("BEGIN IMMEDIATE" in stmt for stmt in seen_sql)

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


def test_cancel_publish_races_and_publish_invariants(tmp_path: Path) -> None:
    """Covers A2-01 (cancel execution & fencing) and A2-02 (publication invariants)."""
    store, _ = _make_store(tmp_path)
    actor = ExportActor(ExportActorKind.PRIMARY, MEMBER_A, session_id="sess-1")
    try:
        # 1. Cancel wins before publication: request_cancel -> canceling blocks publish_result.
        op1 = _admit(store, key="cancel-1", now_ms=BASE_MS).operation.operation_id
        store.mark_started(WS_ID, op1, snapshot_at_utc="2026-12-29T20:00:00Z", now_ms=BASE_MS + 100)
        store.mark_validating(WS_ID, op1, now_ms=BASE_MS + 200)
        canceling = store.request_cancel(WS_ID, op1, actor=actor, now_ms=BASE_MS + 300)
        assert canceling.lifecycle_state == ExportJobState.CANCELING
        # Idempotent cancel retry stays canceling without duplicating events.
        assert (
            store.request_cancel(WS_ID, op1, actor=actor, now_ms=BASE_MS + 310).lifecycle_state
            == ExportJobState.CANCELING
        )
        with pytest.raises(ExportStoreError) as exc_pub_canceled:
            store.publish_result(
                WS_ID,
                PublishOperationRequest(
                    operation_id=op1,
                    expected_workspace_generation=1,
                    expected_authority_revision=1,
                    is_partial=False,
                    artifact_handle="h-never",
                    artifact_sha256="b" * 64,
                    package_bytes=512,
                    total_rows=1,
                    dataset_updates=(
                        DatasetOutcomeUpdate(
                            dataset_key="portfolio/properties",
                            outcome_status=DatasetExecutionStatus.INCLUDED,
                            row_count=1,
                        ),
                    ),
                ),
                now_ms=BASE_MS + 350,
            )
        assert exc_pub_canceled.value.code == "operation_canceled"
        # Finalize canceled retains reserved_bytes until verified cleanup (A2-03).
        canceled = store.finalize_canceled(WS_ID, op1, now_ms=BASE_MS + 400)
        assert canceled.lifecycle_state == ExportJobState.CANCELED
        assert canceled.reserved_bytes == 4096
        store.mark_artifact_cleaned(WS_ID, op1, now_ms=BASE_MS + 450)
        assert store.get_operation(WS_ID, op1, now_ms=BASE_MS + 460).reserved_bytes == 0

        # 2. Publish wins before cancel: request_cancel returns actual published operation.
        op2 = _admit(store, key="pub-wins", now_ms=BASE_MS + 500).operation.operation_id
        published = _publish(store, op2, handle="h-win", now_ms=BASE_MS + 1_500)
        assert published.lifecycle_state == ExportJobState.COMPLETE
        cancel_after = store.request_cancel(WS_ID, op2, actor=actor, now_ms=BASE_MS + 1_600)
        assert cancel_after.lifecycle_state == ExportJobState.COMPLETE
        assert cancel_after.artifact_state == ArtifactState.AVAILABLE
        store.delete_artifact(
            WS_ID, op2, actor=actor, now_ms=BASE_MS + 1_700, release_reservation=True
        )

        # 3. A2-02: publish rejects unknown dataset, pending remaining, zero selected included,
        # and incoherent is_partial vs Tier 2 blocked / failed datasets.
        op3 = _admit(
            store,
            key="partial-check",
            datasets=["portfolio/properties", "money/financial_activity"],
            read_blocked_modules=frozenset({"finance"}),
            now_ms=BASE_MS + 2_000,
        ).operation.operation_id
        store.mark_started(
            WS_ID, op3, snapshot_at_utc="2026-12-29T20:00:00Z", now_ms=BASE_MS + 2_100
        )
        store.mark_validating(WS_ID, op3, now_ms=BASE_MS + 2_200)

        # Unknown dataset key rejected.
        with pytest.raises(ExportStoreError) as exc_unk:
            store.publish_result(
                WS_ID,
                PublishOperationRequest(
                    operation_id=op3,
                    expected_workspace_generation=1,
                    expected_authority_revision=1,
                    is_partial=True,
                    artifact_handle="h-unk",
                    artifact_sha256="c" * 64,
                    package_bytes=128,
                    total_rows=1,
                    dataset_updates=(
                        DatasetOutcomeUpdate(
                            "portfolio/nonexistent", DatasetExecutionStatus.INCLUDED, 1
                        ),
                    ),
                ),
                now_ms=BASE_MS + 2_300,
            )
        assert exc_unk.value.code == "invalid_dataset_update"

        # Unresolved pending dataset rejected.
        with pytest.raises(ExportStoreError) as exc_pend:
            store.publish_result(
                WS_ID,
                PublishOperationRequest(
                    operation_id=op3,
                    expected_workspace_generation=1,
                    expected_authority_revision=1,
                    is_partial=True,
                    artifact_handle="h-pend",
                    artifact_sha256="c" * 64,
                    package_bytes=128,
                    total_rows=0,
                    dataset_updates=(),
                ),
                now_ms=BASE_MS + 2_310,
            )
        assert exc_pend.value.code == "unresolved_pending_datasets"

        # Zero included selected datasets rejected.
        with pytest.raises(ExportStoreError) as exc_zero:
            store.publish_result(
                WS_ID,
                PublishOperationRequest(
                    operation_id=op3,
                    expected_workspace_generation=1,
                    expected_authority_revision=1,
                    is_partial=True,
                    artifact_handle="h-zero",
                    artifact_sha256="c" * 64,
                    package_bytes=128,
                    total_rows=0,
                    dataset_updates=(
                        DatasetOutcomeUpdate(
                            "portfolio/properties",
                            DatasetExecutionStatus.FAILED,
                            None,
                            reason_code="reader_error",
                        ),
                    ),
                ),
                now_ms=BASE_MS + 2_320,
            )
        assert exc_zero.value.code == "no_included_selected_datasets"

        # Incoherent is_partial=False when Tier 2 blocked selected money dataset is skipped.
        with pytest.raises(ExportStoreError) as exc_incoh:
            store.publish_result(
                WS_ID,
                PublishOperationRequest(
                    operation_id=op3,
                    expected_workspace_generation=1,
                    expected_authority_revision=1,
                    is_partial=False,
                    artifact_handle="h-incoh",
                    artifact_sha256="c" * 64,
                    package_bytes=128,
                    total_rows=5,
                    dataset_updates=(
                        DatasetOutcomeUpdate(
                            "portfolio/properties", DatasetExecutionStatus.INCLUDED, 5
                        ),
                    ),
                ),
                now_ms=BASE_MS + 2_330,
            )
        assert exc_incoh.value.code == "incoherent_partial_status"

        # With is_partial=True it publishes cleanly as partial!
        pub_partial = store.publish_result(
            WS_ID,
            PublishOperationRequest(
                operation_id=op3,
                expected_workspace_generation=1,
                expected_authority_revision=1,
                is_partial=True,
                artifact_handle="h-part",
                artifact_sha256="c" * 64,
                package_bytes=256,
                total_rows=5,
                dataset_updates=(
                    DatasetOutcomeUpdate(
                        "portfolio/properties", DatasetExecutionStatus.INCLUDED, 5
                    ),
                ),
                reason_code="source_module_read_blocked",
            ),
            now_ms=BASE_MS + 2_340,
        )
        assert pub_partial.lifecycle_state == ExportJobState.PARTIAL
        assert pub_partial.skipped_dataset_count == 1
    finally:
        store.close()


def test_archive_slot_limit_rolling_quotas_and_reservation_cleanup_idempotency(
    tmp_path: Path,
) -> None:
    store, _ = _make_store(tmp_path)
    actor = ExportActor(ExportActorKind.PRIMARY, MEMBER_A)
    try:
        # 2 available archives fill the workspace archive slots.
        op1 = _admit(store, key="k1", now_ms=BASE_MS).operation.operation_id
        _publish(store, op1, handle="h1", now_ms=BASE_MS + 1_000)
        op2 = _admit(store, key="k2", now_ms=BASE_MS + 2_000).operation.operation_id
        _publish(store, op2, handle="h2", now_ms=BASE_MS + 3_000)

        with pytest.raises(ExportStoreError) as exc_slots:
            _admit(store, key="k3", now_ms=BASE_MS + 4_000)
        assert exc_slots.value.code == "archive_slots_full"

        # A2-03: default delete_artifact fences access but retains reserved_bytes until cleanup.
        deleted = store.delete_artifact(WS_ID, op1, actor=actor, now_ms=BASE_MS + 5_000)
        assert deleted.artifact_state == ArtifactState.DELETED
        assert deleted.reserved_bytes == 1024
        assert deleted.artifact_cleaned_at is None
        # Idempotent retry of delete is safe.
        assert (
            store.delete_artifact(WS_ID, op1, actor=actor, now_ms=BASE_MS + 5_100).artifact_state
            == ArtifactState.DELETED
        )
        # Verified cleanup releases reservation once; retry is idempotent (no duplicate event).
        store.mark_artifact_cleaned(WS_ID, op1, now_ms=BASE_MS + 5_200)
        cleaned = store.get_operation(WS_ID, op1, now_ms=BASE_MS + 5_250)
        assert cleaned.reserved_bytes == 0
        assert cleaned.artifact_cleaned_at == BASE_MS + 5_200
        rev_after_clean = cleaned.revision
        store.mark_artifact_cleaned(WS_ID, op1, now_ms=BASE_MS + 5_300)
        assert store.get_operation(WS_ID, op1, now_ms=BASE_MS + 5_350).revision == rev_after_clean
        cleanup_events = [
            e
            for e in store.list_events(WS_ID, operation_id=op1)
            if e.event_type == ExportEventType.CLEANUP_COMPLETED
        ]
        assert len(cleanup_events) == 1

        # Failed runs do NOT consume the 5/hour success quota and retain reservation until cleaned.
        op_fail = _admit(store, key="kfail", now_ms=BASE_MS + 6_000).operation.operation_id
        failed = store.finalize_failed(
            WS_ID,
            FailOperationRequest(op_fail, reason_code="snapshot_lost"),
            now_ms=BASE_MS + 7_000,
        )
        assert failed.reserved_bytes == 4096
        store.mark_artifact_cleaned(WS_ID, op_fail, now_ms=BASE_MS + 7_100)
        assert store.get_operation(WS_ID, op_fail, now_ms=BASE_MS + 7_200).reserved_bytes == 0

        # Complete 3 more (total 5 completed/partial in rolling hour).
        for idx in range(3, 6):
            t = BASE_MS + idx * 10_000
            if idx == 5:
                op_id = _admit(
                    store,
                    key=f"k{idx}",
                    datasets=["portfolio/properties", "money/financial_activity"],
                    read_blocked_modules=frozenset({"finance"}),
                    now_ms=t,
                ).operation.operation_id
            else:
                op_id = _admit(store, key=f"k{idx}", now_ms=t).operation.operation_id
            _publish(store, op_id, handle=f"h{idx}", is_partial=(idx == 5), now_ms=t + 1_000)
            store.delete_artifact(
                WS_ID, op_id, actor=actor, now_ms=t + 2_000, release_reservation=True
            )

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


def test_db_triggers_enforce_terminal_outcome_freeze_dataset_guards_and_audit(
    tmp_path: Path,
) -> None:
    """Covers A2-07 terminal outcome freeze and export_datasets INSERT OR REPLACE / DELETE guards."""
    store, db_path = _make_store(tmp_path)
    try:
        op_id = _admit(store, key="imm-1", now_ms=BASE_MS).operation.operation_id
        published = _publish(store, op_id, handle="h-imm", now_ms=BASE_MS + 1_000)
        assert published.expires_at is not None
    finally:
        store.close()

    engine = create_sqlite_engine(db_path)
    try:
        # 1. Cannot mutate terminal lifecycle_state OR terminal package_bytes/total_rows/handle.
        for sql in (
            "UPDATE main.export_operations SET lifecycle_state='failed', revision=revision+1 WHERE operation_id=?",
            "UPDATE main.export_operations SET package_bytes=9999, revision=revision+1 WHERE operation_id=?",
            "UPDATE main.export_operations SET total_rows=999, revision=revision+1 WHERE operation_id=?",
            "UPDATE main.export_operations SET artifact_handle='h-tamper', revision=revision+1 WHERE operation_id=?",
            "UPDATE main.export_operations SET expires_at=expires_at+60000, revision=revision+1 WHERE operation_id=?",
        ):
            with pytest.raises(IntegrityError):
                with engine.begin() as conn:
                    conn.exec_driver_sql(sql, (op_id,))

        # 2. Cannot UPDATE, INSERT OR REPLACE, INSERT new row, or DELETE on terminal/available export_datasets.
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "UPDATE main.export_datasets SET row_count=99 WHERE operation_id=?",
                    (op_id,),
                )
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "INSERT OR REPLACE INTO main.export_datasets ("
                    "operation_id, dataset_key, category, selection_origin, disclosure_flags_json, "
                    "outcome_status, row_count, warning_count, reason_code, dependency_reason_code, updated_at"
                    ") VALUES (?,?, 'portfolio', 'selected', '{}', 'included', 999, 0, NULL, NULL, ?)",
                    (op_id, "portfolio/properties", BASE_MS + 2_000),
                )
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "INSERT INTO main.export_datasets ("
                    "operation_id, dataset_key, category, selection_origin, disclosure_flags_json, "
                    "outcome_status, row_count, warning_count, reason_code, dependency_reason_code, updated_at"
                    ") VALUES (?,?, 'portfolio', 'selected', '{}', 'included', 1, 0, NULL, NULL, ?)",
                    (op_id, "portfolio/extra", BASE_MS + 2_000),
                )
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql(
                    "DELETE FROM main.export_datasets WHERE operation_id=?",
                    (op_id,),
                )

        # 3. Cannot update export_events (strictly append-only).
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.exec_driver_sql("UPDATE main.export_events SET reason_code='tampered'")

        # 4. Cannot resurrect available after expired.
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


def test_fences_suspension_reconciliation_retention_legal_hold_and_opt_in_reuse(
    tmp_path: Path,
) -> None:
    store, _ = _make_store(tmp_path)
    actor = ExportActor(ExportActorKind.PRIMARY, MEMBER_A)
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

        # Fence member A: interrupts pending job immediately, retaining reserved_bytes until cleanup (A2-03).
        interrupted, invalidated = store.fence_member_authority(
            WS_ID,
            MEMBER_A,
            reason_code="primary_transferred",
            now_ms=BASE_MS + 100,
        )
        assert interrupted == (res.operation.operation_id,)
        assert invalidated == ()
        assert (
            store.get_operation(
                WS_ID, res.operation.operation_id, now_ms=BASE_MS + 110
            ).reserved_bytes
            == 4096
        )
        store.mark_artifact_cleaned(WS_ID, res.operation.operation_id, now_ms=BASE_MS + 120)

        # A2-05: opt-in-only export stores NULL reusable_selection_json and does NOT shadow prior selection.
        opt_only = _admit(
            store,
            key="opt-only-1",
            member_id=MEMBER_A,
            datasets=["people/provider_references"],
            disclosures=DisclosureOptions(include_provider_references=True),
            now_ms=BASE_MS + 150,
        ).operation
        assert opt_only.reusable_selected_datasets is None
        assert store.get_latest_reusable_selection(WS_ID, MEMBER_A, now_ms=BASE_MS + 160) == (
            "portfolio/properties",
        )
        store.finalize_canceled(
            WS_ID, opt_only.operation_id, now_ms=BASE_MS + 170, release_reservation=True
        )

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

        # Startup reconciliation: surviving valid handle, abandoned job (keeps reservation until cleaned),
        # orphan disk handle, and missing handle becoming unavailable while preserving history.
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
        assert store.get_operation(WS_ID, op_pending, now_ms=BASE_MS + 6_050).reserved_bytes == 4096
        store.mark_artifact_cleaned(WS_ID, op_pending, now_ms=BASE_MS + 6_060)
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

        # A2-04: set_legal_hold requires actor + reason_code and appends ADMIN_INTERVENTION event.
        store.delete_artifact(
            WS_ID, op_ok, actor=actor, now_ms=BASE_MS + 9_000, release_reservation=True
        )
        with pytest.raises(ExportStoreError) as exc_hold_reason:
            store.set_legal_hold(
                WS_ID,
                LegalHoldRequest(op_ok, True, actor_id="admin-1", reason_code=""),
                now_ms=BASE_MS + 9_050,
            )
        assert exc_hold_reason.value.code == "reason_required"
        store.set_legal_hold(
            WS_ID,
            LegalHoldRequest(op_ok, True, actor_id="admin-1", reason_code="litigation_hold"),
            now_ms=BASE_MS + 9_100,
        )
        hold_events = [
            e
            for e in store.list_events(WS_ID, operation_id=op_ok)
            if e.event_type == ExportEventType.ADMIN_INTERVENTION
        ]
        assert len(hold_events) == 1
        assert hold_events[0].actor_id == "admin-1"
        assert hold_events[0].reason_code == "litigation_hold"
        assert hold_events[0].measurements == {"legal_hold": True}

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


def _create_business_db(tmp_path: Path) -> Path:
    biz_dir = tmp_path / "biz"
    biz_dir.mkdir(exist_ok=True)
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
    return biz_db


def _assert_exports_audit_fails(biz_db: Path, exports_db: Path) -> None:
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


def test_shared_validator_and_workspace_audit_reject_inconsistent_exports_stores(
    tmp_path: Path,
) -> None:
    """Covers A2-08: unbound meta, foreign events, opt-in reusable selection, count drift."""
    biz_db = _create_business_db(tmp_path)

    # Valid bound store passes.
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
        op_id = _admit(store, key="valid-1", now_ms=BASE_MS).operation.operation_id
        _publish(store, op_id, handle="h-valid", now_ms=BASE_MS + 1_000)
    finally:
        store.close()

    checks = audit_hosted_assignment(
        biz_db,
        exports_db=exports_db,
        application_directory=APPLICATION,
    )
    assert next(c for c in checks if c.name == "exports_store").status == "passed"

    # Case 1: Unbound export_meta with an event row fails validation & workspace_audit.
    unbound_db = _private_db(tmp_path, "unbound.sqlite")
    initialize_store(HostedStore.EXPORTS, unbound_db, application_directory=APPLICATION)
    raw = sqlite3.connect(unbound_db)
    try:
        raw.execute(
            "INSERT INTO export_events ("
            "event_id, workspace_id, workspace_generation, operation_id, sequence_no, "
            "correlation_id, event_type, actor_kind, actor_id, session_id, occurred_at, "
            "reason_code, measurements_json, retain_until"
            ") VALUES (?,?,1,NULL,1,'c','access_denied','system','system:test',NULL,?,NULL,NULL,?)",
            (str(uuid.uuid4()), MEMBER_B, BASE_MS, BASE_MS + AUDIT_RETENTION_MS),
        )
        raw.commit()
    finally:
        raw.close()
    _assert_exports_audit_fails(biz_db, unbound_db)

    # Case 2: Foreign workspace_id in export_events on a bound store fails.
    foreign_ev_db = _private_db(tmp_path, "foreign_ev.sqlite")
    s2 = ExportsStore(foreign_ev_db, application_directory=APPLICATION)
    s2.ensure_binding(WS_ID, now_ms=BASE_MS)
    s2.close()
    raw = sqlite3.connect(foreign_ev_db)
    try:
        raw.execute(
            "INSERT INTO export_events ("
            "event_id, workspace_id, workspace_generation, operation_id, sequence_no, "
            "correlation_id, event_type, actor_kind, actor_id, session_id, occurred_at, "
            "reason_code, measurements_json, retain_until"
            ") VALUES (?,?,1,NULL,1,'c','access_denied','system','system:test',NULL,?,NULL,NULL,?)",
            (str(uuid.uuid4()), MEMBER_B, BASE_MS, BASE_MS + AUDIT_RETENTION_MS),
        )
        raw.commit()
    finally:
        raw.close()
    _assert_exports_audit_fails(biz_db, foreign_ev_db)

    # Case 3: Opt-in sensitive dataset injected into reusable_selection_json fails.
    bad_reuse_db = _private_db(tmp_path, "bad_reuse.sqlite")
    s3 = ExportsStore(bad_reuse_db, application_directory=APPLICATION)
    s3.ensure_binding(WS_ID, now_ms=BASE_MS)
    op3 = _admit(s3, key="reuse-bad", now_ms=BASE_MS).operation.operation_id
    s3.close()
    raw = sqlite3.connect(bad_reuse_db)
    try:
        raw.execute(
            "UPDATE export_operations SET reusable_selection_json=?, revision=revision+1 "
            "WHERE operation_id=?",
            ('{"datasets":["people/provider_references"]}', op3),
        )
        raw.commit()
    finally:
        raw.close()
    _assert_exports_audit_fails(biz_db, bad_reuse_db)

    # Case 4: Forbidden telemetry key in export_events fails.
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
    _assert_exports_audit_fails(biz_db, exports_db)
