"""Slice A4 tests: supervised worker, pinned snapshot, deadlines, query budgets & host capacity."""

from __future__ import annotations

from datetime import UTC, datetime
import os
from pathlib import Path
import sqlite3
import threading
from uuid import uuid4

import pytest

from app.modules.exports.application.authorization import ExportAuthError
from app.modules.exports.application.registry import ExportRegistry
from app.modules.exports.application.store_ports import (
    AdmitOperationRequest,
    DatasetOutcomeUpdate,
    ExportActor,
)
from app.modules.exports.application.worker import (
    ExportWorkerConfig,
    ExportWorkerDeps,
    SupervisedExportWorker,
)
from app.modules.exports.application.worker_ports import (
    DeadlineBudget,
    ExportCapacityExhaustedError,
    ExportDeadlineExceededError,
    ExportExecutionError,
    ExportPrePinTransientError,
    ExportQueryBudgetExceededError,
    QueryBudgetTracker,
    SealedExportArtifact,
    SnapshotReadHandle,
    StagedExportResult,
)
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    DatasetExecutionStatus,
    ExportActorKind,
    ExportJobState,
    ExportOperationRecord,
    ExportStoreError,
)
from app.modules.exports.infrastructure.host_capacity import (
    FileHostCapacityManager,
    HostCapacityConfig,
)
from app.modules.exports.infrastructure.snapshot_runner import (
    SQLiteSnapshotConfig,
    SQLiteSnapshotPort,
)
from app.modules.exports.infrastructure.store import ExportsStore
from app.platform.product_migrations import initialize_latest_schema
from app.platform.sqlite_engine import create_sqlite_engine

APPLICATION = Path(__file__).resolve().parents[6]
WS_ID = "11111111-1111-4111-8111-111111111111"
MEMBER_ID = "22222222-2222-4222-8222-222222222222"
BASE_MS = 1_767_000_000_000


def _setup_workspace(tmp_path: Path) -> tuple[Path, Path, ExportsStore, FileHostCapacityManager]:
    biz_db = tmp_path / "business.sqlite"
    initialize_latest_schema(biz_db)
    raw = sqlite3.connect(biz_db)
    try:
        raw.execute("PRAGMA journal_mode=WAL")
    finally:
        raw.close()
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
                "VALUES (1, ?, 1, '2026-12-29T00:00:00Z')",
                (WS_ID,),
            )
            conn.exec_driver_sql(
                "INSERT INTO properties ("
                "id, display_name, address_line_1, city, property_type, inventory_layout, "
                "country_code, time_zone, status, created_at, updated_at, property_revision"
                ") VALUES ("
                "'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'Oak House', '100 Oak St', 'Portland', "
                "'single_family_home', 'single_space', 'US', 'America/Los_Angeles', 'active', "
                "'2026-12-29T00:00:00Z', '2026-12-29T00:00:00Z', 1)"
            )
    finally:
        engine.dispose()

    priv = tmp_path / "priv"
    priv.mkdir(mode=0o700)
    os.chmod(priv, 0o700)
    spool = tmp_path / "spool"
    spool.mkdir(mode=0o700)
    os.chmod(spool, 0o700)

    store = ExportsStore(priv / "exports.sqlite", application_directory=APPLICATION)
    store.ensure_binding(WS_ID, now_ms=BASE_MS)
    cap = FileHostCapacityManager(
        HostCapacityConfig(
            spool_dir=spool,
            max_concurrent_generations=2,
            spool_budget_bytes=10 * 1024 * 1024,
            min_free_disk_bytes=1024 * 1024,
            free_disk_probe=lambda _p: 500 * 1024 * 1024,
        )
    )
    return biz_db, spool, store, cap


def _admit_props(store: ExportsStore, key: str, *, reserved_bytes: int = 8192) -> str:
    plan = ExportRegistry().plan_selection(["portfolio/properties"])
    return store.admit_operation(
        AdmitOperationRequest(
            workspace_id=WS_ID,
            workspace_generation=1,
            initiating_member_id=MEMBER_ID,
            authority_revision=1,
            raw_request_key=key,
            plan=plan,
            reserved_bytes=reserved_bytes,
            actor_kind=ExportActorKind.PRIMARY,
        ),
        now_ms=BASE_MS,
    ).operation.operation_id


class _FakeExecutor:
    def __init__(
        self,
        *,
        on_stage=None,
        on_seal=None,
        cleanup_succeeds: bool = True,
        artifact_cleanup_succeeds: bool = True,
        has_runnable_output: bool = True,
        stage_updates: tuple[DatasetOutcomeUpdate, ...] | None = None,
        stage_reason_code: str | None = None,
    ) -> None:
        self.on_stage = on_stage
        self.on_seal = on_seal
        self.cleanup_succeeds = cleanup_succeeds
        self.artifact_cleanup_succeeds = artifact_cleanup_succeeds
        self.has_runnable_output = has_runnable_output
        self.stage_updates = stage_updates
        self.stage_reason_code = stage_reason_code
        self.cleaned_tokens: list[tuple[str, str | None]] = []
        self.cleaned_artifacts: list[tuple[str, str | None]] = []
        self.last_snapshot_connection = None
        self.connection_closed_during_seal: bool | None = None

    def stage_snapshot(
        self,
        operation: ExportOperationRecord,
        snapshot: SnapshotReadHandle,
        *,
        check_guard,
    ) -> StagedExportResult:
        self.last_snapshot_connection = snapshot.connection
        snapshot.query_budget.enter_dataset("portfolio/properties")
        try:
            rows = snapshot.connection.exec_driver_sql(
                "SELECT id, display_name FROM properties ORDER BY id"
            ).all()
            if self.on_stage is not None:
                self.on_stage(operation, snapshot, check_guard)
            check_guard()
        finally:
            snapshot.query_budget.leave_dataset()
        updates = self.stage_updates or (
            DatasetOutcomeUpdate(
                dataset_key="portfolio/properties",
                outcome_status=DatasetExecutionStatus.INCLUDED,
                row_count=len(rows),
            ),
        )
        return StagedExportResult(
            staging_token=f"stg-{operation.operation_id}",
            dataset_updates=updates,
            total_rows=len(rows) if self.has_runnable_output else 0,
            is_partial=False,
            has_runnable_output=self.has_runnable_output,
            reason_code=self.stage_reason_code,
        )

    def seal_and_verify(
        self,
        operation: ExportOperationRecord,
        staged: StagedExportResult,
        *,
        check_guard,
    ) -> SealedExportArtifact:
        # Assert pinned SQLite business read transaction was ALREADY released before sealing!
        self.connection_closed_during_seal = (
            self.last_snapshot_connection is not None and self.last_snapshot_connection.closed
        )
        if self.on_seal is not None:
            self.on_seal(operation, staged, check_guard)
        check_guard()
        return SealedExportArtifact(
            artifact_handle=f"art-{operation.operation_id[:8]}",
            artifact_sha256="a" * 64,
            package_bytes=1024,
            total_rows=staged.total_rows,
            is_partial=staged.is_partial,
            dataset_updates=staged.dataset_updates,
        )

    def cleanup_staging(self, operation_id: str, staging_token: str | None) -> bool:
        self.cleaned_tokens.append((operation_id, staging_token))
        return self.cleanup_succeeds

    def cleanup_artifact(self, operation_id: str, artifact_handle: str | None) -> bool:
        self.cleaned_artifacts.append((operation_id, artifact_handle))
        return self.artifact_cleanup_succeeds


def test_pinned_snapshot_isolates_concurrent_writes_closes_before_seal_and_blocks_mutations(
    tmp_path: Path,
) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    seen_names: list[list[str]] = []

    def _stage_with_concurrent_write(_op, snapshot: SnapshotReadHandle, _guard) -> None:
        # Before concurrent write: sees Oak House.
        before = [
            r[0]
            for r in snapshot.connection.exec_driver_sql(
                "SELECT display_name FROM properties ORDER BY id"
            ).all()
        ]
        # Another writer inserts a new property concurrently while snapshot is pinned!
        writer = create_sqlite_engine(biz_db)
        try:
            with writer.begin() as wconn:
                wconn.exec_driver_sql(
                    "INSERT INTO properties ("
                    "id, display_name, address_line_1, city, property_type, inventory_layout, "
                    "country_code, time_zone, status, created_at, updated_at, property_revision"
                    ") VALUES ("
                    "'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb', 'Maple House', '200 Maple Ave', "
                    "'Portland', 'single_family_home', 'single_space', 'US', 'America/Los_Angeles', "
                    "'active', '2026-12-29T00:05:00Z', '2026-12-29T00:05:00Z', 1)"
                )
        finally:
            writer.dispose()
        # Same pinned snapshot STILL sees only Oak House!
        after = [
            r[0]
            for r in snapshot.connection.exec_driver_sql(
                "SELECT display_name FROM properties ORDER BY id"
            ).all()
        ]
        seen_names.append(before)
        seen_names.append(after)

    executor = _FakeExecutor(on_stage=_stage_with_concurrent_write)
    snapshot_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(
            database_path=biz_db,
            utc_now_fn=lambda: datetime(2026, 12, 29, 21, 30, 0, tzinfo=UTC),
            headroom_check=cap.check_headroom,
        )
    )
    worker = SupervisedExportWorker(
        ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
        ExportWorkerDeps(store=store, snapshot_port=snapshot_port, capacity=cap, executor=executor),
    )
    try:
        op_id = _admit_props(store, "snap-iso", reserved_bytes=8192)
        outcome = worker.execute_operation(op_id)
        assert outcome.final_state == ExportJobState.COMPLETE
        assert seen_names == [["Oak House"], ["Oak House"]]
        assert executor.connection_closed_during_seal is True
        # Peak 8192 reservation reduced down to retained 1024 package_bytes!
        assert cap.committed_bytes() == 1024
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None
        assert op.artifact_state == ArtifactState.AVAILABLE
        assert op.snapshot_at_utc == "2026-12-29T21:30:00Z"

        # Verify write attempts inside snapshot are blocked fail-closed.
        op_write = _admit_props(store, "snap-write-attempt", reserved_bytes=4096)

        def _try_write(_op, snapshot: SnapshotReadHandle, _guard) -> None:
            snapshot.connection.exec_driver_sql("DELETE FROM properties")

        bad_worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 500),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snapshot_port,
                capacity=cap,
                executor=_FakeExecutor(on_stage=_try_write),
            ),
        )
        fail_outcome = bad_worker.execute_operation(op_write)
        assert fail_outcome.final_state == ExportJobState.FAILED
        assert fail_outcome.reason_code == "snapshot_write_forbidden"
    finally:
        store.close()


def test_query_budget_wal_limit_and_deadlines_enforce_bounds(tmp_path: Path) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    try:
        # 1. Per-dataset query budget catches N+1 loops!
        def _n_plus_one(_op, snapshot: SnapshotReadHandle, _guard) -> None:
            for _ in range(10):
                snapshot.connection.exec_driver_sql("SELECT COUNT(*) FROM properties").scalar_one()

        snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
        worker_qb = SupervisedExportWorker(
            ExportWorkerConfig(
                workspace_id=WS_ID,
                max_queries_per_dataset=5,
                wall_clock_ms=lambda: BASE_MS + 100,
            ),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(on_stage=_n_plus_one),
            ),
        )
        op_qb = _admit_props(store, "n-plus-one")
        res_qb = worker_qb.execute_operation(op_qb)
        assert res_qb.final_state == ExportJobState.FAILED
        assert res_qb.reason_code == "dataset_query_budget_exceeded"
        assert cap.committed_bytes() == 0

        # 2. WAL growth ceiling aborts snapshot cleanly.
        snap_wal = SQLiteSnapshotPort(
            SQLiteSnapshotConfig(
                database_path=biz_db,
                max_wal_bytes=1024,
                wal_size_probe=lambda _p: 4096,
            )
        )
        worker_wal = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 200),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_wal,
                capacity=cap,
                executor=_FakeExecutor(),
            ),
        )
        op_wal = _admit_props(store, "wal-too-big")
        res_wal = worker_wal.execute_operation(op_wal)
        assert res_wal.final_state == ExportJobState.FAILED
        assert res_wal.reason_code == "wal_growth_limit_exceeded"

        # 3. DeadlineBudget observes 5s, 15s, 30s checkpoints and enforces 60s read / 120s total.
        now_s = [0.0]
        budget = DeadlineBudget(clock=lambda: now_s[0])
        budget.begin_pinned_read()
        now_s[0] = 6.0
        assert budget.record_observations() == (5.0,)
        now_s[0] = 31.0
        assert budget.record_observations() == (15.0, 30.0)
        now_s[0] = 60.5
        with pytest.raises(ExportDeadlineExceededError) as exc_rd:
            budget.check_read()
        assert exc_rd.value.code == "snapshot_read_deadline_exceeded"
        now_s[0] = 121.0
        with pytest.raises(ExportDeadlineExceededError) as exc_tot:
            budget.check_total()
        assert exc_tot.value.code == "generation_deadline_exceeded"

        # 4. QueryBudgetTracker total budget test.
        qt = QueryBudgetTracker(max_total_queries=2, max_queries_per_dataset=10)
        qt.record_query()
        qt.record_query()
        with pytest.raises(ExportQueryBudgetExceededError) as exc_tot_q:
            qt.record_query()
        assert exc_tot_q.value.code == "query_budget_exceeded"
    finally:
        store.close()


def test_host_capacity_slots_durable_reservations_and_permissions(tmp_path: Path) -> None:
    # World-accessible spool directory is rejected.
    bad_spool = tmp_path / "public_spool"
    bad_spool.mkdir()
    os.chmod(bad_spool, 0o777)
    with pytest.raises(ExportCapacityExhaustedError) as exc_perm:
        FileHostCapacityManager(HostCapacityConfig(spool_dir=bad_spool))
    assert exc_perm.value.code == "unsafe_spool_permissions"

    spool = tmp_path / "priv_spool"
    spool.mkdir(mode=0o700)
    os.chmod(spool, 0o700)
    free_disk = [500_000]
    cfg = HostCapacityConfig(
        spool_dir=spool,
        max_concurrent_generations=2,
        spool_budget_bytes=100_000,
        min_free_disk_bytes=50_000,
        free_disk_probe=lambda _p: free_disk[0],
    )
    mgr1 = FileHostCapacityManager(cfg)

    # 1. Concurrency slots: 2 allowed, 3rd rejected, releasing 1 frees it immediately.
    slot0 = mgr1.acquire_generation_slot()
    slot1 = mgr1.acquire_generation_slot()
    with pytest.raises(ExportCapacityExhaustedError) as exc_conc:
        mgr1.acquire_generation_slot()
    assert exc_conc.value.code == "host_concurrency_limit_reached"
    slot0.release()
    slot2 = mgr1.acquire_generation_slot()
    slot1.release()
    slot2.release()

    # 2. Durable reservations persist across new manager instances (process restart simulation).
    op_a = str(uuid4())
    op_b = str(uuid4())
    mgr1.reserve_bytes(op_a, 60_000)
    with pytest.raises(ExportCapacityExhaustedError) as exc_budget:
        mgr1.reserve_bytes(op_b, 50_000)
    assert exc_budget.value.code == "spool_budget_exhausted"

    mgr2 = FileHostCapacityManager(cfg)
    assert mgr2.committed_bytes() == 60_000
    assert mgr2.list_reservation_operation_ids() == (op_a,)
    mgr2.reduce_reservation(op_a, 20_000)
    assert mgr2.committed_bytes() == 20_000

    # Disk headroom check rejects when free_disk - requested < min_free_disk_bytes.
    free_disk[0] = 60_000
    with pytest.raises(ExportCapacityExhaustedError) as exc_disk:
        mgr2.reserve_bytes(op_b, 20_000)
    assert exc_disk.value.code == "disk_headroom_exhausted"

    mgr2.release_reservation(op_a)
    assert mgr2.committed_bytes() == 0


def test_cancellation_unverified_cleanup_retention_and_background_worker_shutdown(
    tmp_path: Path,
) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
    actor = ExportActor(ExportActorKind.PRIMARY, MEMBER_ID)
    try:
        # 1. Mid-seal operator cancellation aborts publication, cleans staging & releases reservation.
        op_cancel = _admit_props(store, "cancel-mid-seal", reserved_bytes=4096)

        def _cancel_during_seal(op, _staged, _guard) -> None:
            store.request_cancel(WS_ID, op.operation_id, actor=actor, now_ms=BASE_MS + 150)

        exec_cancel = _FakeExecutor(on_seal=_cancel_during_seal, cleanup_succeeds=True)
        worker_c = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 200),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=exec_cancel
            ),
        )
        out_c = worker_c.execute_operation(op_cancel)
        assert out_c.final_state == ExportJobState.CANCELED
        assert out_c.cleanup_verified is True
        assert exec_cancel.cleaned_tokens == [(op_cancel, f"stg-{op_cancel}")]
        assert cap.committed_bytes() == 0

        # 2. Failed cleanup RETAINS host reservation & DB reserved_bytes!
        op_dirty = _admit_props(store, "dirty-fail", reserved_bytes=5000)

        def _fail_seal(_op, _staged, _guard) -> None:
            raise ExportExecutionError("zip_integrity_failed", "ZIP check failed.")

        exec_dirty = _FakeExecutor(on_seal=_fail_seal, cleanup_succeeds=False)
        worker_d = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 300),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=exec_dirty
            ),
        )
        out_d = worker_d.execute_operation(op_dirty)
        assert out_d.final_state == ExportJobState.FAILED
        assert out_d.cleanup_verified is False
        assert cap.committed_bytes() == 5000
        assert store.get_operation(WS_ID, op_dirty, now_ms=BASE_MS + 350).reserved_bytes == 5000
        # Explicit verified cleanup frees both host and DB reservations.
        cap.release_reservation(op_dirty)
        store.mark_artifact_cleaned(WS_ID, op_dirty, now_ms=BASE_MS + 360)

        # 3. Supervised background thread runs off the caller thread and shuts down cleanly.
        worker_thread_ids: list[int] = []
        main_tid = threading.get_ident()

        def _record_tid(_op, _snap, _guard) -> None:
            worker_thread_ids.append(threading.get_ident())

        bg_worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 400),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(on_stage=_record_tid),
            ),
        )
        bg_worker.start()
        try:
            op_bg = _admit_props(store, "bg-job", reserved_bytes=4096)
            bg_worker.enqueue(op_bg)
            bg_outcome = bg_worker.wait_for_operation(op_bg, timeout_s=5.0)
            assert bg_outcome is not None
            assert bg_outcome.final_state == ExportJobState.COMPLETE
            assert worker_thread_ids and worker_thread_ids[0] != main_tid
        finally:
            bg_worker.shutdown(timeout_s=5.0)
        # Verify shutdown released the concurrency slot cleanly.
        slot = cap.acquire_generation_slot()
        slot.release()
    finally:
        store.close()


def test_pre_pin_transient_retry_bounded_to_two_attempts(tmp_path: Path) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
    attempts = [0]

    class _FlakySlotCapacity:
        def __init__(self, fail_times: int) -> None:
            self._fail_times = fail_times

        def acquire_generation_slot(self):
            attempts[0] += 1
            if attempts[0] <= self._fail_times:
                raise ExportPrePinTransientError("staging_open_failed", "busy")
            return cap.acquire_generation_slot()

        def reserve_bytes(self, operation_id: str, byte_count: int) -> None:
            cap.reserve_bytes(operation_id, byte_count)

        def reduce_reservation(self, operation_id: str, actual_bytes: int) -> None:
            cap.reduce_reservation(operation_id, actual_bytes)

        def release_reservation(self, operation_id: str) -> None:
            cap.release_reservation(operation_id)

        def committed_bytes(self) -> int:
            return cap.committed_bytes()

        def check_headroom(self) -> None:
            cap.check_headroom()

    try:
        # Fails twice pre-pin, succeeds on 3rd attempt (2 retries max).
        op_ok = _admit_props(store, "retry-2-ok", reserved_bytes=4096)
        worker_ok = SupervisedExportWorker(
            ExportWorkerConfig(
                workspace_id=WS_ID,
                pre_pin_retry_base_s=0.001,
                pre_pin_retry_jitter_s=0.001,
                sleep_fn=lambda _s: None,
                wall_clock_ms=lambda: BASE_MS + 100,
            ),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=_FlakySlotCapacity(fail_times=2),
                executor=_FakeExecutor(),
            ),
        )
        assert worker_ok.execute_operation(op_ok).final_state == ExportJobState.COMPLETE
        assert attempts[0] == 3

        # Fails 3 times pre-pin -> aborts cleanly (never exceeds 2 retries).
        attempts[0] = 0
        op_fail = _admit_props(store, "retry-3-fail", reserved_bytes=4096)
        worker_fail = SupervisedExportWorker(
            ExportWorkerConfig(
                workspace_id=WS_ID,
                pre_pin_retry_base_s=0.001,
                pre_pin_retry_jitter_s=0.001,
                sleep_fn=lambda _s: None,
                wall_clock_ms=lambda: BASE_MS + 200,
            ),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=_FlakySlotCapacity(fail_times=3),
                executor=_FakeExecutor(),
            ),
        )
        res_fail = worker_fail.execute_operation(op_fail)
        assert res_fail.final_state == ExportJobState.FAILED
        assert res_fail.reason_code == "staging_open_failed"
        assert attempts[0] == 3
    finally:
        store.close()


def test_a4_01_non_operator_interrupts_and_pre_start_cancel_race_never_wedge(
    tmp_path: Path,
) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
    actor = ExportActor(ExportActorKind.PRIMARY, MEMBER_ID)
    try:
        # 1. Mid-stage stale_workspace_generation transitions to INTERRUPTED and frees workspace.
        gen = [1]
        op1 = _admit_props(store, "gen-bump-mid-stage", reserved_bytes=4096)

        def _bump_gen(_op, _snap, _guard) -> None:
            gen[0] = 2

        worker1 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(on_stage=_bump_gen),
                generation_reader=lambda: gen[0],
            ),
        )
        out1 = worker1.execute_operation(op1)
        assert out1.final_state == ExportJobState.INTERRUPTED
        assert out1.reason_code == "stale_workspace_generation"
        assert cap.committed_bytes() == 0
        rec1 = store.get_operation(WS_ID, op1, now_ms=BASE_MS + 110)
        assert rec1 is not None
        assert rec1.lifecycle_state == ExportJobState.INTERRUPTED
        assert rec1.reserved_bytes == 0

        # Workspace is NOT wedged: a new export admits cleanly immediately afterwards.
        op2 = _admit_props(store, "after-interrupt-shutdown", reserved_bytes=4096)
        worker2 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 200),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(on_stage=lambda _o, _s, _g: worker2._stop_event.set()),
            ),
        )
        out2 = worker2.execute_operation(op2)
        assert out2.final_state == ExportJobState.INTERRUPTED
        assert out2.reason_code == "worker_shutdown"
        assert store.get_operation(WS_ID, op2, now_ms=BASE_MS + 210).lifecycle_state == (
            ExportJobState.INTERRUPTED
        )

        # 3. Pre-mark_started() operator cancel race finalizes as CANCELED (not FAILED).
        op3 = _admit_props(store, "pre-start-cancel-race", reserved_bytes=4096)

        class _RacingStoreProxy:
            def __init__(self, inner: ExportsStore) -> None:
                self._inner = inner

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

            def mark_started(self, workspace_id: str, operation_id: str, **kwargs):
                self._inner.request_cancel(
                    workspace_id, operation_id, actor=actor, now_ms=BASE_MS + 305
                )
                return self._inner.mark_started(workspace_id, operation_id, **kwargs)

        worker3 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 310),
            ExportWorkerDeps(
                store=_RacingStoreProxy(store),
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(),
            ),
        )
        out3 = worker3.execute_operation(op3)
        assert out3.final_state == ExportJobState.CANCELED
        assert out3.reason_code == "operator_canceled"
        assert store.get_operation(WS_ID, op3, now_ms=BASE_MS + 320).lifecycle_state == (
            ExportJobState.CANCELED
        )
    finally:
        store.close()


def test_a4_02_read_only_sql_allowlist_blocks_newline_pragma_and_dml(tmp_path: Path) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
    try:
        for idx, bad_sql in enumerate(
            (
                "PRAGMA\nquery_only = OFF",
                "/* sneaky */\nDELETE\nFROM properties",
                "EXPLAIN\nDELETE FROM properties",
            )
        ):
            op_id = _admit_props(store, f"bad-sql-{idx}", reserved_bytes=4096)
            worker = SupervisedExportWorker(
                ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + idx * 10),
                ExportWorkerDeps(
                    store=store,
                    snapshot_port=snap_port,
                    capacity=cap,
                    executor=_FakeExecutor(
                        on_stage=lambda _o, snap, _g, sql=bad_sql: snap.connection.exec_driver_sql(
                            sql
                        )
                    ),
                ),
            )
            out = worker.execute_operation(op_id)
            assert out.final_state == ExportJobState.FAILED
            assert out.reason_code == "snapshot_write_forbidden"

        # EXPLAIN QUERY PLAN SELECT remains allowed.
        op_ok = _admit_props(store, "explain-select-ok", reserved_bytes=4096)
        worker_ok = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 90),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(
                    on_stage=lambda _o, snap, _g: snap.connection.exec_driver_sql(
                        "EXPLAIN QUERY PLAN SELECT id FROM properties"
                    ).all()
                ),
            ),
        )
        assert worker_ok.execute_operation(op_ok).final_state == ExportJobState.COMPLETE
    finally:
        store.close()


def test_a4_03_progress_handler_throttles_io_and_preserves_authority_error(tmp_path: Path) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    try:
        # 1. Seed 5,000-row scan via recursive CTE and count store.get_operation() calls.
        get_op_calls = [0]

        class _CountingStore:
            def __init__(self, inner: ExportsStore) -> None:
                self._inner = inner

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

            def get_operation(self, workspace_id: str, operation_id: str, *, now_ms: int):
                get_op_calls[0] += 1
                return self._inner.get_operation(workspace_id, operation_id, now_ms=now_ms)

        snap_port = SQLiteSnapshotPort(
            SQLiteSnapshotConfig(database_path=biz_db, progress_io_interval_s=0.5)
        )
        op_scan = _admit_props(store, "large-scan", reserved_bytes=4096)

        def _big_scan(_op, snap: SnapshotReadHandle, _guard) -> None:
            rows = snap.connection.exec_driver_sql(
                "WITH RECURSIVE cnt(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM cnt WHERE x < 5000) "
                "SELECT COUNT(*) FROM cnt"
            ).scalar_one()
            assert rows == 5000

        worker_scan = SupervisedExportWorker(
            ExportWorkerConfig(
                workspace_id=WS_ID,
                guard_io_poll_interval_s=0.5,
                wall_clock_ms=lambda: BASE_MS + 100,
            ),
            ExportWorkerDeps(
                store=_CountingStore(store),
                snapshot_port=snap_port,
                capacity=cap,
                executor=_FakeExecutor(on_stage=_big_scan),
            ),
        )
        assert worker_scan.execute_operation(op_scan).final_state == ExportJobState.COMPLETE
        # Bounded to boundary checks (<= 10), NOT 100+ per-1000-opcode calls!
        assert get_op_calls[0] <= 10

        # 2. ExportAuthError raised mid-query inside SQLite progress handler is preserved verbatim.
        op_auth = _admit_props(store, "mid-query-auth-loss", reserved_bytes=4096)
        auth_calls = [0]

        def _revoke_mid_query(_op: ExportOperationRecord) -> None:
            auth_calls[0] += 1
            if auth_calls[0] >= 4:
                raise ExportAuthError("primary_authority_revoked", 403, "Primary revoked.")

        snap_fast = SQLiteSnapshotPort(
            SQLiteSnapshotConfig(database_path=biz_db, progress_io_interval_s=0.0)
        )
        worker_auth = SupervisedExportWorker(
            ExportWorkerConfig(
                workspace_id=WS_ID,
                guard_io_poll_interval_s=0.0,
                wall_clock_ms=lambda: BASE_MS + 200,
            ),
            ExportWorkerDeps(
                store=store,
                snapshot_port=snap_fast,
                capacity=cap,
                executor=_FakeExecutor(on_stage=_big_scan),
                authority_checker=_revoke_mid_query,
            ),
        )
        out_auth = worker_auth.execute_operation(op_auth)
        assert out_auth.final_state == ExportJobState.INTERRUPTED
        assert out_auth.reason_code == "primary_authority_revoked"
    finally:
        store.close()


def test_a4_04_and_a4_05_orphan_sweep_reservation_sync_and_dataset_failure_recording(
    tmp_path: Path,
) -> None:
    biz_db, _, store, cap = _setup_workspace(tmp_path)
    snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
    try:
        # 1. A4-05: has_runnable_output=False forwards dataset_updates to export_datasets.
        op_no_out = _admit_props(store, "no-runnable-output", reserved_bytes=4096)
        exec_no_out = _FakeExecutor(
            has_runnable_output=False,
            stage_reason_code="money_reconciliation_failed",
            stage_updates=(
                DatasetOutcomeUpdate(
                    dataset_key="portfolio/properties",
                    outcome_status=DatasetExecutionStatus.FAILED,
                    row_count=None,
                    reason_code="reader_error",
                ),
            ),
        )
        worker_no_out = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=exec_no_out
            ),
        )
        out_no_out = worker_no_out.execute_operation(op_no_out)
        assert out_no_out.final_state == ExportJobState.FAILED
        rec_no_out = store.get_operation(WS_ID, op_no_out, now_ms=BASE_MS + 110)
        assert rec_no_out is not None
        props_ds = next(d for d in rec_no_out.datasets if d.dataset_key == "portfolio/properties")
        assert props_ds.outcome_status == DatasetExecutionStatus.FAILED
        assert props_ds.reason_code == "reader_error"

        # 2. A4-04 (publish rollback): cleans BOTH staging & unpublished sealed artifact;
        # retains reservations if artifact cleanup fails.
        op_rb = _admit_props(store, "publish-rollback", reserved_bytes=6000)
        exec_rb = _FakeExecutor(cleanup_succeeds=True, artifact_cleanup_succeeds=False)

        class _FailingPublishStore:
            def __init__(self, inner: ExportsStore) -> None:
                self._inner = inner

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

            def publish_result(self, workspace_id: str, request, *, now_ms: int):
                raise ExportStoreError("audit_write_failed", "Simulated publish rollback.")

        worker_rb = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 200),
            ExportWorkerDeps(
                store=_FailingPublishStore(store),
                snapshot_port=snap_port,
                capacity=cap,
                executor=exec_rb,
            ),
        )
        out_rb = worker_rb.execute_operation(op_rb)
        assert out_rb.final_state == ExportJobState.FAILED
        assert out_rb.cleanup_verified is False
        assert exec_rb.cleaned_artifacts == [(op_rb, f"art-{op_rb[:8]}")]
        assert cap.committed_bytes() == 6000
        assert store.get_operation(WS_ID, op_rb, now_ms=BASE_MS + 210).reserved_bytes == 6000
        cap.release_reservation(op_rb)
        store.mark_artifact_cleaned(WS_ID, op_rb, now_ms=BASE_MS + 220)

        # 3. A4-04 (failed post-publish staging cleanup): BOTH host and DB retain peak reservation.
        op_post = _admit_props(store, "post-pub-dirty-stage", reserved_bytes=8192)
        exec_post = _FakeExecutor(cleanup_succeeds=False)
        worker_post = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 300),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=exec_post
            ),
        )
        out_post = worker_post.execute_operation(op_post)
        assert out_post.final_state == ExportJobState.COMPLETE
        assert out_post.cleanup_verified is False
        assert cap.committed_bytes() == 8192
        assert store.get_operation(WS_ID, op_post, now_ms=BASE_MS + 310).reserved_bytes == 8192
    finally:
        store.close()


def test_a4_06_queue_full_shutdown_drain_and_capacity_reservation_growth(tmp_path: Path) -> None:
    biz_db, spool, store, cap = _setup_workspace(tmp_path)
    snap_port = SQLiteSnapshotPort(SQLiteSnapshotConfig(database_path=biz_db))
    try:
        # 1. Non-blocking enqueue fails fast when queue full & shutdown drains queued ops.
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=_FakeExecutor()
            ),
        )
        op_queued = _admit_props(store, "queued-before-shutdown", reserved_bytes=4096)
        worker.enqueue(op_queued)
        worker.enqueue("dummy-2")
        worker.enqueue("dummy-3")
        worker.enqueue("dummy-4")
        with pytest.raises(ExportCapacityExhaustedError) as exc_full:
            worker.enqueue("dummy-5")
        assert exc_full.value.code == "worker_queue_full"

        worker.shutdown(timeout_s=2.0)
        drained = worker.wait_for_operation(op_queued, timeout_s=1.0)
        assert drained is not None
        assert drained.final_state == ExportJobState.INTERRUPTED
        assert drained.reason_code == "worker_shutdown"

        # 2. reduce_reservation accurately tracks actual_bytes > current and enforces budget.
        cap_small = FileHostCapacityManager(
            HostCapacityConfig(
                spool_dir=spool,
                spool_budget_bytes=10_000,
                min_free_disk_bytes=1_000,
                free_disk_probe=lambda _p: 500_000,
            )
        )
        op_grow = str(uuid4())
        cap_small.reserve_bytes(op_grow, 4_000)
        cap_small.reduce_reservation(op_grow, 7_500)
        assert cap_small.committed_bytes() == 7_500
        with pytest.raises(ExportCapacityExhaustedError) as exc_over:
            cap_small.reduce_reservation(op_grow, 12_000)
        assert exc_over.value.code == "spool_budget_exhausted"
        cap_small.release_reservation(op_grow)
    finally:
        store.close()
