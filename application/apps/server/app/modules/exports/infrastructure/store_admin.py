"""Admin incident-control transactional helpers for exports.sqlite."""

from __future__ import annotations

from sqlalchemy import Connection

from app.modules.exports.application.incident_controls import AdminOperationAction
from app.modules.exports.domain.lifecycle import (
    PENDING_JOB_STATES,
    ArtifactState,
    ExportActorKind,
    ExportEventType,
    ExportJobState,
    ExportOperationRecord,
    ExportStoreError,
)
from app.modules.exports.infrastructure.store_models import SecurityAuditEventRequest
from app.modules.exports.infrastructure.store_sql import (
    append_event,
    load_datasets,
    load_meta,
    load_operation,
    map_operation_row,
)

_DENIAL_EVENT_TYPES = (
    ExportEventType.ACCESS_DENIED.value,
    ExportEventType.VERIFICATION_FAILED.value,
    ExportEventType.DOWNLOAD_DENIED.value,
)
_FAILURE_EVENT_TYPES = (
    ExportEventType.OPERATION_FAILED.value,
    ExportEventType.OPERATION_INTERRUPTED.value,
    ExportEventType.CLEANUP_FAILED.value,
)


def list_recent_admin_tx(
    conn: Connection,
    workspace_id: str,
    *,
    support_reference: str | None = None,
    limit: int = 20,
) -> tuple[ExportOperationRecord, ...]:
    bounded = max(1, min(limit, 50))
    load_meta(conn, workspace_id)
    if support_reference:
        cleaned = support_reference.strip().lower()
        rows = (
            conn.exec_driver_sql(
                "SELECT * FROM main.export_operations "
                "WHERE workspace_id=? AND substr(lower(operation_id), 1, length(?)) = ? "
                "ORDER BY created_at DESC, operation_id DESC LIMIT ?",
                (workspace_id, cleaned, cleaned, bounded),
            )
            .mappings()
            .all()
        )
    else:
        rows = (
            conn.exec_driver_sql(
                "SELECT * FROM main.export_operations "
                "WHERE workspace_id=? ORDER BY created_at DESC, operation_id DESC LIMIT ?",
                (workspace_id, bounded),
            )
            .mappings()
            .all()
        )
    return tuple(
        map_operation_row(row, load_datasets(conn, str(row["operation_id"]))) for row in rows
    )


def count_recent_anomalies_tx(
    conn: Connection,
    workspace_id: str,
    *,
    window_ms: int,
    now_ms: int,
) -> tuple[int, int]:
    load_meta(conn, workspace_id)
    since_ms = max(0, now_ms - window_ms)
    denials = int(
        conn.exec_driver_sql(
            "SELECT COUNT(*) FROM main.export_events "
            "WHERE workspace_id=? AND occurred_at>=? AND event_type IN (?,?,?)",
            (workspace_id, since_ms, *_DENIAL_EVENT_TYPES),
        ).scalar_one()
    )
    failures = int(
        conn.exec_driver_sql(
            "SELECT COUNT(*) FROM main.export_events "
            "WHERE workspace_id=? AND occurred_at>=? AND event_type IN (?,?,?)",
            (workspace_id, since_ms, *_FAILURE_EVENT_TYPES),
        ).scalar_one()
    )
    return denials, failures


def count_workspace_live_states_tx(
    conn: Connection,
    workspace_id: str,
) -> tuple[int, int]:
    """Return exact workspace-wide (active_operation_count, available_artifact_count)."""
    load_meta(conn, workspace_id)
    active = int(
        conn.exec_driver_sql(
            "SELECT COUNT(*) FROM main.export_operations "
            "WHERE workspace_id=? "
            "AND lifecycle_state IN ('queued','generating','validating','canceling')",
            (workspace_id,),
        ).scalar_one()
    )
    available = int(
        conn.exec_driver_sql(
            "SELECT COUNT(*) FROM main.export_operations "
            "WHERE workspace_id=? AND artifact_state='available'",
            (workspace_id,),
        ).scalar_one()
    )
    return active, available


def list_uncleaned_terminal_artifacts_tx(
    conn: Connection,
    workspace_id: str,
) -> tuple[tuple[str, str], ...]:
    load_meta(conn, workspace_id)
    rows = conn.exec_driver_sql(
        "SELECT operation_id, artifact_handle FROM main.export_operations "
        "WHERE workspace_id=? AND artifact_handle IS NOT NULL "
        "AND artifact_cleaned_at IS NULL "
        "AND artifact_state IN ('expired','deleted','invalidated','unavailable')",
        (workspace_id,),
    ).fetchall()
    return tuple((str(r[0]), str(r[1])) for r in rows)


def admin_cancel_operation_tx(
    conn: Connection,
    action: AdminOperationAction,
) -> tuple[ExportOperationRecord, bool]:
    load_meta(conn, action.workspace_id)
    op = load_operation(conn, action.workspace_id, action.operation_id)
    if op is None:
        raise ExportStoreError("operation_not_found", "Export operation not found.")
    applied = False
    if op.lifecycle_state == ExportJobState.QUEUED:
        completed_ts = max(action.now_ms, op.created_at)
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET lifecycle_state='canceled', stage='terminal', completed_at=?, "
            "reserved_bytes=0, reason_code=?, updated_at=?, revision=revision+1 "
            "WHERE operation_id=?",
            (completed_ts, action.reason_code, completed_ts, action.operation_id),
        )
        append_event(
            conn,
            SecurityAuditEventRequest(
                workspace_id=action.workspace_id,
                workspace_generation=op.workspace_generation,
                operation_id=action.operation_id,
                event_type=ExportEventType.OPERATION_CANCELED,
                actor_kind=ExportActorKind.ADMIN,
                actor_id=action.actor_id,
                correlation_id=f"admin_canceled:{action.operation_id}:{action.now_ms}",
                reason_code=action.reason_code,
            ),
            now_ms=action.now_ms,
        )
        applied = True
    elif (
        op.lifecycle_state in PENDING_JOB_STATES and op.lifecycle_state != ExportJobState.CANCELING
    ):
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET lifecycle_state='canceling', stage='canceling', "
            "reason_code=?, updated_at=?, revision=revision+1 WHERE operation_id=?",
            (action.reason_code, action.now_ms, action.operation_id),
        )
        applied = True
    append_event(
        conn,
        SecurityAuditEventRequest(
            workspace_id=action.workspace_id,
            workspace_generation=op.workspace_generation,
            operation_id=action.operation_id,
            event_type=ExportEventType.ADMIN_INTERVENTION,
            actor_kind=ExportActorKind.ADMIN,
            actor_id=action.actor_id,
            correlation_id=f"admin_cancel:{action.operation_id}:{action.now_ms}",
            reason_code=action.reason_code,
            measurements={
                "action": "cancel",
                "previous_state": op.lifecycle_state.value,
                "applied": applied,
            },
        ),
        now_ms=action.now_ms,
    )
    updated = load_operation(conn, action.workspace_id, action.operation_id)
    assert updated is not None
    return updated, applied


def admin_invalidate_artifact_tx(
    conn: Connection,
    action: AdminOperationAction,
) -> tuple[ExportOperationRecord, bool]:
    load_meta(conn, action.workspace_id)
    op = load_operation(conn, action.workspace_id, action.operation_id)
    if op is None:
        raise ExportStoreError("operation_not_found", "Export operation not found.")
    applied = False
    if op.artifact_state == ArtifactState.AVAILABLE:
        conn.exec_driver_sql(
            "DELETE FROM main.export_transient_results WHERE operation_id=?",
            (action.operation_id,),
        )
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET artifact_state='invalidated', reason_code=?, updated_at=?, revision=revision+1 "
            "WHERE operation_id=?",
            (action.reason_code, action.now_ms, action.operation_id),
        )
        append_event(
            conn,
            SecurityAuditEventRequest(
                workspace_id=action.workspace_id,
                workspace_generation=op.workspace_generation,
                operation_id=action.operation_id,
                event_type=ExportEventType.ARTIFACT_INVALIDATED,
                actor_kind=ExportActorKind.ADMIN,
                actor_id=action.actor_id,
                correlation_id=f"admin_inv:{action.operation_id}:{action.now_ms}",
                reason_code=action.reason_code,
            ),
            now_ms=action.now_ms,
        )
        applied = True
    append_event(
        conn,
        SecurityAuditEventRequest(
            workspace_id=action.workspace_id,
            workspace_generation=op.workspace_generation,
            operation_id=action.operation_id,
            event_type=ExportEventType.ADMIN_INTERVENTION,
            actor_kind=ExportActorKind.ADMIN,
            actor_id=action.actor_id,
            correlation_id=f"admin_inv_audit:{action.operation_id}:{action.now_ms}",
            reason_code=action.reason_code,
            measurements={
                "action": "invalidate",
                "previous_artifact_state": op.artifact_state.value,
                "applied": applied,
            },
        ),
        now_ms=action.now_ms,
    )
    updated = load_operation(conn, action.workspace_id, action.operation_id)
    assert updated is not None
    return updated, applied
