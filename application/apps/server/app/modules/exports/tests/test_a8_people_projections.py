"""Slice A8 tests: Parties, contacts, owners, tenants, providers & referenced members."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
import io
import os
from pathlib import Path
import sqlite3
import zipfile

import pytest

from app.modules.exports.application.package_executor import (
    ExportPackageExecutor,
    PackageExecutorConfig,
)
from app.modules.exports.application.ports import DatasetReadScope, SnapshotContext
from app.modules.exports.application.registry import ExportRegistry, ExportRegistryConfig
from app.modules.exports.application.store_ports import AdmitOperationRequest
from app.modules.exports.application.worker import (
    ExportWorkerConfig,
    ExportWorkerDeps,
    SupervisedExportWorker,
)
from app.modules.exports.domain.lifecycle import ExportActorKind, ExportJobState
from app.modules.exports.domain.models import DisclosureOptions, SelectionOrigin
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
from app.modules.operator.infrastructure.export_readers import build_operator_export_readers
from app.modules.parties.infrastructure.export_readers import build_parties_export_readers
from app.modules.portfolio.infrastructure.export_readers import build_portfolio_export_readers
from app.modules.tenants.infrastructure.export_readers import build_tenants_export_readers
from app.modules.vendors.infrastructure.export_readers import build_vendors_export_readers
from app.platform.product_migrations import initialize_latest_schema
from app.platform.sqlite_engine import create_sqlite_engine

APPLICATION = Path(__file__).resolve().parents[6]
WS_ID = "11111111-1111-4111-8111-111111111111"
MEMBER_A = "22222222-2222-4222-8222-222222222221"
MEMBER_B = "22222222-2222-4222-8222-222222222222"
MEMBER_UNREF = "22222222-2222-4222-8222-222222222299"
PROP_LA = "10000000-0000-4000-8000-000000000001"
PROP_TYO = "10000000-0000-4000-8000-000000000002"
PARTY_MULTI = "30000000-0000-4000-8000-000000000001"  # Owner + Tenant + Provider!
PARTY_OWNER_EXPIRED = "30000000-0000-4000-8000-000000000002"  # Historical owner in Tokyo only!
PARTY_ROLELESS = "30000000-0000-4000-8000-000000000003"  # Roleless organization!
PARTY_PROV_2 = "30000000-0000-4000-8000-000000000004"  # Unassigned provider!
CAT_PLUMB = "60000000-0000-4000-8000-000000000001"
CAT_ELEC = "60000000-0000-4000-8000-000000000002"
CONTACT_PHONE = "70000000-0000-4000-8000-000000000001"
CONTACT_EMAIL = "70000000-0000-4000-8000-000000000002"
BASE_MS = 1_767_000_000_000
AS_OF_UTC = datetime(2026, 12, 30, 3, 0, 0, tzinfo=UTC)


def _seed_people_db(biz_db: Path) -> None:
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
            conn.exec_driver_sql(
                "INSERT INTO properties ("
                "id, display_name, address_line_1, city, country_code, time_zone, status, "
                "created_at, updated_at, property_type, inventory_layout, property_revision) VALUES "
                "(?, 'LA House', '100 Sunset', 'Los Angeles', 'US', 'America/Los_Angeles', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 'single_family_home', 'single_space', 1),"
                "(?, 'Tokyo Office', '1-1 Shibuya', 'Tokyo', 'JP', 'Asia/Tokyo', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 'office', 'whole_office', 1)",
                (PROP_LA, PROP_TYO),
            )
            conn.exec_driver_sql(
                "INSERT INTO parties (id, party_kind, display_name, created_at, updated_at, archived_at, revision) VALUES "
                "(?, 'individual', 'Jordan Multi-Role', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, 'individual', 'Former Tokyo Owner', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, 'organization', 'Roleless Org LLC', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', '2026-06-01T00:00:00Z', 1),"
                "(?, 'organization', 'Unused Vendor Co', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1)",
                (PARTY_MULTI, PARTY_OWNER_EXPIRED, PARTY_ROLELESS, PARTY_PROV_2),
            )
            conn.exec_driver_sql(
                "INSERT INTO party_contact_methods ("
                "id, party_id, method_kind, display_value, normalized_value, extension, label, "
                "status, created_at, updated_at, archived_at, is_primary) VALUES "
                "(?, ?, 'phone', '+1-503-555-0100', '+15035550100', '204', 'Work', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, ?, 'email', 'jordan@example.com', 'jordan@example.com', NULL, 'Main', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1)",
                (CONTACT_PHONE, PARTY_MULTI, CONTACT_EMAIL, PARTY_MULTI),
            )
            # Ownerships: PARTY_MULTI owns LA (current until 2026-12-30 on LA day 2026-12-29);
            # PARTY_OWNER_EXPIRED owned Tokyo until 2026-12-30 (EXPIRED on Tokyo day 2026-12-30!).
            conn.exec_driver_sql(
                "INSERT INTO property_ownerships ("
                "id, property_id, owner_kind, party_id, starts_on, ends_on, created_at) VALUES "
                "('40000000-0000-4000-8000-000000000001', ?, 'client_owner', ?, '2026-01-01', '2026-12-30', '2026-01-01T00:00:00Z'),"
                "('40000000-0000-4000-8000-000000000002', ?, 'client_owner', ?, '2026-01-01', '2026-12-30', '2026-01-01T00:00:00Z')",
                (PROP_LA, PARTY_MULTI, PROP_TYO, PARTY_OWNER_EXPIRED),
            )
            # Tenant profile for PARTY_MULTI: archived independently of active Party, has official ID!
            conn.exec_driver_sql(
                "INSERT INTO tenant_profiles ("
                "party_id, preferred_contact_method_id, do_not_contact, official_ids_json, "
                "revision, notes, created_at, updated_at, archived_at) VALUES "
                '(?, ?, 1, \'[{"kind":"ssn","value":"123-45-6789"}]\', 1, \'Tenant private note\', '
                "'2026-01-01T00:00:00Z', '2026-05-01T00:00:00Z', '2026-05-01T00:00:00Z')",
                (PARTY_MULTI, CONTACT_PHONE),
            )
            # Provider profiles: PARTY_MULTI (preferred, has official ID) & PARTY_PROV_2 (avoid, no ID).
            conn.exec_driver_sql(
                "INSERT INTO provider_profiles ("
                "party_id, selection_status, selection_reason, notes, created_at, updated_at, "
                "archived_at, revision, official_ids_json) VALUES "
                "(?, 'preferred', 'Great plumber', 'Provider private note', '2026-01-01T00:00:00Z', "
                '\'2026-01-01T00:00:00Z\', NULL, 1, \'[{"kind":"ein","value":"99-1234567"}]\'),'
                "(?, 'avoid', 'Missed appointments', NULL, '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z', NULL, 1, '[]')",
                (PARTY_MULTI, PARTY_PROV_2),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_categories ("
                "id, display_name, normalized_name, description, display_order, created_at, "
                "updated_at, archived_at, archive_reason, create_idempotency_key, "
                "create_request_fingerprint, revision) VALUES "
                "(?, 'Custom Solar', 'custom solar', 'Solar private desc', 101, '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z', NULL, NULL, 'k1', 'f1', 1),"
                "(?, 'Custom Pool', 'custom pool', 'Pool desc', 102, '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z', NULL, NULL, 'k2', 'f2', 1)",
                (CAT_PLUMB, CAT_ELEC),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_category_assignments ("
                "id, provider_party_id, category_id, created_at, updated_at, "
                "create_idempotency_key, create_request_fingerprint) VALUES "
                "('61000000-0000-4000-8000-000000000001', ?, ?, '2026-01-01T00:00:00Z', "
                "'2026-01-01T00:00:00Z', 'ak1', 'af1')",
                (PARTY_MULTI, CAT_PLUMB),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_services ("
                "id, party_id, display_name, normalized_name, created_at, updated_at) VALUES "
                "('62000000-0000-4000-8000-000000000001', ?, 'Pipe repair', 'pipe repair', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (PARTY_MULTI,),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_service_areas ("
                "id, party_id, display_name, normalized_name, country_code, created_at, updated_at) VALUES "
                "('63000000-0000-4000-8000-000000000001', ?, 'Metro Area', 'metro area', 'US', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
                "('63000000-0000-4000-8000-000000000002', ?, 'Local Only', 'local only', '', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (PARTY_MULTI, PARTY_MULTI),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_work_history ("
                "id, party_id, property_id, performed_on, summary, outcome_notes, created_at, updated_at) VALUES "
                "('64000000-0000-4000-8000-000000000001', ?, ?, '2026-08-15', 'Replaced valve', "
                "'Private outcome note', '2026-08-15T00:00:00Z', '2026-08-15T00:00:00Z')",
                (PARTY_MULTI, PROP_LA),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_references ("
                "id, party_id, reference_name, organization_name, relationship, email, phone, "
                "notes, created_at, updated_at) VALUES "
                "('65000000-0000-4000-8000-000000000001', ?, 'Sam Ref', 'Ref Org', 'Past client', "
                "'sam@ref.example', '503-555-0199', 'Ref private note', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (PARTY_MULTI,),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_reputation_links ("
                "id, party_id, source_kind, source_name, normalized_source_key, url, normalized_url, "
                "notes, last_checked_on, created_at, updated_at) VALUES "
                "('66000000-0000-4000-8000-000000000001', ?, 'google', NULL, 'google', "
                "'https://maps.google.com/example-plumber', 'https://maps.google.com/example-plumber', "
                "'Link private note', '2026-10-01', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (PARTY_MULTI,),
            )
            conn.exec_driver_sql(
                "INSERT INTO workspace_member_profiles ("
                "member_id, display_name, status_label, created_at, updated_at, archived_at) VALUES "
                "(?, 'Active Primary', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL),"
                "(?, 'Former Editor', 'former', '2025-01-01T00:00:00Z', '2026-02-01T00:00:00Z', '2026-02-01T00:00:00Z'),"
                "(?, 'Unreferenced Admin', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL)",
                (MEMBER_A, MEMBER_B, MEMBER_UNREF),
            )
    finally:
        engine.dispose()


def _parse_csv(zf: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(zf.read(name).decode("utf-8-sig"), newline="")))
    return [dict(zip(rows[0], r, strict=True)) for r in rows[1:]]


def _build_all_a8_readers():
    return {
        **build_portfolio_export_readers(),
        **build_parties_export_readers(),
        **build_tenants_export_readers(),
        **build_vendors_export_readers(),
        **build_operator_export_readers(),
    }


def test_people_category_multi_role_privacy_switches_and_no_official_id_leak(
    tmp_path: Path,
) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_people_db(biz_db)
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
        EncryptedSpoolConfig(spool_dir=spool_dir, workspace_id=WS_ID, master_key=b"\x88" * 32)
    )
    registry = ExportRegistry(ExportRegistryConfig(readers=_build_all_a8_readers()))
    executor = ExportPackageExecutor(
        registry, spool, PackageExecutorConfig(workspace_display_name="Cascade Rentals LLC")
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    try:
        # 1. Default People category (all optional switches OFF): excludes opt-in provider files,
        # includes roleless/archived parties, derives timezone-exact client owners, and NEVER leaks official IDs!
        plan = registry.plan_selection(registry.expand_category("people"))
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a8-people-default",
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
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.artifact_handle is not None
        raw_zip = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            names = set(zf.namelist())
            assert "people/provider_references.csv" not in names
            assert "people/provider_reputation_links.csv" not in names
            assert (
                "portfolio/properties.csv" not in names
            )  # work_history uses optional context only!

            # Zero official ID strings anywhere in the entire ZIP!
            for member_name in zf.namelist():
                raw_text = zf.read(member_name).decode("utf-8-sig")
                assert "123-45-6789" not in raw_text
                assert "99-1234567" not in raw_text

            # Parties includes roleless archived org + active multi-role person.
            parties = {r["party_id"]: r for r in _parse_csv(zf, "people/parties.csv")}
            assert set(parties.keys()) == {
                PARTY_MULTI,
                PARTY_OWNER_EXPIRED,
                PARTY_ROLELESS,
                PARTY_PROV_2,
            }
            assert parties[PARTY_ROLELESS]["status"] == "archived"

            # Owners includes PARTY_MULTI (LA 2026-12-29), excludes PARTY_OWNER_EXPIRED (Tokyo 2026-12-30)!
            owners = _parse_csv(zf, "people/owners.csv")
            assert [r["party_id"] for r in owners] == [PARTY_MULTI]

            # Tenants: independent archive state, identification_recorded=TRUE, notes blank!
            tenants = _parse_csv(zf, "people/tenants.csv")
            assert len(tenants) == 1
            assert tenants[0]["status"] == "archived"
            assert tenants[0]["do_not_contact"] == "TRUE"
            assert tenants[0]["identification_recorded"] == "TRUE"
            assert tenants[0]["notes"] == ""

            # Providers: identification_recorded TRUE vs FALSE, selection_reason & notes blank!
            provs = {r["party_id"]: r for r in _parse_csv(zf, "people/providers.csv")}
            assert provs[PARTY_MULTI]["identification_recorded"] == "TRUE"
            assert provs[PARTY_MULTI]["selection_reason"] == ""
            assert provs[PARTY_MULTI]["notes"] == ""
            assert provs[PARTY_PROV_2]["identification_recorded"] == "FALSE"

            # Contacts: phone leading '+' neutralized with apostrophe; extension & is_primary preserved!
            contacts = {r["contact_id"]: r for r in _parse_csv(zf, "people/party_contacts.csv")}
            assert contacts[CONTACT_PHONE]["display_value"] == "'+1-503-555-0100"
            assert contacts[CONTACT_PHONE]["extension"] == "204"
            assert contacts[CONTACT_PHONE]["is_primary"] == "TRUE"

            # Service areas: empty country_code exports as blank.
            areas = {r["area_id"]: r for r in _parse_csv(zf, "people/provider_service_areas.csv")}
            assert areas["63000000-0000-4000-8000-000000000001"]["country_code"] == "US"
            assert areas["63000000-0000-4000-8000-000000000002"]["country_code"] == ""

        # 2. Opt-in provider_references + provider_reputation_links (private notes OFF vs ON)
        # AND minimal dependency closure: pulls ONLY PARTY_MULTI provider & party (NOT PARTY_PROV_2 or ROLELESS)!
        plan_opt = registry.plan_selection(
            ["people/provider_references", "people/provider_reputation_links"],
            disclosures=DisclosureOptions(
                include_provider_references=True, include_private_notes=False
            ),
        )
        op_opt = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a8-opt-in-refs",
                plan=plan_opt,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 300,
        ).operation.operation_id
        w_opt = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 350),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert w_opt.execute_operation(op_opt).final_state == ExportJobState.COMPLETE
        rec_opt = store.get_operation(WS_ID, op_opt, now_ms=BASE_MS + 400)
        assert rec_opt is not None and rec_opt.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_opt, rec_opt.artifact_handle))), "r"
        ) as zf_opt:
            assert set(zf_opt.namelist()) == {
                "README.txt",
                "export_summary.csv",
                "people/parties.csv",
                "people/providers.csv",
                "people/provider_references.csv",
                "people/provider_reputation_links.csv",
            }
            # Minimal parent rows: ONLY PARTY_MULTI (never PARTY_PROV_2 or PARTY_ROLELESS)!
            assert [r["party_id"] for r in _parse_csv(zf_opt, "people/providers.csv")] == [
                PARTY_MULTI
            ]
            assert [r["party_id"] for r in _parse_csv(zf_opt, "people/parties.csv")] == [
                PARTY_MULTI
            ]
            # Required-only provider row blanks identification_recorded & notes!
            assert _parse_csv(zf_opt, "people/providers.csv")[0]["identification_recorded"] == ""
            # Opt-in files included, while their private † notes remain blank when private_notes=False!
            refs_csv = _parse_csv(zf_opt, "people/provider_references.csv")
            assert refs_csv[0]["reference_name"] == "Sam Ref"
            assert refs_csv[0]["notes"] == ""
            links_csv = _parse_csv(zf_opt, "people/provider_reputation_links.csv")
            assert links_csv[0]["url"] == "https://maps.google.com/example-plumber"
            assert links_csv[0]["notes"] == ""
    finally:
        store.close()


def test_people_readers_workspace_members_blocked_portfolio_and_keyset_pagination(
    tmp_path: Path,
) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_people_db(biz_db)
    readers = _build_all_a8_readers()
    ro = create_sqlite_engine(biz_db, read_only=True)
    try:
        with ro.connect() as conn:
            ctx = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(include_provider_references=False),
                read_blocked_modules=frozenset({"portfolio"}),
                max_batch_rows=1,
            )

            # 1. workspace_members NEVER dumps unreferenced members on SELECTED or empty required_keys!
            assert (
                list(
                    readers["people/workspace_members"].read_batches(
                        conn,
                        ctx,
                        DatasetReadScope("people/workspace_members", SelectionOrigin.SELECTED),
                    )
                )
                == []
            )
            members = [
                r
                for b in readers["people/workspace_members"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope(
                        "people/workspace_members",
                        SelectionOrigin.REQUIRED,
                        required_keys=frozenset({(MEMBER_B,), (MEMBER_A,)}),
                    ),
                )
                for r in b.rows
            ]
            assert [m["member_id"] for m in members] == [MEMBER_A, MEMBER_B]
            assert members[0]["status"] == "active"
            assert members[1]["status"] == "former"
            assert members[1]["archived_at_utc"] == "2026-02-01T00:00:00Z"

            # 2. provider_work_history skips properties join when portfolio is read-blocked!
            wh = [
                r
                for b in readers["people/provider_work_history"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope("people/provider_work_history", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert len(wh) == 1
            assert wh[0]["property_id"] == PROP_LA
            assert wh[0]["property_name"] is None

            # 3. Opt-in provider readers enforce include_provider_references defense-in-depth!
            with pytest.raises(PermissionError):
                list(
                    readers["people/provider_references"].read_batches(
                        conn,
                        ctx,
                        DatasetReadScope("people/provider_references", SelectionOrigin.SELECTED),
                    )
                )
            with pytest.raises(PermissionError):
                list(
                    readers["people/provider_reputation_links"].read_batches(
                        conn,
                        ctx,
                        DatasetReadScope(
                            "people/provider_reputation_links", SelectionOrigin.SELECTED
                        ),
                    )
                )

            # 4. Required-only providers & provider_categories minimize emitted fields!
            req_cats = [
                r
                for b in readers["people/provider_categories"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope(
                        "people/provider_categories",
                        SelectionOrigin.REQUIRED,
                        required_keys=frozenset({(CAT_ELEC,), (CAT_PLUMB,)}),
                    ),
                )
                for r in b.rows
            ]
            assert [c["category_id"] for c in req_cats] == [CAT_PLUMB, CAT_ELEC]
            assert all(c["description"] is None and c["display_order"] is None for c in req_cats)

            # 5. Keyset pagination with max_batch_rows=1 across contacts, owners, tenants & providers.
            contacts = [
                r["contact_id"]
                for b in readers["people/party_contacts"].read_batches(
                    conn, ctx, DatasetReadScope("people/party_contacts", SelectionOrigin.SELECTED)
                )
                for r in b.rows
            ]
            assert contacts == [CONTACT_PHONE, CONTACT_EMAIL]
            areas = [
                r["area_id"]
                for b in readers["people/provider_service_areas"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope("people/provider_service_areas", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert areas == [
                "63000000-0000-4000-8000-000000000001",
                "63000000-0000-4000-8000-000000000002",
            ]
    finally:
        ro.dispose()

    # 6. Secret URL in provider_reputation_links fails that dataset cleanly without leaking token,
    # while provider_references still succeeds in a PARTIAL ZIP!
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO provider_reputation_links ("
                "id, party_id, source_kind, source_name, normalized_source_key, url, normalized_url, "
                "notes, last_checked_on, created_at, updated_at) VALUES "
                "('66000000-0000-4000-8000-000000000002', ?, 'other', 'Private Portal', 'other:priv', "
                "'https://portal.example.com/view?token=SUPER_SECRET_TOKEN_XYZ', "
                "'https://portal.example.com/view?token=super_secret_token_xyz', "
                "NULL, NULL, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (PARTY_MULTI,),
            )
    finally:
        engine.dispose()

    priv = tmp_path / "priv2"
    priv.mkdir(mode=0o700)
    os.chmod(priv, 0o700)
    spool_dir = tmp_path / "spool2"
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
        EncryptedSpoolConfig(spool_dir=spool_dir, workspace_id=WS_ID, master_key=b"\x99" * 32)
    )
    registry = ExportRegistry(ExportRegistryConfig(readers=readers))
    executor = ExportPackageExecutor(
        registry, spool, PackageExecutorConfig(workspace_display_name="Cascade Rentals LLC")
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    try:
        plan = registry.plan_selection(
            ["people/provider_references", "people/provider_reputation_links"],
            disclosures=DisclosureOptions(include_provider_references=True),
        )
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a8-secret-url-partial",
                plan=plan,
                reserved_bytes=16_384,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 100),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        out = worker.execute_operation(op_id)
        assert out.final_state == ExportJobState.PARTIAL
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 200)
        assert op is not None and op.artifact_handle is not None
        raw_zip = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            assert "people/provider_reputation_links.csv" not in zf.namelist()
            assert "people/provider_references.csv" in zf.namelist()
            for name in zf.namelist():
                assert "SUPER_SECRET_TOKEN_XYZ" not in zf.read(name).decode("utf-8-sig")
    finally:
        store.close()
