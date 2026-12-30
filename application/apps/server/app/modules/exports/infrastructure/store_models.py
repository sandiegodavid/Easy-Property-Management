"""Typed request & result payloads for the DATA-004 operational SQLite store."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from app.modules.exports.domain.lifecycle import (
    DatasetExecutionStatus,
    ExportActorKind,
    ExportEventType,
    ExportOperationRecord,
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
