"""Lifecycle fences, startup reconciliation, cleanup and retention for exports.sqlite."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import Connection

from app.modules.exports.domain.lifecycle import (
    DETAIL_RETENTION_MS,
    ExportActorKind,
    ExportEventType,
    ExportStoreError,
    StartupReconciliationReport,
)
from app.modules.exports.infrastructure.store_models import (
    RetentionMaintenanceReport,
    SecurityAuditEventRequest,
)
from app.modules.exports.infrastructure.store_sql import (
    append_event,
    expire_due_artifacts,
    load_meta,
)


@dataclass(frozen=True)
class _FenceFilter:
    workspace_id: str
    where_clause: str
    params: tuple[object, ...]
    reason_code: str
    now_ms: int


def _interrupt_matching_pending(conn: Connection, target: _FenceFilter) -> tuple[str, ...]:
    rows = (
        conn.exec_driver_sql(
            "SELECT operation_id, workspace_generation FROM main.export_operations "
            "WHERE workspace_id=? "
            "AND lifecycle_state IN ('queued','generating','validating','canceling') "
            f"AND {target.where_clause}",
            (target.workspace_id, *target.params),
        )
        .mappings()
        .all()
    )
    interrupted: list[str] = []
    for row in rows:
        op_id = str(row["operation_id"])
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET lifecycle_state='interrupted', stage='terminal', completed_at=?, "
            "updated_at=?, reason_code=?, revision=revision+1 "
            "WHERE operation_id=?",
            (target.now_ms, target.now_ms, target.reason_code, op_id),
        )
        append_event(
            conn,
            SecurityAuditEventRequest(
                workspace_id=target.workspace_id,
                workspace_generation=int(row["workspace_generation"]),
                operation_id=op_id,
                event_type=ExportEventType.OPERATION_INTERRUPTED,
                actor_kind=ExportActorKind.SYSTEM,
                actor_id="system:fence",
                correlation_id=f"int:{op_id}",
                reason_code=target.reason_code,
            ),
            now_ms=target.now_ms,
        )
        interrupted.append(op_id)
    return tuple(interrupted)


def _invalidate_matching_artifacts(conn: Connection, target: _FenceFilter) -> tuple[str, ...]:
    rows = (
        conn.exec_driver_sql(
            "SELECT operation_id, workspace_generation FROM main.export_operations "
            f"WHERE workspace_id=? AND artifact_state='available' AND {target.where_clause}",
            (target.workspace_id, *target.params),
        )
        .mappings()
        .all()
    )
    invalidated: list[str] = []
    for row in rows:
        op_id = str(row["operation_id"])
        conn.exec_driver_sql(
            "DELETE FROM main.export_transient_results WHERE operation_id=?",
            (op_id,),
        )
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET artifact_state='invalidated', updated_at=?, reason_code=?, revision=revision+1 "
            "WHERE operation_id=?",
            (target.now_ms, target.reason_code, op_id),
        )
        append_event(
            conn,
            SecurityAuditEventRequest(
                workspace_id=target.workspace_id,
                workspace_generation=int(row["workspace_generation"]),
                operation_id=op_id,
                event_type=ExportEventType.ARTIFACT_INVALIDATED,
                actor_kind=ExportActorKind.SYSTEM,
                actor_id="system:fence",
                correlation_id=f"inv:{op_id}",
                reason_code=target.reason_code,
            ),
            now_ms=target.now_ms,
        )
        invalidated.append(op_id)
    return tuple(invalidated)


def fence_member_authority_tx(
    conn: Connection,
    *,
    workspace_id: str,
    member_id: str,
    reason_code: str,
    now_ms: int,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Interrupt active jobs and invalidate available artifacts for one member."""
    meta = load_meta(conn, workspace_id)
    member_filter = _FenceFilter(
        workspace_id=workspace_id,
        where_clause="initiating_member_id=?",
        params=(member_id,),
        reason_code=reason_code,
        now_ms=now_ms,
    )
    interrupted = _interrupt_matching_pending(conn, member_filter)
    invalidated = _invalidate_matching_artifacts(conn, member_filter)
    append_event(
        conn,
        SecurityAuditEventRequest(
            workspace_id=workspace_id,
            workspace_generation=meta.workspace_generation,
            event_type=ExportEventType.GENERATION_FENCED,
            actor_kind=ExportActorKind.SYSTEM,
            actor_id=f"member:{member_id}",
            correlation_id=f"fence:{member_id}:{now_ms}",
            reason_code=reason_code,
            measurements={
                "interrupted_count": len(interrupted),
                "invalidated_count": len(invalidated),
            },
        ),
        now_ms=now_ms,
    )
    return interrupted, invalidated


def fence_workspace_operations_tx(
    conn: Connection,
    *,
    workspace_id: str,
    reason_code: str,
    now_ms: int,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Interrupt all pending jobs and invalidate all available artifacts at current generation."""
    meta = load_meta(conn, workspace_id)
    ws_filter = _FenceFilter(
        workspace_id=workspace_id,
        where_clause="1=1",
        params=(),
        reason_code=reason_code,
        now_ms=now_ms,
    )
    interrupted = _interrupt_matching_pending(conn, ws_filter)
    invalidated = _invalidate_matching_artifacts(conn, ws_filter)
    append_event(
        conn,
        SecurityAuditEventRequest(
            workspace_id=workspace_id,
            workspace_generation=meta.workspace_generation,
            event_type=ExportEventType.GENERATION_FENCED,
            actor_kind=ExportActorKind.SYSTEM,
            actor_id="system:workspace_fence",
            correlation_id=f"ws_fence:{meta.workspace_generation}:{now_ms}",
            reason_code=reason_code,
            measurements={
                "workspace_generation": meta.workspace_generation,
                "interrupted_count": len(interrupted),
                "invalidated_count": len(invalidated),
            },
        ),
        now_ms=now_ms,
    )
    return interrupted, invalidated


def sync_workspace_generation_tx(
    conn: Connection,
    *,
    workspace_id: str,
    target_generation: int,
    reason_code: str,
    now_ms: int,
) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
    """Sync export_meta.workspace_generation to authoritative restore_generation & fence work."""
    meta = load_meta(conn, workspace_id)
    if target_generation < meta.workspace_generation:
        raise ExportStoreError(
            "stale_workspace_generation",
            "Target workspace generation cannot move backwards.",
        )
    if target_generation > meta.workspace_generation:
        conn.exec_driver_sql(
            "UPDATE main.export_meta "
            "SET workspace_generation=?, updated_at=?, revision=revision+1 WHERE id=1",
            (target_generation, now_ms),
        )
    ws_filter = _FenceFilter(
        workspace_id=workspace_id,
        where_clause="1=1",
        params=(),
        reason_code=reason_code,
        now_ms=now_ms,
    )
    interrupted = _interrupt_matching_pending(conn, ws_filter)
    invalidated = _invalidate_matching_artifacts(conn, ws_filter)
    append_event(
        conn,
        SecurityAuditEventRequest(
            workspace_id=workspace_id,
            workspace_generation=target_generation,
            event_type=ExportEventType.GENERATION_FENCED,
            actor_kind=ExportActorKind.SYSTEM,
            actor_id="system:generation",
            correlation_id=f"gen:{target_generation}:{now_ms}",
            reason_code=reason_code,
            measurements={
                "workspace_generation": target_generation,
                "interrupted_count": len(interrupted),
                "invalidated_count": len(invalidated),
            },
        ),
        now_ms=now_ms,
    )
    return target_generation, interrupted, invalidated


def advance_workspace_generation_tx(
    conn: Connection,
    *,
    workspace_id: str,
    reason_code: str,
    now_ms: int,
) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
    """Bump workspace generation and fence every prior-generation job and artifact."""
    meta = load_meta(conn, workspace_id)
    new_gen = meta.workspace_generation + 1
    conn.exec_driver_sql(
        "UPDATE main.export_meta "
        "SET workspace_generation=?, updated_at=?, revision=revision+1 WHERE id=1",
        (new_gen, now_ms),
    )
    gen_filter = _FenceFilter(
        workspace_id=workspace_id,
        where_clause="workspace_generation<?",
        params=(new_gen,),
        reason_code=reason_code,
        now_ms=now_ms,
    )
    interrupted = _interrupt_matching_pending(conn, gen_filter)
    invalidated = _invalidate_matching_artifacts(conn, gen_filter)
    append_event(
        conn,
        SecurityAuditEventRequest(
            workspace_id=workspace_id,
            workspace_generation=new_gen,
            event_type=ExportEventType.GENERATION_FENCED,
            actor_kind=ExportActorKind.SYSTEM,
            actor_id="system:generation",
            correlation_id=f"gen:{new_gen}:{now_ms}",
            reason_code=reason_code,
            measurements={
                "workspace_generation": new_gen,
                "interrupted_count": len(interrupted),
                "invalidated_count": len(invalidated),
            },
        ),
        now_ms=now_ms,
    )
    return new_gen, interrupted, invalidated


def reconcile_startup_tx(
    conn: Connection,
    *,
    workspace_id: str,
    current_generation: int,
    existing_handles: Iterable[str],
    now_ms: int,
) -> StartupReconciliationReport:
    """Reconcile abandoned jobs, mismatched generations, expired and missing files."""
    meta = load_meta(conn, workspace_id)
    if current_generation < meta.workspace_generation:
        raise ExportStoreError(
            "stale_workspace_generation",
            "Startup generation cannot move backwards.",
        )
    if current_generation > meta.workspace_generation:
        conn.exec_driver_sql(
            "UPDATE main.export_meta "
            "SET workspace_generation=?, updated_at=?, revision=revision+1 WHERE id=1",
            (current_generation, now_ms),
        )
    interrupted = _interrupt_matching_pending(
        conn,
        _FenceFilter(
            workspace_id=workspace_id,
            where_clause="1=1",
            params=(),
            reason_code="abandoned_on_restart",
            now_ms=now_ms,
        ),
    )
    invalidated = _invalidate_matching_artifacts(
        conn,
        _FenceFilter(
            workspace_id=workspace_id,
            where_clause="workspace_generation<?",
            params=(current_generation,),
            reason_code="workspace_generation_mismatch",
            now_ms=now_ms,
        ),
    )
    expired = expire_due_artifacts(conn, workspace_id, now_ms=now_ms)

    present = set(existing_handles)
    surviving_rows = (
        conn.exec_driver_sql(
            "SELECT operation_id, workspace_generation, artifact_handle "
            "FROM main.export_operations "
            "WHERE workspace_id=? AND artifact_state='available'",
            (workspace_id,),
        )
        .mappings()
        .all()
    )
    unavailable: list[str] = []
    valid_handles: set[str] = set()
    for row in surviving_rows:
        handle = str(row["artifact_handle"])
        op_id = str(row["operation_id"])
        if handle not in present:
            conn.exec_driver_sql(
                "DELETE FROM main.export_transient_results WHERE operation_id=?",
                (op_id,),
            )
            conn.exec_driver_sql(
                "UPDATE main.export_operations "
                "SET artifact_state='unavailable', reserved_bytes=0, updated_at=?, "
                "reason_code='artifact_missing_on_startup', revision=revision+1 "
                "WHERE operation_id=?",
                (now_ms, op_id),
            )
            append_event(
                conn,
                SecurityAuditEventRequest(
                    workspace_id=workspace_id,
                    workspace_generation=int(row["workspace_generation"]),
                    operation_id=op_id,
                    event_type=ExportEventType.ARTIFACT_UNAVAILABLE,
                    actor_kind=ExportActorKind.SYSTEM,
                    actor_id="system:startup_reconcile",
                    correlation_id=f"missing:{op_id}",
                    reason_code="artifact_missing_on_startup",
                ),
                now_ms=now_ms,
            )
            unavailable.append(op_id)
        else:
            valid_handles.add(handle)

    orphans = tuple(sorted(present - valid_handles))
    return StartupReconciliationReport(
        interrupted_operation_ids=interrupted,
        invalidated_operation_ids=invalidated,
        expired_operation_ids=expired,
        unavailable_operation_ids=tuple(unavailable),
        orphan_artifact_handles=orphans,
    )


def run_retention_maintenance_tx(
    conn: Connection,
    *,
    workspace_id: str,
    now_ms: int,
) -> RetentionMaintenanceReport:
    """Apply 30-day metadata compaction and 12-month retention purge respecting legal holds."""
    meta = load_meta(conn, workspace_id)
    expire_due_artifacts(conn, workspace_id, now_ms=now_ms)

    compact_cutoff = now_ms - DETAIL_RETENTION_MS
    to_compact = (
        conn.exec_driver_sql(
            "SELECT operation_id FROM main.export_operations "
            "WHERE workspace_id=? AND metadata_compacted_at IS NULL "
            "AND lifecycle_state IN ('complete','partial','canceled','failed','interrupted') "
            "AND artifact_state != 'available' AND created_at<=?",
            (workspace_id, compact_cutoff),
        )
        .scalars()
        .all()
    )
    compacted_ids: list[str] = []
    for op_id in to_compact:
        conn.exec_driver_sql(
            "UPDATE main.export_operations "
            "SET reusable_selection_json=NULL, disclosures_json=NULL, "
            "metadata_compacted_at=?, updated_at=?, revision=revision+1 "
            "WHERE operation_id=?",
            (now_ms, now_ms, op_id),
        )
        compacted_ids.append(str(op_id))

    if compacted_ids:
        append_event(
            conn,
            SecurityAuditEventRequest(
                workspace_id=workspace_id,
                workspace_generation=meta.workspace_generation,
                event_type=ExportEventType.RETENTION_COMPACTED,
                actor_kind=ExportActorKind.SYSTEM,
                actor_id="system:retention",
                correlation_id=f"compact:{now_ms}",
                measurements={"compacted_count": len(compacted_ids)},
            ),
            now_ms=now_ms,
        )

    purgeable = (
        conn.exec_driver_sql(
            "SELECT operation_id FROM main.export_operations "
            "WHERE workspace_id=? AND metadata_compacted_at IS NOT NULL "
            "AND legal_hold=0 AND artifact_state!='available' "
            "AND reserved_bytes=0 AND retain_until<=?",
            (workspace_id, now_ms),
        )
        .scalars()
        .all()
    )
    purged_ids: list[str] = []
    for op_id in purgeable:
        conn.exec_driver_sql("DELETE FROM main.export_datasets WHERE operation_id=?", (op_id,))
        conn.exec_driver_sql("DELETE FROM main.export_operations WHERE operation_id=?", (op_id,))
        purged_ids.append(str(op_id))

    deleted_events = conn.exec_driver_sql(
        "DELETE FROM main.export_events "
        "WHERE workspace_id=? AND retain_until<=? "
        "AND (operation_id IS NULL OR operation_id NOT IN ("
        "SELECT operation_id FROM main.export_operations"
        "))",
        (workspace_id, now_ms),
    ).rowcount

    return RetentionMaintenanceReport(
        compacted_operation_ids=tuple(compacted_ids),
        purged_operation_ids=tuple(purged_ids),
        purged_event_count=max(0, int(deleted_events or 0)),
    )
