"""Slice A10 tests: Consolidated Money, independent reconciliation & failure isolation."""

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
from app.modules.finance.infrastructure.export_money_rows import extract_financial_activity_rows
from app.modules.finance.infrastructure.export_readers import build_finance_export_components
from app.modules.finance.infrastructure.export_reconciliation import (
    build_date_windows,
    reconcile_money_export,
)
from app.modules.leases.infrastructure.export_readers import build_leases_export_readers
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
PROP_1 = "10000000-0000-4000-8000-000000000001"
PROP_ARCH = "10000000-0000-4000-8000-000000000002"
SPACE_1 = "20000000-0000-4000-8000-000000000001"
SPACE_2 = "20000000-0000-4000-8000-000000000002"
TENANT_1 = "30000000-0000-4000-8000-000000000001"
OWNER_1 = "30000000-0000-4000-8000-000000000002"
PROV_1 = "30000000-0000-4000-8000-000000000003"
LEASE_1 = "50000000-0000-4000-8000-000000000001"
LEASE_2 = "50000000-0000-4000-8000-000000000002"
TERM_1 = "51000000-0000-4000-8000-000000000001"
TERM_2 = "51000000-0000-4000-8000-000000000002"
CAT_REP = "60000000-0000-4000-8000-000000000001"
BATCH_1 = "70000000-0000-4000-8000-000000000001"

EXP_JAN = "80000000-0000-4000-8000-000000000001"
EXP_FEB = "80000000-0000-4000-8000-000000000002"
EXP_FUT = "80000000-0000-4000-8000-000000000003"
RR_1000 = "81000000-0000-4000-8000-000000000001"
RR_950 = "81000000-0000-4000-8000-000000000002"
RR_VOID = "81000000-0000-4000-8000-000000000003"
ORR_VERIFIED = "82000000-0000-4000-8000-000000000001"
ORR_PENDING = "82000000-0000-4000-8000-000000000002"
CHK_SCHED = "83000000-0000-4000-8000-000000000001"
LF_POL = "84000000-0000-4000-8000-000000000001"
LF_ASSESS_1 = "85000000-0000-4000-8000-000000000001"
LF_ASSESS_2 = "85000000-0000-4000-8000-000000000002"
LF_REC_VOID = "86000000-0000-4000-8000-000000000001"
LF_REC_INT = "86000000-0000-4000-8000-000000000002"
EXPENSE_300 = "87000000-0000-4000-8000-000000000001"
EXPREF_70 = "88000000-0000-4000-8000-000000000001"
DEP_ACC_1 = "90000000-0000-4000-8000-000000000001"
DEP_ACC_2 = "90000000-0000-4000-8000-000000000002"
DEP_REC_500 = "91000000-0000-4000-8000-000000000001"
DEP_REC_900 = "91000000-0000-4000-8000-000000000002"
DEP_SET_1 = "92000000-0000-4000-8000-000000000001"
DEP_DED_RENT = "93000000-0000-4000-8000-000000000001"
DEP_DED_FEE = "93000000-0000-4000-8000-000000000002"
DEP_CRED_10 = "94000000-0000-4000-8000-000000000001"
DEP_REF_100 = "95000000-0000-4000-8000-000000000001"
DEP_TR_400 = "96000000-0000-4000-8000-000000000001"
RENT_ADJ_100 = "97000000-0000-4000-8000-000000000001"
FP64 = "a" * 64
BASE_MS = 1_767_000_000_000
AS_OF_UTC = datetime(2026, 3, 15, 18, 0, 0, tzinfo=UTC)


def _parse_csv(zf: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(zf.read(name).decode("utf-8-sig"), newline="")))
    return [dict(zip(rows[0], r, strict=True)) for r in rows[1:]]


def _init_db(biz_db: Path) -> None:
    initialize_latest_schema(biz_db)
    raw = sqlite3.connect(biz_db)
    try:
        raw.execute("PRAGMA journal_mode=WAL")
    finally:
        raw.close()


def _seed_core_entities(conn) -> None:
    conn.exec_driver_sql(
        "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
        "VALUES (1, ?, 1, '2025-01-01T00:00:00Z')",
        (WS_ID,),
    )
    conn.exec_driver_sql(
        "INSERT INTO properties ("
        "id, display_name, address_line_1, city, country_code, time_zone, status, "
        "created_at, updated_at, archived_at, property_type, inventory_layout, property_revision) VALUES "
        "(?, 'Maple House', '10 Maple St', 'Portland', 'US', 'America/Los_Angeles', 'active', "
        "'2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', NULL, 'single_family_home', 'single_space', 1),"
        "(?, 'Archived Duplex', '20 Oak St', 'Portland', 'US', 'America/Los_Angeles', 'archived', "
        "'2024-01-01T00:00:00Z', '2025-06-01T00:00:00Z', '2025-06-01T00:00:00Z', 'single_family_home', 'single_space', 1)",
        (PROP_1, PROP_ARCH),
    )
    conn.exec_driver_sql(
        "INSERT INTO spaces ("
        "id, property_id, display_name, normalized_name, space_kind, status, status_revision, "
        "created_at, updated_at) VALUES "
        "(?, ?, 'Main Home', 'main home', 'whole_home', 'active', 1, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z'),"
        "(?, ?, 'Old Duplex', 'old duplex', 'whole_home', 'archived', 1, '2024-01-01T00:00:00Z', '2025-06-01T00:00:00Z')",
        (SPACE_1, PROP_1, SPACE_2, PROP_ARCH),
    )
    conn.exec_driver_sql(
        "INSERT INTO parties (id, party_kind, display_name, created_at, updated_at, revision) VALUES "
        "(?, 'individual', 'Alice Tenant', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1),"
        "(?, 'individual', 'Owen Owner', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1),"
        "(?, 'organization', 'Ace Plumbing', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1)",
        (TENANT_1, OWNER_1, PROV_1),
    )
    conn.exec_driver_sql(
        "INSERT INTO tenant_profiles ("
        "party_id, do_not_contact, official_ids_json, revision, created_at, updated_at) VALUES "
        "(?, 0, '[]', 1, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
        (TENANT_1,),
    )
    conn.exec_driver_sql(
        "INSERT INTO provider_profiles ("
        "party_id, selection_status, revision, official_ids_json, created_at, updated_at) VALUES "
        "(?, 'preferred', 1, '[]', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')",
        (PROV_1,),
    )
    conn.exec_driver_sql(
        "INSERT INTO leases ("
        "id, lease_revision, space_id, lease_kind, status, contract_starts_on, contract_ends_on, "
        "occupancy_starts_on, executed_on, created_at, updated_at) VALUES "
        "(?, 1, ?, 'residential', 'executed', '2026-01-01', '2027-01-01', '2026-01-01', '2025-12-15', "
        "'2025-12-15T00:00:00Z', '2025-12-15T00:00:00Z'),"
        "(?, 1, ?, 'residential', 'executed', '2025-01-01', '2026-01-01', '2025-01-01', '2024-12-15', "
        "'2024-12-15T00:00:00Z', '2024-12-15T00:00:00Z')",
        (LEASE_1, SPACE_1, LEASE_2, SPACE_2),
    )
    conn.exec_driver_sql(
        "INSERT INTO lease_term_versions ("
        "id, lease_id, effective_on, ends_on, base_rent_minor, currency_code, "
        "payment_frequency, payment_due_day, agreed_security_deposit_minor, created_at) VALUES "
        "(?, ?, '2026-01-01', '2027-01-01', 100000, 'USD', 'monthly', 1, 50000, '2025-12-15T00:00:00Z'),"
        "(?, ?, '2025-01-01', '2026-01-01', 90000, 'USD', 'monthly', 1, 90000, '2024-12-15T00:00:00Z')",
        (TERM_1, LEASE_1, TERM_2, LEASE_2),
    )
    conn.exec_driver_sql(
        "INSERT INTO expense_categories ("
        "id, display_name, normalized_name, display_order, created_at, updated_at, revision) VALUES "
        "(?, 'Custom Repairs', 'custom repairs', 101, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 1)",
        (CAT_REP,),
    )


def _seed_acceptance_fixtures_db(biz_db: Path) -> None:
    """Seed all Section 5 Acceptance Examples (1 through 5) + multi-window & archived property."""
    _init_db(biz_db)
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            _seed_core_entities(conn)
            # Rent expectations: Jan ($1,000 due), Feb ($1,000 due), Apr ($1,000 future scheduled!)
            conn.exec_driver_sql(
                "INSERT INTO rent_expectations ("
                "id, lease_id, lease_term_id, period_starts_on, period_ends_on, due_on, "
                "expected_amount_minor, currency_code, payment_frequency, schedule_anchor_on, "
                "is_prorated, created_at) VALUES "
                "(?, ?, ?, '2026-01-01', '2026-01-31', '2026-01-01', 100000, 'USD', 'monthly', '2026-01-01', 0, '2025-12-15T00:00:00Z'),"
                "(?, ?, ?, '2026-02-01', '2026-02-28', '2026-02-01', 100000, 'USD', 'monthly', '2026-01-01', 0, '2025-12-15T00:00:00Z'),"
                "(?, ?, ?, '2026-04-01', '2026-04-30', '2026-04-01', 100000, 'USD', 'monthly', '2026-01-01', 0, '2025-12-15T00:00:00Z')",
                (EXP_JAN, LEASE_1, TERM_1, EXP_FEB, LEASE_1, TERM_1, EXP_FUT, LEASE_1, TERM_1),
            )
            # Fixture 1: $1,000 rent receipt with $800 applied across Jan ($500) & Feb ($300) -> $200 unapplied!
            # Fixture 2: $950 rent + $50 fee in BATCH_1, fee subsequently voided -> $950 rent remains!
            # Plus an NSF-reversed rent receipt (excluded!).
            conn.exec_driver_sql(
                "INSERT INTO rent_receipts ("
                "id, lease_id, idempotency_key, payment_batch_id, received_on, amount_minor, "
                "currency_code, payment_method_kind, masked_reference, received_by_party_id, notes, "
                "voided_at, void_reason, reversal_kind, returned_on, created_at) VALUES "
                "(?, ?, '10000000-0000-4000-8000-000000000101', NULL, '2026-01-05', 100000, 'USD', 'check', "
                "'CHK-1001', NULL, 'Private rent note', NULL, NULL, NULL, NULL, '2026-01-05T12:00:00Z'),"
                "(?, ?, '10000000-0000-4000-8000-000000000102', ?, '2026-02-05', 95000, 'USD', 'bank_transfer', "
                "'ACH-2002', ?, NULL, NULL, NULL, NULL, NULL, '2026-02-05T12:00:00Z'),"
                "(?, ?, '10000000-0000-4000-8000-000000000103', NULL, '2026-02-10', 50000, 'USD', 'check', "
                "NULL, NULL, NULL, '2026-02-12T00:00:00Z', 'Bounced', 'nsf_returned', '2026-02-12', '2026-02-10T12:00:00Z')",
                (RR_1000, LEASE_1, RR_950, LEASE_1, BATCH_1, OWNER_1, RR_VOID, LEASE_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO rent_receipt_allocations (id, receipt_id, expectation_id, amount_minor, applied_on, created_at) VALUES "
                "('81100000-0000-4000-8000-000000000001', ?, ?, 50000, '2026-01-05', '2026-01-05T12:00:00Z'),"
                "('81100000-0000-4000-8000-000000000002', ?, ?, 30000, '2026-01-05', '2026-01-05T12:00:00Z'),"
                "('81100000-0000-4000-8000-000000000003', ?, ?, 40000, '2026-02-05', '2026-02-05T12:00:00Z')",
                (RR_1000, EXP_JAN, RR_1000, EXP_FEB, RR_950, EXP_JAN),
            )
            # Owner rent report: 1 verified (attached to RR_950) + 1 pending (excluded!).
            conn.exec_driver_sql(
                "INSERT INTO owner_rent_reports ("
                "id, lease_id, property_id, space_id, property_timezone_snapshot, owner_party_id, "
                "owner_display_name_snapshot, received_on, amount_minor, currency_code, payment_method_kind, "
                "reported_at_utc, status, verified_receipt_id, reviewed_at, review_note, created_at, updated_at, report_revision) VALUES "
                "(?, ?, ?, ?, 'America/Los_Angeles', ?, 'Owen Owner', '2026-02-05', 95000, 'USD', 'bank_transfer', "
                "'2026-02-05T15:00:00Z', 'verified', ?, '2026-02-06T00:00:00Z', 'Verified bank stmt', "
                "'2026-02-05T15:00:00Z', '2026-02-06T00:00:00Z', 2),"
                "(?, ?, ?, ?, 'America/Los_Angeles', ?, 'Owen Owner', '2026-03-01', 100000, 'USD', 'cash', "
                "'2026-03-01T15:00:00Z', 'pending', NULL, NULL, NULL, "
                "'2026-03-01T15:00:00Z', '2026-03-01T15:00:00Z', 1)",
                (
                    ORR_VERIFIED,
                    LEASE_1,
                    PROP_1,
                    SPACE_1,
                    OWNER_1,
                    RR_950,
                    ORR_PENDING,
                    LEASE_1,
                    PROP_1,
                    SPACE_1,
                    OWNER_1,
                ),
            )
            # Scheduled undeposited check for April rent!
            conn.exec_driver_sql(
                "INSERT INTO prepaid_checks ("
                "id, expectation_id, lease_id, payer_party_id, received_on, check_dated_on, "
                "amount_minor, currency_code, masked_reference, status, created_at, updated_at) VALUES "
                "(?, ?, ?, ?, '2026-03-10', '2026-04-01', 100000, 'USD', 'CHK-4444', 'scheduled', "
                "'2026-03-10T00:00:00Z', '2026-03-10T00:00:00Z')",
                (CHK_SCHED, EXP_FUT, LEASE_1, TENANT_1),
            )
            # Late fee policy & assessments: $25 settled via deposit deduction + $35 still open!
            conn.exec_driver_sql(
                "INSERT INTO late_fee_policy_versions ("
                "id, lease_id, lease_term_id, version_number, effective_on, rule_basis, grace_period_days, "
                "calculation_basis, formula_kind, flat_amount_minor, minimum_unpaid_threshold_minor, "
                "rounding_mode, applies_to_prorated_periods, status, operator_confirmed_at, "
                "operator_confirmed_by_actor, created_at) VALUES "
                "(?, ?, ?, 1, '2026-01-01', 'Lease clause 8', 5, 'current_unpaid_rent', 'fixed_flat', "
                "2500, 0, 'half_up', 1, 'active', '2026-01-01T00:00:00Z', 'local_operator', '2026-01-01T00:00:00Z')",
                (LF_POL, LEASE_1, TERM_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO late_fee_assessments ("
                "id, lease_id, rent_expectation_id, policy_version_id, occurrence_number, as_of_date, "
                "accrual_starts_on, accrual_ends_on, accrual_days, assessed_amount_minor, currency_code, "
                "time_zone, rule_basis_snapshot, calculation_snapshot_json, calculation_snapshot_hash, "
                "processing_acknowledged, internal_notes, assessed_at, assessed_by_actor) VALUES "
                "(?, ?, ?, ?, 1, '2026-01-10', '2026-01-06', '2026-01-10', 5, 2500, 'USD', "
                "'America/Los_Angeles', 'Clause 8', '{}', ?, 0, 'Private fee note', '2026-01-10T00:00:00Z', 'local_operator'),"
                "(?, ?, ?, ?, 1, '2026-02-10', '2026-02-06', '2026-02-10', 5, 3500, 'USD', "
                "'America/Los_Angeles', 'Clause 8', '{}', ?, 0, NULL, '2026-02-10T00:00:00Z', 'local_operator')",
                (
                    LF_ASSESS_1,
                    LEASE_1,
                    EXP_JAN,
                    LF_POL,
                    FP64,
                    LF_ASSESS_2,
                    LEASE_1,
                    EXP_FEB,
                    LF_POL,
                    FP64,
                ),
            )
            # Fixture 2: $50 voided late fee receipt in BATCH_1 (excluded!)
            # Fixture 4: $25 internally funded late fee receipt from deposit deduction!
            conn.exec_driver_sql(
                "INSERT INTO late_fee_receipts ("
                "id, lease_id, idempotency_key, payment_batch_id, received_on, amount_minor, "
                "currency_code, payment_method_kind, voided_at, void_reason, created_at) VALUES "
                "(?, ?, '10000000-0000-4000-8000-000000000201', ?, '2026-02-05', 5000, 'USD', 'bank_transfer', "
                "'2026-02-06T00:00:00Z', 'Voided fee leg', '2026-02-05T12:00:00Z'),"
                "(?, ?, '10000000-0000-4000-8000-000000000202', NULL, '2026-03-01', 2500, 'USD', 'bank_transfer', "
                "NULL, NULL, '2026-03-01T12:00:00Z')",
                (LF_REC_VOID, LEASE_1, BATCH_1, LF_REC_INT, LEASE_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO late_fee_receipt_allocations (id, receipt_id, assessment_id, amount_minor, created_at) VALUES "
                "('86100000-0000-4000-8000-000000000001', ?, ?, 2500, '2026-03-01T12:00:00Z')",
                (LF_REC_INT, LF_ASSESS_1),
            )
            # Fixture 3: $300 January expense with $70 February refund -> net expense $230!
            conn.exec_driver_sql(
                "INSERT INTO expenses ("
                "id, idempotency_key, request_fingerprint, property_id, space_id, category_id, "
                "provider_party_id, payee_name, paid_by_kind, paid_by_party_id, paid_on, amount_minor, "
                "currency_code, description, reference, notes, created_at, updated_at) VALUES "
                "(?, '10000000-0000-4000-8000-000000000301', ?, ?, ?, ?, ?, 'Ace Plumbing', 'local_operator', "
                "NULL, '2026-01-20', 30000, 'USD', 'Sink leak repair', 'RAW-INV-99887766', 'Private exp note', "
                "'2026-01-20T00:00:00Z', '2026-01-20T00:00:00Z')",
                (EXPENSE_300, FP64, PROP_1, SPACE_1, CAT_REP, PROV_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO expense_refunds ("
                "id, expense_id, idempotency_key, received_on, amount_minor, currency_code, notes, created_at) VALUES "
                "(?, ?, '10000000-0000-4000-8000-000000000302', '2026-02-15', 7000, 'USD', 'Part rebate', '2026-02-15T00:00:00Z')",
                (EXPREF_70, EXPENSE_300),
            )
            # Fixture 4 & 5: Security deposit accounts on active PROP_1 & archived PROP_ARCH!
            # Account 1: $500 received, $10 interest credit, $100 rent deduction + $25 fee deduction, $100 refund
            #   -> before transfer: 500 + 10 - 125 - 100 = $285
            # Account 2 (archived property!): $900 received, $400 transferred to Account 1!
            #   -> Account 2 obligation: 900 - 400 = $500
            #   -> Account 1 obligation: 285 + 400 = $685
            #   -> Portfolio net obligation: $685 + $500 = $1,185 (transfer cancels portfolio-wide!)
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_accounts ("
                "id, lease_id, lease_term_id, property_id, space_id, agreed_amount_minor, "
                "currency_code, created_at, updated_at) VALUES "
                "(?, ?, ?, ?, ?, 50000, 'USD', '2025-12-15T00:00:00Z', '2025-12-15T00:00:00Z'),"
                "(?, ?, ?, ?, ?, 90000, 'USD', '2024-12-15T00:00:00Z', '2024-12-15T00:00:00Z')",
                (
                    DEP_ACC_1,
                    LEASE_1,
                    TERM_1,
                    PROP_1,
                    SPACE_1,
                    DEP_ACC_2,
                    LEASE_2,
                    TERM_2,
                    PROP_ARCH,
                    SPACE_2,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_receipts ("
                "id, account_id, idempotency_key, request_fingerprint, received_on, amount_minor, "
                "currency_code, received_from_party_id, received_from_name, received_by_kind, "
                "received_by_party_id, received_by_name, reference, notes, created_at) VALUES "
                "(?, ?, '10000000-0000-4000-8000-000000000401', ?, '2026-01-01', 50000, 'USD', ?, 'Alice Tenant', "
                "'local_operator', NULL, NULL, 'RAW-DEP-REF-12345', 'Deposit note', '2026-01-01T00:00:00Z'),"
                "(?, ?, '10000000-0000-4000-8000-000000000402', ?, '2025-01-01', 90000, 'USD', ?, 'Alice Tenant', "
                "'local_operator', NULL, NULL, NULL, NULL, '2025-01-01T00:00:00Z')",
                (DEP_REC_500, DEP_ACC_1, FP64, TENANT_1, DEP_REC_900, DEP_ACC_2, FP64, TENANT_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_settlements ("
                "id, account_id, status, settlement_due_on, receipt_total_minor, credit_total_minor, "
                "deduction_total_minor, refund_due_minor, tenant_owes_minor, deficiency_acknowledged, "
                "dispute_status, approved_at, created_at, updated_at) VALUES "
                "(?, ?, 'approved', '2026-03-31', 50000, 1000, 12500, 38500, 0, 0, 'none', "
                "'2026-03-01T20:00:00Z', '2026-03-01T19:00:00Z', '2026-03-01T20:00:00Z')",
                (DEP_SET_1, DEP_ACC_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_credits ("
                "id, settlement_id, kind, amount_minor, description, created_at, updated_at) VALUES "
                "(?, ?, 'interest', 1000, 'Statutory deposit interest', '2026-03-01T19:00:00Z', '2026-03-01T19:00:00Z')",
                (DEP_CRED_10, DEP_SET_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_deductions ("
                "id, settlement_id, category, amount_minor, description, rationale, created_at, updated_at) VALUES "
                "(?, ?, 'unpaid_rent', 10000, 'Applied to Jan rent', 'Lease clause 5', '2026-03-01T19:00:00Z', '2026-03-01T19:00:00Z'),"
                "(?, ?, 'contractual_fee', 2500, 'Applied to Jan late fee', 'Lease clause 8', '2026-03-01T19:00:00Z', '2026-03-01T19:00:00Z')",
                (DEP_DED_RENT, DEP_SET_1, DEP_DED_FEE, DEP_SET_1),
            )
            # Rent adjustment applying $100 deposit deduction to EXP_JAN (Jan remaining: $1000 - $100 - $500 - $400 = $0!)
            conn.exec_driver_sql(
                "INSERT INTO rent_expectation_adjustments ("
                "id, lease_id, expectation_id, adjustment_kind, category, amount_minor, effective_on, "
                "reason, created_at) VALUES "
                "(?, ?, ?, 'credit', 'deposit_applied', 10000, '2026-03-01', 'Deposit deduction applied', '2026-03-01T20:00:00Z')",
                (RENT_ADJ_100, LEASE_1, EXP_JAN),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_deduction_sources ("
                "id, deduction_id, source_kind, source_id, source_summary, historical_confirmed, "
                "duplicate_use_confirmed, apply_to_ledger, application_status, "
                "applied_rent_adjustment_id, applied_late_fee_receipt_id, created_at) VALUES "
                "('93100000-0000-4000-8000-000000000001', ?, 'rent_expectation', ?, 'Jan rent', 0, 0, 1, 'applied', ?, NULL, '2026-03-01T20:00:00Z'),"
                "('93100000-0000-4000-8000-000000000002', ?, 'late_fee_assessment', ?, 'Jan fee', 0, 0, 1, 'applied', NULL, ?, '2026-03-01T20:00:00Z')",
                (DEP_DED_RENT, EXP_JAN, RENT_ADJ_100, DEP_DED_FEE, LF_ASSESS_1, LF_REC_INT),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_refunds ("
                "id, account_id, authorized_by_settlement_id, idempotency_key, request_fingerprint, "
                "recipient_party_id, recipient_name, paid_on, amount_minor, currency_code, "
                "delivery_status, notes, created_at) VALUES "
                "(?, ?, ?, '10000000-0000-4000-8000-000000000501', ?, ?, 'Alice Tenant', '2026-03-05', "
                "10000, 'USD', 'issued', 'Partial refund check', '2026-03-05T00:00:00Z')",
                (DEP_REF_100, DEP_ACC_1, DEP_SET_1, FP64, TENANT_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_transfers ("
                "id, from_account_id, to_account_id, from_lease_id, to_lease_id, idempotency_key, "
                "amount_minor, currency_code, transferred_on, notes, created_at) VALUES "
                "(?, ?, ?, ?, ?, '10000000-0000-4000-8000-000000000601', 40000, 'USD', '2026-01-01', "
                "'Renewal carryover', '2026-01-01T00:00:00Z')",
                (DEP_TR_400, DEP_ACC_2, DEP_ACC_1, LEASE_2, LEASE_1),
            )
    finally:
        engine.dispose()


def _make_harness(tmp_path: Path, biz_db: Path, *, reconcile_fn=None, read_blocked=frozenset()):
    priv = tmp_path / "priv"
    priv.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(priv, 0o700)
    spool_dir = tmp_path / "spool"
    spool_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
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
        EncryptedSpoolConfig(spool_dir=spool_dir, workspace_id=WS_ID, master_key=b"\x66" * 32)
    )
    fin_readers, fin_validators, summary_builder = (
        build_finance_export_components(reconcile_fn=reconcile_fn)
        if reconcile_fn is not None
        else build_finance_export_components()
    )
    readers = {
        **build_portfolio_export_readers(),
        **build_parties_export_readers(),
        **build_tenants_export_readers(),
        **build_vendors_export_readers(),
        **build_operator_export_readers(),
        **build_leases_export_readers(),
        **fin_readers,
    }
    registry = ExportRegistry(ExportRegistryConfig(readers=readers, validators=fin_validators))
    executor = ExportPackageExecutor(
        registry,
        spool,
        PackageExecutorConfig(
            workspace_display_name="Cascade Rentals LLC",
            read_blocked_modules=read_blocked,
        ),
        money_summary_builder=summary_builder,
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    return store, spool, cap, registry, executor, snap_port


def test_money_all_acceptance_fixtures_reconciliation_and_privacy(tmp_path: Path) -> None:
    biz_db = tmp_path / "money.sqlite"
    _seed_acceptance_fixtures_db(biz_db)
    store, spool, cap, registry, executor, snap_port = _make_harness(tmp_path, biz_db)
    try:
        plan = registry.plan_selection(["money/financial_activity"])
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-money-full",
                plan=plan,
                reserved_bytes=65_536,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 100)
        assert op is not None and op.artifact_handle is not None

        raw_zip = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            # Money stands alone — zero extra dependency CSVs!
            assert set(zf.namelist()) == {
                "README.txt",
                "export_summary.csv",
                "money/financial_activity.csv",
            }
            # Raw freeform expense/deposit reference values must NEVER appear anywhere!
            for member in zf.namelist():
                raw_txt = zf.read(member).decode("utf-8-sig")
                assert "RAW-INV-99887766" not in raw_txt
                assert "RAW-DEP-REF-12345" not in raw_txt

            rows = {
                (r["record_type"], r["record_id"], r["activity_type"]): r
                for r in _parse_csv(zf, "money/financial_activity.csv")
            }
            # Voided receipts & pending owner report excluded! (18 active rows across all 12 activity types)
            assert ("rent_receipt", RR_VOID, "rent_received") not in rows
            assert ("late_fee_receipt", LF_REC_VOID, "fee_received") not in rows
            assert len(rows) == 18

            # Fixture 1: $1,000 receipt with $800 applied across 2 periods -> $1,000 inflow & $200 unapplied!
            rr1 = rows[("rent_receipt", RR_1000, "rent_received")]
            assert rr1["money_in"] == "1000.00"
            assert rr1["recorded_receipt_amount"] == "1000.00"
            assert rr1["unapplied_credit"] == "200.00"
            assert rr1["notes"] == ""  # private notes OFF

            # Fixture 2: $950 rent leg remains in BATCH_1; verified owner report preserved!
            rr2 = rows[("rent_receipt", RR_950, "rent_received")]
            assert rr2["payment_batch_id"] == BATCH_1
            assert rr2["reported_by_owner_party_id"] == OWNER_1
            assert rr2["source_kind"] == "owner_rent_report"
            assert rr2["source_id"] == ORR_VERIFIED
            assert rr2["unapplied_credit"] == "550.00"

            # Rent due vs future scheduled: Jan settled ($0 after $500+$400 alloc + $100 deposit credit!),
            # Feb overdue ($700), Apr future scheduled ($1,000 in scheduled_amount, blank outstanding)!
            exp_jan = rows[("rent_expectation", EXP_JAN, "rent_due")]
            assert exp_jan["status"] == "settled"
            assert exp_jan["outstanding"] == "0.00"
            assert exp_jan["period_last_included_on"] == "2026-01-31"
            exp_feb = rows[("rent_expectation", EXP_FEB, "rent_due")]
            assert exp_feb["status"] == "overdue"
            assert exp_feb["outstanding"] == "700.00"
            exp_fut = rows[("rent_expectation", EXP_FUT, "rent_due")]
            assert exp_fut["status"] == "scheduled"
            assert exp_fut["outstanding"] == ""
            assert exp_fut["scheduled_amount"] == "1000.00"

            # Scheduled check: printed date in due_on, receipt date in activity_on
            chk = rows[("prepaid_check", CHK_SCHED, "scheduled_check")]
            assert chk["activity_on"] == "2026-03-10"
            assert chk["due_on"] == "2026-04-01"
            assert chk["scheduled_amount"] == "1000.00"

            # Fixture 3: $300 Jan expense + $70 Feb refund
            e300 = rows[("expense", EXPENSE_300, "expense_paid")]
            assert e300["money_out"] == "300.00"
            assert e300["net_movement"] == "-300.00"
            assert e300["description"] == ""  # private notes OFF
            er70 = rows[("expense_refund", EXPREF_70, "expense_refunded")]
            assert er70["money_in"] == "70.00"
            assert er70["source_kind"] == "expense"
            assert er70["source_id"] == EXPENSE_300

            # Fixture 4: $25 internally funded late fee -> recorded_receipt_amount=25.00, NO money_in, NO noncash!
            lfr = rows[("late_fee_receipt", LF_REC_INT, "fee_received")]
            assert lfr["funding_source"] == "deposit_deduction"
            assert lfr["money_in"] == ""
            assert lfr["net_movement"] == ""
            assert lfr["noncash_amount"] == ""
            assert lfr["recorded_receipt_amount"] == "25.00"
            assert lfr["source_kind"] == "security_deposit_deduction"
            assert lfr["source_id"] == DEP_DED_FEE
            dd_fee = rows[("security_deposit_deduction", DEP_DED_FEE, "deposit_deduction")]
            assert dd_fee["noncash_amount"] == "25.00"
            assert dd_fee["deposit_obligation"] == "-25.00"

            # Fixture 5: $400 renewal transfer -> -400.00 source, +400.00 dest, zero external movement!
            tr = rows[("security_deposit_transfer", DEP_TR_400, "deposit_transfer")]
            assert tr["money_in"] == ""
            assert tr["money_out"] == ""
            assert tr["noncash_amount"] == "400.00"
            assert tr["deposit_obligation"] == "-400.00"
            assert tr["destination_deposit_obligation"] == "400.00"
            assert tr["destination_account_id"] == DEP_ACC_1
            assert tr["destination_lease_id"] == LEASE_1

            # README contains exact reconciled totals!
            readme = zf.read("README.txt").decode("utf-8")
            assert "Rent received: 1950.00" in readme
            assert "Late fees received (recorded): 25.00" in readme
            assert "Late fees received (external): 0.00" in readme
            assert "Late fees received (deposit-funded): 25.00" in readme
            assert "Operating receipts: 1975.00" in readme
            assert "Expenses paid: 300.00" in readme
            assert "Expense refunds received: 70.00" in readme
            assert "Net recorded expenses: 230.00" in readme
            assert "Rent less net expenses: 1720.00" in readme
            assert "Operating receipts less net expenses: 1745.00" in readme
            assert "Current rent outstanding (due/overdue): 700.00" in readme
            assert "Current assessed late fees outstanding: 35.00" in readme
            assert "Future scheduled rent remaining: 1000.00" in readme
            assert "Unapplied receipt credits: 750.00" in readme
            assert "Scheduled undeposited checks: 1000.00" in readme
            assert "Net recorded deposit obligation: 1185.00" in readme
            assert "export_summary.csv" in zf.namelist()
            # Never include monetary totals in export_summary.csv!
            assert "1950.00" not in zf.read("export_summary.csv").decode("utf-8-sig")
    finally:
        store.close()


def test_money_multi_window_point_in_time_dedup_and_105_properties_batching(
    tmp_path: Path,
) -> None:
    """Acceptance Example 6: >3,660-day multi-window + >100 properties -> $900 obligation ONCE!"""
    assert build_date_windows("2014-01-15", "2026-12-01", fallback_day="2026-12-01") == [
        ("2014-01-15", "2024-01-22"),
        ("2024-01-23", "2026-12-01"),
    ]
    biz_db = tmp_path / "multi_win.sqlite"
    _init_db(biz_db)
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            _seed_core_entities(conn)
            # Add 103 extra properties (105 total -> forces 2 property batches of 100 + 5!)
            for idx in range(3, 106):
                pid = f"10000000-0000-4000-8000-{idx:012d}"
                conn.exec_driver_sql(
                    "INSERT INTO properties ("
                    "id, display_name, address_line_1, city, country_code, time_zone, status, "
                    "created_at, updated_at, property_type, inventory_layout, property_revision) VALUES "
                    "(?, ?, '1 Rd', 'Portland', 'US', 'America/Los_Angeles', 'active', "
                    "'2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', 'single_family_home', 'single_space', 1)",
                    (pid, f"Prop {idx}"),
                )
            # Expense in 2014 (Window 1) + $900 deposit receipt in 2026 (Window 2) -> span > 3,660 days!
            conn.exec_driver_sql(
                "INSERT INTO expenses ("
                "id, idempotency_key, request_fingerprint, property_id, category_id, payee_name, "
                "paid_by_kind, paid_on, amount_minor, currency_code, description, created_at, updated_at) VALUES "
                "(?, '10000000-0000-4000-8000-000000000701', ?, ?, ?, 'Old Vendor', 'local_operator', "
                "'2014-01-15', 15000, 'USD', 'Historic repair', '2014-01-15T00:00:00Z', '2014-01-15T00:00:00Z')",
                (EXPENSE_300, FP64, PROP_1, CAT_REP),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_accounts ("
                "id, lease_id, lease_term_id, property_id, space_id, agreed_amount_minor, "
                "currency_code, created_at, updated_at) VALUES "
                "(?, ?, ?, ?, ?, 90000, 'USD', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (DEP_ACC_1, LEASE_1, TERM_1, PROP_1, SPACE_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_receipts ("
                "id, account_id, idempotency_key, request_fingerprint, received_on, amount_minor, "
                "currency_code, received_by_kind, created_at) VALUES "
                "(?, ?, '10000000-0000-4000-8000-000000000702', ?, '2026-02-01', 90000, 'USD', "
                "'local_operator', '2026-02-01T00:00:00Z')",
                (DEP_REC_900, DEP_ACC_1, FP64),
            )
    finally:
        engine.dispose()

    store, spool, cap, registry, executor, snap_port = _make_harness(tmp_path, biz_db)
    try:
        plan = registry.plan_selection(["money/financial_activity"])
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-multi-window",
                plan=plan,
                reserved_bytes=65_536,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        op = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 100)
        assert op is not None and op.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))), "r"
        ) as zf:
            readme = zf.read("README.txt").decode("utf-8")
            assert "Expenses paid: 150.00" in readme
            # $900 obligation reconciled ONCE across 2 date windows (NEVER $1800.00)!
            assert "Net recorded deposit obligation: 900.00" in readme
            assert "Deposit obligations (positive accounts): 900.00" in readme
    finally:
        store.close()


def test_money_zero_vs_unavailable_partial_isolation_and_blocked_modules(tmp_path: Path) -> None:
    """Acceptance Example 7 + Zero vs Unavailable + Money-only failure + read-blocked checks."""
    # Empty workspace (valid 0 properties, 0 money records)
    biz_db = tmp_path / "empty.sqlite"
    _init_db(biz_db)
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
                "VALUES (1, ?, 1, '2026-01-01T00:00:00Z')",
                (WS_ID,),
            )
    finally:
        engine.dispose()

    # 1. Valid empty Money -> header-only CSV (row_count=0) + explicit 0.00 totals!
    store, spool, cap, registry, executor, snap_port = _make_harness(tmp_path / "z", biz_db)
    try:
        plan_z = registry.plan_selection(["portfolio/properties", "money/financial_activity"])
        op_z = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-valid-zero",
                plan=plan_z,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker_z = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker_z.execute_operation(op_z).final_state == ExportJobState.COMPLETE
        rec_z = store.get_operation(WS_ID, op_z, now_ms=BASE_MS + 100)
        assert rec_z is not None and rec_z.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_z, rec_z.artifact_handle))), "r"
        ) as zf_z:
            assert _parse_csv(zf_z, "money/financial_activity.csv") == []
            summary_z = {r["dataset"]: r for r in _parse_csv(zf_z, "export_summary.csv")}
            assert summary_z["money/financial_activity"]["row_count"] == "0"
            assert "Rent received: 0.00" in zf_z.read("README.txt").decode("utf-8")
        store.delete_artifact(
            WS_ID,
            op_z,
            actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=MEMBER_A),
            now_ms=BASE_MS + 150,
            release_reservation=True,
        )
    finally:
        store.close()

    # 2. Acceptance Example 7: Reconciliation fails alongside valid empty Properties!
    def _failing_reconcile(_conn, _ctx, _acc):
        raise ExportSerializationError("money_reconciliation_failed", "Simulated mismatch.")

    store_f, spool_f, cap_f, reg_f, exec_f, snap_f = _make_harness(
        tmp_path / "fail", biz_db, reconcile_fn=_failing_reconcile
    )
    try:
        plan_p = reg_f.plan_selection(["portfolio/properties", "money/financial_activity"])
        op_p = store_f.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-partial-money-fail",
                plan=plan_p,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker_p = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store_f, snapshot_port=snap_f, capacity=cap_f, executor=exec_f),
        )
        assert worker_p.execute_operation(op_p).final_state == ExportJobState.PARTIAL
        rec_p = store_f.get_operation(WS_ID, op_p, now_ms=BASE_MS + 100)
        assert rec_p is not None and rec_p.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool_f.iter_artifact_chunks(op_p, rec_p.artifact_handle))), "r"
        ) as zf_p:
            assert "portfolio/properties.csv" in zf_p.namelist()
            assert _parse_csv(zf_p, "portfolio/properties.csv") == []
            assert "money/financial_activity.csv" not in zf_p.namelist()
            summary_p = {r["dataset"]: r for r in _parse_csv(zf_p, "export_summary.csv")}
            assert summary_p["money/financial_activity"]["status"] == "failed"
            assert (
                summary_p["money/financial_activity"]["reason_code"]
                == "money_reconciliation_failed"
            )
            readme_p = zf_p.read("README.txt").decode("utf-8")
            assert readme_p.startswith("PARTIAL")
            assert "Rent received:" not in readme_p
            assert (
                "Financial activity is missing and no financial totals are available." in readme_p
            )

        # 3. Money-only failure -> FAILED with zero published artifact!
        plan_m = reg_f.plan_selection(["money/financial_activity"])
        op_m = store_f.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-money-only-fail",
                plan=plan_m,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS + 200,
        ).operation.operation_id
        worker_m = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 250),
            ExportWorkerDeps(store=store_f, snapshot_port=snap_f, capacity=cap_f, executor=exec_f),
        )
        res_m = worker_m.execute_operation(op_m)
        assert res_m.final_state == ExportJobState.FAILED
        assert res_m.reason_code == "money_reconciliation_failed"
    finally:
        store_f.close()

    # 4. Read-blocked enforcement on FinancialActivityExportReader
    fin_readers, _, _ = build_finance_export_components()
    reader = fin_readers["money/financial_activity"]
    ro = create_sqlite_engine(biz_db, read_only=True)
    try:
        with ro.connect() as conn:
            for mod in ("finance", "owner_accounting", "portfolio", "leases"):
                ctx = SnapshotContext(
                    workspace_id=WS_ID,
                    workspace_generation="1",
                    as_of_utc="2026-03-15T18:00:00Z",
                    format_version="1.0",
                    disclosures=DisclosureOptions(),
                    read_blocked_modules=frozenset({mod}),
                )
                with pytest.raises(ExportSerializationError) as exc:
                    list(
                        reader.read_batches(
                            conn,
                            ctx,
                            DatasetReadScope("money/financial_activity", SelectionOrigin.SELECTED),
                        )
                    )
                assert exc.value.code == "source_module_read_blocked"
    finally:
        ro.dispose()


def test_money_negative_obligation_voided_settlement_refund_real_mismatch_and_parties_blocked(
    tmp_path: Path,
) -> None:
    """Verify retained refund on voided settlement, negative obligation disclosure, parties-blocked warning & real reconciliation failure."""
    biz_db = tmp_path / "neg.sqlite"
    _init_db(biz_db)
    void_set_id = "92000000-0000-4000-8000-000000000099"
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            _seed_core_entities(conn)
            # Account 1: $500 received, settlement voided, retained $600 refund -> -$100 negative obligation!
            # Account 2: $900 received -> +$900 positive obligation! Net = +$800.
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_accounts ("
                "id, lease_id, lease_term_id, property_id, space_id, agreed_amount_minor, "
                "currency_code, created_at, updated_at) VALUES "
                "(?, ?, ?, ?, ?, 50000, 'USD', '2025-12-15T00:00:00Z', '2025-12-15T00:00:00Z'),"
                "(?, ?, ?, ?, ?, 90000, 'USD', '2024-12-15T00:00:00Z', '2024-12-15T00:00:00Z')",
                (
                    DEP_ACC_1,
                    LEASE_1,
                    TERM_1,
                    PROP_1,
                    SPACE_1,
                    DEP_ACC_2,
                    LEASE_2,
                    TERM_2,
                    PROP_ARCH,
                    SPACE_2,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_receipts ("
                "id, account_id, idempotency_key, request_fingerprint, received_on, amount_minor, "
                "currency_code, received_from_party_id, received_from_name, received_by_kind, created_at) VALUES "
                "(?, ?, '10000000-0000-4000-8000-000000000801', ?, '2026-01-01', 50000, 'USD', ?, 'Alice Tenant', 'local_operator', '2026-01-01T00:00:00Z'),"
                "(?, ?, '10000000-0000-4000-8000-000000000802', ?, '2025-01-01', 90000, 'USD', ?, 'Alice Tenant', 'local_operator', '2025-01-01T00:00:00Z')",
                (DEP_REC_500, DEP_ACC_1, FP64, TENANT_1, DEP_REC_900, DEP_ACC_2, FP64, TENANT_1),
            )
            # Voided settlement whose retained $600 refund MUST still be counted!
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_settlements ("
                "id, account_id, status, settlement_due_on, receipt_total_minor, credit_total_minor, "
                "deduction_total_minor, refund_due_minor, tenant_owes_minor, deficiency_acknowledged, "
                "dispute_status, approved_at, voided_at, void_reason, created_at, updated_at) VALUES "
                "(?, ?, 'voided', '2026-03-31', 50000, 0, 0, 50000, 0, 0, 'none', "
                "'2026-02-01T18:00:00Z', '2026-02-10T18:00:00Z', 'Superseded', '2026-02-01T00:00:00Z', '2026-02-10T18:00:00Z')",
                (void_set_id, DEP_ACC_1),
            )
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_refunds ("
                "id, account_id, authorized_by_settlement_id, idempotency_key, request_fingerprint, "
                "recipient_party_id, recipient_name, paid_on, amount_minor, currency_code, "
                "delivery_status, notes, created_at) VALUES "
                "(?, ?, ?, '10000000-0000-4000-8000-000000000803', ?, ?, 'Alice Tenant', '2026-02-05', "
                "60000, 'USD', 'cleared', 'Over-refunded note', '2026-02-05T00:00:00Z')",
                (DEP_REF_100, DEP_ACC_1, void_set_id, FP64, TENANT_1),
            )
    finally:
        engine.dispose()

    # 1. Parties read-blocked + include_private_notes=True: retains voided-settlement refund,
    # separates +900.00 / -100.00 obligations, blanks party names with optional_enrichment_unavailable!
    store, spool, cap, registry, executor, snap_port = _make_harness(
        tmp_path / "neg_run", biz_db, read_blocked=frozenset({"parties"})
    )
    try:
        plan = registry.plan_selection(
            ["money/financial_activity"],
            disclosures=DisclosureOptions(include_private_notes=True),
        )
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-neg-parties-blocked",
                plan=plan,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        rec = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 100)
        assert rec is not None and rec.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_id, rec.artifact_handle))), "r"
        ) as zf:
            rows = {
                (r["record_type"], r["record_id"], r["activity_type"]): r
                for r in _parse_csv(zf, "money/financial_activity.csv")
            }
            ref_row = rows[("security_deposit_refund", DEP_REF_100, "deposit_refunded")]
            assert ref_row["money_out"] == "600.00"
            assert ref_row["deposit_obligation"] == "-600.00"
            assert ref_row["recipient_name"] == ""
            assert ref_row["notes"] == "Over-refunded note"
            summary = {r["dataset"]: r for r in _parse_csv(zf, "export_summary.csv")}
            assert int(summary["money/financial_activity"]["warning_count"]) >= 1
            readme = zf.read("README.txt").decode("utf-8")
            assert "Deposit obligations (positive accounts): 900.00" in readme
            assert "Deposit obligations (negative accounts): -100.00" in readme
            assert "Net recorded deposit obligation: 800.00" in readme
            assert "1 deposit account(s) have a negative obligation" in readme
            assert "optional_enrichment_unavailable" in readme
    finally:
        store.close()

    # 2. Real reconciliation failure: approved settlement header claims $50 deduction with 0 deduction items!
    engine2 = create_sqlite_engine(biz_db)
    try:
        with engine2.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO security_deposit_settlements ("
                "id, account_id, status, settlement_due_on, receipt_total_minor, credit_total_minor, "
                "deduction_total_minor, refund_due_minor, tenant_owes_minor, deficiency_acknowledged, "
                "dispute_status, approved_at, created_at, updated_at) VALUES "
                "(?, ?, 'approved', '2026-03-31', 90000, 0, 5000, 85000, 0, 0, 'none', "
                "'2026-03-01T18:00:00Z', '2026-03-01T00:00:00Z', '2026-03-01T18:00:00Z')",
                (DEP_SET_1, DEP_ACC_2),
            )
    finally:
        engine2.dispose()

    store2, spool2, cap2, reg2, exec2, snap2 = _make_harness(tmp_path / "real_mismatch", biz_db)
    try:
        plan2 = reg2.plan_selection(["portfolio/properties", "money/financial_activity"])
        op2 = store2.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-real-reconcile-mismatch",
                plan=plan2,
                reserved_bytes=32_768,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker2 = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store2, snapshot_port=snap2, capacity=cap2, executor=exec2),
        )
        assert worker2.execute_operation(op2).final_state == ExportJobState.PARTIAL
        rec2 = store2.get_operation(WS_ID, op2, now_ms=BASE_MS + 100)
        assert rec2 is not None and rec2.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool2.iter_artifact_chunks(op2, rec2.artifact_handle))), "r"
        ) as zf2:
            assert "money/financial_activity.csv" not in zf2.namelist()
            assert "portfolio/properties.csv" in zf2.namelist()
            s2 = {r["dataset"]: r for r in _parse_csv(zf2, "export_summary.csv")}
            assert s2["money/financial_activity"]["reason_code"] == "money_reconciliation_failed"
            assert "Rent received:" not in zf2.read("README.txt").decode("utf-8")
    finally:
        store2.close()


def test_money_inconsistent_funding_per_account_mismatch_orphans_private_notes_and_coverage(
    tmp_path: Path,
) -> None:
    """Verify A10-01/A10-02/A10-04: funding defects, per-account mismatch, non-USD/orphans, private notes & coverage."""
    biz_db = tmp_path / "a10_controls.sqlite"
    _seed_acceptance_fixtures_db(biz_db)
    # Add an operator_coverage_reviews row for SPACE_1 rent!
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO operator_coverage_reviews ("
                "id, subject_kind, subject_id, area, time_zone, evidence_revision, basis, reason, "
                "idempotency_key, request_fingerprint, request_json, result_json, correlation_id, created_at) "
                "VALUES ('98000000-0000-4000-8000-000000000001', 'space', ?, 'rent', 'America/Los_Angeles', "
                "?, 'acknowledged', 'Historical gap reviewed', '98000000-0000-4000-8000-000000000002', "
                "?, '{}', '{}', '98000000-0000-4000-8000-000000000003', '2026-03-01T00:00:00Z')",
                (SPACE_1, FP64, FP64),
            )
    finally:
        engine.dispose()

    # 1. include_private_notes=True exposes † description/notes across Money rows + coverage_status + caveat!
    store, spool, cap, registry, executor, snap_port = _make_harness(tmp_path / "priv_cov", biz_db)
    try:
        plan = registry.plan_selection(
            ["money/financial_activity"],
            disclosures=DisclosureOptions(include_private_notes=True),
        )
        op_id = store.admit_operation(
            AdmitOperationRequest(
                workspace_id=WS_ID,
                workspace_generation=1,
                initiating_member_id=MEMBER_A,
                authority_revision=1,
                raw_request_key="a10-priv-and-cov",
                plan=plan,
                reserved_bytes=65_536,
                actor_kind=ExportActorKind.PRIMARY,
            ),
            now_ms=BASE_MS,
        ).operation.operation_id
        worker = SupervisedExportWorker(
            ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: BASE_MS + 50),
            ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
        )
        assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
        rec = store.get_operation(WS_ID, op_id, now_ms=BASE_MS + 100)
        assert rec is not None and rec.artifact_handle is not None
        with zipfile.ZipFile(
            io.BytesIO(b"".join(spool.iter_artifact_chunks(op_id, rec.artifact_handle))), "r"
        ) as zf:
            rows = {
                (r["record_type"], r["record_id"], r["activity_type"]): r
                for r in _parse_csv(zf, "money/financial_activity.csv")
            }
            assert (
                rows[("expense", EXPENSE_300, "expense_paid")]["description"] == "Sink leak repair"
            )
            assert rows[("expense", EXPENSE_300, "expense_paid")]["notes"] == "Private exp note"
            assert (
                rows[("late_fee_assessment", LF_ASSESS_1, "fee_assessed")]["notes"]
                == "Private fee note"
            )
            assert rows[("rent_receipt", RR_1000, "rent_received")]["notes"] == "Private rent note"
            assert (
                rows[("rent_receipt", RR_1000, "rent_received")]["coverage_status"]
                == "acknowledged"
            )
            assert (
                rows[("security_deposit_credit", DEP_CRED_10, "deposit_credit")]["description"]
                == "Statutory deposit interest"
            )
            assert (
                rows[("security_deposit_deduction", DEP_DED_RENT, "deposit_deduction")][
                    "description"
                ]
                == "Applied to Jan rent"
            )
            assert (
                rows[("security_deposit_deduction", DEP_DED_RENT, "deposit_deduction")]["notes"]
                == "Lease clause 5"
            )
            assert (
                rows[("security_deposit_transfer", DEP_TR_400, "deposit_transfer")]["notes"]
                == "Renewal carryover"
            )
            readme = zf.read("README.txt").decode("utf-8")
            assert "operator coverage review notes" in readme
    finally:
        store.close()

    # 2. Per-account reconciliation catches offsetting cross-account discrepancies!
    ctx = SnapshotContext(
        workspace_id=WS_ID,
        workspace_generation="1",
        as_of_utc="2026-03-15T18:00:00Z",
        format_version="1.0",
        disclosures=DisclosureOptions(),
        read_blocked_modules=frozenset(),
    )
    ro = create_sqlite_engine(biz_db, read_only=True)
    try:
        with ro.connect() as conn:
            _, _, acc = extract_financial_activity_rows(conn, ctx)
            # Offset DEP_ACC_1 (+$100) and DEP_ACC_2 (-$100) so portfolio positive/net stay identical!
            acc.account_totals[DEP_ACC_1].obligation += 10_000
            acc.account_totals[DEP_ACC_2].obligation -= 10_000
            with pytest.raises(ExportSerializationError) as exc:
                reconcile_money_export(conn, ctx, acc)
            assert exc.value.code == "money_reconciliation_failed"
    finally:
        ro.dispose()

    # 3. Inconsistent deposit funding (a): approved settlement deduction pointing to voided late_fee_receipt!
    bad_funding_a = tmp_path / "bad_funding_a.sqlite"
    _seed_acceptance_fixtures_db(bad_funding_a)
    raw = sqlite3.connect(bad_funding_a)
    try:
        raw.execute(
            "UPDATE late_fee_receipts SET voided_at='2026-03-02T00:00:00Z', void_reason='Voided' WHERE id=?",
            (LF_REC_INT,),
        )
        raw.commit()
    finally:
        raw.close()
    ro = create_sqlite_engine(bad_funding_a, read_only=True)
    try:
        with ro.connect() as conn:
            _, _, acc = extract_financial_activity_rows(conn, ctx)
            with pytest.raises(ExportSerializationError) as exc:
                reconcile_money_export(conn, ctx, acc)
            assert exc.value.code == "money_reconciliation_failed"
    finally:
        ro.dispose()

    # 4. Inconsistent deposit funding (b): voided settlement pointing to an active late_fee_receipt!
    bad_funding_b = tmp_path / "bad_funding_b.sqlite"
    _seed_acceptance_fixtures_db(bad_funding_b)
    raw = sqlite3.connect(bad_funding_b)
    try:
        raw.execute(
            "UPDATE security_deposit_settlements "
            "SET status='voided', voided_at='2026-03-02T00:00:00Z', void_reason='Voided' WHERE id=?",
            (DEP_SET_1,),
        )
        raw.commit()
    finally:
        raw.close()
    ro = create_sqlite_engine(bad_funding_b, read_only=True)
    try:
        with ro.connect() as conn:
            _, _, acc = extract_financial_activity_rows(conn, ctx)
            with pytest.raises(ExportSerializationError) as exc:
                reconcile_money_export(conn, ctx, acc)
            assert exc.value.code == "money_reconciliation_failed"
    finally:
        ro.dispose()

    # 5. Non-USD currency / orphan reference on rent_expectations, prepaid_checks, and security_deposit_transfers!
    for table, sql in (
        (
            "rent_expectations",
            f"UPDATE rent_expectations SET currency_code='CAD' WHERE id='{EXP_JAN}'",
        ),
        ("prepaid_checks", f"UPDATE prepaid_checks SET currency_code='EUR' WHERE id='{CHK_SCHED}'"),
        (
            "security_deposit_transfers",
            f"UPDATE security_deposit_transfers SET from_account_id='90000000-0000-4000-8000-000000000999' WHERE id='{DEP_TR_400}'",
        ),
    ):
        tampered = tmp_path / f"tampered_{table}.sqlite"
        _seed_acceptance_fixtures_db(tampered)
        raw = sqlite3.connect(tampered)
        try:
            raw.execute("PRAGMA foreign_keys=OFF")
            raw.execute("PRAGMA ignore_check_constraints=ON")
            raw.execute(sql)
            raw.commit()
        finally:
            raw.close()
        ro = create_sqlite_engine(tampered, read_only=True)
        try:
            with ro.connect() as conn:
                _, _, acc = extract_financial_activity_rows(conn, ctx)
                with pytest.raises(ExportSerializationError) as exc:
                    reconcile_money_export(conn, ctx, acc)
                assert exc.value.code == "money_reconciliation_failed"
        finally:
            ro.dispose()
