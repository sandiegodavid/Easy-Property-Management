"""Application ports, deadline/query budgets and execution contracts for DATA-004 worker."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.modules.exports.application.store_ports import (
    DatasetOutcomeUpdate,
    FailOperationRequest,
    PublishOperationRequest,
    SecurityAuditEventRequest,
)
from app.modules.exports.domain.lifecycle import ExportOperationRecord

GENERATION_DEADLINE_S = 120.0
PINNED_READ_DEADLINE_S = 60.0
MAX_PRE_PIN_RETRIES = 2
PROGRESS_OBSERVATION_CHECKPOINTS_S: tuple[float, ...] = (5.0, 15.0, 30.0)

DEFAULT_HOST_MAX_CONCURRENT_GENERATIONS = 2
DEFAULT_HOST_SPOOL_BUDGET_BYTES = 2 * 1024 * 1024 * 1024
DEFAULT_MIN_FREE_DISK_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_WAL_BYTES = 64 * 1024 * 1024

DEFAULT_MAX_TOTAL_QUERIES = 500
DEFAULT_MAX_QUERIES_PER_DATASET = 100


class ExportExecutionError(RuntimeError):
    """Typed non-PII execution failure inside the export worker."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class ExportPrePinTransientError(ExportExecutionError):
    """Retryable busy/staging-open error strictly before snapshot pinning."""


class ExportCanceledError(ExportExecutionError):
    """Raised when an operator cancels an in-flight export job."""

    def __init__(self, code: str = "operator_canceled", message: str = "Export canceled.") -> None:
        super().__init__(code, message)


class ExportInterruptedError(ExportExecutionError):
    """Raised when shutdown, generation advance, or authority loss interrupts an in-flight job."""

    def __init__(
        self, code: str = "operation_interrupted", message: str = "Export interrupted."
    ) -> None:
        super().__init__(code, message)


class ExportDeadlineExceededError(ExportExecutionError):
    """Raised when pinned-read (60s) or total generation (120s) deadline is exceeded."""


class ExportCapacityExhaustedError(ExportExecutionError):
    """Raised when host concurrency slots, spool budget, disk headroom or WAL ceiling fail."""


class ExportQueryBudgetExceededError(ExportExecutionError):
    """Raised when dataset or total snapshot SQL queries exceed configured N+1 bounds."""


@dataclass
class DeadlineBudget:
    """Monotonic deadline tracker enforcing 120s total, 60s pinned read & 5/15/30s observations."""

    clock: Callable[[], float]
    total_deadline_s: float = GENERATION_DEADLINE_S
    read_deadline_s: float = PINNED_READ_DEADLINE_S
    checkpoints_s: tuple[float, ...] = PROGRESS_OBSERVATION_CHECKPOINTS_S
    started_at: float = field(init=False)
    read_started_at: float | None = field(default=None, init=False)
    observed_checkpoints_s: list[float] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if self.total_deadline_s <= 0 or self.read_deadline_s <= 0:
            raise ValueError("Deadlines must be positive.")
        if self.read_deadline_s > self.total_deadline_s:
            raise ValueError("Pinned read deadline cannot exceed total generation deadline.")
        self.started_at = self.clock()

    def elapsed_total_s(self) -> float:
        return max(0.0, self.clock() - self.started_at)

    def remaining_total_s(self) -> float:
        return max(0.0, self.total_deadline_s - self.elapsed_total_s())

    def begin_pinned_read(self) -> None:
        self.check_total()
        self.read_started_at = self.clock()

    def elapsed_read_s(self) -> float:
        if self.read_started_at is None:
            return 0.0
        return max(0.0, self.clock() - self.read_started_at)

    def record_observations(self) -> tuple[float, ...]:
        """Return any newly crossed observation thresholds (e.g. 5s, 15s, 30s)."""
        elapsed = self.elapsed_total_s()
        newly_crossed: list[float] = []
        for threshold in self.checkpoints_s:
            if elapsed >= threshold and threshold not in self.observed_checkpoints_s:
                self.observed_checkpoints_s.append(threshold)
                newly_crossed.append(threshold)
        return tuple(newly_crossed)

    def check_total(self) -> None:
        self.record_observations()
        if self.elapsed_total_s() >= self.total_deadline_s:
            raise ExportDeadlineExceededError(
                "generation_deadline_exceeded",
                "Export generation exceeded its total runtime deadline.",
            )

    def check_read(self) -> None:
        self.check_total()
        if self.read_started_at is not None and self.elapsed_read_s() >= self.read_deadline_s:
            raise ExportDeadlineExceededError(
                "snapshot_read_deadline_exceeded",
                "Export pinned snapshot read exceeded its maximum read deadline.",
            )


@dataclass
class QueryBudgetTracker:
    """Enforces bounded query counts per dataset and across a snapshot to prevent N+1 regressions."""

    max_total_queries: int = DEFAULT_MAX_TOTAL_QUERIES
    max_queries_per_dataset: int = DEFAULT_MAX_QUERIES_PER_DATASET
    total_queries: int = field(default=0, init=False)
    active_dataset: str | None = field(default=None, init=False)
    per_dataset_queries: dict[str, int] = field(default_factory=dict, init=False)

    def enter_dataset(self, dataset_key: str) -> None:
        self.active_dataset = dataset_key
        self.per_dataset_queries.setdefault(dataset_key, 0)

    def leave_dataset(self) -> None:
        self.active_dataset = None

    def record_query(self) -> None:
        self.total_queries += 1
        if self.total_queries > self.max_total_queries:
            raise ExportQueryBudgetExceededError(
                "query_budget_exceeded",
                f"Snapshot exceeded total query budget ({self.max_total_queries}).",
            )
        if self.active_dataset is not None:
            count = self.per_dataset_queries.get(self.active_dataset, 0) + 1
            self.per_dataset_queries[self.active_dataset] = count
            if count > self.max_queries_per_dataset:
                raise ExportQueryBudgetExceededError(
                    "dataset_query_budget_exceeded",
                    f"Dataset '{self.active_dataset}' exceeded query budget "
                    f"({self.max_queries_per_dataset}).",
                )


@dataclass(frozen=True)
class SnapshotReadHandle:
    """Pinned query-only business DB snapshot exposed to module readers."""

    connection: Any
    workspace_id: str
    workspace_generation: int
    as_of_utc: str
    query_budget: QueryBudgetTracker
    pin_retries_used: int = 0


@dataclass(frozen=True)
class StagedExportResult:
    """Output produced inside the pinned read before releasing the SQLite read lock."""

    staging_token: str
    dataset_updates: tuple[DatasetOutcomeUpdate, ...]
    total_rows: int
    is_partial: bool
    has_runnable_output: bool
    reason_code: str | None = None


@dataclass(frozen=True)
class SealedExportArtifact:
    """Validated, sealed encrypted archive ready for atomic publication."""

    artifact_handle: str
    artifact_sha256: str
    package_bytes: int
    total_rows: int
    is_partial: bool
    dataset_updates: tuple[DatasetOutcomeUpdate, ...]
    encrypted_summary_blob: bytes | None = None
    summary_nonce: bytes | None = None
    reason_code: str | None = None
    measurements: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ActiveSlotLease:
    """Handle to a crash-released host concurrency slot (released via context exit/close)."""

    slot_index: int
    release: Callable[[], None]

    def __enter__(self) -> ActiveSlotLease:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


class HostCapacityPort(Protocol):
    """Host-coordinated concurrency slots and durable disk reservations."""

    def acquire_generation_slot(self) -> ActiveSlotLease: ...

    def reserve_bytes(self, operation_id: str, byte_count: int) -> None: ...

    def reduce_reservation(self, operation_id: str, actual_bytes: int) -> None: ...

    def release_reservation(self, operation_id: str) -> None: ...

    def committed_bytes(self) -> int: ...

    def check_headroom(self) -> None: ...


@dataclass(frozen=True)
class SnapshotOpenRequest:
    """Parameters required to open one pinned query-only business snapshot."""

    workspace_id: str
    workspace_generation: int
    budget: DeadlineBudget
    query_budget: QueryBudgetTracker
    check_cancel: Callable[[], None]
    check_progress: Callable[[], None] | None = None


class SnapshotPort(Protocol):
    """Opens one query-only pinned business snapshot with deadline, WAL & query-budget guards."""

    def open_pinned_snapshot(
        self,
        request: SnapshotOpenRequest,
    ) -> AbstractContextManager[SnapshotReadHandle]: ...


class ExportJobExecutorPort(Protocol):
    """Two-phase export runner separating pinned DB reads from compression/sealing."""

    def stage_snapshot(
        self,
        operation: ExportOperationRecord,
        snapshot: SnapshotReadHandle,
        *,
        check_guard: Callable[[], None],
    ) -> StagedExportResult: ...

    def seal_and_verify(
        self,
        operation: ExportOperationRecord,
        staged: StagedExportResult,
        *,
        check_guard: Callable[[], None],
    ) -> SealedExportArtifact: ...

    def cleanup_staging(self, operation_id: str, staging_token: str | None) -> bool: ...

    def cleanup_artifact(self, operation_id: str, artifact_handle: str | None) -> bool: ...


class WorkerStorePort(Protocol):
    """Operational store surface required by SupervisedExportWorker."""

    def get_operation(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord | None: ...

    def mark_started(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        snapshot_at_utc: str,
        now_ms: int,
    ) -> ExportOperationRecord: ...

    def mark_validating(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord: ...

    def record_heartbeat(self, workspace_id: str, operation_id: str, *, now_ms: int) -> None: ...

    def publish_result(
        self,
        workspace_id: str,
        request: PublishOperationRequest,
        *,
        now_ms: int,
    ) -> ExportOperationRecord: ...

    def finalize_canceled(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        reason_code: str = "operator_canceled",
        now_ms: int,
        release_reservation: bool = False,
    ) -> ExportOperationRecord: ...

    def finalize_interrupted(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        reason_code: str = "operation_interrupted",
        now_ms: int,
        release_reservation: bool = False,
    ) -> ExportOperationRecord: ...

    def finalize_failed(
        self,
        workspace_id: str,
        request: FailOperationRequest,
        *,
        now_ms: int,
    ) -> ExportOperationRecord: ...

    def reduce_reserved_bytes(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        actual_bytes: int,
        now_ms: int,
    ) -> None: ...

    def mark_artifact_cleaned(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> None: ...

    def record_security_event(self, event: SecurityAuditEventRequest, *, now_ms: int) -> str: ...
