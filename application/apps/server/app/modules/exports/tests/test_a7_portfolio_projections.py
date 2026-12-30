"""Slice A7 tests: Portfolio, ownership, occupancy & availability projections."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
import io
import os
from pathlib import Path
import sqlite3
import time
import zipfile

import pytest

from app.modules.exports.application.worker_ports import (
    DeadlineBudget,
    QueryBudgetTracker,
    SnapshotOpenRequest,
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
from app.modules.exports.domain.lifecycle import ExportActorKind, ExportJobState
from app.modules.exports.domain.models import DisclosureOptions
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
from app.modules.portfolio.infrastructure.export_readers import build_portfolio_export_readers
from app.platform.product_migrations import initialize_latest_schema
from app.platform.sqlite_engine import create_sqlite_engine

APPLICATION = Path(__file__).resolve().parents[6]
WS_ID = "11111111-1111-4111-8111-111111111111"
MEMBER_ID = "22222222-2222-4222-8222-222222222222"
PROP_LA = "10000000-0000-4000-8000-000000000001"
PROP_TYO = "10000000-0000-4000-8000-000000000002"
PROP_ARCH = "10000000-0000-4000-8000-000000000003"
SPACE_LA = "20000000-0000-4000-8000-000000000001"
SPACE_TYO = "20000000-0000-4000-8000-000000000002"
SPACE_ARCH = "20000000-0000-4000-8000-000000000003"
PARTY_OWNER = "30000000-0000-4000-8000-000000000001"
PARTY_UNREFERENCED = "30000000-0000-4000-8000-000000000099"
BASE_MS = 1_767_000_000_000
# 2026-12-30T03:00:00Z -> 2026-12-29 in America/Los_Angeles (UTC-8), 2026-12-30 in Asia/Tokyo (UTC+9)!
AS_OF_UTC = datetime(2026, 12, 30, 3, 0, 0, tzinfo=UTC)


class _MinimalPartiesReader:
    @property
    def owning_module(self) -> str:
        return "parties"

    def read_batches(self, connection, _ctx: SnapshotContext, scope: DatasetReadScope):
        rows = (
            connection.exec_driver_sql(
                "SELECT id, party_kind, display_name, archived_at FROM parties ORDER BY id"
            )
            .mappings()
            .all()
        )
        req_ids = (
            {k[0] for k in scope.required_keys}
            if scope.is_required_only and scope.required_keys
            else None
        )
        out = [
            {
                "party_id": str(r["id"]),
                "party_kind": str(r["party_kind"]),
                "display_name": str(r["display_name"]),
                "status": "archived" if r["archived_at"] else "active",
                "archived_at_utc": r["archived_at"],
            }
            for r in rows
            if req_ids is None or str(r["id"]) in req_ids
        ]
        yield DatasetBatch(rows=tuple(out))


def _seed_portfolio_db(biz_db: Path) -> None:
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
                "VALUES (1, ?, 1, '2026-01-01T00:00:00Z')",
                (WS_ID,),
            )
            # Two active properties in opposing timezones + one archived property.
            conn.exec_driver_sql(
                "INSERT INTO properties ("
                "id, display_name, address_line_1, city, region, postal_code, country_code, "
                "time_zone, notes, status, created_at, updated_at, archived_at, property_type, "
                "inventory_layout, property_revision) VALUES "
                "(?, 'LA House', '100 Sunset Blvd', 'Los Angeles', 'CA', '90001', 'US', "
                "'America/Los_Angeles', 'LA private note', 'active', '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z', NULL, 'single_family_home', 'single_space', 1),"
                "(?, 'Tokyo Office', '1-1 Shibuya', 'Tokyo', NULL, '150-0002', 'JP', "
                "'Asia/Tokyo', 'Tokyo private note', 'active', '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z', NULL, 'office', 'whole_office', 1),"
                "(?, 'Archived Condo', '50 Old St', 'Seattle', 'WA', '98101', 'US', "
                "'America/Los_Angeles', 'Archived note', 'archived', '2025-01-01T00:00:00Z', "
                "'2026-06-01T00:00:00Z', '2026-06-01T00:00:00Z', 'condo', 'single_space', 1)",
                (PROP_LA, PROP_TYO, PROP_ARCH),
            )
            # Spaces (active LA, active Tokyo, archived space on archived property).
            conn.exec_driver_sql(
                "INSERT INTO spaces ("
                "id, property_id, space_kind, display_name, normalized_name, suite_or_floor, "
                "notes, status, status_revision, created_at, updated_at, archived_at) VALUES "
                "(?, ?, 'whole_home', 'LA Main', 'la main', NULL, 'Space private note', 'active', 1, "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL),"
                "(?, ?, 'whole_office', 'Tokyo Floor 3', 'tokyo floor 3', '3F', NULL, 'active', 1, "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL),"
                "(?, ?, 'whole_home', 'Old Unit', 'old unit', '2A', NULL, 'archived', 1, "
                "'2025-01-01T00:00:00Z', '2026-06-01T00:00:00Z', '2026-06-01T00:00:00Z')",
                (SPACE_LA, PROP_LA, SPACE_TYO, PROP_TYO, SPACE_ARCH, PROP_ARCH),
            )
            # Parties (one referenced client owner, one unreferenced party).
            conn.exec_driver_sql(
                "INSERT INTO parties (id, party_kind, display_name, created_at, updated_at, revision) "
                "VALUES (?, 'individual', 'Client Owner A', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 1),"
                "(?, 'individual', 'Unreferenced Party', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 1)",
                (PARTY_OWNER, PARTY_UNREFERENCED),
            )
            # Property ownerships exercising exact timezone boundary 2026-12-30, shares, local_operator,
            # historical exclusion, and cancelled (ends_on == starts_on) exclusion!
            conn.exec_driver_sql(
                "INSERT INTO property_ownerships ("
                "id, property_id, owner_kind, party_id, starts_on, ends_on, created_at, share_basis_points"
                ") VALUES "
                # LA (local day 2026-12-29): ends_on=2026-12-30 is CURRENT (last_included_on=2026-12-29)!
                "('40000000-0000-4000-8000-000000000001', ?, 'client_owner', ?, '2026-01-01', '2026-12-30', '2026-01-01T00:00:00Z', 6000),"
                # LA scheduled starting 2026-12-30 (open-ended, unknown share_basis_points -> blank, local_operator -> blank party_id!)
                "('40000000-0000-4000-8000-000000000002', ?, 'local_operator', NULL, '2026-12-30', NULL, '2026-01-01T00:00:00Z', NULL),"
                # LA cancelled future ownership (ends_on == starts_on) -> EXCLUDED!
                "('40000000-0000-4000-8000-000000000003', ?, 'local_operator', NULL, '2027-01-01', '2027-01-01', '2026-01-01T00:00:00Z', NULL),"
                # Tokyo (local day 2026-12-30): ends_on=2026-12-30 is HISTORICAL -> EXCLUDED!
                "('40000000-0000-4000-8000-000000000004', ?, 'client_owner', ?, '2026-01-01', '2026-12-30', '2026-01-01T00:00:00Z', 10000),"
                # Tokyo starting 2026-12-30 is CURRENT on Tokyo local day 2026-12-30!
                "('40000000-0000-4000-8000-000000000005', ?, 'local_operator', NULL, '2026-12-30', NULL, '2026-01-01T00:00:00Z', NULL)",
                (PROP_LA, PARTY_OWNER, PROP_LA, PROP_LA, PROP_TYO, PARTY_OWNER, PROP_TYO),
            )
            # Space occupancy periods: historical, cancelled, superseded (all EXCLUDED) + boundary current/scheduled!
            conn.exec_driver_sql(
                "INSERT INTO space_occupancy_periods ("
                "id, space_id, occupancy_status, starts_on, ends_on, record_state, source_kind, note, created_at"
                ") VALUES "
                # LA (2026-12-29): current vacant until 2026-12-30, scheduled occupied starting 2026-12-30
                "('50000000-0000-4000-8000-000000000001', ?, 'vacant', '2026-10-01', '2026-12-30', 'valid', 'manual', 'Occ note', '2026-10-01T00:00:00Z'),"
                "('50000000-0000-4000-8000-000000000002', ?, 'occupied', '2026-12-30', NULL, 'valid', 'manual', NULL, '2026-12-01T00:00:00Z'),"
                # LA historical, cancelled, superseded -> all EXCLUDED!
                "('50000000-0000-4000-8000-000000000003', ?, 'occupied', '2026-01-01', '2026-10-01', 'valid', 'manual', NULL, '2026-01-01T00:00:00Z'),"
                "('50000000-0000-4000-8000-000000000004', ?, 'occupied', '2027-02-01', NULL, 'cancelled', 'manual', NULL, '2026-12-01T00:00:00Z'),"
                "('50000000-0000-4000-8000-000000000005', ?, 'unknown', '2027-03-01', NULL, 'superseded', 'manual', NULL, '2026-12-01T00:00:00Z'),"
                # Tokyo (2026-12-30): ends_on=2026-12-30 is historical (EXCLUDED), starts_on=2026-12-30 is CURRENT!
                "('50000000-0000-4000-8000-000000000006', ?, 'vacant', '2026-10-01', '2026-12-30', 'valid', 'manual', NULL, '2026-10-01T00:00:00Z'),"
                "('50000000-0000-4000-8000-000000000007', ?, 'occupied', '2026-12-30', NULL, 'valid', 'manual', NULL, '2026-12-01T00:00:00Z')",
                (SPACE_LA, SPACE_LA, SPACE_LA, SPACE_LA, SPACE_LA, SPACE_TYO, SPACE_TYO),
            )
            # Space availability: both set to available_on='2026-12-30':
            # In LA (2026-12-29) -> availability_at_export='available_on'
            # In Tokyo (2026-12-30) -> availability_at_export='available_now'
            # Archived space has NO availability row -> availability_at_export='' (unset preserved)!
            conn.exec_driver_sql(
                "INSERT INTO space_availability ("
                "space_id, availability_status, available_on, source_kind, note, updated_at"
                ") VALUES "
                "(?, 'available_on', '2026-12-30', 'manual', 'Avail note LA', '2026-12-01T00:00:00Z'),"
                "(?, 'available_on', '2026-12-30', 'manual', NULL, '2026-12-01T00:00:00Z')",
                (SPACE_LA, SPACE_TYO),
            )
    finally:
        engine.dispose()


def _parse_csv_entry(zf: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(zf.read(name).decode("utf-8-sig"), newline="")))
    header = rows[0]
    return [dict(zip(header, row, strict=True)) for row in rows[1:]]


def test_portfolio_projections_timezone_boundaries_archived_stock_and_minimal_parents(
    tmp_path: Path,
) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_portfolio_db(biz_db)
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
            spool_budget_bytes=50 * 1024 * 1024,
            min_free_disk_bytes=1024 * 1024,
            free_disk_probe=lambda _p: 500 * 1024 * 1024,
        )
    )
    spool = EncryptedExportSpool(
        EncryptedSpoolConfig(spool_dir=spool_dir, workspace_id=WS_ID, master_key=b"\x77" * 32)
    )
    readers = {**build_portfolio_export_readers(), "people/parties": _MinimalPartiesReader()}
    registry = ExportRegistry(ExportRegistryConfig(readers=readers))
    executor = ExportPackageExecutor(
        registry,
        spool,
        PackageExecutorConfig(workspace_display_name="Cascade Rentals LLC"),
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    worker = SupervisedExportWorker(
        ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
        ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
    )
    try:
        # 1. Full Portfolio category export (private notes OFF).
        plan = registry.plan_selection(registry.expand_category("portfolio"))
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="a7-full-portfolio",
                plan=plan,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        outcome = worker.execute_operation(op_id)
        assert outcome.final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.artifact_handle is not None

        zip_bytes = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            # Properties: includes active + archived, distinct local_date_at_export per zone, notes blank!
            props = {r["property_id"]: r for r in _parse_csv_entry(zf, "portfolio/properties.csv")}
            assert set(props.keys()) == {PROP_LA, PROP_TYO, PROP_ARCH}
            assert props[PROP_LA]["local_date_at_export"] == "2026-12-29"
            assert props[PROP_TYO]["local_date_at_export"] == "2026-12-30"
            assert props[PROP_ARCH]["status"] == "archived"
            assert props[PROP_ARCH]["archived_at_utc"] == "2026-06-01T00:00:00Z"
            assert props[PROP_LA]["notes"] == ""

            # Spaces: evaluates occupancy_at_export & availability_at_export on each property's local day!
            spaces = {r["space_id"]: r for r in _parse_csv_entry(zf, "portfolio/spaces.csv")}
            assert spaces[SPACE_LA]["occupancy_at_export"] == "vacant"
            assert spaces[SPACE_LA]["availability_at_export"] == "available_on"
            assert spaces[SPACE_TYO]["occupancy_at_export"] == "occupied"
            assert spaces[SPACE_TYO]["availability_at_export"] == "available_now"
            # Archived space preserves unset occupancy/availability as blank.
            assert spaces[SPACE_ARCH]["status"] == "archived"
            assert spaces[SPACE_ARCH]["occupancy_at_export"] == ""
            assert spaces[SPACE_ARCH]["availability_at_export"] == ""

            # Ownerships: excludes historical Tokyo & cancelled future LA; formats 6000 bps -> 60.00!
            owns = {
                r["ownership_id"]: r
                for r in _parse_csv_entry(zf, "portfolio/property_ownerships.csv")
            }
            assert set(owns.keys()) == {
                "40000000-0000-4000-8000-000000000001",
                "40000000-0000-4000-8000-000000000002",
                "40000000-0000-4000-8000-000000000005",
            }
            la_cur = owns["40000000-0000-4000-8000-000000000001"]
            assert la_cur["share_percent"] == "60.00"
            assert la_cur["ends_on_exclusive"] == "2026-12-30"
            assert la_cur["last_included_on"] == "2026-12-29"
            assert la_cur["state_at_export"] == "current"
            assert la_cur["owner_name"] == "Client Owner A"
            la_sched = owns["40000000-0000-4000-8000-000000000002"]
            assert la_sched["owner_kind"] == "local_operator"
            assert la_sched["party_id"] == ""
            assert la_sched["share_percent"] == ""
            assert la_sched["state_at_export"] == "scheduled"
            assert owns["40000000-0000-4000-8000-000000000005"]["state_at_export"] == "current"

            # Required-only people/parties contains ONLY the referenced Client Owner A (not Unreferenced Party)!
            parties = _parse_csv_entry(zf, "people/parties.csv")
            assert [r["party_id"] for r in parties] == [PARTY_OWNER]

            # Occupancy: excludes historical, cancelled, superseded; LA has current + scheduled, Tokyo has current only!
            occs = {
                r["occupancy_id"]: r for r in _parse_csv_entry(zf, "portfolio/space_occupancy.csv")
            }
            assert set(occs.keys()) == {
                "50000000-0000-4000-8000-000000000001",
                "50000000-0000-4000-8000-000000000002",
                "50000000-0000-4000-8000-000000000007",
            }
            assert occs["50000000-0000-4000-8000-000000000001"]["state_at_export"] == "current"
            assert occs["50000000-0000-4000-8000-000000000001"]["last_included_on"] == "2026-12-29"
            assert occs["50000000-0000-4000-8000-000000000002"]["state_at_export"] == "scheduled"
            assert occs["50000000-0000-4000-8000-000000000007"]["state_at_export"] == "current"

            # Space availability: exports recorded rows cleanly.
            avails = {
                r["space_id"]: r for r in _parse_csv_entry(zf, "portfolio/space_availability.csv")
            }
            assert set(avails.keys()) == {SPACE_LA, SPACE_TYO}
            assert avails[SPACE_LA]["availability_status"] == "available_on"
            assert avails[SPACE_LA]["available_on"] == "2026-12-30"
            assert avails[SPACE_LA]["note"] == ""

        # 2. Leaf-only selection (`portfolio/space_availability`) pulls ONLY referenced required-only
        # Spaces & Properties (excluding PROP_ARCH & SPACE_ARCH) with non-parent columns blanked!
        plan_leaf = registry.plan_selection(
            ["portfolio/space_availability"],
            disclosures=DisclosureOptions(include_private_notes=True),
        )
        op_leaf = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_ID,
                authority_revision=1,
                raw_request_key="a7-leaf-avail-only",
                plan=plan_leaf,
                reserved_bytes=16_384,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 300,
        ).operation.operation_id
        worker_leaf = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 350),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker_leaf.execute_operation(op_leaf).final_state == ExportJobState.COMPLETE
        rec_leaf = store.get_operation(WS_ID, op_leaf, now_ms=BASE_MS + 400)
        assert rec_leaf is not None and rec_leaf.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_leaf, rec_leaf.artifact_handle))),
            "r",
        ) as zf_leaf:
            leaf_props = _parse_csv_entry(zf_leaf, "portfolio/properties.csv")
            assert {r["property_id"] for r in leaf_props} == {PROP_LA, PROP_TYO}
            # Required-only parent property blanks address_line_1 and notes even with private_notes=True!
            assert all(r["address_line_1"] == "" and r["notes"] == "" for r in leaf_props)
            leaf_spaces = _parse_csv_entry(zf_leaf, "portfolio/spaces.csv")
            assert {r["space_id"] for r in leaf_spaces} == {SPACE_LA, SPACE_TYO}
            assert all(r["occupancy_at_export"] == "" for r in leaf_spaces)
            leaf_avail = {
                r["space_id"]: r
                for r in _parse_csv_entry(zf_leaf, "portfolio/space_availability.csv")
            }
            assert leaf_avail[SPACE_LA]["note"] == "Avail note LA"
    finally:
        store.close()


def test_portfolio_readers_keyset_pagination_and_overlapping_occupancy_conflict(
    tmp_path: Path,
) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_portfolio_db(biz_db)
    # Seed a second overlapping valid occupancy period on SPACE_LA to verify conflict -> 'unknown'.
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO space_occupancy_periods ("
                "id, space_id, occupancy_status, starts_on, ends_on, record_state, source_kind, created_at"
                ") VALUES ('50000000-0000-4000-8000-000000000099', ?, 'occupied', '2026-11-01', "
                "'2026-12-30', 'valid', 'manual', '2026-11-01T00:00:00Z')",
                (SPACE_LA,),
            )
    finally:
        engine.dispose()

    readers = build_portfolio_export_readers()
    ctx = SnapshotContext(
        workspace_id=WS_ID,
        workspace_generation="1",
        as_of_utc="2026-12-30T03:00:00Z",
        format_version="1.0",
        disclosures=DisclosureOptions(),
        max_batch_rows=1,  # Force 1-row keyset pagination across every reader!
    )
    from app.modules.exports.domain.models import SelectionOrigin

    ro = create_sqlite_engine(biz_db, read_only=True)
    try:
        with ro.connect() as conn:
            props = [
                r["property_id"]
                for b in readers["portfolio/properties"].read_batches(
                    conn, ctx, DatasetReadScope("portfolio/properties", SelectionOrigin.SELECTED)
                )
                for r in b.rows
            ]
            assert props == sorted([PROP_LA, PROP_TYO, PROP_ARCH])

            spaces_rows = [
                r
                for b in readers["portfolio/spaces"].read_batches(
                    conn, ctx, DatasetReadScope("portfolio/spaces", SelectionOrigin.SELECTED)
                )
                for r in b.rows
            ]
            assert [(r["property_id"], r["space_id"]) for r in spaces_rows] == sorted(
                [(PROP_LA, SPACE_LA), (PROP_TYO, SPACE_TYO), (PROP_ARCH, SPACE_ARCH)]
            )
            la_space = next(r for r in spaces_rows if r["space_id"] == SPACE_LA)
            # Conflicting valid current occupancy periods resolve safely to 'unknown'!
            assert la_space["occupancy_at_export"] == "unknown"

            # Required-only spaces with max_batch_rows=1 still emit strict (property_id, space_id) order!
            req_spaces = [
                (r["property_id"], r["space_id"])
                for b in readers["portfolio/spaces"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope(
                        "portfolio/spaces",
                        SelectionOrigin.REQUIRED,
                        required_keys=frozenset({(SPACE_TYO,), (SPACE_LA,), (SPACE_ARCH,)}),
                    ),
                )
                for r in b.rows
            ]
            assert req_spaces == sorted(
                [(PROP_LA, SPACE_LA), (PROP_TYO, SPACE_TYO), (PROP_ARCH, SPACE_ARCH)]
            )

            # Keyset pagination skips historical/cancelled ownership rows cleanly across 1-row pages!
            own_ids = [
                r["ownership_id"]
                for b in readers["portfolio/property_ownerships"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope("portfolio/property_ownerships", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert own_ids == [
                "40000000-0000-4000-8000-000000000001",
                "40000000-0000-4000-8000-000000000002",
                "40000000-0000-4000-8000-000000000005",
            ]
    finally:
        ro.dispose()


def test_a7_review_regressions_query_budget_seeks_minimization_and_boundaries(
    tmp_path: Path,
) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_portfolio_db(biz_db)
    space_la_2 = "20000000-0000-4000-8000-000000000010"
    lease_src = "90000000-0000-4000-8000-000000000001"
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            # 1. Multi-space property (`PROP_LA` gets a 2nd space) + past available_on < effective_on
            # + source_kind='lease' with source_id + archived property current ownership!
            conn.exec_driver_sql(
                "INSERT INTO spaces ("
                "id, property_id, space_kind, display_name, normalized_name, suite_or_floor, "
                "notes, status, status_revision, created_at, updated_at, archived_at) VALUES "
                "(?, ?, 'office_suite', 'LA Suite B', 'la suite b', 'Suite B', 'Private suite note', "
                "'active', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL)",
                (space_la_2, PROP_LA),
            )
            conn.exec_driver_sql(
                "INSERT INTO space_availability ("
                "space_id, availability_status, available_on, source_kind, source_id, note, updated_at"
                ") VALUES (?, 'available_on', '2026-12-01', 'lease', ?, NULL, '2026-11-01T00:00:00Z')",
                (space_la_2, lease_src),
            )
            conn.exec_driver_sql(
                "INSERT INTO space_occupancy_periods ("
                "id, space_id, occupancy_status, starts_on, ends_on, record_state, source_kind, source_id, created_at"
                ") VALUES ('50000000-0000-4000-8000-000000000088', ?, 'occupied', '2026-06-01', NULL, "
                "'valid', 'lease', ?, '2026-06-01T00:00:00Z')",
                (space_la_2, lease_src),
            )
            # Current ownership on archived property PROP_ARCH is retained!
            conn.exec_driver_sql(
                "INSERT INTO property_ownerships ("
                "id, property_id, owner_kind, party_id, starts_on, ends_on, created_at, share_basis_points"
                ") VALUES ('40000000-0000-4000-8000-000000000088', ?, 'local_operator', NULL, "
                "'2025-01-01', NULL, '2025-01-01T00:00:00Z', NULL)",
                (PROP_ARCH,),
            )
            # 2. Seed 120 historical ownership rows & 120 historical occupancy rows (years 2000-2024)
            # to verify SQL lower-bound pruning avoids exhausting QueryBudgetTracker!
            for idx in range(120):
                yr = 2000 + (idx // 12)
                mo = (idx % 12) + 1
                next_yr = yr + (1 if mo == 12 else 0)
                next_mo = 1 if mo == 12 else mo + 1
                start_d = f"{yr:04d}-{mo:02d}-01"
                end_d = f"{next_yr:04d}-{next_mo:02d}-01"
                conn.exec_driver_sql(
                    "INSERT INTO property_ownerships ("
                    "id, property_id, owner_kind, party_id, starts_on, ends_on, created_at"
                    ") VALUES (?, ?, 'local_operator', NULL, ?, ?, '2020-01-01T00:00:00Z')",
                    (f"41000000-0000-4000-8000-{idx:012d}", PROP_LA, start_d, end_d),
                )
                conn.exec_driver_sql(
                    "INSERT INTO space_occupancy_periods ("
                    "id, space_id, occupancy_status, starts_on, ends_on, record_state, source_kind, created_at"
                    ") VALUES (?, ?, 'occupied', ?, ?, 'valid', 'manual', '2020-01-01T00:00:00Z')",
                    (f"51000000-0000-4000-8000-{idx:012d}", SPACE_LA, start_d, end_d),
                )
    finally:
        engine.dispose()

    readers = build_portfolio_export_readers()
    from app.modules.exports.domain.models import SelectionOrigin

    # A7-05: Naive as_of_utc is rejected explicitly.
    naive_ctx = SnapshotContext(
        workspace_id=WS_ID,
        workspace_generation="1",
        as_of_utc="2026-12-30T03:00:00",
        format_version="1.0",
        disclosures=DisclosureOptions(),
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    budget = DeadlineBudget(clock=time.monotonic)
    qbudget = QueryBudgetTracker(max_total_queries=80, max_queries_per_dataset=20)
    with snap_port.open_pinned_snapshot(
        SnapshotOpenRequest(WS_ID, 1, budget, qbudget, lambda: None)
    ) as snap:
        with pytest.raises(ValueError, match="timezone-aware"):
            list(
                readers["portfolio/properties"].read_batches(
                    snap.connection,
                    naive_ctx,
                    DatasetReadScope("portfolio/properties", SelectionOrigin.SELECTED),
                )
            )

        ctx_p1 = SnapshotContext(
            workspace_id=WS_ID,
            workspace_generation="1",
            as_of_utc="2026-12-30T03:00:00Z",
            format_version="1.0",
            disclosures=DisclosureOptions(),
            max_batch_rows=1,
        )

        # A7-01: 120 historical rows pruned in SQL -> stays well below 20-query per-dataset cap!
        qbudget.enter_dataset("portfolio/property_ownerships")
        owns = [
            r
            for b in readers["portfolio/property_ownerships"].read_batches(
                snap.connection,
                ctx_p1,
                DatasetReadScope("portfolio/property_ownerships", SelectionOrigin.SELECTED),
            )
            for r in b.rows
        ]
        qbudget.leave_dataset()
        assert qbudget.per_dataset_queries["portfolio/property_ownerships"] <= 10
        assert "40000000-0000-4000-8000-000000000088" in {r["ownership_id"] for r in owns}

        qbudget.enter_dataset("portfolio/space_occupancy")
        occs = [
            r
            for b in readers["portfolio/space_occupancy"].read_batches(
                snap.connection,
                ctx_p1,
                DatasetReadScope("portfolio/space_occupancy", SelectionOrigin.SELECTED),
            )
            for r in b.rows
        ]
        qbudget.leave_dataset()
        assert qbudget.per_dataset_queries["portfolio/space_occupancy"] <= 10
        lease_occ = next(r for r in occs if r["space_id"] == space_la_2)
        assert lease_occ["source_kind"] == "lease" and lease_occ["source_id"] == lease_src

        # A7-02: EXPLAIN QUERY PLAN verifies indexed SEARCH (not full SCAN) for row-value keyset!
        plan_occ = " ".join(
            str(r[3])
            for r in snap.connection.exec_driver_sql(
                "EXPLAIN QUERY PLAN SELECT o.id FROM space_occupancy_periods o "
                "WHERE o.record_state = 'valid' AND (o.ends_on IS NULL OR o.ends_on > '2026-12-29') "
                "AND (o.space_id, o.starts_on, o.id) > ('a', '2026-01-01', 'b') "
                "ORDER BY o.space_id ASC, o.starts_on ASC, o.id ASC LIMIT 10"
            ).all()
        )
        assert "SEARCH o USING INDEX space_occupancy_periods_space_dates" in plan_occ

        # A7-06: Multi-space (property_id, space_id) keyset tie-breaking & past available_on -> available_now.
        spaces = [
            r
            for b in readers["portfolio/spaces"].read_batches(
                snap.connection,
                ctx_p1,
                DatasetReadScope("portfolio/spaces", SelectionOrigin.SELECTED),
            )
            for r in b.rows
        ]
        assert [(r["property_id"], r["space_id"]) for r in spaces] == sorted(
            [
                (PROP_LA, SPACE_LA),
                (PROP_LA, space_la_2),
                (PROP_TYO, SPACE_TYO),
                (PROP_ARCH, SPACE_ARCH),
            ]
        )
        suite_b = next(r for r in spaces if r["space_id"] == space_la_2)
        assert suite_b["availability_at_export"] == "available_now"
        avail_rows = {
            r["space_id"]: r
            for b in readers["portfolio/space_availability"].read_batches(
                snap.connection,
                ctx_p1,
                DatasetReadScope("portfolio/space_availability", SelectionOrigin.SELECTED),
            )
            for r in b.rows
        }
        assert avail_rows[space_la_2]["availability_status"] == "available_on"
        assert avail_rows[space_la_2]["source_kind"] == "lease"
        assert avail_rows[space_la_2]["source_id"] == lease_src

        # A7-04: Direct REQUIRED reader calls minimize emitted fields to required_when_parent only!
        req_props = [
            r
            for b in readers["portfolio/properties"].read_batches(
                snap.connection,
                ctx_p1,
                DatasetReadScope(
                    "portfolio/properties",
                    SelectionOrigin.REQUIRED,
                    required_keys=frozenset({(PROP_LA,)}),
                ),
            )
            for r in b.rows
        ]
        assert len(req_props) == 1
        assert req_props[0]["property_id"] == PROP_LA
        assert req_props[0]["notes"] is None
        assert req_props[0]["address_line_1"] is None
        assert req_props[0]["local_date_at_export"] is None

        req_spaces = [
            r
            for b in readers["portfolio/spaces"].read_batches(
                snap.connection,
                ctx_p1,
                DatasetReadScope(
                    "portfolio/spaces",
                    SelectionOrigin.REQUIRED,
                    required_keys=frozenset({(space_la_2,)}),
                ),
            )
            for r in b.rows
        ]
        assert len(req_spaces) == 1
        assert req_spaces[0]["space_id"] == space_la_2
        assert req_spaces[0]["suite_or_floor"] is None
        assert req_spaces[0]["notes"] is None
        assert req_spaces[0]["occupancy_at_export"] is None
