"""Platform Admin scoped incident controls & operational alerts for DATA-004."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import re
from typing import Literal, Protocol

from app.modules.exports.application.delivery import (
    CleanupRetryScheduler,
    ExportDeliveryService,
)
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportJobState,
    ExportMetaRecord,
    ExportOperationRecord,
    ExportStoreError,
)

AdminIncidentActionKind = Literal["cancel", "invalidate", "retry_cleanup", "suspend", "resume"]

_REASON_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
_SUPPORT_REF_RE = re.compile(r"^[0-9a-fA-F-]{1,36}$")
ANOMALY_WINDOW_MS = 15 * 60 * 1000
DENIAL_SPIKE_THRESHOLD = 5
FAILURE_SPIKE_THRESHOLD = 3
CAPACITY_ALERT_RATIO = 0.80


def validate_incident_reason(reason_code: str | None) -> str:
    """Require a safe, DDL-valid CODE reason for every Admin incident action."""
    if not isinstance(reason_code, str) or not _REASON_CODE_RE.match(reason_code):
        raise ExportStoreError(
            "reason_required",
            "Admin export incident actions require a valid reason code (^[a-z][a-z0-9_]{2,63}$).",
        )
    return reason_code


def validate_support_reference(support_reference: str | None) -> str | None:
    """Validate optional hex/UUID support reference prefix (reject wildcards & non-hex)."""
    if support_reference is None:
        return None
    cleaned = support_reference.strip()
    if not cleaned:
        return None
    if not _SUPPORT_REF_RE.match(cleaned):
        raise ExportStoreError(
            "invalid_support_reference",
            "support_reference must contain only hexadecimal characters and hyphens (1-36 chars).",
        )
    return cleaned


@dataclass(frozen=True)
class AdminOperationView:
    """Strictly sanitized operational view (no totals, filenames, selections or PII)."""

    operation_id: str
    support_reference: str
    workspace_generation: int
    lifecycle_state: str
    stage: str
    artifact_state: str
    reason_code: str | None
    created_at: int
    started_at: int | None
    completed_at: int | None
    expires_at: int | None
    reserved_bytes: int
    package_bytes: int | None
    included_dataset_count: int
    failed_dataset_count: int
    skipped_dataset_count: int
    warning_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "operationId": self.operation_id,
            "supportReference": self.support_reference,
            "workspaceGeneration": self.workspace_generation,
            "lifecycleState": self.lifecycle_state,
            "stage": self.stage,
            "artifactState": self.artifact_state,
            "reasonCode": self.reason_code,
            "createdAt": self.created_at,
            "startedAt": self.started_at,
            "completedAt": self.completed_at,
            "expiresAt": self.expires_at,
            "reservedBytes": self.reserved_bytes,
            "packageBytes": self.package_bytes,
            "includedDatasetCount": self.included_dataset_count,
            "failedDatasetCount": self.failed_dataset_count,
            "skippedDatasetCount": self.skipped_dataset_count,
            "warningCount": self.warning_count,
        }


@dataclass(frozen=True)
class AdminExportStatusSummary:
    """Scoped Admin operational telemetry for one workspace."""

    workspace_id: str
    workspace_generation: int
    admissions_suspended: bool
    suspension_reason_code: str | None
    active_operation_count: int
    available_artifact_count: int
    reserved_bytes: int
    spool_budget_bytes: int
    cleanup_backlog_count: int
    cleanup_alert_active: bool
    denial_count_15m: int
    failure_count_15m: int
    denial_spike_alert: bool
    failure_spike_alert: bool
    capacity_alert_active: bool
    operations: tuple[AdminOperationView, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "workspaceId": self.workspace_id,
            "workspaceGeneration": self.workspace_generation,
            "admissionsSuspended": self.admissions_suspended,
            "suspensionReasonCode": self.suspension_reason_code,
            "activeOperationCount": self.active_operation_count,
            "availableArtifactCount": self.available_artifact_count,
            "reservedBytes": self.reserved_bytes,
            "spoolBudgetBytes": self.spool_budget_bytes,
            "cleanupBacklogCount": self.cleanup_backlog_count,
            "cleanupAlertActive": self.cleanup_alert_active,
            "denialCount15m": self.denial_count_15m,
            "failureCount15m": self.failure_count_15m,
            "denialSpikeAlert": self.denial_spike_alert,
            "failureSpikeAlert": self.failure_spike_alert,
            "capacityAlertActive": self.capacity_alert_active,
            "operations": [op.to_dict() for op in self.operations],
        }


@dataclass(frozen=True)
class AdminIncidentActionRequest:
    action: AdminIncidentActionKind
    actor_id: str
    reason_code: str
    operation_id: str | None = None


@dataclass(frozen=True)
class AdminIncidentActionResult:
    action: AdminIncidentActionKind
    applied: bool
    reason_code: str
    operation_id: str | None = None
    lifecycle_state: str | None = None
    artifact_state: str | None = None
    admissions_suspended: bool | None = None
    cleaned_count: int = 0
    deferred_count: int = 0
    reserved_bytes_after: int = 0
    error_code: str | None = None

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "action": self.action,
            "applied": self.applied,
            "reasonCode": self.reason_code,
            "operationId": self.operation_id,
            "lifecycleState": self.lifecycle_state,
            "artifactState": self.artifact_state,
            "admissionsSuspended": self.admissions_suspended,
            "cleanedCount": self.cleaned_count,
            "deferredCount": self.deferred_count,
            "reservedBytesAfter": self.reserved_bytes_after,
        }
        if self.error_code is not None:
            payload["errorCode"] = self.error_code
        return payload


@dataclass(frozen=True)
class AdminOperationAction:
    workspace_id: str
    operation_id: str
    actor_id: str
    reason_code: str
    now_ms: int


@dataclass(frozen=True)
class AdminCleanupRetryAudit:
    workspace_id: str
    actor_id: str
    reason_code: str
    cleaned_count: int
    deferred_count: int
    now_ms: int


class IncidentStorePort(Protocol):
    def get_meta(self, workspace_id: str) -> ExportMetaRecord: ...

    def get_operation(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord | None: ...

    def list_recent_admin(
        self,
        workspace_id: str,
        *,
        support_reference: str | None = None,
        now_ms: int,
        limit: int = 20,
    ) -> tuple[ExportOperationRecord, ...]: ...

    def count_recent_security_anomalies(
        self,
        workspace_id: str,
        *,
        window_ms: int = ANOMALY_WINDOW_MS,
        now_ms: int,
    ) -> tuple[int, int]: ...

    def count_workspace_live_states(
        self,
        workspace_id: str,
        *,
        now_ms: int,
    ) -> tuple[int, int]: ...

    def list_uncleaned_terminal_artifacts(
        self,
        workspace_id: str,
        *,
        now_ms: int,
    ) -> tuple[tuple[str, str], ...]: ...

    def sweep_expired_artifacts(self, workspace_id: str, *, now_ms: int) -> tuple[str, ...]: ...

    def admin_cancel_operation(
        self, action: AdminOperationAction
    ) -> tuple[ExportOperationRecord, bool]: ...

    def admin_invalidate_artifact(
        self, action: AdminOperationAction
    ) -> tuple[ExportOperationRecord, bool]: ...

    def record_admin_cleanup_retry(self, audit: AdminCleanupRetryAudit) -> None: ...

    def set_admissions_suspended(
        self,
        workspace_id: str,
        *,
        suspended: bool,
        reason_code: str | None,
        actor_id: str,
        now_ms: int,
    ) -> ExportMetaRecord: ...


class IncidentCapacityPort(Protocol):
    def committed_bytes(self) -> int: ...

    def release_reservation(self, operation_id: str) -> None: ...

    def list_reservation_operation_ids(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class IncidentControlDeps:
    workspace_id: str
    store: IncidentStorePort
    delivery: ExportDeliveryService
    cleanup: CleanupRetryScheduler
    capacity: IncidentCapacityPort
    spool_budget_bytes: int
    now_ms: Callable[[], int]


def _to_admin_op_view(op: ExportOperationRecord) -> AdminOperationView:
    return AdminOperationView(
        operation_id=op.operation_id,
        support_reference=op.operation_id[:12].upper(),
        workspace_generation=op.workspace_generation,
        lifecycle_state=op.lifecycle_state.value,
        stage=op.stage.value,
        artifact_state=op.artifact_state.value,
        reason_code=op.reason_code,
        created_at=op.created_at,
        started_at=op.started_at,
        completed_at=op.completed_at,
        expires_at=op.expires_at,
        reserved_bytes=op.reserved_bytes,
        package_bytes=op.package_bytes,
        included_dataset_count=op.included_dataset_count,
        failed_dataset_count=op.failed_dataset_count,
        skipped_dataset_count=op.skipped_dataset_count,
        warning_count=op.warning_count,
    )


class ExportIncidentControlService:
    """Scoped, audited Admin incident controls (no impersonation, generation or download)."""

    def __init__(self, deps: IncidentControlDeps) -> None:
        self._workspace_id = deps.workspace_id
        self._store = deps.store
        self._delivery = deps.delivery
        self._cleanup = deps.cleanup
        self._capacity = deps.capacity
        self._spool_budget_bytes = max(1, deps.spool_budget_bytes)
        self._now_ms = deps.now_ms

    def inspect_status(
        self,
        *,
        support_reference: str | None = None,
        now_ms: int | None = None,
    ) -> AdminExportStatusSummary:
        ts = self._now_ms() if now_ms is None else now_ms
        validated_ref = validate_support_reference(support_reference)
        meta = self._store.get_meta(self._workspace_id)
        ops = self._store.list_recent_admin(
            self._workspace_id,
            support_reference=validated_ref,
            now_ms=ts,
            limit=20,
        )
        active_cnt, avail_cnt = self._store.count_workspace_live_states(
            self._workspace_id, now_ms=ts
        )
        denials, failures = self._store.count_recent_security_anomalies(
            self._workspace_id,
            window_ms=ANOMALY_WINDOW_MS,
            now_ms=ts,
        )
        uncleaned = self._store.list_uncleaned_terminal_artifacts(self._workspace_id, now_ms=ts)
        reserved = self._capacity.committed_bytes()
        backlog = max(self._cleanup.pending_backlog_count, len(uncleaned))
        capacity_alert = (reserved / self._spool_budget_bytes) >= CAPACITY_ALERT_RATIO
        return AdminExportStatusSummary(
            workspace_id=self._workspace_id,
            workspace_generation=meta.workspace_generation,
            admissions_suspended=meta.admissions_suspended,
            suspension_reason_code=meta.suspension_reason_code,
            active_operation_count=active_cnt,
            available_artifact_count=avail_cnt,
            reserved_bytes=reserved,
            spool_budget_bytes=self._spool_budget_bytes,
            cleanup_backlog_count=backlog,
            cleanup_alert_active=self._cleanup.has_cleanup_alert or backlog > 0,
            denial_count_15m=denials,
            failure_count_15m=failures,
            denial_spike_alert=denials >= DENIAL_SPIKE_THRESHOLD,
            failure_spike_alert=failures >= FAILURE_SPIKE_THRESHOLD,
            capacity_alert_active=capacity_alert,
            operations=tuple(_to_admin_op_view(op) for op in ops),
        )

    def execute_action(
        self,
        request: AdminIncidentActionRequest,
        *,
        now_ms: int | None = None,
    ) -> AdminIncidentActionResult:
        ts = self._now_ms() if now_ms is None else now_ms
        reason = validate_incident_reason(request.reason_code)
        if not request.actor_id or not request.actor_id.strip():
            raise ExportStoreError("invalid_actor", "Admin actor identity is required.")
        if request.action == "cancel":
            return self._do_cancel(request, reason=reason, now_ms=ts)
        if request.action == "invalidate":
            return self._do_invalidate(request, reason=reason, now_ms=ts)
        if request.action == "retry_cleanup":
            return self._do_retry_cleanup(request.actor_id, reason=reason, now_ms=ts)
        if request.action in {"suspend", "resume"}:
            return self._do_suspension(request.action, request.actor_id, reason=reason, now_ms=ts)
        raise ExportStoreError("invalid_action", f"Unsupported incident action '{request.action}'.")

    def _require_op_id(self, op_id: str | None) -> str:
        if not op_id or not op_id.strip():
            raise ExportStoreError("operation_id_required", "operation_id is required.")
        return op_id.strip()

    def _do_cancel(
        self,
        request: AdminIncidentActionRequest,
        *,
        reason: str,
        now_ms: int,
    ) -> AdminIncidentActionResult:
        op_id = self._require_op_id(request.operation_id)
        op, applied = self._store.admin_cancel_operation(
            AdminOperationAction(
                workspace_id=self._workspace_id,
                operation_id=op_id,
                actor_id=request.actor_id,
                reason_code=reason,
                now_ms=now_ms,
            )
        )
        if applied and op.lifecycle_state == ExportJobState.CANCELED:
            self._capacity.release_reservation(op.operation_id)
        return AdminIncidentActionResult(
            action="cancel",
            applied=applied,
            reason_code=reason,
            operation_id=op.operation_id,
            lifecycle_state=op.lifecycle_state.value,
            artifact_state=op.artifact_state.value,
            reserved_bytes_after=self._capacity.committed_bytes(),
            error_code=None if applied else "operation_not_pending",
        )

    def _do_invalidate(
        self,
        request: AdminIncidentActionRequest,
        *,
        reason: str,
        now_ms: int,
    ) -> AdminIncidentActionResult:
        op_id = self._require_op_id(request.operation_id)
        op, applied = self._store.admin_invalidate_artifact(
            AdminOperationAction(
                workspace_id=self._workspace_id,
                operation_id=op_id,
                actor_id=request.actor_id,
                reason_code=reason,
                now_ms=now_ms,
            )
        )
        cleaned: tuple[str, ...] = ()
        deferred: tuple[str, ...] = ()
        if applied:
            self._delivery.signal_operation_revoked(op_id)
            if op.artifact_handle is not None:
                self._cleanup.schedule(
                    self._workspace_id,
                    op.operation_id,
                    artifact_handle=op.artifact_handle,
                    now_ms=now_ms,
                )
                cleaned, deferred = self._cleanup.run_due(
                    now_ms=now_ms,
                    active_readers_fn=self._delivery.active_downloads_for_operation,
                )
        return AdminIncidentActionResult(
            action="invalidate",
            applied=applied,
            reason_code=reason,
            operation_id=op.operation_id,
            lifecycle_state=op.lifecycle_state.value,
            artifact_state=op.artifact_state.value,
            cleaned_count=len(cleaned),
            deferred_count=len(deferred),
            reserved_bytes_after=self._capacity.committed_bytes(),
            error_code=None if applied else "artifact_not_available",
        )

    def _do_retry_cleanup(
        self,
        actor_id: str,
        *,
        reason: str,
        now_ms: int,
    ) -> AdminIncidentActionResult:
        self._store.sweep_expired_artifacts(self._workspace_id, now_ms=now_ms)
        for op_id, handle in self._store.list_uncleaned_terminal_artifacts(
            self._workspace_id, now_ms=now_ms
        ):
            self._cleanup.schedule(
                self._workspace_id,
                op_id,
                artifact_handle=handle,
                now_ms=now_ms,
            )
        cleaned, deferred = self._cleanup.run_due(
            now_ms=now_ms,
            active_readers_fn=self._delivery.active_downloads_for_operation,
        )
        uncleaned_ids = {
            op_id
            for op_id, _handle in self._store.list_uncleaned_terminal_artifacts(
                self._workspace_id, now_ms=now_ms
            )
        }
        for reserved_op_id in self._capacity.list_reservation_operation_ids():
            if reserved_op_id in uncleaned_ids:
                continue
            op = self._store.get_operation(self._workspace_id, reserved_op_id, now_ms=now_ms)
            if op is None or (
                op.lifecycle_state
                not in {
                    ExportJobState.QUEUED,
                    ExportJobState.GENERATING,
                    ExportJobState.VALIDATING,
                    ExportJobState.CANCELING,
                }
                and op.artifact_state != ArtifactState.AVAILABLE
            ):
                self._capacity.release_reservation(reserved_op_id)
        self._store.record_admin_cleanup_retry(
            AdminCleanupRetryAudit(
                workspace_id=self._workspace_id,
                actor_id=actor_id,
                reason_code=reason,
                cleaned_count=len(cleaned),
                deferred_count=len(deferred),
                now_ms=now_ms,
            )
        )
        return AdminIncidentActionResult(
            action="retry_cleanup",
            applied=True,
            reason_code=reason,
            cleaned_count=len(cleaned),
            deferred_count=len(deferred),
            reserved_bytes_after=self._capacity.committed_bytes(),
        )

    def _do_suspension(
        self,
        action: Literal["suspend", "resume"],
        actor_id: str,
        *,
        reason: str,
        now_ms: int,
    ) -> AdminIncidentActionResult:
        meta = self._store.set_admissions_suspended(
            self._workspace_id,
            suspended=(action == "suspend"),
            reason_code=reason,
            actor_id=actor_id,
            now_ms=now_ms,
        )
        return AdminIncidentActionResult(
            action=action,
            applied=True,
            reason_code=reason,
            admissions_suspended=meta.admissions_suspended,
            reserved_bytes_after=self._capacity.committed_bytes(),
        )
