"""Transactional operational store for DATA-004 workspace CSV exports (exports.sqlite)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import json
from pathlib import Path
import uuid

from sqlalchemy import Connection
from sqlalchemy.exc import IntegrityError

from app.modules.exports.application.incident_controls import (
    AdminCleanupRetryAudit,
    AdminOperationAction,
)
from app.modules.exports.domain.contract_v1 import DATASETS_V1
from app.modules.exports.domain.lifecycle import (
    ACTIVE_GENERATION_LIMIT_PER_WORKSPACE,
    ARTIFACT_LIFETIME_MS,
    AUDIT_RETENTION_MS,
    AVAILABLE_ARTIFACT_LIMIT_PER_WORKSPACE,
    DAILY_COMPLETED_LIMIT,
    DETAIL_RETENTION_MS,
    HOURLY_COMPLETED_LIMIT,
    PENDING_JOB_STATES,
    RECENT_OPERATIONS_LIMIT,
    ROLLING_DAY_MS,
    ROLLING_HOUR_MS,
    ArtifactState,
    DatasetExecutionStatus,
    ExportActorKind,
    ExportEventRecord,
    ExportEventType,
    ExportJobState,
    ExportMetaRecord,
    ExportOperationRecord,
    ExportStoreError,
    StartupReconciliationReport,
    fingerprint_request_key,
)
from app.modules.exports.domain.models import SelectionOrigin
from app.modules.exports.infrastructure.store_admin import (
    admin_cancel_operation_tx,
    admin_invalidate_artifact_tx,
    count_recent_anomalies_tx,
    count_workspace_live_states_tx,
    list_recent_admin_tx,
    list_uncleaned_terminal_artifacts_tx,
)
from app.modules.exports.infrastructure.store_maintenance import (
    advance_workspace_generation_tx,
    fence_member_authority_tx,
    fence_workspace_operations_tx,
    reconcile_startup_tx,
    run_retention_maintenance_tx,
    sync_workspace_generation_tx,
)
from app.modules.exports.infrastructure.store_models import (
    AdmitOperationRequest,
    AdmitOperationResult,
    DatasetOutcomeUpdate,
    ExportActor,
    FailOperationRequest,
    LegalHoldRequest,
    PublishOperationRequest,
    RetentionMaintenanceReport,
    SecurityAuditEventRequest,
)
from app.modules.exports.infrastructure.store_sql import (
    append_event,
    dump_json,
    expire_due_artifacts,
    load_datasets,
    load_meta,
    load_operation,
    map_event_row,
    map_operation_row,
)
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine

_DESCRIPTORS_BY_KEY = {item.key: item for item in DATASETS_V1}


@dataclass(frozen=True)
class _DatasetStats:
    included: int
    failed: int
    skipped: int
    warnings: int
    pending: int
    selected_included: int
    selected_skipped: int


def _check_admission_quotas(conn: Connection, workspace_id: str, *, now_ms: int) -> None:
    active_count = conn.exec_driver_sql(
        "SELECT COUNT(*) FROM main.export_operations "
        "WHERE workspace_id=? AND lifecycle_state IN ('queued','generating','validating','canceling')",
        (workspace_id,),
    ).scalar_one()
    if active_count >= ACTIVE_GENERATION_LIMIT_PER_WORKSPACE:
        raise ExportStoreError(
            "active_operation_exists",
            "Another export is already in progress for this workspace.",
        )
    available_count = conn.exec_driver_sql(
        "SELECT COUNT(*) FROM main.export_operations "
        "WHERE workspace_id=? AND artifact_state='available'",
        (workspace_id,),
    ).scalar_one()
    if available_count >= AVAILABLE_ARTIFACT_LIMIT_PER_WORKSPACE:
        raise ExportStoreError(
            "archive_slots_full",
            "Two export archives are already available; delete one or wait for expiry.",
        )
    _check_rolling_window(conn, workspace_id, ROLLING_HOUR_MS, HOURLY_COMPLETED_LIMIT, now_ms)
    _check_rolling_window(conn, workspace_id, ROLLING_DAY_MS, DAILY_COMPLETED_LIMIT, now_ms)


def _check_rolling_window(
    conn: Connection,
    workspace_id: str,
    window_ms: int,
    limit: int,
    now_ms: int,
) -> None:
    cutoff = now_ms - window_ms
    rows = (
        conn.exec_driver_sql(
            "SELECT completed_at FROM main.export_operations "
            "WHERE workspace_id=? AND lifecycle_state IN ('complete','partial') "
            "AND completed_at>? ORDER BY completed_at ASC",
            (workspace_id, cutoff),
        )
        .scalars()
        .all()
    )
    if len(rows) >= limit:
        oldest = int(rows[0])
        retry_after = max(1_000, (oldest + window_ms) - now_ms)
        raise ExportStoreError(
            "quota_exceeded",
            "Workspace export rate limit reached; retry later.",
            retry_after_ms=retry_after,
        )


def _reusable_non_sensitive_datasets(selected: Sequence[str]) -> list[str]:
    return [
        key
        for key in selected
        if key in _DESCRIPTORS_BY_KEY and _DESCRIPTORS_BY_KEY[key].required_disclosure is None
    ]


def _insert_plan_datasets(
    conn: Connection,
    operation_id: str,
    request: AdmitOperationRequest,
    *,
    now_ms: int,
) -> None:
    disclosures_json = dump_json(request.plan.disclosures.to_dict())
    rows: list[tuple[object, ...]] = []
    for key in request.plan.selected_datasets:
        rows.append(
            (key, SelectionOrigin.SELECTED.value, DatasetExecutionStatus.PENDING.value, None)
        )
    for key in request.plan.required_datasets:
        rows.append(
            (key, SelectionOrigin.REQUIRED.value, DatasetExecutionStatus.PENDING.value, None)
        )
    for blocked in request.plan.blocked_datasets:
        rows.append(
            (
                blocked.dataset_key,
                blocked.selection_origin.value,
                DatasetExecutionStatus.SKIPPED.value,
                blocked.reason_code,
            )
        )
    for key in request.plan.excluded_datasets:
        rows.append(
            (key, SelectionOrigin.EXCLUDED.value, DatasetExecutionStatus.EXCLUDED.value, None)
        )
    for key, origin, status, reason in rows:
        category = _DESCRIPTORS_BY_KEY[str(key)].category
        conn.exec_driver_sql(
            "INSERT INTO main.export_datasets ("
            "operation_id, dataset_key, category, selection_origin, disclosure_flags_json, "
            "outcome_status, row_count, warning_count, reason_code, dependency_reason_code, updated_at"
            ") VALUES (?,?,?,?,?,?,NULL,0,?,NULL,?)",
            (operation_id, key, category, origin, disclosures_json, status, reason, now_ms),
        )


def _apply_dataset_updates(
    conn: Connection,
    operation_id: str,
    updates: Sequence[DatasetOutcomeUpdate],
    *,
    now_ms: int,
) -> _DatasetStats:
    seen: set[str] = set()
    for item in updates:
        if item.dataset_key in seen:
            raise ExportStoreError(
                "duplicate_dataset_update",
                f"Duplicate dataset outcome update for '{item.dataset_key}'.",
            )
        seen.add(item.dataset_key)
        result = conn.exec_driver_sql(
            "UPDATE main.export_datasets "
            "SET outcome_status=?, row_count=?, warning_count=?, reason_code=?, "
            "dependency_reason_code=?, updated_at=? "
            "WHERE operation_id=? AND dataset_key=? AND outcome_status='pending'",
            (
                item.outcome_status.value,
                item.row_count,
                item.warning_count,
                item.reason_code,
                item.dependency_reason_code,
                now_ms,
                operation_id,
                item.dataset_key,
            ),
        )
        if result.rowcount != 1:
            raise ExportStoreError(
                "invalid_dataset_update",
                f"Dataset '{item.dataset_key}' is not a pending dataset for this operation.",
            )
    stats = (
        conn.exec_driver_sql(
            "SELECT "
            "SUM(CASE WHEN outcome_status='included' THEN 1 ELSE 0 END) AS inc_cnt, "
            "SUM(CASE WHEN outcome_status='failed' THEN 1 ELSE 0 END) AS fail_cnt, "
            "SUM(CASE WHEN outcome_status='skipped' THEN 1 ELSE 0 END) AS skip_cnt, "
            "SUM(CASE WHEN outcome_status='pending' THEN 1 ELSE 0 END) AS pend_cnt, "
            "SUM(CASE WHEN selection_origin='selected' AND outcome_status='included' THEN 1 ELSE 0 END) AS sel_inc_cnt, "
            "SUM(CASE WHEN selection_origin='selected' AND outcome_status='skipped' THEN 1 ELSE 0 END) AS sel_skip_cnt, "
            "COALESCE(SUM(warning_count), 0) AS warn_cnt "
            "FROM main.export_datasets WHERE operation_id=?",
            (operation_id,),
        )
        .mappings()
        .one()
    )
    return _DatasetStats(
        included=int(stats["inc_cnt"] or 0),
        failed=int(stats["fail_cnt"] or 0),
        skipped=int(stats["skip_cnt"] or 0),
        warnings=int(stats["warn_cnt"] or 0),
        pending=int(stats["pend_cnt"] or 0),
        selected_included=int(stats["sel_inc_cnt"] or 0),
        selected_skipped=int(stats["sel_skip_cnt"] or 0),
    )


def _validate_publish_preconditions(
    meta: ExportMetaRecord,
    op: ExportOperationRecord,
    request: PublishOperationRequest,
) -> None:
    if (
        meta.workspace_generation != request.expected_workspace_generation
        or op.workspace_generation != meta.workspace_generation
    ):
        raise ExportStoreError(
            "stale_workspace_generation",
            "Workspace generation advanced before publication.",
        )
    if op.authority_revision != request.expected_authority_revision:
        raise ExportStoreError(
            "authority_changed",
            "Member authority changed before publication.",
        )
    if op.lifecycle_state == ExportJobState.CANCELING:
        raise ExportStoreError(
            "operation_canceled",
            "Export operation is canceling; abort publication and clean up.",
        )
    if op.lifecycle_state != ExportJobState.VALIDATING:
        raise ExportStoreError(
            "publication_blocked",
            f"Operation cannot publish from state '{op.lifecycle_state.value}'.",
        )


def _validate_publish_dataset_stats(stats: _DatasetStats, *, is_partial: bool) -> None:
    if stats.pending != 0:
        raise ExportStoreError(
            "unresolved_pending_datasets",
            "Cannot publish while pending datasets remain unresolved.",
        )
    if stats.selected_included < 1:
        raise ExportStoreError(
            "no_included_selected_datasets",
            "Cannot publish an export with zero included selected datasets.",
        )
    has_incomplete = stats.failed > 0 or stats.selected_skipped > 0
    if is_partial != has_incomplete:
        raise ExportStoreError(
            "incoherent_partial_status",
            "Declared complete/partial status disagrees with dataset outcomes.",
        )


class ExportsStore:
    """Private SQLite operational store for DATA-004 export jobs, audit and lifecycle fences."""

    def __init__(self, db_path: Path, *, application_directory: Path) -> None:
        self._db_path = db_path
        self._application_directory = application_directory
        initialize_store(
            HostedStore.EXPORTS,
            db_path,
            application_directory=application_directory,
        )
        self._engine = create_sqlite_engine(db_path)

    def close(self) -> None:
        self._engine.dispose()

    @contextmanager
    def _write_tx(self):
        with self._engine.connect() as conn:
            conn.info["sqlite_immediate"] = True
            with conn.begin():
                yield conn

    def _expire_if_due(self, workspace_id: str, *, now_ms: int) -> None:
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            has_due = conn.exec_driver_sql(
                "SELECT 1 FROM main.export_operations "
                "WHERE workspace_id=? AND artifact_state='available' AND expires_at<=? LIMIT 1",
                (workspace_id, now_ms),
            ).first()
        if has_due is not None:
            with self._write_tx() as conn:
                expire_due_artifacts(conn, workspace_id, now_ms=now_ms)

    def ensure_binding(self, workspace_id: str, *, now_ms: int) -> ExportMetaRecord:
        with self._write_tx() as conn:
            existing = (
                conn.exec_driver_sql("SELECT * FROM main.export_meta WHERE id=1")
                .mappings()
                .one_or_none()
            )
            if existing is None:
                conn.exec_driver_sql(
                    "INSERT INTO main.export_meta "
                    "(id, workspace_id, workspace_generation, admissions_suspended, "
                    "suspension_reason_code, updated_at, revision) "
                    "VALUES (1, ?, 1, 0, NULL, ?, 1)",
                    (workspace_id, now_ms),
                )
            return load_meta(conn, workspace_id)

    def get_meta(self, workspace_id: str) -> ExportMetaRecord:
        with self._engine.connect() as conn:
            return load_meta(conn, workspace_id)

    def record_security_event(self, event: SecurityAuditEventRequest, *, now_ms: int) -> str:
        with self._write_tx() as conn:
            load_meta(conn, event.workspace_id)
            return append_event(conn, event, now_ms=now_ms)

    def admit_operation(
        self,
        request: AdmitOperationRequest,
        *,
        now_ms: int,
    ) -> AdmitOperationResult:
        if not request.plan.has_runnable_selection:
            raise ExportStoreError(
                "no_runnable_selected_datasets",
                "No runnable selected datasets remain to export.",
            )
        key_fp = fingerprint_request_key(
            workspace_id=request.workspace_id,
            workspace_generation=request.workspace_generation,
            initiating_member_id=request.initiating_member_id,
            raw_request_key=request.raw_request_key,
        )
        with self._write_tx() as conn:
            meta = load_meta(conn, request.workspace_id)
            expire_due_artifacts(conn, request.workspace_id, now_ms=now_ms)

            existing = (
                conn.exec_driver_sql(
                    "SELECT operation_id, selection_digest, accepted_version "
                    "FROM main.export_operations "
                    "WHERE workspace_id=? AND workspace_generation=? "
                    "AND initiating_member_id=? AND request_key_fingerprint=?",
                    (
                        request.workspace_id,
                        request.workspace_generation,
                        request.initiating_member_id,
                        key_fp,
                    ),
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                if (
                    existing["selection_digest"] != request.plan.selection_digest
                    or existing["accepted_version"] != request.plan.format_version
                ):
                    raise ExportStoreError(
                        "request_key_conflict",
                        "Request key was already used with different export inputs.",
                    )
                op = load_operation(conn, request.workspace_id, str(existing["operation_id"]))
                assert op is not None
                return AdmitOperationResult(operation=op, replayed=True)

            if meta.admissions_suspended:
                raise ExportStoreError(
                    "exports_suspended",
                    "CSV export admission is temporarily suspended.",
                )
            if request.workspace_generation != meta.workspace_generation:
                raise ExportStoreError(
                    "stale_workspace_generation",
                    "Workspace generation has changed; start a new export request.",
                )
            _check_admission_quotas(conn, request.workspace_id, now_ms=now_ms)

            op_id = str(uuid.uuid4())
            reusable_list = _reusable_non_sensitive_datasets(request.plan.selected_datasets)
            reusable = dump_json({"datasets": reusable_list}) if reusable_list else None
            disclosures_json = dump_json(request.plan.disclosures.to_dict())
            try:
                conn.exec_driver_sql(
                    "INSERT INTO main.export_operations ("
                    "operation_id, workspace_id, workspace_generation, initiating_member_id, "
                    "authority_revision, request_key_fingerprint, selection_digest, contract_digest, "
                    "accepted_version, coverage_scope, lifecycle_state, stage, artifact_state, "
                    "created_at, updated_at, reserved_bytes, reusable_selection_json, "
                    "disclosures_json, retain_until, revision"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?,'queued','queued','none',?,?,?,?,?,?,1)",
                    (
                        op_id,
                        request.workspace_id,
                        request.workspace_generation,
                        request.initiating_member_id,
                        request.authority_revision,
                        key_fp,
                        request.plan.selection_digest,
                        request.plan.contract_digest,
                        request.plan.format_version,
                        request.plan.coverage_scope.value,
                        now_ms,
                        now_ms,
                        request.reserved_bytes,
                        reusable,
                        disclosures_json,
                        now_ms + AUDIT_RETENTION_MS,
                    ),
                )
            except IntegrityError as exc:
                raise ExportStoreError(
                    "active_operation_exists",
                    "Another export is already active for this workspace.",
                ) from exc

            _insert_plan_datasets(conn, op_id, request, now_ms=now_ms)
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=request.workspace_id,
                    workspace_generation=request.workspace_generation,
                    operation_id=op_id,
                    event_type=ExportEventType.OPERATION_ADMITTED,
                    actor_kind=request.actor_kind,
                    actor_id=request.initiating_member_id,
                    session_id=request.session_id,
                    correlation_id=request.correlation_id or f"adm:{op_id}",
                    measurements={
                        "reserved_bytes": request.reserved_bytes,
                        "selected_count": len(request.plan.selected_datasets),
                        "required_count": len(request.plan.required_datasets),
                        "blocked_count": len(request.plan.blocked_datasets),
                    },
                ),
                now_ms=now_ms,
            )
            op = load_operation(conn, request.workspace_id, op_id)
            assert op is not None
            return AdmitOperationResult(operation=op, replayed=False)

    def mark_started(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        snapshot_at_utc: str,
        now_ms: int,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.lifecycle_state != ExportJobState.QUEUED:
                raise ExportStoreError(
                    "invalid_state_transition",
                    f"Cannot start operation in state '{op.lifecycle_state.value}'.",
                )
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state='generating', stage='preparing_records', "
                "started_at=?, snapshot_at_utc=?, heartbeat_at=?, updated_at=?, revision=revision+1 "
                "WHERE operation_id=?",
                (now_ms, snapshot_at_utc, now_ms, now_ms, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.OPERATION_STARTED,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:worker",
                    correlation_id=f"start:{operation_id}",
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def mark_validating(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.lifecycle_state != ExportJobState.GENERATING:
                raise ExportStoreError(
                    "invalid_state_transition",
                    f"Cannot enter validating from '{op.lifecycle_state.value}'.",
                )
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state='validating', stage='checking_files', "
                "heartbeat_at=?, updated_at=?, revision=revision+1 WHERE operation_id=?",
                (now_ms, now_ms, operation_id),
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def record_heartbeat(self, workspace_id: str, operation_id: str, *, now_ms: int) -> None:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None or op.lifecycle_state not in PENDING_JOB_STATES:
                return
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET heartbeat_at=?, updated_at=?, revision=revision+1 WHERE operation_id=?",
                (now_ms, now_ms, operation_id),
            )

    def request_cancel(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        actor: ExportActor,
        now_ms: int,
    ) -> ExportOperationRecord:
        """Idempotent pending cancellation; returns actual state if already terminal."""
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.lifecycle_state not in PENDING_JOB_STATES:
                return op
            if op.lifecycle_state == ExportJobState.CANCELING:
                return op
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state='canceling', stage='canceling', "
                "updated_at=?, revision=revision+1 WHERE operation_id=?",
                (now_ms, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.OPERATION_CANCEL_REQUESTED,
                    actor_kind=actor.actor_kind,
                    actor_id=actor.actor_id,
                    session_id=actor.session_id,
                    correlation_id=f"cancel_req:{operation_id}",
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def finalize_canceled(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        reason_code: str = "operator_canceled",
        now_ms: int,
        release_reservation: bool = False,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.lifecycle_state == ExportJobState.CANCELED:
                return op
            if op.lifecycle_state not in {ExportJobState.QUEUED, ExportJobState.CANCELING}:
                raise ExportStoreError(
                    "invalid_state_transition",
                    f"Cannot finalize cancel from '{op.lifecycle_state.value}'.",
                )
            new_reserved = 0 if release_reservation else op.reserved_bytes
            cleaned_at = now_ms if release_reservation else op.artifact_cleaned_at
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state='canceled', stage='terminal', completed_at=?, "
                "updated_at=?, reserved_bytes=?, artifact_cleaned_at=?, reason_code=?, "
                "revision=revision+1 WHERE operation_id=?",
                (now_ms, now_ms, new_reserved, cleaned_at, reason_code, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.OPERATION_CANCELED,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:worker",
                    correlation_id=f"canceled:{operation_id}",
                    reason_code=reason_code,
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def finalize_interrupted(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        reason_code: str = "operation_interrupted",
        now_ms: int,
        release_reservation: bool = False,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.lifecycle_state == ExportJobState.INTERRUPTED:
                return op
            if op.lifecycle_state not in PENDING_JOB_STATES:
                raise ExportStoreError(
                    "invalid_state_transition",
                    f"Cannot interrupt terminal operation '{op.lifecycle_state.value}'.",
                )
            new_reserved = 0 if release_reservation else op.reserved_bytes
            cleaned_at = now_ms if release_reservation else op.artifact_cleaned_at
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state='interrupted', stage='terminal', completed_at=?, "
                "updated_at=?, reserved_bytes=?, artifact_cleaned_at=?, reason_code=?, "
                "revision=revision+1 WHERE operation_id=?",
                (now_ms, now_ms, new_reserved, cleaned_at, reason_code, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.OPERATION_INTERRUPTED,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:worker",
                    correlation_id=f"interrupted:{operation_id}",
                    reason_code=reason_code,
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def finalize_failed(
        self,
        workspace_id: str,
        request: FailOperationRequest,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, request.operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.lifecycle_state not in PENDING_JOB_STATES:
                raise ExportStoreError(
                    "invalid_state_transition",
                    f"Cannot fail terminal operation '{op.lifecycle_state.value}'.",
                )
            stats = _apply_dataset_updates(
                conn, request.operation_id, request.dataset_updates, now_ms=now_ms
            )
            new_reserved = 0 if request.release_reservation else op.reserved_bytes
            cleaned_at = now_ms if request.release_reservation else op.artifact_cleaned_at
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state='failed', stage='terminal', completed_at=?, "
                "updated_at=?, reserved_bytes=?, artifact_cleaned_at=?, "
                "included_dataset_count=?, failed_dataset_count=?, skipped_dataset_count=?, "
                "warning_count=?, reason_code=?, revision=revision+1 WHERE operation_id=?",
                (
                    now_ms,
                    now_ms,
                    new_reserved,
                    cleaned_at,
                    stats.included,
                    stats.failed,
                    stats.skipped,
                    stats.warnings,
                    request.reason_code,
                    request.operation_id,
                ),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=request.operation_id,
                    event_type=ExportEventType.OPERATION_FAILED,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:worker",
                    correlation_id=f"failed:{request.operation_id}",
                    reason_code=request.reason_code,
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, request.operation_id)
            assert updated is not None
            return updated

    def publish_result(
        self,
        workspace_id: str,
        request: PublishOperationRequest,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        """Atomically publish validated artifact pointer, dataset counts and mandatory audit."""
        with self._write_tx() as conn:
            meta = load_meta(conn, workspace_id)
            op = load_operation(conn, workspace_id, request.operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            _validate_publish_preconditions(meta, op, request)
            stats = _apply_dataset_updates(
                conn, request.operation_id, request.dataset_updates, now_ms=now_ms
            )
            _validate_publish_dataset_stats(stats, is_partial=request.is_partial)

            final_state = ExportJobState.PARTIAL if request.is_partial else ExportJobState.COMPLETE
            expires_at = now_ms + ARTIFACT_LIFETIME_MS
            retained_reserved = (
                max(op.reserved_bytes, request.package_bytes)
                if request.retain_peak_reservation
                else request.package_bytes
            )
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET lifecycle_state=?, stage='ready', artifact_state='available', "
                "completed_at=?, updated_at=?, expires_at=?, reserved_bytes=?, "
                "package_bytes=?, total_rows=?, included_dataset_count=?, "
                "failed_dataset_count=?, skipped_dataset_count=?, warning_count=?, "
                "reason_code=?, artifact_handle=?, revision=revision+1 "
                "WHERE operation_id=?",
                (
                    final_state.value,
                    now_ms,
                    now_ms,
                    expires_at,
                    retained_reserved,
                    request.package_bytes,
                    request.total_rows,
                    stats.included,
                    stats.failed,
                    stats.skipped,
                    stats.warnings,
                    request.reason_code,
                    request.artifact_handle,
                    request.operation_id,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO main.export_transient_results ("
                "operation_id, artifact_handle, encrypted_summary_blob, summary_nonce, "
                "artifact_sha256, created_at, expires_at"
                ") VALUES (?,?,?,?,?,?,?)",
                (
                    request.operation_id,
                    request.artifact_handle,
                    request.encrypted_summary_blob,
                    request.summary_nonce,
                    request.artifact_sha256,
                    now_ms,
                    expires_at,
                ),
            )
            event_type = (
                ExportEventType.OPERATION_PARTIAL
                if request.is_partial
                else ExportEventType.OPERATION_COMPLETED
            )
            measurements: dict[str, object] = {
                "package_bytes": request.package_bytes,
                "total_rows": request.total_rows,
                "included_datasets": stats.included,
                "failed_datasets": stats.failed,
                "skipped_datasets": stats.skipped,
                "warning_count": stats.warnings,
            }
            if request.measurements:
                measurements.update(request.measurements)
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=request.operation_id,
                    event_type=event_type,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:worker",
                    correlation_id=f"pub:{request.operation_id}",
                    reason_code=request.reason_code,
                    measurements=measurements,
                ),
                now_ms=now_ms,
            )
            published = load_operation(conn, workspace_id, request.operation_id)
            assert published is not None
            return published

    def reduce_reserved_bytes(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        actual_bytes: int,
        now_ms: int,
    ) -> None:
        """Update DB reserved_bytes to retained archive size after verified staging cleanup."""
        if actual_bytes <= 0:
            raise ValueError("actual_bytes must be positive.")
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None or op.artifact_state != ArtifactState.AVAILABLE:
                return
            if op.reserved_bytes == actual_bytes:
                return
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET reserved_bytes=?, updated_at=?, revision=revision+1 "
                "WHERE operation_id=?",
                (actual_bytes, now_ms, operation_id),
            )

    def delete_artifact(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        actor: ExportActor,
        now_ms: int,
        release_reservation: bool = False,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.artifact_state == ArtifactState.NONE:
                raise ExportStoreError("no_artifact", "Operation has no server artifact to delete.")
            if op.artifact_state == ArtifactState.DELETED:
                return op
            conn.exec_driver_sql(
                "DELETE FROM main.export_transient_results WHERE operation_id=?",
                (operation_id,),
            )
            new_reserved = 0 if release_reservation else op.reserved_bytes
            cleaned_at = now_ms if release_reservation else op.artifact_cleaned_at
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET artifact_state='deleted', reserved_bytes=?, artifact_cleaned_at=?, "
                "updated_at=?, revision=revision+1 WHERE operation_id=?",
                (new_reserved, cleaned_at, now_ms, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.ARTIFACT_DELETED,
                    actor_kind=actor.actor_kind,
                    actor_id=actor.actor_id,
                    session_id=actor.session_id,
                    correlation_id=f"del:{operation_id}",
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def mark_artifact_cleaned(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> None:
        """Idempotently release reserved_bytes after verified physical removal."""
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if (
                op is None
                or op.lifecycle_state in PENDING_JOB_STATES
                or op.artifact_state == ArtifactState.AVAILABLE
            ):
                return
            if op.reserved_bytes == 0 and op.artifact_cleaned_at is not None:
                return
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET reserved_bytes=0, artifact_cleaned_at=?, updated_at=?, revision=revision+1 "
                "WHERE operation_id=?",
                (now_ms, now_ms, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.CLEANUP_COMPLETED,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:cleanup",
                    correlation_id=f"clean:{operation_id}:{now_ms}",
                ),
                now_ms=now_ms,
            )

    def mark_artifact_unavailable(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        reason_code: str = "artifact_missing",
        now_ms: int,
    ) -> ExportOperationRecord:
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            if op.artifact_state != ArtifactState.AVAILABLE:
                return op
            conn.exec_driver_sql(
                "DELETE FROM main.export_transient_results WHERE operation_id=?",
                (operation_id,),
            )
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET artifact_state='unavailable', reserved_bytes=0, updated_at=?, "
                "reason_code=?, revision=revision+1 WHERE operation_id=?",
                (now_ms, reason_code, operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=operation_id,
                    event_type=ExportEventType.ARTIFACT_UNAVAILABLE,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:storage",
                    correlation_id=f"unavail:{operation_id}",
                    reason_code=reason_code,
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, operation_id)
            assert updated is not None
            return updated

    def set_legal_hold(
        self,
        workspace_id: str,
        request: LegalHoldRequest,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        if not request.actor_id or not request.reason_code:
            raise ExportStoreError(
                "reason_required",
                "Changing legal_hold requires an explicit actor and reason code.",
            )
        with self._write_tx() as conn:
            op = load_operation(conn, workspace_id, request.operation_id)
            if op is None:
                raise ExportStoreError("operation_not_found", "Export operation not found.")
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET legal_hold=?, updated_at=?, revision=revision+1 WHERE operation_id=?",
                (1 if request.legal_hold else 0, now_ms, request.operation_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=op.workspace_generation,
                    operation_id=request.operation_id,
                    event_type=ExportEventType.ADMIN_INTERVENTION,
                    actor_kind=ExportActorKind.ADMIN,
                    actor_id=request.actor_id,
                    correlation_id=f"hold:{request.operation_id}:{now_ms}",
                    reason_code=request.reason_code,
                    measurements={"legal_hold": request.legal_hold},
                ),
                now_ms=now_ms,
            )
            updated = load_operation(conn, workspace_id, request.operation_id)
            assert updated is not None
            return updated

    def set_admissions_suspended(
        self,
        workspace_id: str,
        *,
        suspended: bool,
        reason_code: str | None,
        actor_id: str,
        now_ms: int,
    ) -> ExportMetaRecord:
        with self._write_tx() as conn:
            meta = load_meta(conn, workspace_id)
            if suspended and not reason_code:
                raise ExportStoreError(
                    "reason_required",
                    "Suspending export admissions requires an explicit reason code.",
                )
            conn.exec_driver_sql(
                "UPDATE main.export_meta "
                "SET admissions_suspended=?, suspension_reason_code=?, "
                "updated_at=?, revision=revision+1 WHERE id=1",
                (1 if suspended else 0, reason_code if suspended else None, now_ms),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=meta.workspace_generation,
                    event_type=ExportEventType.ADMIN_INTERVENTION,
                    actor_kind=ExportActorKind.ADMIN,
                    actor_id=actor_id,
                    correlation_id=f"suspend:{now_ms}",
                    reason_code=reason_code or "admissions_resumed",
                    measurements={"admissions_suspended": suspended},
                ),
                now_ms=now_ms,
            )
            return load_meta(conn, workspace_id)

    def fence_member_authority(
        self,
        workspace_id: str,
        member_id: str,
        *,
        reason_code: str,
        now_ms: int,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        with self._write_tx() as conn:
            return fence_member_authority_tx(
                conn,
                workspace_id=workspace_id,
                member_id=member_id,
                reason_code=reason_code,
                now_ms=now_ms,
            )

    def fence_workspace_operations(
        self,
        workspace_id: str,
        *,
        reason_code: str,
        now_ms: int,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        with self._write_tx() as conn:
            return fence_workspace_operations_tx(
                conn,
                workspace_id=workspace_id,
                reason_code=reason_code,
                now_ms=now_ms,
            )

    def sync_workspace_generation(
        self,
        workspace_id: str,
        *,
        target_generation: int,
        reason_code: str,
        now_ms: int,
    ) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
        with self._write_tx() as conn:
            return sync_workspace_generation_tx(
                conn,
                workspace_id=workspace_id,
                target_generation=target_generation,
                reason_code=reason_code,
                now_ms=now_ms,
            )

    def advance_workspace_generation(
        self,
        workspace_id: str,
        *,
        reason_code: str,
        now_ms: int,
    ) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
        with self._write_tx() as conn:
            return advance_workspace_generation_tx(
                conn,
                workspace_id=workspace_id,
                reason_code=reason_code,
                now_ms=now_ms,
            )

    def reconcile_on_startup(
        self,
        workspace_id: str,
        *,
        current_generation: int,
        existing_handles: Iterable[str],
        now_ms: int,
    ) -> StartupReconciliationReport:
        with self._write_tx() as conn:
            return reconcile_startup_tx(
                conn,
                workspace_id=workspace_id,
                current_generation=current_generation,
                existing_handles=existing_handles,
                now_ms=now_ms,
            )

    def sweep_expired_artifacts(self, workspace_id: str, *, now_ms: int) -> tuple[str, ...]:
        with self._write_tx() as conn:
            load_meta(conn, workspace_id)
            return expire_due_artifacts(conn, workspace_id, now_ms=now_ms)

    def run_retention_maintenance(
        self,
        workspace_id: str,
        *,
        now_ms: int,
    ) -> RetentionMaintenanceReport:
        with self._write_tx() as conn:
            return run_retention_maintenance_tx(conn, workspace_id=workspace_id, now_ms=now_ms)

    def list_recent_admin(
        self,
        workspace_id: str,
        *,
        support_reference: str | None = None,
        now_ms: int,
        limit: int = 20,
    ) -> tuple[ExportOperationRecord, ...]:
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            return list_recent_admin_tx(
                conn,
                workspace_id,
                support_reference=support_reference,
                limit=limit,
            )

    def count_recent_security_anomalies(
        self,
        workspace_id: str,
        *,
        window_ms: int = 15 * 60 * 1000,
        now_ms: int,
    ) -> tuple[int, int]:
        with self._engine.connect() as conn:
            return count_recent_anomalies_tx(conn, workspace_id, window_ms=window_ms, now_ms=now_ms)

    def count_workspace_live_states(
        self,
        workspace_id: str,
        *,
        now_ms: int,
    ) -> tuple[int, int]:
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            return count_workspace_live_states_tx(conn, workspace_id)

    def list_uncleaned_terminal_artifacts(
        self,
        workspace_id: str,
        *,
        now_ms: int,
    ) -> tuple[tuple[str, str], ...]:
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            return list_uncleaned_terminal_artifacts_tx(conn, workspace_id)

    def admin_cancel_operation(
        self, action: AdminOperationAction
    ) -> tuple[ExportOperationRecord, bool]:
        with self._write_tx() as conn:
            return admin_cancel_operation_tx(conn, action)

    def admin_invalidate_artifact(
        self, action: AdminOperationAction
    ) -> tuple[ExportOperationRecord, bool]:
        with self._write_tx() as conn:
            return admin_invalidate_artifact_tx(conn, action)

    def record_admin_cleanup_retry(self, audit: AdminCleanupRetryAudit) -> None:
        with self._write_tx() as conn:
            meta = load_meta(conn, audit.workspace_id)
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=audit.workspace_id,
                    workspace_generation=meta.workspace_generation,
                    event_type=ExportEventType.ADMIN_INTERVENTION,
                    actor_kind=ExportActorKind.ADMIN,
                    actor_id=audit.actor_id,
                    correlation_id=f"admin_cleanup:{audit.now_ms}",
                    reason_code=audit.reason_code,
                    measurements={
                        "action": "retry_cleanup",
                        "cleaned_count": audit.cleaned_count,
                        "deferred_count": audit.deferred_count,
                    },
                ),
                now_ms=audit.now_ms,
            )

    def get_operation(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord | None:
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            return load_operation(conn, workspace_id, operation_id)

    def get_transient_result(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> tuple[str, str, bytes | None, bytes | None] | None:
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            row = (
                conn.exec_driver_sql(
                    "SELECT tr.artifact_handle, tr.artifact_sha256, "
                    "tr.encrypted_summary_blob, tr.summary_nonce "
                    "FROM main.export_transient_results tr "
                    "JOIN main.export_operations op ON op.operation_id = tr.operation_id "
                    "WHERE op.workspace_id=? AND op.operation_id=? "
                    "AND op.artifact_state='available'",
                    (workspace_id, operation_id),
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                return None
            blob = bytes(row["encrypted_summary_blob"]) if row["encrypted_summary_blob"] else None
            nonce = bytes(row["summary_nonce"]) if row["summary_nonce"] else None
            return (str(row["artifact_handle"]), str(row["artifact_sha256"]), blob, nonce)

    def get_by_request_key(
        self,
        workspace_id: str,
        *,
        workspace_generation: int,
        initiating_member_id: str,
        raw_request_key: str,
        now_ms: int,
    ) -> ExportOperationRecord | None:
        key_fp = fingerprint_request_key(
            workspace_id=workspace_id,
            workspace_generation=workspace_generation,
            initiating_member_id=initiating_member_id,
            raw_request_key=raw_request_key,
        )
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            op_id = conn.exec_driver_sql(
                "SELECT operation_id FROM main.export_operations "
                "WHERE workspace_id=? AND workspace_generation=? "
                "AND initiating_member_id=? AND request_key_fingerprint=?",
                (workspace_id, workspace_generation, initiating_member_id, key_fp),
            ).scalar_one_or_none()
            if op_id is None:
                return None
            return load_operation(conn, workspace_id, str(op_id))

    def list_recent_for_member(
        self,
        workspace_id: str,
        initiating_member_id: str,
        *,
        now_ms: int,
        limit: int = RECENT_OPERATIONS_LIMIT,
    ) -> tuple[ExportOperationRecord, ...]:
        bounded = max(1, min(limit, RECENT_OPERATIONS_LIMIT))
        self._expire_if_due(workspace_id, now_ms=now_ms)
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            rows = (
                conn.exec_driver_sql(
                    "SELECT * FROM main.export_operations "
                    "WHERE workspace_id=? AND initiating_member_id=? "
                    "ORDER BY created_at DESC, operation_id DESC LIMIT ?",
                    (workspace_id, initiating_member_id, bounded),
                )
                .mappings()
                .all()
            )
            return tuple(
                map_operation_row(row, load_datasets(conn, str(row["operation_id"])))
                for row in rows
            )

    def get_latest_reusable_selection(
        self,
        workspace_id: str,
        initiating_member_id: str,
        *,
        now_ms: int,
    ) -> tuple[str, ...] | None:
        cutoff = now_ms - DETAIL_RETENTION_MS
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            raw = conn.exec_driver_sql(
                "SELECT reusable_selection_json FROM main.export_operations "
                "WHERE workspace_id=? AND initiating_member_id=? "
                "AND reusable_selection_json IS NOT NULL AND created_at>? "
                "ORDER BY created_at DESC, operation_id DESC LIMIT 1",
                (workspace_id, initiating_member_id, cutoff),
            ).scalar_one_or_none()
            if raw is None:
                return None
            return tuple(json.loads(str(raw))["datasets"])

    def list_events(
        self,
        workspace_id: str,
        *,
        operation_id: str | None = None,
    ) -> tuple[ExportEventRecord, ...]:
        with self._engine.connect() as conn:
            load_meta(conn, workspace_id)
            if operation_id is None:
                rows = (
                    conn.exec_driver_sql(
                        "SELECT * FROM main.export_events "
                        "WHERE workspace_id=? ORDER BY sequence_no ASC",
                        (workspace_id,),
                    )
                    .mappings()
                    .all()
                )
            else:
                rows = (
                    conn.exec_driver_sql(
                        "SELECT * FROM main.export_events "
                        "WHERE workspace_id=? AND operation_id=? ORDER BY sequence_no ASC",
                        (workspace_id, operation_id),
                    )
                    .mappings()
                    .all()
                )
            return tuple(map_event_row(row) for row in rows)
