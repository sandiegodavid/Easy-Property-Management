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
from app.modules.exports.application.store_ports import AdmitOperationRequest, ExportActor
from app.modules.exports.application.worker import (
    ExportWorkerConfig,
    ExportWorkerDeps,
    SupervisedExportWorker,
)
from app.modules.exports.domain.formatting import ExportSerializationError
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
PARTY_OWNER_MIXED = (
    "30000000-0000-4000-8000-000000000005"  # Expired Tokyo + scheduled LA owner + no-ID tenant!
)
PARTY_OWNER_CANCELLED = "30000000-0000-4000-8000-000000000006"  # Cancelled future ownership only!
CAT_PLUMB = "60000000-0000-4000-8000-000000000001"
CAT_ELEC = "60000000-0000-4000-8000-000000000002"
CONTACT_PHONE = "70000000-0000-4000-8000-000000000001"
CONTACT_EMAIL = "70000000-0000-4000-8000-000000000002"
CONTACT_MAIL_ARCHIVED = "70000000-0000-4000-8000-000000000003"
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
                "(?, 'organization', 'Unused Vendor Co', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, 'individual', 'Mixed Timezone Owner', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, 'individual', 'Cancelled Future Owner', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1)",
                (
                    PARTY_MULTI,
                    PARTY_OWNER_EXPIRED,
                    PARTY_ROLELESS,
                    PARTY_PROV_2,
                    PARTY_OWNER_MIXED,
                    PARTY_OWNER_CANCELLED,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO party_contact_methods ("
                "id, party_id, method_kind, display_value, normalized_value, extension, label, "
                "status, created_at, updated_at, archived_at, is_primary) VALUES "
                "(?, ?, 'phone', '+1-503-555-0100', '+15035550100', '204', 'Work', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, ?, 'email', 'jordan@example.com', 'jordan@example.com', NULL, 'Main', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, ?, 'mailing_address', '100 Main St\nSuite 4B\nPortland, OR', "
                "'100 main st suite 4b portland or', NULL, 'Old Mail', 'archived', "
                "'2026-01-01T00:00:00Z', '2026-04-01T00:00:00Z', '2026-04-01T00:00:00Z', 0)",
                (
                    CONTACT_PHONE,
                    PARTY_MULTI,
                    CONTACT_EMAIL,
                    PARTY_MULTI,
                    CONTACT_MAIL_ARCHIVED,
                    PARTY_MULTI,
                ),
            )
            # Ownerships:
            # - PARTY_MULTI owns LA (current until 2026-12-30 on LA day 2026-12-29);
            # - PARTY_OWNER_EXPIRED owned Tokyo until 2026-12-30 (EXPIRED on Tokyo day 2026-12-30);
            # - PARTY_OWNER_MIXED has expired Tokyo + scheduled future LA ownership (qualifies once!);
            # - PARTY_OWNER_CANCELLED has only a cancelled future ownership (ends_on == starts_on, excluded!).
            conn.exec_driver_sql(
                "INSERT INTO property_ownerships ("
                "id, property_id, owner_kind, party_id, starts_on, ends_on, created_at) VALUES "
                "('40000000-0000-4000-8000-000000000001', ?, 'client_owner', ?, '2026-01-01', '2026-12-30', '2026-01-01T00:00:00Z'),"
                "('40000000-0000-4000-8000-000000000002', ?, 'client_owner', ?, '2026-01-01', '2026-12-30', '2026-01-01T00:00:00Z'),"
                "('40000000-0000-4000-8000-000000000003', ?, 'client_owner', ?, '2025-01-01', '2026-12-30', '2025-01-01T00:00:00Z'),"
                "('40000000-0000-4000-8000-000000000004', ?, 'client_owner', ?, '2027-02-01', NULL, '2026-12-01T00:00:00Z'),"
                "('40000000-0000-4000-8000-000000000005', ?, 'client_owner', ?, '2027-03-01', '2027-03-01', '2026-12-01T00:00:00Z')",
                (
                    PROP_LA,
                    PARTY_MULTI,
                    PROP_TYO,
                    PARTY_OWNER_EXPIRED,
                    PROP_TYO,
                    PARTY_OWNER_MIXED,
                    PROP_LA,
                    PARTY_OWNER_MIXED,
                    PROP_LA,
                    PARTY_OWNER_CANCELLED,
                ),
            )
            # Tenant profiles: PARTY_MULTI (archived, has official ID) & PARTY_OWNER_MIXED (active, no ID).
            conn.exec_driver_sql(
                "INSERT INTO tenant_profiles ("
                "party_id, preferred_contact_method_id, do_not_contact, official_ids_json, "
                "revision, notes, created_at, updated_at, archived_at) VALUES "
                '(?, ?, 1, \'[{"kind":"ssn","value":"123-45-6789"}]\', 1, \'Tenant private note\', '
                "'2026-01-01T00:00:00Z', '2026-05-01T00:00:00Z', '2026-05-01T00:00:00Z'),"
                "(?, NULL, 0, '[]', 1, NULL, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL)",
                (PARTY_MULTI, CONTACT_PHONE, PARTY_OWNER_MIXED),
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

            # Parties includes roleless archived org + active multi-role & mixed-owner persons.
            parties = {r["party_id"]: r for r in _parse_csv(zf, "people/parties.csv")}
            assert set(parties.keys()) == {
                PARTY_MULTI,
                PARTY_OWNER_EXPIRED,
                PARTY_ROLELESS,
                PARTY_PROV_2,
                PARTY_OWNER_MIXED,
                PARTY_OWNER_CANCELLED,
            }
            assert parties[PARTY_ROLELESS]["status"] == "archived"

            # Owners includes PARTY_MULTI (LA 2026-12-29) & PARTY_OWNER_MIXED (expired Tokyo + scheduled LA),
            # excludes PARTY_OWNER_EXPIRED (Tokyo 2026-12-30) & PARTY_OWNER_CANCELLED (ends_on == starts_on)!
            owners = _parse_csv(zf, "people/owners.csv")
            assert [r["party_id"] for r in owners] == [PARTY_MULTI, PARTY_OWNER_MIXED]

            # Tenants: independent archive state, identification_recorded TRUE vs FALSE, notes blank!
            tenants = {r["party_id"]: r for r in _parse_csv(zf, "people/tenants.csv")}
            assert len(tenants) == 2
            assert tenants[PARTY_MULTI]["status"] == "archived"
            assert tenants[PARTY_MULTI]["do_not_contact"] == "TRUE"
            assert tenants[PARTY_MULTI]["identification_recorded"] == "TRUE"
            assert tenants[PARTY_MULTI]["notes"] == ""
            assert tenants[PARTY_OWNER_MIXED]["status"] == "active"
            assert tenants[PARTY_OWNER_MIXED]["identification_recorded"] == "FALSE"

            # Providers: identification_recorded TRUE vs FALSE, selection_reason & notes blank!
            provs = {r["party_id"]: r for r in _parse_csv(zf, "people/providers.csv")}
            assert provs[PARTY_MULTI]["identification_recorded"] == "TRUE"
            assert provs[PARTY_MULTI]["selection_reason"] == ""
            assert provs[PARTY_MULTI]["notes"] == ""
            assert provs[PARTY_PROV_2]["identification_recorded"] == "FALSE"

            # Category assignments & services CSVs exported accurately.
            assignments = _parse_csv(zf, "people/provider_category_assignments.csv")
            assert len(assignments) == 1
            assert assignments[0]["provider_party_id"] == PARTY_MULTI
            assert assignments[0]["category_id"] == CAT_PLUMB
            assert assignments[0]["category_name"] == "Custom Solar"
            services = _parse_csv(zf, "people/provider_services.csv")
            assert len(services) == 1
            assert services[0]["display_name"] == "Pipe repair"

            # Work history unblocked: resolves property_name == "LA House" with 0 warnings!
            work_history = _parse_csv(zf, "people/provider_work_history.csv")
            assert len(work_history) == 1
            assert work_history[0]["property_id"] == PROP_LA
            assert work_history[0]["property_name"] == "LA House"
            assert work_history[0]["outcome_notes"] == ""
            summary_rows = {r["dataset"]: r for r in _parse_csv(zf, "export_summary.csv")}
            assert summary_rows["people/provider_work_history"]["warning_count"] == "0"

            # Contacts: phone leading '+' neutralized, multiline mailing_address & archived contact preserved!
            contacts = {r["contact_id"]: r for r in _parse_csv(zf, "people/party_contacts.csv")}
            assert contacts[CONTACT_PHONE]["display_value"] == "'+1-503-555-0100"
            assert contacts[CONTACT_PHONE]["extension"] == "204"
            assert contacts[CONTACT_PHONE]["is_primary"] == "TRUE"
            assert contacts[CONTACT_MAIL_ARCHIVED]["method_kind"] == "mailing_address"
            assert contacts[CONTACT_MAIL_ARCHIVED]["display_value"] == (
                "100 Main St\nSuite 4B\nPortland, OR"
            )
            assert contacts[CONTACT_MAIL_ARCHIVED]["status"] == "archived"
            assert contacts[CONTACT_MAIL_ARCHIVED]["archived_at_utc"] == "2026-04-01T00:00:00Z"
            assert contacts[CONTACT_MAIL_ARCHIVED]["is_primary"] == "FALSE"

            # Service areas: empty country_code exports as blank.
            areas = {r["area_id"]: r for r in _parse_csv(zf, "people/provider_service_areas.csv")}
            assert areas["63000000-0000-4000-8000-000000000001"]["country_code"] == "US"
            assert areas["63000000-0000-4000-8000-000000000002"]["country_code"] == ""
        store.delete_artifact(
            WS_ID,
            op_id,
            actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=MEMBER_A),
            now_ms=BASE_MS + 250,
            release_reservation=True,
        )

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
        store.delete_artifact(
            WS_ID,
            op_opt,
            actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=MEMBER_A),
            now_ms=BASE_MS + 450,
            release_reservation=True,
        )

        # 3. include_private_notes=True + include_provider_references=True exposes all People † fields!
        plan_priv = registry.plan_selection(
            [
                *registry.expand_category("people"),
                "people/provider_references",
                "people/provider_reputation_links",
            ],
            disclosures=DisclosureOptions(
                include_private_notes=True, include_provider_references=True
            ),
        )
        op_priv = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a8-private-notes-on",
                plan=plan_priv,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 500,
        ).operation.operation_id
        w_priv = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 550),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert w_priv.execute_operation(op_priv).final_state == ExportJobState.COMPLETE
        rec_priv = store.get_operation(WS_ID, op_priv, now_ms=BASE_MS + 600)
        assert rec_priv is not None and rec_priv.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_priv, rec_priv.artifact_handle))), "r"
        ) as zf_priv:
            t_priv = {r["party_id"]: r for r in _parse_csv(zf_priv, "people/tenants.csv")}
            assert t_priv[PARTY_MULTI]["notes"] == "Tenant private note"
            p_priv = {r["party_id"]: r for r in _parse_csv(zf_priv, "people/providers.csv")}
            assert p_priv[PARTY_MULTI]["selection_reason"] == "Great plumber"
            assert p_priv[PARTY_MULTI]["notes"] == "Provider private note"
            c_priv = {
                r["category_id"]: r for r in _parse_csv(zf_priv, "people/provider_categories.csv")
            }
            assert c_priv[CAT_PLUMB]["description"] == "Solar private desc"
            wh_priv = _parse_csv(zf_priv, "people/provider_work_history.csv")
            assert wh_priv[0]["outcome_notes"] == "Private outcome note"
            ref_priv = _parse_csv(zf_priv, "people/provider_references.csv")
            assert ref_priv[0]["notes"] == "Ref private note"
            lnk_priv = _parse_csv(zf_priv, "people/provider_reputation_links.csv")
            assert lnk_priv[0]["notes"] == "Link private note"
        store.delete_artifact(
            WS_ID,
            op_priv,
            actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=MEMBER_A),
            now_ms=BASE_MS + 650,
            release_reservation=True,
        )

        # 4. Leaf-only selection of people/provider_category_assignments proves minimal
        # multi-parent required-only closure across providers, provider_categories & parties!
        plan_leaf = registry.plan_selection(["people/provider_category_assignments"])
        op_leaf = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a8-leaf-assignments",
                plan=plan_leaf,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 700,
        ).operation.operation_id
        w_leaf = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 750),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert w_leaf.execute_operation(op_leaf).final_state == ExportJobState.COMPLETE
        rec_leaf = store.get_operation(WS_ID, op_leaf, now_ms=BASE_MS + 800)
        assert rec_leaf is not None and rec_leaf.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_leaf, rec_leaf.artifact_handle))), "r"
        ) as zf_leaf:
            assert set(zf_leaf.namelist()) == {
                "README.txt",
                "export_summary.csv",
                "people/parties.csv",
                "people/providers.csv",
                "people/provider_categories.csv",
                "people/provider_category_assignments.csv",
            }
            assert [r["party_id"] for r in _parse_csv(zf_leaf, "people/parties.csv")] == [
                PARTY_MULTI
            ]
            assert [r["party_id"] for r in _parse_csv(zf_leaf, "people/providers.csv")] == [
                PARTY_MULTI
            ]
            leaf_cats = _parse_csv(zf_leaf, "people/provider_categories.csv")
            assert [r["category_id"] for r in leaf_cats] == [CAT_PLUMB]
            assert leaf_cats[0]["description"] == ""
            assert leaf_cats[0]["display_order"] == ""
        store.delete_artifact(
            WS_ID,
            op_leaf,
            actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=MEMBER_A),
            now_ms=BASE_MS + 850,
            release_reservation=True,
        )

        # 5. Blocked-portfolio provider_work_history end-to-end: blanks property_name and propagates
        # warning_count > 0 + optional_enrichment_unavailable to export_summary.csv & README.txt!
        blocked_executor = ExportPackageExecutor(
            registry,
            spool,
            PackageExecutorConfig(
                workspace_display_name="Cascade Rentals LLC",
                read_blocked_modules=frozenset({"portfolio"}),
            ),
        )
        plan_wh = registry.plan_selection(["people/provider_work_history"])
        op_wh = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a8-wh-blocked-portfolio",
                plan=plan_wh,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 900,
        ).operation.operation_id
        w_wh = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 950),
            ExportWorkerDeps(
                store=store, snapshot_port=snap_port, capacity=cap, executor=blocked_executor
            ),
        )
        assert w_wh.execute_operation(op_wh).final_state == ExportJobState.COMPLETE
        rec_wh = store.get_operation(WS_ID, op_wh, now_ms=BASE_MS + 1000)
        assert rec_wh is not None and rec_wh.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_wh, rec_wh.artifact_handle))), "r"
        ) as zf_wh:
            wh_rows = _parse_csv(zf_wh, "people/provider_work_history.csv")
            assert len(wh_rows) == 1
            assert wh_rows[0]["property_id"] == PROP_LA
            assert wh_rows[0]["property_name"] == ""
            wh_summary = {r["dataset"]: r for r in _parse_csv(zf_wh, "export_summary.csv")}
            assert wh_summary["people/provider_work_history"]["warning_count"] == "1"
            assert "optional_enrichment_unavailable" in zf_wh.read("README.txt").decode("utf-8")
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

            # 2. provider_work_history skips properties join when portfolio is read-blocked
            # and emits optional_enrichment_unavailable warning!
            wh_batches = list(
                readers["people/provider_work_history"].read_batches(
                    conn,
                    ctx,
                    DatasetReadScope("people/provider_work_history", SelectionOrigin.SELECTED),
                )
            )
            wh = [r for b in wh_batches for r in b.rows]
            assert len(wh) == 1
            assert wh[0]["property_id"] == PROP_LA
            assert wh[0]["property_name"] is None
            assert [w for b in wh_batches for w in b.warnings] == [
                "optional_enrichment_unavailable"
            ]

            # 3. Opt-in provider readers raise ExportSerializationError("disclosure_required")!
            with pytest.raises(ExportSerializationError) as ref_exc:
                list(
                    readers["people/provider_references"].read_batches(
                        conn,
                        ctx,
                        DatasetReadScope("people/provider_references", SelectionOrigin.SELECTED),
                    )
                )
            assert ref_exc.value.code == "disclosure_required"
            with pytest.raises(ExportSerializationError) as link_exc:
                list(
                    readers["people/provider_reputation_links"].read_batches(
                        conn,
                        ctx,
                        DatasetReadScope(
                            "people/provider_reputation_links", SelectionOrigin.SELECTED
                        ),
                    )
                )
            assert link_exc.value.code == "disclosure_required"

            # 3b. Cross-module read_blocked_modules enforcement fails closed before SQL!
            parties_blocked_ctx = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(include_provider_references=True),
                read_blocked_modules=frozenset({"parties"}),
                max_batch_rows=1,
            )
            for ds_key in (
                "people/parties",
                "people/party_contacts",
                "people/owners",
                "people/tenants",
                "people/providers",
            ):
                with pytest.raises(ExportSerializationError) as blk_exc:
                    list(
                        readers[ds_key].read_batches(
                            conn,
                            parties_blocked_ctx,
                            DatasetReadScope(ds_key, SelectionOrigin.SELECTED),
                        )
                    )
                assert blk_exc.value.code == "source_module_read_blocked"

            # OwnersExportReader also blocks when portfolio is read-blocked.
            with pytest.raises(ExportSerializationError) as own_blk_exc:
                list(
                    readers["people/owners"].read_batches(
                        conn, ctx, DatasetReadScope("people/owners", SelectionOrigin.SELECTED)
                    )
                )
            assert own_blk_exc.value.code == "source_module_read_blocked"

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
            unblocked_ctx = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(include_provider_references=False),
                read_blocked_modules=frozenset(),
                max_batch_rows=1,
            )
            owners_paged = [
                r["party_id"]
                for b in readers["people/owners"].read_batches(
                    conn,
                    unblocked_ctx,
                    DatasetReadScope("people/owners", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert owners_paged == [PARTY_MULTI, PARTY_OWNER_MIXED]
            contacts = [
                r["contact_id"]
                for b in readers["people/party_contacts"].read_batches(
                    conn, ctx, DatasetReadScope("people/party_contacts", SelectionOrigin.SELECTED)
                )
                for r in b.rows
            ]
            assert contacts == [CONTACT_PHONE, CONTACT_EMAIL, CONTACT_MAIL_ARCHIVED]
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
