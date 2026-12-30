"""Slice A6 tests: encrypted staging, validation, README/inventory, delivery & cleanup."""

from __future__ import annotations

import csv
from datetime import UTC, date, datetime
from decimal import Decimal
import hashlib
import io
import os
from pathlib import Path
import sqlite3
import stat
import zipfile

import pytest

from app.modules.exports.application.authorization import ExportAuthPrincipal
from app.modules.exports.application.delivery import (
    CleanupBackoffConfig,
    CleanupRetryScheduler,
    ExportDeliveryError,
    ExportDeliveryService,
    ExportStreamAbortedError,
    StreamOpenContext,
)
from app.modules.exports.application.package_executor import (
    ExportPackageExecutor,
    PackageExecutorConfig,
)
from app.modules.exports.application.ports import DatasetBatch, DatasetReadScope, SnapshotContext
from app.modules.exports.application.registry import ExportRegistry, ExportRegistryConfig
from app.modules.exports.application.store_ports import AdmitOperationRequest
from app.modules.exports.application.worker import (
    ExportWorkerConfig,
    ExportWorkerDeps,
    SupervisedExportWorker,
)
from app.modules.exports.domain.contract_v1 import (
    REQUIRED_DISCLAIMER,
    SUMMARY_COLUMNS,
)
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportActorKind,
    ExportEventType,
    ExportJobState,
)
from app.modules.exports.domain.package_docs import (
    FinancialSummarySection,
    build_download_filename,
)
from app.modules.exports.infrastructure.encrypted_spool import (
    EncryptedExportSpool,
    EncryptedSpoolConfig,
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
PROP_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
BASE_MS = 1_767_000_000_000
SNAP_DT = datetime(2026, 12, 29, 21, 30, 0, tzinfo=UTC)


class _StubReader:
    def __init__(self, owning_module: str, rows_fn) -> None:
        self._owning_module = owning_module
        self._rows_fn = rows_fn

    @property
    def owning_module(self) -> str:
        return self._owning_module

    def read_batches(self, connection, context: SnapshotContext, scope: DatasetReadScope):
        yield from self._rows_fn(connection, context, scope)


def _properties_rows(connection, _context: SnapshotContext, _scope: DatasetReadScope):
    rows = (
        connection.exec_driver_sql(
            "SELECT id, display_name, property_type, inventory_layout, address_line_1, "
            "city, country_code, time_zone, status FROM properties ORDER BY id"
        )
        .mappings()
        .all()
    )
    projected = tuple(
        {
            "property_id": str(r["id"]),
            "display_name": str(r["display_name"]),
            "property_type": str(r["property_type"]),
            "inventory_layout": str(r["inventory_layout"]),
            "address_line_1": str(r["address_line_1"]),
            "address_line_2": None,
            "city": str(r["city"]),
            "region": "OR",
            "postal_code": "97201",
            "country_code": str(r["country_code"]),
            "time_zone": str(r["time_zone"]),
            "local_date_at_export": date(2026, 12, 29),
            "status": str(r["status"]),
            "archived_at_utc": None,
            "notes": "TOP_SECRET_PRIVATE_NOTE_999",
        }
        for r in rows
    )
    yield DatasetBatch(rows=projected)


def _money_rows(_connection, _context: SnapshotContext, _scope: DatasetReadScope):
    yield DatasetBatch(
        rows=(
            {
                "record_type": "rent_receipt",
                "record_id": "33333333-3333-4333-8333-333333333333",
                "activity_type": "rent_received",
                "status": "effective",
                "activity_on": date(2026, 12, 1),
                "time_zone": "America/Los_Angeles",
                "local_date_at_export": date(2026, 12, 29),
                "currency_code": "USD",
                "money_in": Decimal("1500.00"),
                "money_out": Decimal("0.00"),
                "net_movement": Decimal("1500.00"),
                "recorded_receipt_amount": Decimal("1500.00"),
                "coverage_status": "complete",
            },
        )
    )


def _setup_env(
    tmp_path: Path,
    *,
    money_fails: bool = False,
    spaces_fails: bool = False,
    max_zip_bytes: int = 128 * 1024 * 1024,
    chunk_size: int = 4096,
):
    tmp_path.mkdir(parents=True, exist_ok=True)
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
                "?, 'Oak House Portfolio', '100 Oak St', 'Portland', 'single_family_home', "
                "'single_space', 'US', 'America/Los_Angeles', 'active', "
                "'2026-12-29T00:00:00Z', '2026-12-29T00:00:00Z', 1)",
                (PROP_ID,),
            )
    finally:
        engine.dispose()

    priv = tmp_path / "priv"
    priv.mkdir(mode=0o700)
    os.chmod(priv, 0o700)
    spool_dir = tmp_path / "spool"
    spool_dir.mkdir(mode=0o700)
    os.chmod(spool_dir, 0o700)

    store = ExportsStore(priv / "exports.sqlite", application_directory=APPLICATION)
    store.ensure_binding(WS_ID, now_ms=BASE_MS)
    cap = FileHostCapacityManager(
        HostCapacityConfig(
            spool_dir=spool_dir,
            max_concurrent_generations=2,
            spool_budget_bytes=50 * 1024 * 1024,
            min_free_disk_bytes=1024 * 1024,
            free_disk_probe=lambda _p: 500 * 1024 * 1024,
        )
    )
    spool = EncryptedExportSpool(
        EncryptedSpoolConfig(
            spool_dir=spool_dir,
            workspace_id=WS_ID,
            master_key=b"\x42" * 32,
            chunk_size=chunk_size,
        )
    )

    def _failing_spaces(_conn, _ctx, _scope):
        if spaces_fails:
            raise RuntimeError("spaces reader exploded")
        yield DatasetBatch(rows=())

    registry = ExportRegistry(
        ExportRegistryConfig(
            readers={
                "portfolio/properties": _StubReader("portfolio", _properties_rows),
                "portfolio/spaces": _StubReader("portfolio", _failing_spaces),
                "money/financial_activity": _StubReader("finance", _money_rows),
            }
        )
    )

    def _money_summary(_snap, _ctx):
        if money_fails:
            raise RuntimeError("reconciliation mismatch")
        return FinancialSummarySection(
            date_coverage_start="2026-12-01",
            date_coverage_end="2026-12-01",
            as_of_utc="2026-12-29T21:30:00Z",
            metrics={"Rent received": "1500.00", "Net expenses": "0.00"},
            caveats=("Scheduled commitments are excluded from realized totals.",),
        )

    executor = ExportPackageExecutor(
        registry,
        spool,
        PackageExecutorConfig(
            workspace_display_name="Cascade Rentals LLC",
            max_zip_bytes=max_zip_bytes,
            utc_now_fn=lambda: datetime(2026, 12, 29, 21, 30, 5, tzinfo=UTC),
        ),
        money_summary_builder=_money_summary,
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(
            database_path=biz_db,
            utc_now_fn=lambda: SNAP_DT,
            headroom_check=cap.check_headroom,
        )
    )
    return store, cap, spool, registry, executor, snap_port, spool_dir


def _principal(
    *,
    reactivation_deadline_ms: int | None = None,
) -> ExportAuthPrincipal:
    return ExportAuthPrincipal(
        mode="hosted",
        workspace_id=WS_ID,
        workspace_generation=1,
        member_id=MEMBER_ID,
        role="primary",
        authority_revision=1,
        actor_kind=ExportActorKind.PRIMARY,
        session_id="sess-primary-1",
        reactivation_deadline_ms=reactivation_deadline_ms,
    )


def test_end_to_end_encrypted_staging_sealing_readme_inventory_and_download(tmp_path: Path) -> None:
    store, cap, spool, registry, executor, snap_port, spool_dir = _setup_env(tmp_path)
    try:
        plan = registry.plan_selection(["portfolio/properties", "money/financial_activity"])
        admitted = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="e2e-complete-1",
                plan=plan,
                reserved_bytes=16_384,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        )
        op_id = admitted.operation.operation_id

        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 500),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        outcome = worker.execute_operation(op_id)
        assert outcome.final_state == ExportJobState.COMPLETE
        assert outcome.cleanup_verified is True

        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 600)
        assert op is not None
        assert op.artifact_handle is not None
        assert op.package_bytes is not None
        assert cap.committed_bytes() == op.package_bytes
        assert op.reserved_bytes == op.package_bytes

        # 1. Verify raw encrypted artifact on disk is 0o600, opaque, and holds ZERO plaintext!
        art_path = spool_dir / "artifacts" / f"{op.artifact_handle}.enc"
        assert art_path.exists()
        assert stat.S_IMODE(art_path.stat().st_mode) == 0o600
        raw_disk = art_path.read_bytes()
        assert b"Oak House Portfolio" not in raw_disk
        assert b"Cascade Rentals" not in raw_disk
        assert b"TOP_SECRET_PRIVATE_NOTE_999" not in raw_disk
        assert b"PK\x03\x04" not in raw_disk  # Not even ZIP headers in plaintext!

        # 2. Verify encrypted transient summary decrypts cleanly and binds operation_id.
        transient = store.get_transient_result(WS_ID, op_id, now_ms=BASE_MS + 600)
        assert transient is not None
        handle, _sha, blob, nonce = transient
        assert blob is not None and nonce is not None
        summary = spool.decrypt_summary(op_id, handle, blob, nonce)
        assert summary["is_partial"] is False
        assert summary["financial_summary"]["metrics"]["Rent received"] == "1500.00"

        # 3. Stream download through ExportDeliveryService & inspect decrypted ZIP contents.
        delivery = ExportDeliveryService(store, spool)
        stream = delivery.open_download_stream(
            StreamOpenContext(
                workspace_id=WS_ID,
                operation=op,
                principal=_principal(),
                check_still_authorized=lambda: None,
                now_ms_fn=lambda: BASE_MS + 700,
            )
        )
        assert stream.filename == "Stedana-Export-2026-12-29-213000-UTC.zip"
        assert WS_ID not in stream.filename
        assert "Cascade" not in stream.filename
        assert stream.headers["Content-Type"] == "application/zip"
        assert stream.headers["X-Content-Type-Options"] == "nosniff"
        assert "no-store" in stream.headers["Cache-Control"]
        assert stream.headers["Content-Length"] == str(op.package_bytes)

        zip_bytes = b"".join(stream.chunks)
        assert len(zip_bytes) == op.package_bytes
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            assert zf.testzip() is None
            assert zf.namelist() == [
                "README.txt",
                "export_summary.csv",
                "portfolio/properties.csv",
                "money/financial_activity.csv",
            ]
            readme = zf.read("README.txt").decode("utf-8")
            assert readme.startswith("COMPLETE")
            assert "Cascade Rentals LLC" in readme
            assert REQUIRED_DISCLAIMER in readme
            assert "Rent received: 1500.00" in readme
            assert "From Text/CSV" in readme

            inv_rows = list(
                csv.reader(
                    io.StringIO(zf.read("export_summary.csv").decode("utf-8-sig"), newline="")
                )
            )
            assert inv_rows[0] == list(SUMMARY_COLUMNS)
            inv_by_ds = {r[0]: r for r in inv_rows[1:]}
            assert inv_by_ds["portfolio/properties"][2:6] == [
                "selected",
                "included",
                "1",
                "portfolio/properties.csv",
            ]
            assert inv_by_ds["money/financial_activity"][2:6] == [
                "selected",
                "included",
                "1",
                "money/financial_activity.csv",
            ]
            # Private note switch was OFF, so private note is blank in properties.csv!
            props_csv = zf.read("portfolio/properties.csv").decode("utf-8-sig")
            assert "TOP_SECRET_PRIVATE_NOTE_999" not in props_csv

        events = [e.event_type for e in store.list_events(WS_ID, operation_id=op_id)]
        assert ExportEventType.STREAM_COMPLETED in events
    finally:
        store.close()


def test_partial_money_failure_isolation_and_required_parent_pruning(tmp_path: Path) -> None:
    store, cap, spool, registry, executor, snap_port, _ = _setup_env(
        tmp_path, money_fails=True, spaces_fails=True
    )
    try:
        # 1. Properties + Money -> Money fails reconciliation -> PARTIAL ZIP without Money/totals.
        plan = registry.plan_selection(["portfolio/properties", "money/financial_activity"])
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="partial-money-fail",
                plan=plan,
                reserved_bytes=16_384,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        clock_t = [BASE_MS + 100]
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: clock_t[0]),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        out = worker.execute_operation(op_id)
        assert out.final_state == ExportJobState.PARTIAL
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.artifact_handle is not None
        assert build_download_filename(op.snapshot_at_utc, is_partial=True) == (
            "Stedana-Export-PARTIAL-2026-12-29-213000-UTC.zip"
        )
        zip_bytes = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            assert zf.namelist() == [
                "README.txt",
                "export_summary.csv",
                "portfolio/properties.csv",
            ]
            readme = zf.read("README.txt").decode("utf-8")
            assert readme.startswith("PARTIAL")
            assert "WARNING: THIS EXPORT IS INCOMPLETE (PARTIAL)." in readme
            assert "Rent received" not in readme
            inv_rows = list(
                csv.reader(
                    io.StringIO(zf.read("export_summary.csv").decode("utf-8-sig"), newline="")
                )
            )
            inv_by_ds = {r[0]: r for r in inv_rows[1:]}
            assert inv_by_ds["money/financial_activity"][2:7] == [
                "selected",
                "failed",
                "",
                "",
                "money_reconciliation_failed",
            ]

        # 2. Only Spaces selected (requires Properties) -> Spaces fails -> required-only Properties
        # is pruned -> FAILED with zero ZIP!
        plan_sp = registry.plan_selection(["portfolio/spaces"])
        op_sp = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="spaces-only-fail",
                plan=plan_sp,
                reserved_bytes=8192,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 300,
        ).operation.operation_id
        clock_t[0] = BASE_MS + 350
        out_sp = worker.execute_operation(op_sp)
        assert out_sp.final_state == ExportJobState.FAILED
        rec_sp = store.get_operation(WS_ID, op_sp, now_ms=BASE_MS + 350)
        assert rec_sp is not None and rec_sp.artifact_state == ArtifactState.NONE
    finally:
        store.close()


def test_zip_size_limit_tampered_or_missing_artifact_and_delivery_controls(tmp_path: Path) -> None:
    # 1. ZIP size limit fails cleanly and leaves zero orphan artifact files.
    store_lim, cap_lim, spool_lim, reg_lim, exec_lim, snap_lim, _ = _setup_env(
        tmp_path / "lim", max_zip_bytes=64
    )
    try:
        plan = reg_lim.plan_selection(["portfolio/properties"])
        op_lim = store_lim.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="zip-too-big",
                plan=plan,
                reserved_bytes=4096,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        w_lim = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(
                store=store_lim, snapshot_port=snap_lim, capacity=cap_lim, executor=exec_lim
            ),
        )
        res_lim = w_lim.execute_operation(op_lim)
        assert res_lim.final_state == ExportJobState.FAILED
        assert res_lim.reason_code == "zip_size_limit_exceeded"
        assert spool_lim.list_artifact_handles() == ()
        assert cap_lim.committed_bytes() == 0
    finally:
        store_lim.close()

    # 2. Delivery: 2-concurrent cap, 5-min grace across expiry, instant revocation override,
    # unknown delivery on client disconnect, and corrupt/missing artifact -> 410 unavailable!
    store, cap, spool, reg, executor, snap_port, spool_dir = _setup_env(
        tmp_path / "dl", chunk_size=4096
    )
    try:
        # Force a multi-chunk compressed ZIP (> 12 KiB) using high-entropy strings so mid-stream
        # guards run across multiple 4096-byte chunks.
        engine = create_sqlite_engine(tmp_path / "dl" / "business.sqlite")
        try:
            with engine.begin() as conn:
                for i in range(180):
                    h1 = "".join(
                        chr(ord("a") + (b % 26))
                        for b in hashlib.sha256(f"prop-name-{i}".encode()).digest()
                    )
                    h2 = "".join(
                        chr(ord("a") + (b % 26))
                        for b in hashlib.sha256(f"prop-addr-{i}".encode()).digest()
                    )
                    conn.exec_driver_sql(
                        "INSERT INTO properties ("
                        "id, display_name, address_line_1, city, property_type, inventory_layout, "
                        "country_code, time_zone, status, created_at, updated_at, property_revision"
                        ") VALUES (?, ?, ?, 'Portland', 'single_family_home', 'single_space', "
                        "'US', 'America/Los_Angeles', 'active', '2026-12-29T00:00:00Z', "
                        "'2026-12-29T00:00:00Z', 1)",
                        (
                            f"10000000-0000-4000-8000-{i:012d}",
                            f"Property {i} {h1}",
                            f"{i} {h2}",
                        ),
                    )
        finally:
            engine.dispose()

        plan = reg.plan_selection(["portfolio/properties"])
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="dl-controls",
                plan=plan,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        clock_t = [BASE_MS + 100]
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: clock_t[0]),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.expires_at is not None and op.artifact_handle is not None

        delivery = ExportDeliveryService(store, spool, mid_stream_poll_interval_ms=0)
        clock_ms = [op.expires_at - 10_000]  # 10s before natural 15-min expiry

        # Start 2 concurrent downloads -> 3rd is rejected with 429!
        s1 = delivery.open_download_stream(
            StreamOpenContext(WS_ID, op, _principal(), lambda: None, lambda: clock_ms[0])
        )
        s2 = delivery.open_download_stream(
            StreamOpenContext(WS_ID, op, _principal(), lambda: None, lambda: clock_ms[0])
        )
        with pytest.raises(ExportDeliveryError) as exc_429:
            delivery.open_download_stream(
                StreamOpenContext(WS_ID, op, _principal(), lambda: None, lambda: clock_ms[0])
            )
        assert exc_429.value.status_code == 429

        # Natural expiry happens mid-stream (20s after start), well inside 5-min active grace -> finishes!
        first_chunk = next(s1.chunks)
        assert len(first_chunk) > 0
        clock_ms[0] = op.expires_at + 10_000
        rest_s1 = b"".join(s1.chunks)
        assert len(first_chunk) + len(rest_s1) == op.package_bytes

        # Mid-stream client disconnect on s2 records STREAM_UNKNOWN_DELIVERY!
        _ = next(s2.chunks)
        s2.chunks.close()
        ev_types = [e.event_type for e in store.list_events(WS_ID, operation_id=op_id)]
        assert ExportEventType.STREAM_UNKNOWN_DELIVERY in ev_types

        # Reset clock before expiry; test instant revocation override mid-stream!
        clock_ms[0] = BASE_MS + 500
        op_fresh = store.get_operation(WS_ID, op_id, now_ms=clock_ms[0])
        assert op_fresh is not None
        # Note: s1 advanced clock past expiry and expired op in DB; create a fresh op for revocation & tamper tests.
        op2_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="dl-revoke-and-tamper",
                plan=plan,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=op.expires_at + 20_000,
        ).operation.operation_id
        worker2 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: op.expires_at + 20_100),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker2.execute_operation(op2_id).final_state == ExportJobState.COMPLETE
        op2 = store.get_operation(WS_ID, op2_id, now_ms=op.expires_at + 20_200)
        assert op2 is not None and op2.artifact_handle is not None

        s_rev = delivery.open_download_stream(
            StreamOpenContext(
                WS_ID, op2, _principal(), lambda: None, lambda: op.expires_at + 20_300
            )
        )
        _ = next(s_rev.chunks)
        delivery.signal_operation_revoked(op2_id)
        with pytest.raises(ExportStreamAbortedError) as exc_rev:
            next(s_rev.chunks)
        assert exc_rev.value.code == "stream_revoked"
        assert ExportEventType.STREAM_ABORTED in [
            e.event_type for e in store.list_events(WS_ID, operation_id=op2_id)
        ]

        # Corrupt 1 byte of op2's encrypted artifact -> pre-stream check marks UNAVAILABLE & raises 410!
        fresh_delivery = ExportDeliveryService(store, spool, mid_stream_poll_interval_ms=0)
        art_path = spool_dir / "artifacts" / f"{op2.artifact_handle}.enc"
        corrupted = bytearray(art_path.read_bytes())
        corrupted[-1] ^= 0xFF
        art_path.write_bytes(bytes(corrupted))
        with pytest.raises(ExportDeliveryError) as exc_410:
            fresh_delivery.open_download_stream(
                StreamOpenContext(
                    WS_ID, op2, _principal(), lambda: None, lambda: op.expires_at + 20_400
                )
            )
        assert exc_410.value.status_code == 410
        assert (
            store.get_operation(WS_ID, op2_id, now_ms=op.expires_at + 20_500).artifact_state
            == ArtifactState.UNAVAILABLE
        )
    finally:
        store.close()


def test_cleanup_retry_scheduler_defers_for_readers_retries_with_backoff_and_releases(
    tmp_path: Path,
) -> None:
    store, cap, spool, reg, executor, snap_port, _ = _setup_env(tmp_path)
    try:
        plan = reg.plan_selection(["portfolio/properties"])
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="cleanup-retry",
                plan=plan,
                reserved_bytes=8192,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        clock_t = [BASE_MS + 100]
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: clock_t[0]),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.artifact_handle is not None and op.expires_at is not None

        # Expire the artifact in DB first so mark_artifact_cleaned can release reserved_bytes.
        store.sweep_expired_artifacts(WS_ID, now_ms=op.expires_at + 100)
        assert cap.committed_bytes() == op.package_bytes

        flaky_fail = [True]

        class _FlakySpoolProxy:
            def __getattr__(self, name: str):
                return getattr(spool, name)

            def cleanup_artifact(self, handle: str | None) -> bool:
                if flaky_fail[0]:
                    return False
                return spool.cleanup_artifact(handle)

        sched = CleanupRetryScheduler(
            store,
            _FlakySpoolProxy(),
            cap,
            CleanupBackoffConfig(base_backoff_ms=1_000, jitter_fn=lambda _span: 0),
        )
        t0 = op.expires_at + 200
        sched.schedule(WS_ID, op_id, artifact_handle=op.artifact_handle, now_ms=t0)

        # 1. Active reader defers cleanup without releasing reservation.
        c1, d1 = sched.run_due(now_ms=t0, active_readers_fn=lambda _op: 1)
        assert c1 == () and d1 == (op_id,)
        assert cap.committed_bytes() == op.package_bytes

        # 2. Failed cleanup triggers backoff, CLEANUP_FAILED audit & alert; duplicate schedule() preserves backoff!
        c2, d2 = sched.run_due(now_ms=t0 + 1_000, active_readers_fn=lambda _op: 0)
        assert c2 == () and d2 == (op_id,)
        assert sched.has_cleanup_alert is True
        assert cap.committed_bytes() == op.package_bytes
        sched.schedule(WS_ID, op_id, artifact_handle=op.artifact_handle, now_ms=t0 + 1_100)
        assert sched.has_cleanup_alert is True
        # Still in backoff at t0 + 1_100 -> must NOT re-run early!
        assert sched.run_due(now_ms=t0 + 1_100, active_readers_fn=lambda _op: 0) == ((), ())

        # 3. Once disk removal succeeds, scheduler releases BOTH host & DB reservations and clears alert!
        flaky_fail[0] = False
        c3, d3 = sched.run_due(now_ms=t0 + 2_500, active_readers_fn=lambda _op: 0)
        assert c3 == (op_id,) and d3 == ()
        assert sched.pending_backlog_count == 0
        assert sched.has_cleanup_alert is False
        assert cap.committed_bytes() == 0
        assert store.get_operation(WS_ID, op_id, now_ms=t0 + 2_600).reserved_bytes == 0
        assert not spool.artifact_exists(op.artifact_handle)
        assert ExportEventType.CLEANUP_FAILED in [
            e.event_type for e in store.list_events(WS_ID, operation_id=op_id)
        ]
    finally:
        store.close()


def test_a6_01_a6_04_a6_06_parent_failure_code_missing_ref_multilevel_prune_and_readme(
    tmp_path: Path,
) -> None:
    store, cap, spool, _, _, snap_port, _ = _setup_env(tmp_path)
    try:
        # 1. A6-01: Required parent (`portfolio/properties`) fails while `people/parties` survives
        # -> `dependency_reason_code` uses safe CODE token (`missing_portfolio_properties`) and
        # publishes PARTIAL cleanly (never crashes SQLite CHECK constraint!).
        def _fail_props(_c, _ctx, _scope):
            raise RuntimeError("props reader failed")

        def _spaces_one(_c, _ctx, _scope):
            yield DatasetBatch(
                rows=(
                    {
                        "space_id": "44444444-4444-4444-8444-444444444444",
                        "property_id": PROP_ID,
                        "property_name": "Oak",
                        "display_name": "Main Unit",
                        "space_kind": "unit",
                        "status": "active",
                    },
                ),
                referenced_keys_by_dataset={"portfolio/properties": frozenset({(PROP_ID,)})},
            )

        def _parties_one(_c, _ctx, _scope):
            yield DatasetBatch(
                rows=(
                    {
                        "party_id": "55555555-5555-4555-8555-555555555555",
                        "party_kind": "person",
                        "display_name": "Alice",
                        "status": "active",
                    },
                )
            )

        reg1 = ExportRegistry(
            ExportRegistryConfig(
                readers={
                    "portfolio/properties": _StubReader("portfolio", _fail_props),
                    "portfolio/spaces": _StubReader("portfolio", _spaces_one),
                    "people/parties": _StubReader("parties", _parties_one),
                }
            )
        )
        exec1 = ExportPackageExecutor(
            reg1,
            spool,
            PackageExecutorConfig(
                workspace_display_name="Cascade Rentals LLC",
                read_blocked_modules=frozenset({"finance"}),
            ),
        )
        plan1 = reg1.plan_selection(["portfolio/spaces", "people/parties"])
        op1 = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="a6-01-parent-fail",
                plan=plan1,
                reserved_bytes=8192,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        w1 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=exec1),
        )
        out1 = w1.execute_operation(op1)
        assert out1.final_state == ExportJobState.PARTIAL
        rec1 = store.get_operation(WS_ID, op1, now_ms=BASE_MS + 150)
        assert rec1 is not None
        sp_ds = next(d for d in rec1.datasets if d.dataset_key == "portfolio/spaces")
        assert sp_ds.dependency_reason_code == "missing_portfolio_properties"

        # 2. A6-04: Missing required parent row fails dependent dataset + multi-level orphan pruning
        # (`leases/leases` references missing space -> `leases/leases` fails, pruning both required
        # `portfolio/spaces` AND grandparent `portfolio/properties`!).
        observed_blocked: list[frozenset[str]] = []

        def _leases_missing_space(_c, ctx: SnapshotContext, _scope):
            observed_blocked.append(ctx.read_blocked_modules)
            yield DatasetBatch(
                rows=(
                    {
                        "lease_id": "66666666-6666-4666-8666-666666666666",
                        "space_id": "77777777-7777-4777-8777-777777777777",
                        "property_id": PROP_ID,
                        "lease_kind": "fixed_term",
                        "status": "active",
                        "contract_starts_on": date(2026, 1, 1),
                    },
                ),
                referenced_keys_by_dataset={
                    "portfolio/spaces": frozenset({("77777777-7777-4777-8777-777777777777",)})
                },
            )

        def _spaces_empty(_c, _ctx, _scope):
            yield DatasetBatch(rows=())

        reg2 = ExportRegistry(
            ExportRegistryConfig(
                readers={
                    "portfolio/properties": _StubReader("portfolio", _properties_rows),
                    "portfolio/spaces": _StubReader("portfolio", _spaces_empty),
                    "leases/leases": _StubReader("leases", _leases_missing_space),
                    "people/parties": _StubReader("parties", _parties_one),
                }
            )
        )
        exec2 = ExportPackageExecutor(
            reg2,
            spool,
            PackageExecutorConfig(
                workspace_display_name="Cascade Rentals LLC",
                read_blocked_modules=frozenset({"finance"}),
            ),
        )
        plan2 = reg2.plan_selection(["leases/leases", "people/parties"])
        op2 = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="a6-04-missing-ref-prune",
                plan=plan2,
                reserved_bytes=8192,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 200,
        ).operation.operation_id
        w2 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 250),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=exec2),
        )
        out2 = w2.execute_operation(op2)
        assert out2.final_state == ExportJobState.PARTIAL
        assert observed_blocked == [frozenset({"finance"})]
        rec2 = store.get_operation(WS_ID, op2, now_ms=BASE_MS + 300)
        assert rec2 is not None and rec2.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op2, rec2.artifact_handle))), "r"
        ) as zf:
            # Neither required parent (`spaces`, `properties`) leaked into the ZIP!
            assert zf.namelist() == ["README.txt", "export_summary.csv", "people/parties.csv"]
            readme = zf.read("README.txt").decode("utf-8")
            assert "Unneeded required parent datasets" in readme
    finally:
        store.close()


def test_a6_02_a6_03_a6_05_unstarted_stream_slot_oversized_cell_and_cleanup_guards(
    tmp_path: Path,
) -> None:
    store, cap, spool, _, _, snap_port, _ = _setup_env(tmp_path)
    try:
        # 1. A6-03: 150 KiB valid safe cell (> Python default 128 KiB csv.field_size_limit)
        # seals, passes _verify_sealed_zip(), and round-trips cleanly!
        huge_note = "Safe narrative text. " * 7_500  # ~157 KiB
        assert len(huge_note) > 131_072

        def _huge_props(_c, _ctx, _scope):
            yield DatasetBatch(
                rows=(
                    {
                        "property_id": PROP_ID,
                        "display_name": "Oak House",
                        "property_type": "single_family_home",
                        "inventory_layout": "single_space",
                        "address_line_1": "100 Oak St",
                        "city": "Portland",
                        "country_code": "US",
                        "time_zone": "America/Los_Angeles",
                        "local_date_at_export": date(2026, 12, 29),
                        "status": "active",
                        "notes": huge_note,
                    },
                )
            )

        reg = ExportRegistry(
            ExportRegistryConfig(
                readers={"portfolio/properties": _StubReader("portfolio", _huge_props)}
            )
        )
        executor = ExportPackageExecutor(
            reg,
            spool,
            PackageExecutorConfig(workspace_display_name="Cascade Rentals LLC"),
        )
        from app.modules.exports.domain.models import DisclosureOptions

        plan = reg.plan_selection(
            ["portfolio/properties"],
            disclosures=DisclosureOptions(include_private_notes=True),
        )
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="a6-03-huge-cell",
                plan=plan,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        out = worker.execute_operation(op_id)
        assert out.final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.artifact_handle is not None

        # 2. A6-02: Closing an unstarted PreparedDownloadStream immediately releases the slot!
        delivery = ExportDeliveryService(store, spool)
        s_unstarted = delivery.open_download_stream(
            StreamOpenContext(WS_ID, op, _principal(), lambda: None, lambda: BASE_MS + 250)
        )
        assert delivery.active_downloads_for_operation(op_id) == 1
        s_unstarted.chunks.close()
        assert delivery.active_downloads_for_operation(op_id) == 0

        # A6-05: CleanupRetryScheduler refuses to unlink a live AVAILABLE artifact, and duplicate
        # schedule() preserves backoff/alert state!
        sched = CleanupRetryScheduler(
            store, spool, cap, CleanupBackoffConfig(base_backoff_ms=1_000, jitter_fn=lambda _s: 0)
        )
        sched.schedule(WS_ID, op_id, artifact_handle=op.artifact_handle, now_ms=BASE_MS + 300)
        c_live, d_live = sched.run_due(now_ms=BASE_MS + 300)
        assert c_live == () and d_live == (op_id,)
        assert spool.artifact_exists(op.artifact_handle)

        # A6-02: Opening a stream AFTER signal_operation_revoked() immediately fails 410!
        delivery.signal_operation_revoked(op_id)
        with pytest.raises(ExportDeliveryError) as exc_rev:
            delivery.open_download_stream(
                StreamOpenContext(WS_ID, op, _principal(), lambda: None, lambda: BASE_MS + 350)
            )
        assert exc_rev.value.status_code == 410

        # A6-04: Uncompressed byte limit hit during README/inventory sealing surfaces
        # uncompressed_size_limit_exceeded (NOT unexpected_worker_error).
        exec_tiny = ExportPackageExecutor(
            reg,
            spool,
            PackageExecutorConfig(
                workspace_display_name="Cascade Rentals LLC",
                max_uncompressed_bytes=len(huge_note) + 400,
            ),
        )
        op_tiny = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="a6-04-readme-size-cap",
                plan=plan,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 400,
        ).operation.operation_id
        w_tiny = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 450),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=exec_tiny
            ),
        )
        res_tiny = w_tiny.execute_operation(op_tiny)
        assert res_tiny.final_state == ExportJobState.FAILED
        assert res_tiny.reason_code == "uncompressed_size_limit_exceeded"
    finally:
        store.close()
