"""Supervised single-workspace off-event-loop worker for DATA-004 CSV exports."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import queue
import random
import threading
import time

from app.modules.exports.application.store_ports import (
    FailOperationRequest,
    PublishOperationRequest,
)
from app.modules.exports.application.worker_ports import (
    DEFAULT_MAX_QUERIES_PER_DATASET,
    DEFAULT_MAX_TOTAL_QUERIES,
    GENERATION_DEADLINE_S,
    MAX_PRE_PIN_RETRIES,
    PINNED_READ_DEADLINE_S,
    ActiveSlotLease,
    DeadlineBudget,
    ExportCanceledError,
    ExportCapacityExhaustedError,
    ExportDeadlineExceededError,
    ExportExecutionError,
    ExportJobExecutorPort,
    ExportPrePinTransientError,
    ExportQueryBudgetExceededError,
    HostCapacityPort,
    QueryBudgetTracker,
    SnapshotPort,
    StagedExportResult,
    WorkerStorePort,
)
from app.modules.exports.domain.lifecycle import (
    ExportJobState,
    ExportOperationRecord,
    ExportStoreError,
)


@dataclass(frozen=True)
class ExportWorkerConfig:
    workspace_id: str
    total_deadline_s: float = GENERATION_DEADLINE_S
    read_deadline_s: float = PINNED_READ_DEADLINE_S
    heartbeat_interval_s: float = 2.0
    max_total_queries: int = DEFAULT_MAX_TOTAL_QUERIES
    max_queries_per_dataset: int = DEFAULT_MAX_QUERIES_PER_DATASET
    pre_pin_retry_base_s: float = 0.05
    pre_pin_retry_jitter_s: float = 0.05
    monotonic_clock: Callable[[], float] = time.monotonic
    wall_clock_ms: Callable[[], int] = lambda: int(time.time() * 1000)
    sleep_fn: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class ExportWorkerDeps:
    """Injected ports for SupervisedExportWorker."""

    store: WorkerStorePort
    snapshot_port: SnapshotPort
    capacity: HostCapacityPort
    executor: ExportJobExecutorPort
    generation_reader: Callable[[], int] | None = None
    authority_checker: Callable[[ExportOperationRecord], None] | None = None


@dataclass(frozen=True)
class WorkerRunOutcome:
    operation_id: str
    final_state: ExportJobState
    reason_code: str | None = None
    observed_checkpoints_s: tuple[float, ...] = ()
    total_queries: int = 0
    cleanup_verified: bool = True


class SupervisedExportWorker:
    """One supervised worker thread off the event loop per workspace with clean shutdown."""

    def __init__(self, config: ExportWorkerConfig, deps: ExportWorkerDeps) -> None:
        self._config = config
        self._store = deps.store
        self._snapshot_port = deps.snapshot_port
        self._capacity = deps.capacity
        self._executor = deps.executor
        self._generation_reader = deps.generation_reader
        self._authority_checker = deps.authority_checker
        self._stop_event = threading.Event()
        self._queue: queue.Queue[str | None] = queue.Queue(maxsize=4)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._outcomes: dict[str, WorkerRunOutcome] = {}
        self._done_events: dict[str, threading.Event] = {}

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name=f"epm-export-worker-{self._config.workspace_id[:8]}",
                daemon=True,
            )
            self._thread.start()

    def enqueue(self, operation_id: str) -> None:
        if self._stop_event.is_set():
            raise ExportExecutionError("worker_shutting_down", "Export worker is shutting down.")
        with self._lock:
            self._done_events.setdefault(operation_id, threading.Event())
        self._queue.put(operation_id)

    def wait_for_operation(
        self, operation_id: str, *, timeout_s: float = 10.0
    ) -> WorkerRunOutcome | None:
        with self._lock:
            evt = self._done_events.setdefault(operation_id, threading.Event())
        if not evt.wait(timeout=timeout_s):
            return None
        with self._lock:
            return self._outcomes.get(operation_id)

    def shutdown(self, *, timeout_s: float = 5.0) -> None:
        self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout_s)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if item is None:
                return
            outcome = self.execute_operation(item)
            with self._lock:
                self._outcomes[item] = outcome
                evt = self._done_events.setdefault(item, threading.Event())
                evt.set()

    def _acquire_slot_with_pre_pin_retry(self, budget: DeadlineBudget) -> ActiveSlotLease:
        attempt = 0
        while True:
            budget.check_total()
            try:
                return self._capacity.acquire_generation_slot()
            except ExportPrePinTransientError:
                if attempt >= MAX_PRE_PIN_RETRIES:
                    raise
                delay = self._config.pre_pin_retry_base_s * (attempt + 1) + random.uniform(
                    0.0, self._config.pre_pin_retry_jitter_s
                )
                self._config.sleep_fn(min(delay, budget.remaining_total_s()))
                attempt += 1

    def _make_guard(
        self,
        op: ExportOperationRecord,
        budget: DeadlineBudget,
        *,
        in_read: bool,
    ) -> Callable[[], None]:
        last_hb = [self._config.monotonic_clock()]

        def _guard() -> None:
            if self._stop_event.is_set():
                raise ExportCanceledError("worker_shutdown", "Worker shutting down.")
            if in_read:
                budget.check_read()
            else:
                budget.check_total()
            self._capacity.check_headroom()
            if (
                self._generation_reader is not None
                and self._generation_reader() != op.workspace_generation
            ):
                raise ExportCanceledError(
                    "stale_workspace_generation", "Workspace generation changed."
                )
            if self._authority_checker is not None:
                self._authority_checker(op)
            now_mono = self._config.monotonic_clock()
            now_ms = self._config.wall_clock_ms()
            current = self._store.get_operation(
                self._config.workspace_id, op.operation_id, now_ms=now_ms
            )
            if current is None or current.lifecycle_state == ExportJobState.CANCELING:
                raise ExportCanceledError("operator_canceled", "Export operation canceled.")
            if current.lifecycle_state == ExportJobState.INTERRUPTED:
                raise ExportCanceledError("operation_interrupted", "Export operation interrupted.")
            if now_mono - last_hb[0] >= self._config.heartbeat_interval_s:
                self._store.record_heartbeat(
                    self._config.workspace_id, op.operation_id, now_ms=now_ms
                )
                last_hb[0] = now_mono

        return _guard

    def _cleanup_and_finalize_cancel(
        self,
        op_id: str,
        staging_token: str | None,
        *,
        reason_code: str,
        budget: DeadlineBudget,
        query_budget: QueryBudgetTracker,
    ) -> WorkerRunOutcome:
        cleaned = self._executor.cleanup_staging(op_id, staging_token)
        if cleaned:
            self._capacity.release_reservation(op_id)
        now_ms = self._config.wall_clock_ms()
        try:
            self._store.finalize_canceled(
                self._config.workspace_id,
                op_id,
                reason_code=reason_code,
                now_ms=now_ms,
                release_reservation=cleaned,
            )
            final = ExportJobState.CANCELED
        except ExportStoreError:
            # Operation may already be interrupted by an external authority fence.
            current = self._store.get_operation(self._config.workspace_id, op_id, now_ms=now_ms)
            if cleaned and current is not None:
                self._store.mark_artifact_cleaned(self._config.workspace_id, op_id, now_ms=now_ms)
            final = current.lifecycle_state if current is not None else ExportJobState.INTERRUPTED
        return WorkerRunOutcome(
            operation_id=op_id,
            final_state=final,
            reason_code=reason_code,
            observed_checkpoints_s=tuple(budget.observed_checkpoints_s),
            total_queries=query_budget.total_queries,
            cleanup_verified=cleaned,
        )

    def _cleanup_and_finalize_failure(
        self,
        op_id: str,
        staging_token: str | None,
        *,
        reason_code: str,
        budget: DeadlineBudget,
        query_budget: QueryBudgetTracker,
    ) -> WorkerRunOutcome:
        cleaned = self._executor.cleanup_staging(op_id, staging_token)
        if cleaned:
            self._capacity.release_reservation(op_id)
        now_ms = self._config.wall_clock_ms()
        try:
            self._store.finalize_failed(
                self._config.workspace_id,
                FailOperationRequest(
                    operation_id=op_id,
                    reason_code=reason_code,
                    release_reservation=cleaned,
                ),
                now_ms=now_ms,
            )
            final = ExportJobState.FAILED
        except ExportStoreError:
            current = self._store.get_operation(self._config.workspace_id, op_id, now_ms=now_ms)
            if cleaned and current is not None:
                self._store.mark_artifact_cleaned(self._config.workspace_id, op_id, now_ms=now_ms)
            final = current.lifecycle_state if current is not None else ExportJobState.FAILED
        return WorkerRunOutcome(
            operation_id=op_id,
            final_state=final,
            reason_code=reason_code,
            observed_checkpoints_s=tuple(budget.observed_checkpoints_s),
            total_queries=query_budget.total_queries,
            cleanup_verified=cleaned,
        )

    def _run_staged_pipeline(
        self,
        op: ExportOperationRecord,
        budget: DeadlineBudget,
        query_budget: QueryBudgetTracker,
        staging_ref: list[str | None],
    ) -> WorkerRunOutcome:
        read_guard = self._make_guard(op, budget, in_read=True)
        post_read_guard = self._make_guard(op, budget, in_read=False)

        # Phase 1: Pin one query-only deferred business snapshot and stage rows.
        staged: StagedExportResult
        with self._snapshot_port.open_pinned_snapshot(
            workspace_id=op.workspace_id,
            workspace_generation=op.workspace_generation,
            budget=budget,
            query_budget=query_budget,
            check_cancel=read_guard,
        ) as snapshot:
            self._store.mark_started(
                op.workspace_id,
                op.operation_id,
                snapshot_at_utc=snapshot.as_of_utc,
                now_ms=self._config.wall_clock_ms(),
            )
            staged = self._executor.stage_snapshot(op, snapshot, check_guard=read_guard)
            staging_ref[0] = staged.staging_token
        # Pinned SQLite business read transaction is now CLOSED before compression/sealing!

        if not staged.has_runnable_output:
            return self._cleanup_and_finalize_failure(
                op.operation_id,
                staging_ref[0],
                reason_code=staged.reason_code or "no_included_selected_datasets",
                budget=budget,
                query_budget=query_budget,
            )

        # Phase 2: Validate, compress & seal privately off the business read transaction.
        post_read_guard()
        self._store.mark_validating(
            op.workspace_id, op.operation_id, now_ms=self._config.wall_clock_ms()
        )
        sealed = self._executor.seal_and_verify(op, staged, check_guard=post_read_guard)

        # Phase 3: Final authority/cancellation recheck & atomic publication.
        post_read_guard()
        measurements = dict(sealed.measurements)
        measurements["total_queries"] = query_budget.total_queries
        measurements["elapsed_ms"] = int(budget.elapsed_total_s() * 1000)
        published = self._store.publish_result(
            op.workspace_id,
            PublishOperationRequest(
                operation_id=op.operation_id,
                expected_workspace_generation=op.workspace_generation,
                expected_authority_revision=op.authority_revision,
                is_partial=sealed.is_partial,
                artifact_handle=sealed.artifact_handle,
                artifact_sha256=sealed.artifact_sha256,
                package_bytes=sealed.package_bytes,
                total_rows=sealed.total_rows,
                dataset_updates=sealed.dataset_updates,
                encrypted_summary_blob=sealed.encrypted_summary_blob,
                summary_nonce=sealed.summary_nonce,
                reason_code=sealed.reason_code,
                measurements=measurements,
            ),
            now_ms=self._config.wall_clock_ms(),
        )
        # Shrink peak staging reservation down to retained final archive size ONLY after
        # verified staging cleanup; otherwise retain peak reservation for cleanup retry.
        staging_cleaned = self._executor.cleanup_staging(op.operation_id, staging_ref[0])
        if staging_cleaned:
            self._capacity.reduce_reservation(op.operation_id, sealed.package_bytes)
        return WorkerRunOutcome(
            operation_id=op.operation_id,
            final_state=published.lifecycle_state,
            reason_code=published.reason_code,
            observed_checkpoints_s=tuple(budget.observed_checkpoints_s),
            total_queries=query_budget.total_queries,
            cleanup_verified=staging_cleaned,
        )

    def execute_operation(self, operation_id: str) -> WorkerRunOutcome:
        """Run one admitted operation end to end with host slot, reservation & deadline guards."""
        budget = DeadlineBudget(
            clock=self._config.monotonic_clock,
            total_deadline_s=self._config.total_deadline_s,
            read_deadline_s=self._config.read_deadline_s,
        )
        query_budget = QueryBudgetTracker(
            max_total_queries=self._config.max_total_queries,
            max_queries_per_dataset=self._config.max_queries_per_dataset,
        )
        op = self._store.get_operation(
            self._config.workspace_id, operation_id, now_ms=self._config.wall_clock_ms()
        )
        if op is None:
            return WorkerRunOutcome(operation_id, ExportJobState.FAILED, "operation_not_found")
        if op.lifecycle_state == ExportJobState.CANCELING:
            return self._cleanup_and_finalize_cancel(
                operation_id,
                None,
                reason_code="operator_canceled",
                budget=budget,
                query_budget=query_budget,
            )
        if op.lifecycle_state != ExportJobState.QUEUED:
            return WorkerRunOutcome(operation_id, op.lifecycle_state, op.reason_code)

        staging_ref: list[str | None] = [None]
        try:
            with self._acquire_slot_with_pre_pin_retry(budget):
                self._capacity.reserve_bytes(operation_id, max(1, op.reserved_bytes))
                return self._run_staged_pipeline(op, budget, query_budget, staging_ref)
        except ExportCanceledError as exc:
            return self._cleanup_and_finalize_cancel(
                operation_id,
                staging_ref[0],
                reason_code=exc.code,
                budget=budget,
                query_budget=query_budget,
            )
        except ExportStoreError as exc:
            if exc.code == "operation_canceled":
                return self._cleanup_and_finalize_cancel(
                    operation_id,
                    staging_ref[0],
                    reason_code="operator_canceled",
                    budget=budget,
                    query_budget=query_budget,
                )
            return self._cleanup_and_finalize_failure(
                operation_id,
                staging_ref[0],
                reason_code=exc.code,
                budget=budget,
                query_budget=query_budget,
            )
        except (
            ExportDeadlineExceededError,
            ExportCapacityExhaustedError,
            ExportQueryBudgetExceededError,
            ExportPrePinTransientError,
            ExportExecutionError,
        ) as exc:
            return self._cleanup_and_finalize_failure(
                operation_id,
                staging_ref[0],
                reason_code=exc.code,
                budget=budget,
                query_budget=query_budget,
            )
        except Exception:
            return self._cleanup_and_finalize_failure(
                operation_id,
                staging_ref[0],
                reason_code="unexpected_worker_error",
                budget=budget,
                query_budget=query_budget,
            )
