"""Operational lifecycle state machine, quotas, retention and audit hygiene for DATA-004."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
import hashlib

ARTIFACT_LIFETIME_MS = 15 * 60 * 1000
DETAIL_RETENTION_MS = 30 * 24 * 60 * 60 * 1000
AUDIT_RETENTION_MS = 365 * 24 * 60 * 60 * 1000
ROLLING_HOUR_MS = 60 * 60 * 1000
ROLLING_DAY_MS = 24 * 60 * 60 * 1000

ACTIVE_GENERATION_LIMIT_PER_WORKSPACE = 1
AVAILABLE_ARTIFACT_LIMIT_PER_WORKSPACE = 2
HOURLY_COMPLETED_LIMIT = 5
DAILY_COMPLETED_LIMIT = 20
RECENT_OPERATIONS_LIMIT = 10


class ExportJobState(StrEnum):
    QUEUED = "queued"
    GENERATING = "generating"
    VALIDATING = "validating"
    CANCELING = "canceling"
    COMPLETE = "complete"
    PARTIAL = "partial"
    CANCELED = "canceled"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class ExportStage(StrEnum):
    QUEUED = "queued"
    PREPARING_RECORDS = "preparing_records"
    CHECKING_FILES = "checking_files"
    CANCELING = "canceling"
    READY = "ready"
    TERMINAL = "terminal"


class ArtifactState(StrEnum):
    NONE = "none"
    AVAILABLE = "available"
    EXPIRED = "expired"
    DELETED = "deleted"
    INVALIDATED = "invalidated"
    UNAVAILABLE = "unavailable"


class DatasetExecutionStatus(StrEnum):
    PENDING = "pending"
    INCLUDED = "included"
    FAILED = "failed"
    SKIPPED = "skipped"
    EXCLUDED = "excluded"


class ExportEventType(StrEnum):
    VERIFICATION_SUCCEEDED = "verification_succeeded"
    VERIFICATION_FAILED = "verification_failed"
    ACCESS_DENIED = "access_denied"
    OPERATION_ADMITTED = "operation_admitted"
    OPERATION_STARTED = "operation_started"
    OPERATION_COMPLETED = "operation_completed"
    OPERATION_PARTIAL = "operation_partial"
    OPERATION_FAILED = "operation_failed"
    OPERATION_INTERRUPTED = "operation_interrupted"
    OPERATION_CANCEL_REQUESTED = "operation_cancel_requested"
    OPERATION_CANCELED = "operation_canceled"
    DOWNLOAD_AUTHORIZED = "download_authorized"
    DOWNLOAD_DENIED = "download_denied"
    STREAM_COMPLETED = "stream_completed"
    STREAM_ABORTED = "stream_aborted"
    STREAM_UNKNOWN_DELIVERY = "stream_unknown_delivery"
    ARTIFACT_DELETED = "artifact_deleted"
    ARTIFACT_EXPIRED = "artifact_expired"
    ARTIFACT_INVALIDATED = "artifact_invalidated"
    ARTIFACT_UNAVAILABLE = "artifact_unavailable"
    CLEANUP_COMPLETED = "cleanup_completed"
    CLEANUP_FAILED = "cleanup_failed"
    ADMIN_INTERVENTION = "admin_intervention"
    GENERATION_FENCED = "generation_fenced"
    RETENTION_COMPACTED = "retention_compacted"


class ExportActorKind(StrEnum):
    PRIMARY = "primary"
    MEMBER = "member"
    ADMIN = "admin"
    SYSTEM = "system"
    STANDALONE_OWNER = "standalone_owner"


PENDING_JOB_STATES: frozenset[ExportJobState] = frozenset(
    {
        ExportJobState.QUEUED,
        ExportJobState.GENERATING,
        ExportJobState.VALIDATING,
        ExportJobState.CANCELING,
    }
)

TERMINAL_JOB_STATES: frozenset[ExportJobState] = frozenset(
    {
        ExportJobState.COMPLETE,
        ExportJobState.PARTIAL,
        ExportJobState.CANCELED,
        ExportJobState.FAILED,
        ExportJobState.INTERRUPTED,
    }
)

DELIVERABLE_JOB_STATES: frozenset[ExportJobState] = frozenset(
    {
        ExportJobState.COMPLETE,
        ExportJobState.PARTIAL,
    }
)

TERMINAL_ARTIFACT_STATES: frozenset[ArtifactState] = frozenset(
    {
        ArtifactState.EXPIRED,
        ArtifactState.DELETED,
        ArtifactState.INVALIDATED,
        ArtifactState.UNAVAILABLE,
    }
)

# Forbidden keys that must never appear in retained telemetry, audit or operation metadata.
FORBIDDEN_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "money_in",
        "money_out",
        "net_movement",
        "recorded_receipt_amount",
        "outstanding",
        "unapplied_credit",
        "deposit_obligation",
        "financial_totals",
        "totals",
        "summary_totals",
        "original_filename",
        "filename",
        "file_path",
        "staging_path",
        "raw_request_key",
        "request_key",
        "proof",
        "raw_proof",
        "grant",
        "token",
        "secret",
        "password",
        "email",
        "phone",
        "address",
        "body",
        "subject",
        "notes",
        "cells",
        "rows",
        "provider_locator",
        "r2_key",
    }
)


class ExportStoreError(RuntimeError):
    """Typed operational store error carrying a safe non-PII code."""

    def __init__(self, code: str, message: str, *, retry_after_ms: int | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.retry_after_ms = retry_after_ms


@dataclass(frozen=True)
class ExportMetaRecord:
    workspace_id: str
    workspace_generation: int
    admissions_suspended: bool
    suspension_reason_code: str | None
    updated_at: int
    revision: int


@dataclass(frozen=True)
class ExportDatasetRecord:
    operation_id: str
    dataset_key: str
    category: str
    selection_origin: str
    disclosure_flags: Mapping[str, bool]
    outcome_status: DatasetExecutionStatus
    row_count: int | None
    warning_count: int
    reason_code: str | None
    dependency_reason_code: str | None
    updated_at: int


@dataclass(frozen=True)
class ExportOperationRecord:
    operation_id: str
    workspace_id: str
    workspace_generation: int
    initiating_member_id: str
    authority_revision: int
    request_key_fingerprint: str
    selection_digest: str
    contract_digest: str
    accepted_version: str
    coverage_scope: str
    lifecycle_state: ExportJobState
    stage: ExportStage
    artifact_state: ArtifactState
    created_at: int
    started_at: int | None
    snapshot_at_utc: str | None
    completed_at: int | None
    updated_at: int
    heartbeat_at: int | None
    expires_at: int | None
    artifact_cleaned_at: int | None
    reserved_bytes: int
    package_bytes: int | None
    total_rows: int | None
    included_dataset_count: int
    failed_dataset_count: int
    skipped_dataset_count: int
    warning_count: int
    reason_code: str | None
    artifact_handle: str | None
    reusable_selected_datasets: tuple[str, ...] | None
    disclosures: Mapping[str, bool] | None
    metadata_compacted_at: int | None
    legal_hold: bool
    retain_until: int
    revision: int
    datasets: tuple[ExportDatasetRecord, ...] = ()


@dataclass(frozen=True)
class ExportEventRecord:
    event_id: str
    workspace_id: str
    workspace_generation: int
    operation_id: str | None
    sequence_no: int
    correlation_id: str
    event_type: ExportEventType
    actor_kind: ExportActorKind
    actor_id: str
    session_id: str | None
    occurred_at: int
    reason_code: str | None
    measurements: Mapping[str, object] | None
    retain_until: int


@dataclass(frozen=True)
class StartupReconciliationReport:
    interrupted_operation_ids: tuple[str, ...]
    invalidated_operation_ids: tuple[str, ...]
    expired_operation_ids: tuple[str, ...]
    unavailable_operation_ids: tuple[str, ...]
    orphan_artifact_handles: tuple[str, ...]


def fingerprint_request_key(
    *,
    workspace_id: str,
    workspace_generation: int,
    initiating_member_id: str,
    raw_request_key: str,
) -> str:
    """Compute a non-reversible scoped SHA-256 fingerprint of an opaque request key."""
    if not raw_request_key or len(raw_request_key) > 256:
        raise ExportStoreError("invalid_request_key", "Request key must be 1..256 characters.")
    material = f"epm:export:v1:{workspace_id}:{workspace_generation}:{initiating_member_id}:{raw_request_key}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def assert_safe_metadata_mapping(payload: Mapping[str, object] | None, *, label: str) -> None:
    """Reject forbidden sensitive/financial keys anywhere inside a metadata JSON object."""
    if payload is None:
        return
    stack: list[object] = [payload]
    while stack:
        current = stack.pop()
        if isinstance(current, Mapping):
            for key, value in current.items():
                normalized = str(key).strip().lower()
                if normalized in FORBIDDEN_METADATA_KEYS:
                    raise ExportStoreError(
                        "forbidden_metadata_key",
                        f"Forbidden key '{normalized}' rejected in {label}.",
                    )
                stack.append(value)
        elif isinstance(current, (list, tuple)):
            stack.extend(current)
