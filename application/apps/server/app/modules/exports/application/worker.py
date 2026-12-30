"""Supervised single-workspace off-event-loop worker for DATA-004 CSV exports."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import queue
import random
import threading
import time

from app.modules.exports.application.authorization import ExportAuthError
from app.modules.exports.application.store_ports import (
    DatasetOutcomeUpdate,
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
    ExportInterruptedError,
    ExportJobExecutorPort,
    ExportPrePinTransientError,
    ExportQueryBudgetExceededError,
    HostCapacityPort,
    QueryBudgetTracker,
    SnapshotOpenRequest,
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
    guard_io_poll_interval_s: float = 0.25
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


@dataclass
class _OperationRunState:
    op_id: str
    budget: DeadlineBudget
    query_budget: QueryBudgetTracker
    staging_token: str | None = None
    sealed_handle: str | None = None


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
        try:
            self._queue.put_nowait(operation_id)
        except queue.Full as exc:
            raise ExportCapacityExhaustedError(
                "worker_queue_full",
                "Workspace export worker queue is full.",
            ) from exc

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
        self._drain_queued_on_shutdown()

    def _record_outcome(self, outcome: WorkerRunOutcome) -> None:
        with self._lock:
            self._outcomes[outcome.operation_id] = outcome
            evt = self._done_events.setdefault(outcome.operation_id, threading.Event())
            evt.set()

    def _drain_queued_on_shutdown(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return
            if item is None:
                continue
            run = self._new_run_state(item)
            outcome = self._finalize_interrupted(run, reason_code="worker_shutdown")
            self._record_outcome(outcome)

    def _run_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                try:
                    item = self._queue.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is None:
                    return
                outcome = self.execute_operation(item)
                self._record_outcome(outcome)
        finally:
            self._drain_queued_on_shutdown()

    def _new_run_state(self, operation_id: str) -> _OperationRunState:
        return _OperationRunState(
            op_id=operation_id,
            budget=DeadlineBudget(
                clock=self._config.monotonic_clock,
                total_deadline_s=self._config.total_deadline_s,
                read_deadline_s=self._config.read_deadline_s,
            ),
            query_budget=QueryBudgetTracker(
                max_total_queries=self._config.max_total_queries,
                max_queries_per_dataset=self._config.max_queries_per_dataset,
            ),
        )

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

    def _run_io_checks(
        self,
        op: ExportOperationRecord,
        now_mono: float,
        last_hb: list[float],
    ) -> None:
        self._capacity.check_headroom()
        if (
            self._generation_reader is not None
            and self._generation_reader() != op.workspace_generation
        ):
            raise ExportInterruptedError(
                "stale_workspace_generation", "Workspace generation changed."
            )
        if self._authority_checker is not None:
            self._authority_checker(op)
        now_ms = self._config.wall_clock_ms()
        current = self._store.get_operation(
            self._config.workspace_id, op.operation_id, now_ms=now_ms
        )
        if current is None or current.lifecycle_state == ExportJobState.CANCELING:
            raise ExportCanceledError("operator_canceled", "Export operation canceled.")
        if current.lifecycle_state == ExportJobState.INTERRUPTED:
            raise ExportInterruptedError("operation_interrupted", "Export operation interrupted.")
        if now_mono - last_hb[0] >= self._config.heartbeat_interval_s:
            self._store.record_heartbeat(self._config.workspace_id, op.operation_id, now_ms=now_ms)
            last_hb[0] = now_mono

    def _make_guards(
        self,
        op: ExportOperationRecord,
        budget: DeadlineBudget,
        *,
        in_read: bool,
    ) -> tuple[Callable[[], None], Callable[[], None]]:
        now0 = self._config.monotonic_clock()
        last_hb = [now0]
        last_io = [now0]

        def _fast_check() -> None:
            if self._stop_event.is_set():
                raise ExportInterruptedError("worker_shutdown", "Worker shutting down.")
            if in_read:
                budget.check_read()
            else:
                budget.check_total()

        def _boundary_guard() -> None:
            _fast_check()
            now_mono = self._config.monotonic_clock()
            last_io[0] = now_mono
            self._run_io_checks(op, now_mono, last_hb)

        def _progress_guard() -> None:
            _fast_check()
            now_mono = self._config.monotonic_clock()
            if now_mono - last_io[0] >= self._config.guard_io_poll_interval_s:
                last_io[0] = now_mono
                self._run_io_checks(op, now_mono, last_hb)

        return _boundary_guard, _progress_guard

    def _cleanup_pending_files(self, run: _OperationRunState) -> bool:
        staging_ok = self._executor.cleanup_staging(run.op_id, run.staging_token)
        artifact_ok = (
            True
            if run.sealed_handle is None
            else self._executor.cleanup_artifact(run.op_id, run.sealed_handle)
        )
        cleaned = staging_ok and artifact_ok
        if cleaned:
            self._capacity.release_reservation(run.op_id)
        return cleaned

    def _make_outcome(
        self,
        run: _OperationRunState,
        final_state: ExportJobState,
        *,
        reason_code: str | None,
        cleanup_verified: bool,
    ) -> WorkerRunOutcome:
        return WorkerRunOutcome(
            operation_id=run.op_id,
            final_state=final_state,
            reason_code=reason_code,
            observed_checkpoints_s=tuple(run.budget.observed_checkpoints_s),
            total_queries=run.query_budget.total_queries,
            cleanup_verified=cleanup_verified,
        )

    def _finalize_cancel(self, run: _OperationRunState, *, reason_code: str) -> WorkerRunOutcome:
        cleaned = self._cleanup_pending_files(run)
        now_ms = self._config.wall_clock_ms()
        try:
            self._store.finalize_canceled(
                self._config.workspace_id,
                run.op_id,
                reason_code=reason_code,
                now_ms=now_ms,
                release_reservation=cleaned,
            )
            final = ExportJobState.CANCELED
        except ExportStoreError:
            current = self._store.get_operation(self._config.workspace_id, run.op_id, now_ms=now_ms)
            if cleaned and current is not None:
                self._store.mark_artifact_cleaned(
                    self._config.workspace_id, run.op_id, now_ms=now_ms
                )
            final = current.lifecycle_state if current is not None else ExportJobState.INTERRUPTED
        return self._make_outcome(run, final, reason_code=reason_code, cleanup_verified=cleaned)

    def _finalize_interrupted(
        self, run: _OperationRunState, *, reason_code: str
    ) -> WorkerRunOutcome:
        cleaned = self._cleanup_pending_files(run)
        now_ms = self._config.wall_clock_ms()
        try:
            self._store.finalize_interrupted(
                self._config.workspace_id,
                run.op_id,
                reason_code=reason_code,
                now_ms=now_ms,
                release_reservation=cleaned,
            )
            final = ExportJobState.INTERRUPTED
        except ExportStoreError:
            current = self._store.get_operation(self._config.workspace_id, run.op_id, now_ms=now_ms)
            if cleaned and current is not None:
                self._store.mark_artifact_cleaned(
                    self._config.workspace_id, run.op_id, now_ms=now_ms
                )
            final = current.lifecycle_state if current is not None else ExportJobState.INTERRUPTED
        return self._make_outcome(run, final, reason_code=reason_code, cleanup_verified=cleaned)

    def _finalize_failure(
        self,
        run: _OperationRunState,
        *,
        reason_code: str,
        dataset_updates: tuple[DatasetOutcomeUpdate, ...] = (),
    ) -> WorkerRunOutcome:
        cleaned = self._cleanup_pending_files(run)
        now_ms = self._config.wall_clock_ms()
        try:
            self._store.finalize_failed(
                self._config.workspace_id,
                FailOperationRequest(
                    operation_id=run.op_id,
                    reason_code=reason_code,
                    dataset_updates=dataset_updates,
                    release_reservation=cleaned,
                ),
                now_ms=now_ms,
            )
            final = ExportJobState.FAILED
        except ExportStoreError:
            current = self._store.get_operation(self._config.workspace_id, run.op_id, now_ms=now_ms)
            if cleaned and current is not None:
                self._store.mark_artifact_cleaned(
                    self._config.workspace_id, run.op_id, now_ms=now_ms
                )
            final = current.lifecycle_state if current is not None else ExportJobState.FAILED
        return self._make_outcome(run, final, reason_code=reason_code, cleanup_verified=cleaned)

    def _handle_store_error(
        self, run: _OperationRunState, exc: ExportStoreError
    ) -> WorkerRunOutcome:
        now_ms = self._config.wall_clock_ms()
        current = self._store.get_operation(self._config.workspace_id, run.op_id, now_ms=now_ms)
        if exc.code == "operation_canceled" or (
            current is not None
            and current.lifecycle_state in {ExportJobState.CANCELING, ExportJobState.CANCELED}
        ):
            return self._finalize_cancel(run, reason_code="operator_canceled")
        if exc.code in {"stale_workspace_generation", "authority_changed"} or (
            current is not None and current.lifecycle_state == ExportJobState.INTERRUPTED
        ):
            reason = "operation_interrupted" if exc.code == "invalid_state_transition" else exc.code
            return self._finalize_interrupted(run, reason_code=reason)
        return self._finalize_failure(run, reason_code=exc.code)

    def _run_staged_pipeline(
        self,
        op: ExportOperationRecord,
        run: _OperationRunState,
    ) -> WorkerRunOutcome:
        read_boundary, read_progress = self._make_guards(op, run.budget, in_read=True)
        post_boundary, _ = self._make_guards(op, run.budget, in_read=False)

        # Phase 1: Pin one query-only deferred business snapshot and stage rows.
        staged: StagedExportResult
        with self._snapshot_port.open_pinned_snapshot(
            SnapshotOpenRequest(
                workspace_id=op.workspace_id,
                workspace_generation=op.workspace_generation,
                budget=run.budget,
                query_budget=run.query_budget,
                check_cancel=read_boundary,
                check_progress=read_progress,
            )
        ) as snapshot:
            self._store.mark_started(
                op.workspace_id,
                op.operation_id,
                snapshot_at_utc=snapshot.as_of_utc,
                now_ms=self._config.wall_clock_ms(),
            )
            staged = self._executor.stage_snapshot(op, snapshot, check_guard=read_boundary)
            run.staging_token = staged.staging_token
        # Pinned SQLite business read transaction is now CLOSED before compression/sealing!

        if not staged.has_runnable_output:
            return self._finalize_failure(
                run,
                reason_code=staged.reason_code or "no_included_selected_datasets",
                dataset_updates=staged.dataset_updates,
            )

        # Phase 2: Validate, compress & seal privately off the business read transaction.
        post_boundary()
        self._store.mark_validating(
            op.workspace_id, op.operation_id, now_ms=self._config.wall_clock_ms()
        )
        sealed = self._executor.seal_and_verify(op, staged, check_guard=post_boundary)
        run.sealed_handle = sealed.artifact_handle

        # Phase 3: Final authority/cancellation recheck & atomic publication.
        post_boundary()
        measurements = dict(sealed.measurements)
        measurements["total_queries"] = run.query_budget.total_queries
        measurements["elapsed_ms"] = int(run.budget.elapsed_total_s() * 1000)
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
                retain_peak_reservation=True,
            ),
            now_ms=self._config.wall_clock_ms(),
        )
        run.sealed_handle = None

        # Reduce BOTH host and DB reservations down to retained size ONLY after staging cleanup.
        staging_cleaned = self._executor.cleanup_staging(op.operation_id, run.staging_token)
        if staging_cleaned:
            try:
                self._capacity.reduce_reservation(op.operation_id, sealed.package_bytes)
                self._store.reduce_reserved_bytes(
                    op.workspace_id,
                    op.operation_id,
                    actual_bytes=sealed.package_bytes,
                    now_ms=self._config.wall_clock_ms(),
                )
            except ExportCapacityExhaustedError, ExportStoreError:
                staging_cleaned = False
        return self._make_outcome(
            run,
            published.lifecycle_state,
            reason_code=published.reason_code,
            cleanup_verified=staging_cleaned,
        )

    def execute_operation(self, operation_id: str) -> WorkerRunOutcome:
        """Run one admitted operation end to end with host slot, reservation & deadline guards."""
        run = self._new_run_state(operation_id)
        op = self._store.get_operation(
            self._config.workspace_id, operation_id, now_ms=self._config.wall_clock_ms()
        )
        if op is None:
            return WorkerRunOutcome(operation_id, ExportJobState.FAILED, "operation_not_found")
        if op.lifecycle_state == ExportJobState.CANCELING:
            return self._finalize_cancel(run, reason_code="operator_canceled")
        if op.lifecycle_state != ExportJobState.QUEUED:
            return WorkerRunOutcome(operation_id, op.lifecycle_state, op.reason_code)

        try:
            with self._acquire_slot_with_pre_pin_retry(run.budget):
                self._capacity.reserve_bytes(operation_id, max(1, op.reserved_bytes))
                return self._run_staged_pipeline(op, run)
        except ExportCanceledError as exc:
            return self._finalize_cancel(run, reason_code=exc.code)
        except (ExportInterruptedError, ExportAuthError) as exc:
            return self._finalize_interrupted(run, reason_code=exc.code)
        except ExportStoreError as exc:
            return self._handle_store_error(run, exc)
        except (
            ExportDeadlineExceededError,
            ExportCapacityExhaustedError,
            ExportQueryBudgetExceededError,
            ExportPrePinTransientError,
            ExportExecutionError,
        ) as exc:
            return self._finalize_failure(run, reason_code=exc.code)
        except Exception:
            return self._finalize_failure(run, reason_code="unexpected_worker_error")
