"""Slice A14 — Release A Qualification Gate: core matrix, privacy, concurrency, scale & spreadsheets."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
import io
from pathlib import Path
import sqlite3
import threading
import time
from uuid import uuid4
import zipfile
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pytest

from app.modules.exports.api.router import EXPORTS_ROUTE_PREFIX, build_exports_router
from app.modules.exports.application.service import AdmitExportInput, ExportRequestCredentials
from app.modules.exports.domain.contract_v1 import DATASETS_V1
from app.modules.exports.domain.lifecycle import ArtifactState, ExportJobState
from app.modules.exports.domain.models import DisclosureOptions, Milestone
from app.modules.exports.infrastructure.host_capacity import (
    FileHostCapacityManager,
    HostCapacityConfig,
)
from app.modules.exports.infrastructure.runtime_factory import (
    ExportsRuntimeConfig,
    LazyWorkspaceExportsRuntime,
    build_release_a_registry,
)
from app.modules.exports.application.worker_ports import ExportCapacityExhaustedError
from app.platform.product_migrations import initialize_latest_schema
from app.platform.sqlite_engine import create_sqlite_engine

WS_ID = "11111111-1111-4111-8111-111111111111"
DEFAULT_CORE_KEYS = tuple(
    d.key
    for d in DATASETS_V1
    if d.milestone == Milestone.A and d.selectable and d.required_disclosure is None
)


class _HealthyRuntimeStub:
    ready = True
    can_write = True
    degraded_modules: dict = {}


def _create_empty_workspace_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    initialize_latest_schema(db_path)
    raw = sqlite3.connect(db_path)
    try:
        raw.execute("PRAGMA journal_mode=WAL")
        raw.execute(
            "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
            "VALUES (1, ?, 1, '2025-01-01T00:00:00Z')",
            (WS_ID,),
        )
        raw.commit()
    finally:
        raw.close()


def _seed_scaled_portfolio(
    db_path: Path,
    *,
    unit_count: int,
    include_special_fixtures: bool = False,
) -> dict[str, int]:
    """Seed a deterministic N-unit portfolio across Portfolio, People, Leases & Money."""
    _create_empty_workspace_db(db_path)
    engine = create_sqlite_engine(db_path)
    prop_count = max(1, (unit_count + 4) // 5)
    try:
        with engine.begin() as conn:
            # Multi-role Party (Owner + Tenant + Provider) for happy-path & privacy verification.
            multi_party_id = "30000000-0000-4000-8000-000000000001"
            conn.exec_driver_sql(
                "INSERT INTO parties ("
                "id, party_kind, display_name, created_at, updated_at, revision"
                ") VALUES (?, 'individual', ?, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1)",
                (
                    multi_party_id,
                    '=SUM(A1:A2) "Café" — 東京' if include_special_fixtures else "Alex Multi-Role",
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO party_contact_methods ("
                "id, party_id, method_kind, display_value, normalized_value, label, status, "
                "is_primary, created_at, updated_at"
                ") VALUES (?, ?, 'email', 'alex@example.test', 'alex@example.test', 'Work', "
                "'active', 1, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
                ("31000000-0000-4000-8000-000000000001", multi_party_id),
            )
            conn.exec_driver_sql(
                "INSERT INTO tenant_profiles ("
                "party_id, do_not_contact, notes, official_ids_json, revision, created_at, updated_at"
                ") VALUES (?, 0, 'PRIVATE-NOTE-CANARY-TENANT', '[]', 1, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
                (multi_party_id,),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_profiles ("
                "party_id, selection_status, notes, revision, official_ids_json, created_at, updated_at"
                ") VALUES (?, 'preferred', 'PRIVATE-NOTE-CANARY-PROVIDER', 1, '[]', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
                (multi_party_id,),
            )
            conn.exec_driver_sql(
                "INSERT INTO provider_references ("
                "id, party_id, reference_name, phone, notes, created_at, updated_at"
                ") VALUES (?, ?, 'Ref Canary', '555-0199', 'PROVIDER-REF-CANARY', "
                "'2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
                ("32000000-0000-4000-8000-000000000001", multi_party_id),
            )
            conn.exec_driver_sql(
                "INSERT INTO expense_categories ("
                "id, display_name, normalized_name, display_order, created_at, updated_at, revision"
                ") VALUES ('60000000-0000-4000-8000-000000000001', 'Maintenance', 'maintenance', 101, "
                "'2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1)"
            )

            prop_ids: list[str] = []
            for p_idx in range(prop_count):
                pid = f"10000000-0000-4000-8000-{p_idx + 1:012d}"
                prop_ids.append(pid)
                is_archived = p_idx == prop_count - 1 and prop_count > 1
                name = (
                    f'+Line1\nLine2 "Quote" Prop {p_idx + 1}'
                    if (include_special_fixtures and p_idx == 0)
                    else f"Building {p_idx + 1}"
                )
                postal = "02138" if (include_special_fixtures and p_idx == 0) else "97201"
                tz = (
                    "America/New_York"
                    if (include_special_fixtures and p_idx == 0)
                    else "America/Los_Angeles"
                )
                created_at = (
                    "2026-03-08T07:30:00Z"  # Right after US spring-forward DST jump!
                    if (include_special_fixtures and p_idx == 0)
                    else "2025-01-01T00:00:00Z"
                )
                conn.exec_driver_sql(
                    "INSERT INTO properties ("
                    "id, display_name, address_line_1, city, region, postal_code, "
                    "country_code, time_zone, status, notes, created_at, updated_at, archived_at, "
                    "property_type, inventory_layout, property_revision"
                    ") VALUES (?, ?, ?, 'Boston', 'MA', ?, 'US', ?, ?, 'PRIVATE-NOTE-CANARY-PROP', "
                    "?, ?, ?, 'office', 'office_suites', 1)",
                    (
                        pid,
                        name,
                        f"{100 + p_idx} Main St",
                        postal,
                        tz,
                        "archived" if is_archived else "active",
                        created_at,
                        "2026-11-01T05:30:00Z"
                        if (include_special_fixtures and p_idx == 0)
                        else created_at,
                        "2026-03-08T07:30:00Z"
                        if (include_special_fixtures and is_archived)
                        else ("2025-12-01T00:00:00Z" if is_archived else None),
                    ),
                )
                conn.exec_driver_sql(
                    "INSERT INTO property_ownerships ("
                    "id, property_id, owner_kind, party_id, starts_on, ends_on, "
                    "share_basis_points, created_at"
                    ") VALUES (?, ?, 'client_owner', ?, '2025-01-01', '2027-01-01', "
                    "10000, '2025-01-01T00:00:00Z')",
                    (f"11000000-0000-4000-8000-{p_idx + 1:012d}", pid, multi_party_id),
                )

            for u_idx in range(unit_count):
                sid = f"20000000-0000-4000-8000-{u_idx + 1:012d}"
                pid = prop_ids[u_idx % prop_count]
                lid = f"50000000-0000-4000-8000-{u_idx + 1:012d}"
                tid = f"51000000-0000-4000-8000-{u_idx + 1:012d}"
                exp_id = f"80000000-0000-4000-8000-{u_idx + 1:012d}"
                rec_id = f"81000000-0000-4000-8000-{u_idx + 1:012d}"
                alloc_id = f"82000000-0000-4000-8000-{u_idx + 1:012d}"
                conn.exec_driver_sql(
                    "INSERT INTO spaces ("
                    "id, property_id, display_name, normalized_name, space_kind, status, "
                    "status_revision, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, 'office_suite', 'active', 1, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
                    (sid, pid, f"Unit {u_idx + 1}", f"unit {u_idx + 1}"),
                )
                conn.exec_driver_sql(
                    "INSERT INTO leases ("
                    "id, lease_revision, space_id, lease_kind, status, contract_starts_on, "
                    "contract_ends_on, occupancy_starts_on, executed_on, created_at, updated_at"
                    ") VALUES (?, 1, ?, 'residential', 'executed', '2026-01-01', '2027-01-01', "
                    "'2026-01-01', '2025-12-15', '2025-12-15T00:00:00Z', '2025-12-15T00:00:00Z')",
                    (lid, sid),
                )
                conn.exec_driver_sql(
                    "INSERT INTO lease_term_versions ("
                    "id, lease_id, effective_on, ends_on, base_rent_minor, currency_code, "
                    "payment_frequency, payment_due_day, agreed_security_deposit_minor, created_at"
                    ") VALUES (?, ?, '2026-01-01', '2027-01-01', 150000, 'USD', 'monthly', 1, 150000, "
                    "'2025-12-15T00:00:00Z')",
                    (tid, lid),
                )
                conn.exec_driver_sql(
                    "INSERT INTO lease_participants ("
                    "id, lease_id, tenant_party_id, participant_role, starts_on, ends_on, "
                    "notes, created_at, updated_at"
                    ") VALUES (?, ?, ?, 'primary_tenant', '2026-01-01', '2027-01-01', "
                    "'PRIVATE-NOTE-CANARY-LP', '2025-12-15T00:00:00Z', '2025-12-15T00:00:00Z')",
                    (f"52000000-0000-4000-8000-{u_idx + 1:012d}", lid, multi_party_id),
                )
                conn.exec_driver_sql(
                    "INSERT INTO rent_expectations ("
                    "id, lease_id, lease_term_id, period_starts_on, period_ends_on, due_on, "
                    "expected_amount_minor, currency_code, payment_frequency, schedule_anchor_on, "
                    "is_prorated, created_at"
                    ") VALUES (?, ?, ?, '2026-01-01', '2026-01-31', '2026-01-01', 150000, 'USD', "
                    "'monthly', '2026-01-01', 0, '2025-12-15T00:00:00Z')",
                    (exp_id, lid, tid),
                )
                conn.exec_driver_sql(
                    "INSERT INTO rent_receipts ("
                    "id, lease_id, idempotency_key, received_on, amount_minor, currency_code, "
                    "payment_method_kind, masked_reference, notes, created_at"
                    ") VALUES (?, ?, ?, '2026-01-03', 150000, 'USD', 'check', 'CHK-0001', "
                    "'PRIVATE-NOTE-CANARY-RECEIPT', '2026-01-03T12:00:00Z')",
                    (rec_id, lid, f"83000000-0000-4000-8000-{u_idx + 1:012d}"),
                )
                conn.exec_driver_sql(
                    "INSERT INTO rent_receipt_allocations ("
                    "id, receipt_id, expectation_id, amount_minor, applied_on, created_at"
                    ") VALUES (?, ?, ?, 150000, '2026-01-03', '2026-01-03T12:00:00Z')",
                    (alloc_id, rec_id, exp_id),
                )
            # Also seed an expense (negative money_out in consolidated Money) & a future scheduled check.
            conn.exec_driver_sql(
                "INSERT INTO expenses ("
                "id, idempotency_key, request_fingerprint, property_id, category_id, "
                "provider_party_id, payee_name, paid_by_kind, paid_on, amount_minor, currency_code, "
                "description, notes, created_at, updated_at"
                ") VALUES ("
                "'87000000-0000-4000-8000-000000000001', '87000000-0000-4000-8000-000000000101', "
                "?, ?, '60000000-0000-4000-8000-000000000001', ?, 'Alex Multi-Role', 'local_operator', '2026-01-10', "
                "5000, 'USD', '@cmd repair', 'PRIVATE-NOTE-CANARY-EXPENSE', "
                "'2026-01-10T10:00:00Z', '2026-01-10T10:00:00Z')",
                ("a" * 64, prop_ids[0], multi_party_id),
            )
            conn.exec_driver_sql(
                "INSERT INTO rent_expectations ("
                "id, lease_id, lease_term_id, period_starts_on, period_ends_on, due_on, "
                "expected_amount_minor, currency_code, payment_frequency, schedule_anchor_on, "
                "is_prorated, created_at"
                ") VALUES ("
                "'80000000-0000-4000-8000-000000009999', '50000000-0000-4000-8000-000000000001', "
                "'51000000-0000-4000-8000-000000000001', '2027-02-01', '2027-02-28', '2027-02-01', "
                "150000, 'USD', 'monthly', '2026-01-01', 0, '2025-12-15T00:00:00Z')"
            )
            conn.exec_driver_sql(
                "INSERT INTO prepaid_checks ("
                "id, expectation_id, lease_id, payer_party_id, received_on, check_dated_on, "
                "amount_minor, currency_code, masked_reference, status, created_at, updated_at"
                ") VALUES ("
                "'88000000-0000-4000-8000-000000000001', '80000000-0000-4000-8000-000000009999', "
                "'50000000-0000-4000-8000-000000000001', ?, '2026-01-15', '2027-02-01', "
                "150000, 'USD', '0042', 'scheduled', '2026-01-15T10:00:00Z', '2026-01-15T10:00:00Z')",
                (multi_party_id,),
            )
    finally:
        engine.dispose()
    return {"properties": prop_count, "units": unit_count}


def _run_standalone_export(
    rt: LazyWorkspaceExportsRuntime,
    *,
    datasets: list[str],
    disclosures: DisclosureOptions | None = None,
    sensitive_acknowledged: bool = False,
    request_key: str | None = None,
) -> tuple[object, bytes]:
    svc = rt.get_service()
    op = svc.admit_export(
        AdmitExportInput(
            raw_request_key=request_key or f"a14-{uuid4().hex}",
            selected_datasets=datasets,
            disclosures=disclosures or DisclosureOptions(),
            sensitive_acknowledged=sensitive_acknowledged,
        ),
        ExportRequestCredentials(local_confirmed=True),
    )
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        detail = svc.get_operation(op.operation_id, ExportRequestCredentials())
        if detail.operation.lifecycle_state in {
            ExportJobState.COMPLETE,
            ExportJobState.PARTIAL,
            ExportJobState.FAILED,
            ExportJobState.CANCELED,
            ExportJobState.INTERRUPTED,
        }:
            break
        time.sleep(0.02)
    else:
        raise AssertionError("Export did not finish within deadline")
    if detail.operation.artifact_state == ArtifactState.AVAILABLE:
        stream = svc.prepare_download(
            op.operation_id, ExportRequestCredentials(local_confirmed=True)
        )
        return detail, b"".join(stream.chunks)
    return detail, b""


def _parse_csv_entry(zf: zipfile.ZipFile, entry: str) -> tuple[list[str], list[dict[str, str]]]:
    raw = zf.read(entry)
    assert raw.startswith(b"\xef\xbb\xbf"), f"{entry} missing UTF-8 BOM"
    text_body = raw.decode("utf-8-sig")
    # Every row line terminator must be CRLF (except embedded newlines inside quoted fields).
    assert "\r\n" in text_body
    rows = list(csv.reader(io.StringIO(text_body, newline="")))
    headers = rows[0]
    records = [dict(zip(headers, row, strict=True)) for row in rows[1:]]
    return headers, records


def test_release_a_empty_single_custom_all_core_and_invalid_matrix(tmp_path: Path) -> None:
    """Section 9 Happy Paths + Invalid Combinations + Minimal Dependency Expansion."""
    # 1. Empty workspace -> header-only CSVs with row_count=0.
    empty_db = tmp_path / "empty" / "property-management.sqlite"
    _create_empty_workspace_db(empty_db)
    rt_empty = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=empty_db,
            exports_root=tmp_path / "empty" / ".csv-exports",
            runtime=_HealthyRuntimeStub(),
            workspace_display_name_reader=lambda: "Empty Portfolio",
        )
    )
    try:
        detail, zip_bytes = _run_standalone_export(rt_empty, datasets=list(DEFAULT_CORE_KEYS))
        assert detail.operation.lifecycle_state == ExportJobState.COMPLETE
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            headers, rows = _parse_csv_entry(zf, "portfolio/properties.csv")
            assert "property_id" in headers
            assert rows == []
            _, money_empty = _parse_csv_entry(zf, "money/financial_activity.csv")
            assert money_empty == []
            _, leases_empty = _parse_csv_entry(zf, "leases/leases.csv")
            assert leases_empty == []
    finally:
        rt_empty.shutdown()

    # 2. Seeded multi-role + archived + scheduled workspace -> custom selection minimal closure & invalid checks.
    biz_db = tmp_path / "seeded" / "property-management.sqlite"
    _seed_scaled_portfolio(biz_db, unit_count=10, include_special_fixtures=True)
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=biz_db,
            exports_root=tmp_path / "seeded" / ".csv-exports",
            runtime=_HealthyRuntimeStub(),
            workspace_display_name_reader=lambda: "Qualification Portfolio",
        )
    )
    try:
        # 2a. Single-type selection: ["portfolio/properties"] -> strictly properties + README + summary,
        # deterministic ordering & exact SQLite row-count reconciliation.
        single_detail, single_zip = _run_standalone_export(rt, datasets=["portfolio/properties"])
        assert single_detail.operation.lifecycle_state == ExportJobState.COMPLETE
        with zipfile.ZipFile(io.BytesIO(single_zip)) as zf:
            assert set(zf.namelist()) == {
                "README.txt",
                "export_summary.csv",
                "portfolio/properties.csv",
            }
            _, single_props = _parse_csv_entry(zf, "portfolio/properties.csv")
        with sqlite3.connect(biz_db) as raw_conn:
            expected_prop_ids = [
                str(r[0]) for r in raw_conn.execute("SELECT id FROM properties ORDER BY id ASC")
            ]
        assert len(single_props) == len(expected_prop_ids)
        assert sorted(r["property_id"] for r in single_props) == expected_prop_ids

        # 2b. Custom selection: leases/leases + money/financial_activity -> minimal parent expansion only,
        # NO unrequested people/parties or private notes!
        detail, zip_bytes = _run_standalone_export(
            rt, datasets=["leases/leases", "money/financial_activity"]
        )
        assert detail.operation.lifecycle_state == ExportJobState.COMPLETE
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = set(zf.namelist())
            assert "leases/leases.csv" in names
            assert "money/financial_activity.csv" in names
            assert "portfolio/properties.csv" in names
            assert "portfolio/spaces.csv" in names
            assert "people/parties.csv" not in names
            assert "people/provider_references.csv" not in names

            # Check raw ZIP entries for zero restricted canary leakage when disclosures are off.
            for entry_name in names:
                raw_text = zf.read(entry_name).decode("utf-8", errors="replace")
                assert "PRIVATE-NOTE-CANARY" not in raw_text
                assert "PROVIDER-REF-CANARY" not in raw_text

            # Verify scheduled prepaid check & negative expense appear in Money.
            _, money_rows = _parse_csv_entry(zf, "money/financial_activity.csv")
            activity_types = {r["activity_type"] for r in money_rows}
            assert "scheduled_check" in activity_types
            assert "expense_paid" in activity_types
            expense_rows = [r for r in money_rows if r["activity_type"] == "expense_paid"]
            assert expense_rows[0]["net_movement"] == "-50.00"
            assert expense_rows[0]["money_out"] == "50.00"
            # Formula-triggering description is withheld when include_private_notes=False (or neutralized if shown).
            assert expense_rows[0]["description"] in {"", "'@cmd repair"}

        # Verify operational store & recent exports API expose zero financial totals or canary PII.
        from fastapi import FastAPI

        api_app = FastAPI()
        api_app.include_router(build_exports_router(rt.get_service, mode="standalone"))
        with TestClient(api_app) as client:
            # Invalid combinations: empty, unknown, duplicate, Milestone B unavailable, inapplicable disclosure, stale format.
            assert (
                client.post(f"{EXPORTS_ROUTE_PREFIX}/preview", json={"datasets": []}).status_code
                == 422
            )
            assert (
                client.post(
                    f"{EXPORTS_ROUTE_PREFIX}/preview",
                    json={"datasets": ["unknown/dataset"]},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    f"{EXPORTS_ROUTE_PREFIX}/preview",
                    json={"datasets": ["portfolio/properties", "portfolio/properties"]},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    f"{EXPORTS_ROUTE_PREFIX}/preview",
                    json={"datasets": ["inspections/reports"]},
                ).status_code
                == 200
            )
            assert (
                client.post(
                    f"{EXPORTS_ROUTE_PREFIX}/preview",
                    json={
                        "datasets": ["portfolio/properties"],
                        "disclosures": {"includeCommunicationContent": True},
                    },
                ).status_code
                == 422
            )
            assert (
                client.post(
                    f"{EXPORTS_ROUTE_PREFIX}/preview",
                    json={"formatVersion": "0.9", "datasets": ["portfolio/properties"]},
                ).status_code
                == 409
            )

            recent = client.get(EXPORTS_ROUTE_PREFIX)
            assert recent.status_code == 200
            recent_text = recent.text
            assert "PRIVATE-NOTE-CANARY" not in recent_text
            assert "PROVIDER-REF-CANARY" not in recent_text
            assert "$15,000.00" not in recent_text
            assert "protectedSummary" not in recent_text or '"protectedSummary":null' in recent_text
    finally:
        rt.shutdown()


def test_release_a_mid_export_concurrent_write_preserves_single_snapshot(tmp_path: Path) -> None:
    """Section 9 Concurrency: edit property + insert rent receipt mid-export -> strictly pre-edit snapshot."""
    biz_db = tmp_path / "conc" / "property-management.sqlite"
    _seed_scaled_portfolio(biz_db, unit_count=5)

    write_committed = threading.Event()
    writer_error: list[BaseException] = []

    def _concurrent_writer() -> None:
        try:
            conn = sqlite3.connect(biz_db, timeout=5.0)
            try:
                conn.execute(
                    "UPDATE properties SET display_name = 'MID-EXPORT-MUTATED-NAME' "
                    "WHERE id = '10000000-0000-4000-8000-000000000001'"
                )
                conn.execute(
                    "INSERT INTO rent_receipts ("
                    "id, lease_id, idempotency_key, received_on, amount_minor, currency_code, "
                    "payment_method_kind, created_at"
                    ") VALUES ("
                    "'81000000-0000-4000-8000-999999999999', "
                    "'50000000-0000-4000-8000-000000000001', "
                    "'83000000-0000-4000-8000-999999999999', "
                    "'2026-01-20', 99900, 'USD', 'check', '2026-01-20T12:00:00Z')"
                )
                conn.commit()
            finally:
                conn.close()
        except BaseException as exc:  # noqa: BLE001
            writer_error.append(exc)
        finally:
            write_committed.set()

    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=biz_db,
            exports_root=tmp_path / "conc" / ".csv-exports",
            runtime=_HealthyRuntimeStub(),
            workspace_display_name_reader=lambda: "Snapshot Isolation",
        )
    )
    try:
        svc = rt.get_service()
        orig_open = svc._worker._snapshot_port.open_pinned_snapshot  # noqa: SLF001

        from contextlib import contextmanager

        @contextmanager
        def _pinned_then_mutate(*args, **kwargs):
            with orig_open(*args, **kwargs) as handle:
                # Snapshot transaction is already pinned by open_pinned_snapshot; fire concurrent WAL write!
                t = threading.Thread(target=_concurrent_writer)
                t.start()
                assert write_committed.wait(timeout=5.0)
                t.join(timeout=5.0)
                assert not writer_error
                yield handle

        svc._worker._snapshot_port.open_pinned_snapshot = _pinned_then_mutate  # type: ignore[method-assign]  # noqa: SLF001
        detail, zip_bytes = _run_standalone_export(
            rt, datasets=["portfolio/properties", "money/financial_activity"]
        )
        assert detail.operation.lifecycle_state == ExportJobState.COMPLETE
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            _, prop_rows = _parse_csv_entry(zf, "portfolio/properties.csv")
            assert all(r["display_name"] != "MID-EXPORT-MUTATED-NAME" for r in prop_rows)
            _, money_rows = _parse_csv_entry(zf, "money/financial_activity.csv")
            assert all(r["record_id"] != "81000000-0000-4000-8000-999999999999" for r in money_rows)
            readme = zf.read("README.txt").decode("utf-8")
            # 5 units * 1500.00 = 7500.00 (NOT 8499.00!).
            assert "Rent received: 7500.00" in readme
            assert "8499.00" not in readme
    finally:
        rt.shutdown()


@pytest.mark.parametrize(
    ("unit_count", "max_seconds"),
    [(10, 5.0), (50, 15.0), (100, 30.0)],
)
def test_release_a_scale_performance_and_query_budget_qualification(
    tmp_path: Path,
    unit_count: int,
    max_seconds: float,
) -> None:
    """Section 6 & 9: 10/50/100-unit all-Core generation stays within time and O(datasets) query budgets."""
    biz_db = tmp_path / f"scale_{unit_count}" / "property-management.sqlite"
    counts = _seed_scaled_portfolio(biz_db, unit_count=unit_count)

    # Measure total SQL queries executed during a full snapshot read via QueryBudgetTracker.
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=biz_db,
            exports_root=tmp_path / f"scale_{unit_count}" / ".csv-exports",
            runtime=_HealthyRuntimeStub(),
            workspace_display_name_reader=lambda: f"Scale {unit_count}",
        )
    )
    try:
        svc = rt.get_service()
        real_open = svc._worker._snapshot_port.open_pinned_snapshot  # noqa: SLF001
        from contextlib import contextmanager

        query_budget_box: list[object] = []

        @contextmanager
        def _counting_open(*args, **kwargs):
            with real_open(*args, **kwargs) as handle:
                qb = kwargs.get("query_budget")
                if qb is None:
                    for item in args:
                        if hasattr(item, "total_queries"):
                            qb = item
                            break
                if qb is None:
                    qb = getattr(handle, "query_budget", None)
                if qb is not None:
                    query_budget_box.append(qb)
                yield handle

        svc._worker._snapshot_port.open_pinned_snapshot = _counting_open  # type: ignore[method-assign]  # noqa: SLF001
        t0 = time.monotonic()
        detail, zip_bytes = _run_standalone_export(rt, datasets=list(DEFAULT_CORE_KEYS))
        elapsed_s = time.monotonic() - t0
        query_count = (
            int(getattr(query_budget_box[0], "total_queries", 0)) if query_budget_box else 0
        )
        print(
            f"\n[A14 Scale {unit_count} units] elapsed={elapsed_s:.3f}s "
            f"(limit={max_seconds}s), queries={query_count}, bytes={len(zip_bytes)}"
        )

        assert detail.operation.lifecycle_state == ExportJobState.COMPLETE
        assert detail.operation.artifact_state == ArtifactState.AVAILABLE
        assert elapsed_s < max_seconds, (
            f"{unit_count}-unit export took {elapsed_s:.2f}s >= {max_seconds}s"
        )
        # Anti-N+1 guard: total queries across all 27 Core datasets stays flat (O(datasets), zero N+1).
        assert 0 < query_count < 120, f"Unexpected query count at {unit_count} units: {query_count}"

        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            _, props = _parse_csv_entry(zf, "portfolio/properties.csv")
            _, spaces = _parse_csv_entry(zf, "portfolio/spaces.csv")
            _, leases = _parse_csv_entry(zf, "leases/leases.csv")
            assert len(props) == counts["properties"]
            assert len(spaces) == unit_count
            assert len(leases) == unit_count
    finally:
        rt.shutdown()


def test_release_a_spreadsheet_compatibility_and_host_slot_contention(tmp_path: Path) -> None:
    """Section 9 Spreadsheet compatibility (Unicode, formulas, quotes, DST, leading zeros) + 2-slot host cap."""
    biz_db = tmp_path / "compat" / "property-management.sqlite"
    _seed_scaled_portfolio(biz_db, unit_count=6, include_special_fixtures=True)
    # Pin clock to 2026-03-08T07:30:00Z (3:30 AM EDT in America/New_York = 2026-03-08;
    # 11:30 PM PST on 2026-03-07 in America/Los_Angeles — right across US spring-forward DST!).
    dst_boundary_ms = int(datetime(2026, 3, 8, 7, 30, 0, tzinfo=UTC).timestamp() * 1000)
    rt = LazyWorkspaceExportsRuntime(
        ExportsRuntimeConfig(
            mode="standalone",
            business_database_path=biz_db,
            exports_root=tmp_path / "compat" / ".csv-exports",
            runtime=_HealthyRuntimeStub(),
            workspace_display_name_reader=lambda: "Spreadsheet Compat",
            now_ms=lambda: dst_boundary_ms,
        )
    )
    try:
        detail, zip_bytes = _run_standalone_export(
            rt,
            datasets=[
                "portfolio/properties",
                "portfolio/property_ownerships",
                "people/parties",
                "people/providers",
                "people/provider_references",
                "money/financial_activity",
            ],
            disclosures=DisclosureOptions(include_provider_references=True),
            sensitive_acknowledged=True,
        )
        assert detail.operation.lifecycle_state == ExportJobState.COMPLETE
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            _, props = _parse_csv_entry(zf, "portfolio/properties.csv")
            p0 = next(
                r for r in props if r["property_id"] == "10000000-0000-4000-8000-000000000001"
            )
            p_arch = next(r for r in props if r["status"] == "archived")
            # Embedded newline, quotes, formula prefix '+', leading-zero postal code preserved!
            assert p0["display_name"].startswith("'+Line1\nLine2")
            assert '"Quote"' in p0["display_name"]
            assert p0["postal_code"] == "02138"
            # DST-aware timezone and local_date_at_export verification across US zones!
            assert p0["time_zone"] == "America/New_York"
            assert p_arch["time_zone"] == "America/Los_Angeles"
            assert p_arch["archived_at_utc"] == "2026-03-08T07:30:00Z"
            snap_dt = datetime.fromisoformat(
                detail.operation.snapshot_at_utc.replace("Z", "+00:00")
            )
            assert (
                p0["local_date_at_export"]
                == snap_dt.astimezone(ZoneInfo("America/New_York")).date().isoformat()
            )
            assert (
                p_arch["local_date_at_export"]
                == snap_dt.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
            )

            # Exclusive end date -> inclusive last_included_on derived cleanly.
            _, owns = _parse_csv_entry(zf, "portfolio/property_ownerships.csv")
            assert owns[0]["ends_on_exclusive"] == "2027-01-01"
            assert owns[0]["last_included_on"] == "2026-12-31"

            # Unicode + formula neutralization '=' on party display_name.
            _, parties = _parse_csv_entry(zf, "people/parties.csv")
            assert parties[0]["display_name"] == '\'=SUM(A1:A2) "Café" — 東京'

            # Provider references explicitly included when opted-in + acknowledged.
            _, refs = _parse_csv_entry(zf, "people/provider_references.csv")
            assert len(refs) == 1
            assert refs[0]["reference_name"] == "Ref Canary"

            # Inventory CSV matches delivered files.
            _, inv = _parse_csv_entry(zf, "export_summary.csv")
            included_files = {r["file"] for r in inv if r["status"] == "included"}
            assert "portfolio/properties.csv" in included_files
            assert "money/financial_activity.csv" in included_files
    finally:
        rt.shutdown()

    # Host 2-concurrent-generator slot contention check.
    spool_dir = tmp_path / "shared_spool"
    spool_dir.mkdir(mode=0o700)
    spool_dir.chmod(0o700)
    cap = FileHostCapacityManager(
        HostCapacityConfig(spool_dir=spool_dir, max_concurrent_generations=2)
    )
    slot1 = cap.acquire_generation_slot()
    slot2 = cap.acquire_generation_slot()
    try:
        with pytest.raises(ExportCapacityExhaustedError):
            cap.acquire_generation_slot()
    finally:
        slot1.release()
        slot2.release()
    # Released slots can be reacquired cleanly.
    slot3 = cap.acquire_generation_slot()
    slot3.release()
    # Build-time registry check confirms all 27 Milestone A readers remain registered.
    reg, _ = build_release_a_registry()
    assert len(reg.descriptors(active_only=True)) == 27
