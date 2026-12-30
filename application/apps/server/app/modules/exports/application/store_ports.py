"""Application-layer port and DTOs for the DATA-004 operational export store."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from app.modules.exports.domain.lifecycle import (
    DatasetExecutionStatus,
    ExportActorKind,
    ExportEventType,
    ExportOperationRecord,
    RECENT_OPERATIONS_LIMIT,
)
from app.modules.exports.domain.models import NormalizedExportPlan


@dataclass(frozen=True)
class ExportActor:
    actor_kind: ExportActorKind
    actor_id: str
    session_id: str | None = None


@dataclass(frozen=True)
class AdmitOperationRequest:
    workspace_id: str
    workspace_generation: int
    initiating_member_id: str
    authority_revision: int
    raw_request_key: str
    plan: NormalizedExportPlan
    reserved_bytes: int
    actor_kind: ExportActorKind
    session_id: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class AdmitOperationResult:
    operation: ExportOperationRecord
    replayed: bool


@dataclass(frozen=True)
class DatasetOutcomeUpdate:
    dataset_key: str
    outcome_status: DatasetExecutionStatus
    row_count: int | None
    warning_count: int = 0
    reason_code: str | None = None
    dependency_reason_code: str | None = None


@dataclass(frozen=True)
class PublishOperationRequest:
    operation_id: str
    expected_workspace_generation: int
    expected_authority_revision: int
    is_partial: bool
    artifact_handle: str
    artifact_sha256: str
    package_bytes: int
    total_rows: int
    dataset_updates: tuple[DatasetOutcomeUpdate, ...]
    encrypted_summary_blob: bytes | None = None
    summary_nonce: bytes | None = None
    reason_code: str | None = None
    measurements: Mapping[str, object] | None = None
    retain_peak_reservation: bool = False


@dataclass(frozen=True)
class SecurityAuditEventRequest:
    workspace_id: str
    workspace_generation: int
    event_type: ExportEventType
    actor_kind: ExportActorKind
    actor_id: str
    correlation_id: str
    operation_id: str | None = None
    session_id: str | None = None
    reason_code: str | None = None
    measurements: Mapping[str, object] | None = None


@dataclass(frozen=True)
class FailOperationRequest:
    operation_id: str
    reason_code: str
    dataset_updates: tuple[DatasetOutcomeUpdate, ...] = ()
    release_reservation: bool = False


@dataclass(frozen=True)
class LegalHoldRequest:
    operation_id: str
    legal_hold: bool
    actor_id: str
    reason_code: str


@dataclass(frozen=True)
class RetentionMaintenanceReport:
    compacted_operation_ids: tuple[str, ...] = field(default_factory=tuple)
    purged_operation_ids: tuple[str, ...] = field(default_factory=tuple)
    purged_event_count: int = 0


class ExportsStorePort(Protocol):
    """Application port implemented by infrastructure ExportsStore."""

    def record_security_event(self, event: SecurityAuditEventRequest, *, now_ms: int) -> str: ...

    def admit_operation(
        self,
        request: AdmitOperationRequest,
        *,
        now_ms: int,
    ) -> AdmitOperationResult: ...

    def get_operation(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord | None: ...

    def get_by_request_key(
        self,
        workspace_id: str,
        *,
        workspace_generation: int,
        initiating_member_id: str,
        raw_request_key: str,
        now_ms: int,
    ) -> ExportOperationRecord | None: ...

    def list_recent_for_member(
        self,
        workspace_id: str,
        initiating_member_id: str,
        *,
        now_ms: int,
        limit: int = RECENT_OPERATIONS_LIMIT,
    ) -> tuple[ExportOperationRecord, ...]: ...

    def get_latest_reusable_selection(
        self,
        workspace_id: str,
        initiating_member_id: str,
        *,
        now_ms: int,
    ) -> tuple[str, ...] | None: ...

    def get_transient_result(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> tuple[str, str, bytes | None, bytes | None] | None: ...

    def request_cancel(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        actor: ExportActor,
        now_ms: int,
    ) -> ExportOperationRecord: ...

    def delete_artifact(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        actor: ExportActor,
        now_ms: int,
        release_reservation: bool = False,
    ) -> ExportOperationRecord: ...
