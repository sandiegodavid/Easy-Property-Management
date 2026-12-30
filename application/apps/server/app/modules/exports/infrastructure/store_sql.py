"""Shared SQLite helpers, row mappers and mandatory audit writer for exports.sqlite."""

from __future__ import annotations

from collections.abc import Mapping
import json
import uuid

from sqlalchemy import Connection

from app.modules.exports.domain.lifecycle import (
    AUDIT_RETENTION_MS,
    ArtifactState,
    DatasetExecutionStatus,
    ExportActorKind,
    ExportDatasetRecord,
    ExportEventRecord,
    ExportEventType,
    ExportJobState,
    ExportMetaRecord,
    ExportOperationRecord,
    ExportStage,
    ExportStoreError,
    assert_safe_metadata_mapping,
)
from app.modules.exports.infrastructure.store_models import SecurityAuditEventRequest


def dump_json(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def load_meta(conn: Connection, workspace_id: str) -> ExportMetaRecord:
    row = conn.exec_driver_sql("SELECT * FROM main.export_meta WHERE id=1").mappings().one_or_none()
    if row is None:
        raise ExportStoreError("exports_not_bound", "Export operational store is not bound.")
    if row["workspace_id"] != workspace_id:
        raise ExportStoreError("workspace_mismatch", "Workspace binding mismatch.")
    return ExportMetaRecord(
        workspace_id=row["workspace_id"],
        workspace_generation=row["workspace_generation"],
        admissions_suspended=bool(row["admissions_suspended"]),
        suspension_reason_code=row["suspension_reason_code"],
        updated_at=row["updated_at"],
        revision=row["revision"],
    )


def append_event(conn: Connection, event: SecurityAuditEventRequest, *, now_ms: int) -> str:
    """Append one immutable attributed event inside the caller's active transaction."""
    assert_safe_metadata_mapping(event.measurements, label="export_events.measurements_json")
    next_seq = conn.exec_driver_sql(
        "SELECT COALESCE(MAX(sequence_no), 0) + 1 FROM main.export_events WHERE workspace_id=?",
        (event.workspace_id,),
    ).scalar_one()
    event_id = str(uuid.uuid4())
    measurements_raw = dump_json(event.measurements) if event.measurements is not None else None
    conn.exec_driver_sql(
        "INSERT INTO main.export_events ("
        "event_id, workspace_id, workspace_generation, operation_id, sequence_no, "
        "correlation_id, event_type, actor_kind, actor_id, session_id, occurred_at, "
        "reason_code, measurements_json, retain_until"
        ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            event_id,
            event.workspace_id,
            event.workspace_generation,
            event.operation_id,
            next_seq,
            event.correlation_id,
            event.event_type.value,
            event.actor_kind.value,
            event.actor_id,
            event.session_id,
            now_ms,
            event.reason_code,
            measurements_raw,
            now_ms + AUDIT_RETENTION_MS,
        ),
    )
    return event_id


def map_dataset_row(row: Mapping[str, object]) -> ExportDatasetRecord:
    return ExportDatasetRecord(
        operation_id=str(row["operation_id"]),
        dataset_key=str(row["dataset_key"]),
        category=str(row["category"]),
        selection_origin=str(row["selection_origin"]),
        disclosure_flags=json.loads(str(row["disclosure_flags_json"])),
        outcome_status=DatasetExecutionStatus(str(row["outcome_status"])),
        row_count=row["row_count"] if row["row_count"] is None else int(row["row_count"]),
        warning_count=int(row["warning_count"]),
        reason_code=None if row["reason_code"] is None else str(row["reason_code"]),
        dependency_reason_code=(
            None if row["dependency_reason_code"] is None else str(row["dependency_reason_code"])
        ),
        updated_at=int(row["updated_at"]),
    )


def load_datasets(conn: Connection, operation_id: str) -> tuple[ExportDatasetRecord, ...]:
    rows = (
        conn.exec_driver_sql(
            "SELECT * FROM main.export_datasets WHERE operation_id=? ORDER BY dataset_key",
            (operation_id,),
        )
        .mappings()
        .all()
    )
    return tuple(map_dataset_row(row) for row in rows)


def map_operation_row(
    row: Mapping[str, object],
    datasets: tuple[ExportDatasetRecord, ...],
) -> ExportOperationRecord:
    reusable_raw = row["reusable_selection_json"]
    reusable = (
        tuple(json.loads(str(reusable_raw))["datasets"]) if reusable_raw is not None else None
    )
    disclosures_raw = row["disclosures_json"]
    disclosures = json.loads(str(disclosures_raw)) if disclosures_raw is not None else None
    return ExportOperationRecord(
        operation_id=str(row["operation_id"]),
        workspace_id=str(row["workspace_id"]),
        workspace_generation=int(row["workspace_generation"]),
        initiating_member_id=str(row["initiating_member_id"]),
        authority_revision=int(row["authority_revision"]),
        request_key_fingerprint=str(row["request_key_fingerprint"]),
        selection_digest=str(row["selection_digest"]),
        contract_digest=str(row["contract_digest"]),
        accepted_version=str(row["accepted_version"]),
        coverage_scope=str(row["coverage_scope"]),
        lifecycle_state=ExportJobState(str(row["lifecycle_state"])),
        stage=ExportStage(str(row["stage"])),
        artifact_state=ArtifactState(str(row["artifact_state"])),
        created_at=int(row["created_at"]),
        started_at=None if row["started_at"] is None else int(row["started_at"]),
        snapshot_at_utc=None if row["snapshot_at_utc"] is None else str(row["snapshot_at_utc"]),
        completed_at=None if row["completed_at"] is None else int(row["completed_at"]),
        updated_at=int(row["updated_at"]),
        heartbeat_at=None if row["heartbeat_at"] is None else int(row["heartbeat_at"]),
        expires_at=None if row["expires_at"] is None else int(row["expires_at"]),
        artifact_cleaned_at=(
            None if row["artifact_cleaned_at"] is None else int(row["artifact_cleaned_at"])
        ),
        reserved_bytes=int(row["reserved_bytes"]),
        package_bytes=None if row["package_bytes"] is None else int(row["package_bytes"]),
        total_rows=None if row["total_rows"] is None else int(row["total_rows"]),
        included_dataset_count=int(row["included_dataset_count"]),
        failed_dataset_count=int(row["failed_dataset_count"]),
        skipped_dataset_count=int(row["skipped_dataset_count"]),
        warning_count=int(row["warning_count"]),
        reason_code=None if row["reason_code"] is None else str(row["reason_code"]),
        artifact_handle=None if row["artifact_handle"] is None else str(row["artifact_handle"]),
        reusable_selected_datasets=reusable,
        disclosures=disclosures,
        metadata_compacted_at=(
            None if row["metadata_compacted_at"] is None else int(row["metadata_compacted_at"])
        ),
        legal_hold=bool(row["legal_hold"]),
        retain_until=int(row["retain_until"]),
        revision=int(row["revision"]),
        datasets=datasets,
    )


def load_operation(
    conn: Connection,
    workspace_id: str,
    operation_id: str,
) -> ExportOperationRecord | None:
    row = (
        conn.exec_driver_sql(
            "SELECT * FROM main.export_operations WHERE workspace_id=? AND operation_id=?",
            (workspace_id, operation_id),
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    return map_operation_row(row, load_datasets(conn, operation_id))


def map_event_row(row: Mapping[str, object]) -> ExportEventRecord:
    raw = row["measurements_json"]
    return ExportEventRecord(
        event_id=str(row["event_id"]),
        workspace_id=str(row["workspace_id"]),
        workspace_generation=int(row["workspace_generation"]),
        operation_id=None if row["operation_id"] is None else str(row["operation_id"]),
        sequence_no=int(row["sequence_no"]),
        correlation_id=str(row["correlation_id"]),
        event_type=ExportEventType(str(row["event_type"])),
        actor_kind=ExportActorKind(str(row["actor_kind"])),
        actor_id=str(row["actor_id"]),
        session_id=None if row["session_id"] is None else str(row["session_id"]),
        occurred_at=int(row["occurred_at"]),
        reason_code=None if row["reason_code"] is None else str(row["reason_code"]),
        measurements=json.loads(str(raw)) if raw is not None else None,
        retain_until=int(row["retain_until"]),
    )


def expire_due_artifacts(conn: Connection, workspace_id: str, *, now_ms: int) -> tuple[str, ...]:
    """Transition every due available artifact to expired and wipe transient results."""
    due_rows = (
        conn.exec_driver_sql(
            "SELECT operation_id, workspace_generation, revision "
            "FROM main.export_operations "
            "WHERE workspace_id=? AND artifact_state='available' AND expires_at<=?",
            (workspace_id, now_ms),
        )
        .mappings()
        .all()
    )
    expired_ids: list[str] = []
    for row in due_rows:
        op_id = str(row["operation_id"])
        conn.exec_driver_sql(
            "DELETE FROM main.export_transient_results WHERE operation_id=?",
            (op_id,),
        )
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET artifact_state='expired', updated_at=?, revision=revision+1 "
            "WHERE operation_id=? AND artifact_state='available'",
            (now_ms, op_id),
        )
        append_event(
            conn,
            SecurityAuditEventRequest(
                workspace_id=workspace_id,
                workspace_generation=int(row["workspace_generation"]),
                operation_id=op_id,
                event_type=ExportEventType.ARTIFACT_EXPIRED,
                actor_kind=ExportActorKind.SYSTEM,
                actor_id="system:expiry",
                correlation_id=f"exp:{op_id}",
                reason_code="artifact_ttl_elapsed",
            ),
            now_ms=now_ms,
        )
        expired_ids.append(op_id)
    return tuple(expired_ids)
