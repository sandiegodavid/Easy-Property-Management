"""Slice A9 tests: Leases, terms, recurring charges, participants, notes, renewals & termination."""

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
MEMBER_UNREF = "22222222-2222-4222-8222-222222222299"

PROP_LA = "10000000-0000-4000-8000-000000000001"
PROP_TYO = "10000000-0000-4000-8000-000000000002"
PROP_UNUSED = "10000000-0000-4000-8000-000000000099"
SPACE_LA = "20000000-0000-4000-8000-000000000001"
SPACE_TYO = "20000000-0000-4000-8000-000000000002"
SPACE_UNUSED = "20000000-0000-4000-8000-000000000099"

TENANT_1 = "30000000-0000-4000-8000-000000000001"
TENANT_2 = "30000000-0000-4000-8000-000000000002"
PARTY_UNUSED = "30000000-0000-4000-8000-000000000099"

LEASE_LA_ACTIVE = "50000000-0000-4000-8000-000000000001"
LEASE_TYO_ACTIVE = "50000000-0000-4000-8000-000000000002"
LEASE_ENDED = "50000000-0000-4000-8000-000000000003"
LEASE_TERMINATED = "50000000-0000-4000-8000-000000000004"
LEASE_HOLDOVER = "50000000-0000-4000-8000-000000000005"
LEASE_DRAFT = "50000000-0000-4000-8000-000000000006"

TERM_LA_HIST = "51000000-0000-4000-8000-000000000001"
TERM_LA_CURR = "51000000-0000-4000-8000-000000000002"
TERM_LA_SCHED = "51000000-0000-4000-8000-000000000003"
TERM_TYO_HIST = "51000000-0000-4000-8000-000000000004"
TERM_TYO_CURR = "51000000-0000-4000-8000-000000000005"
TERM_END_OLD = "51000000-0000-4000-8000-000000000006"
TERM_END_FINAL = "51000000-0000-4000-8000-000000000007"
TERM_EARLY_FINAL = "51000000-0000-4000-8000-000000000008"
TERM_EARLY_NEVER = "51000000-0000-4000-8000-000000000009"
TERM_HOLDOVER = "51000000-0000-4000-8000-000000000010"
TERM_DRAFT = "51000000-0000-4000-8000-000000000011"

CHG_HIST = "52000000-0000-4000-8000-000000000001"
CHG_CURR_PET = "52000000-0000-4000-8000-000000000002"
CHG_CURR_PARK = "52000000-0000-4000-8000-000000000003"
CHG_SCHED = "52000000-0000-4000-8000-000000000004"

PART_1 = "53000000-0000-4000-8000-000000000001"
PART_2 = "53000000-0000-4000-8000-000000000002"

NOTE_ORIG = "54000000-0000-4000-8000-000000000001"
NOTE_CORR = "54000000-0000-4000-8000-000000000002"
NOTE_LOCAL = "54000000-0000-4000-8000-000000000003"
NOTE_SYS = "54000000-0000-4000-8000-000000000004"

RENEWAL_1 = "55000000-0000-4000-8000-000000000001"

CASE_REPL = "56000000-0000-4000-8000-000000000001"
CASE_DECLINED = "56000000-0000-4000-8000-000000000002"
PROP_V1_COUNTERED = "57000000-0000-4000-8000-000000000001"
PROP_V2_ACCEPTED = "57000000-0000-4000-8000-000000000002"
PROP_V3_OPEN = "57000000-0000-4000-8000-000000000003"
PROP_D1_COUNTERED = "57000000-0000-4000-8000-000000000004"
PROP_D2_REJECTED = "57000000-0000-4000-8000-000000000005"

BASE_MS = 1_767_000_000_000
AS_OF_UTC = datetime(2026, 12, 30, 3, 0, 0, tzinfo=UTC)


def _seed_leases_db(biz_db: Path) -> None:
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
                "INSERT INTO workspace_member_profiles ("
                "member_id, display_name, status_label, created_at, updated_at, archived_at) VALUES "
                "(?, 'Primary Ops', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL),"
                "(?, 'Unreferenced Staff', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL)",
                (MEMBER_A, MEMBER_UNREF),
            )
            conn.exec_driver_sql(
                "INSERT INTO properties ("
                "id, display_name, address_line_1, city, country_code, time_zone, status, "
                "created_at, updated_at, property_type, inventory_layout, property_revision) VALUES "
                "(?, 'LA House', '100 Sunset', 'Los Angeles', 'US', 'America/Los_Angeles', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 'single_family_home', 'single_space', 1),"
                "(?, 'Tokyo Office', '1-1 Shibuya', 'Tokyo', 'JP', 'Asia/Tokyo', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 'office', 'whole_office', 1),"
                "(?, 'Unused Property', '999 Empty Rd', 'Austin', 'US', 'America/Chicago', 'active', "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 'single_family_home', 'single_space', 1)",
                (PROP_LA, PROP_TYO, PROP_UNUSED),
            )
            conn.exec_driver_sql(
                "INSERT INTO spaces ("
                "id, property_id, display_name, normalized_name, space_kind, status, status_revision, "
                "created_at, updated_at) VALUES "
                "(?, ?, 'Main Home', 'main home', 'whole_home', 'active', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
                "(?, ?, 'Shibuya Floor', 'shibuya floor', 'whole_office', 'active', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
                "(?, ?, 'Unused Space', 'unused space', 'whole_home', 'active', 1, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (SPACE_LA, PROP_LA, SPACE_TYO, PROP_TYO, SPACE_UNUSED, PROP_UNUSED),
            )
            conn.exec_driver_sql(
                "INSERT INTO parties (id, party_kind, display_name, created_at, updated_at, archived_at, revision) VALUES "
                "(?, 'individual', 'Alice Tenant', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, 'individual', 'Bob CoTenant', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1),"
                "(?, 'individual', 'Unused Party', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL, 1)",
                (TENANT_1, TENANT_2, PARTY_UNUSED),
            )
            conn.exec_driver_sql(
                "INSERT INTO tenant_profiles ("
                "party_id, preferred_contact_method_id, do_not_contact, official_ids_json, "
                "revision, notes, created_at, updated_at, archived_at) VALUES "
                "(?, NULL, 0, '[]', 1, NULL, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL),"
                "(?, NULL, 0, '[]', 1, NULL, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL)",
                (TENANT_1, TENANT_2),
            )
            conn.exec_driver_sql(
                "INSERT INTO leases ("
                "id, lease_revision, space_id, lease_kind, status, contract_starts_on, contract_ends_on, "
                "occupancy_starts_on, executed_on, actual_move_out_on, end_reason, notes, created_at, updated_at, "
                "utilities, max_occupants, pet_policy, smoking_policy, subletting_policy, short_stay_policy, "
                "renters_insurance_required, renters_insurance_min_liability_minor, early_termination_terms, policy_notes) VALUES "
                "(?, 1, ?, 'residential', 'executed', '2025-01-01', '2027-12-30', '2025-01-01', '2024-12-15', NULL, NULL, "
                "'Private lease note', '2025-01-01T00:00:00Z', '2026-01-01T00:00:00Z', "
                '\'{"water":"included_in_rent","electricity":"tenant_paid"}\', 4, \'allowed_with_approval\', '
                "'not_allowed', 'with_written_consent', 'not_allowed', 1, 10000000, "
                "'60 days notice plus 1 month fee', 'Private policy note'),"
                "(?, 1, ?, 'commercial', 'executed', '2026-01-01', '2027-12-30', '2026-01-01', '2025-12-20', NULL, NULL, "
                "NULL, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', '{}', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),"
                "(?, 1, ?, 'residential', 'ended', '2025-01-01', '2026-07-01', '2025-01-01', '2024-12-20', '2026-06-30', "
                "'contract_completed', NULL, '2025-01-01T00:00:00Z', '2026-07-01T00:00:00Z', '{}', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),"
                "(?, 1, ?, 'residential', 'terminated', '2026-01-01', '2027-01-01', '2026-01-01', '2025-12-20', '2026-05-15', "
                "'early_termination', NULL, '2026-01-01T00:00:00Z', '2026-05-15T00:00:00Z', '{}', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),"
                "(?, 1, ?, 'residential', 'executed', '2025-01-01', '2026-01-01', '2025-01-01', '2024-12-10', NULL, NULL, "
                "NULL, '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z', '{}', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL),"
                "(?, 1, ?, 'residential', 'draft', '2027-02-01', NULL, '2027-02-01', NULL, NULL, NULL, "
                "NULL, '2026-12-20T00:00:00Z', '2026-12-20T00:00:00Z', '{}', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL)",
                (
                    LEASE_LA_ACTIVE,
                    SPACE_LA,
                    LEASE_TYO_ACTIVE,
                    SPACE_TYO,
                    LEASE_ENDED,
                    SPACE_LA,
                    LEASE_TERMINATED,
                    SPACE_LA,
                    LEASE_HOLDOVER,
                    SPACE_LA,
                    LEASE_DRAFT,
                    SPACE_LA,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_term_versions ("
                "id, lease_id, effective_on, ends_on, base_rent_minor, currency_code, "
                "payment_frequency, payment_due_day, agreed_security_deposit_minor, created_at, "
                "proration_method, notice_clause, end_of_term_behavior, deposit_return_window_days, "
                "deposit_interest_rate_basis_points, deposit_rule_reference) VALUES "
                "(?, ?, '2025-01-01', '2026-01-01', 210000, 'USD', 'monthly', 1, 210000, '2025-01-01T00:00:00Z', "
                "'actual_days', 'Old notice', 'fixed_end', 21, 100, 'CA Civil 1950.5'),"
                "(?, ?, '2026-01-01', '2026-12-30', 220000, 'USD', 'monthly', 1, 220000, '2026-01-01T00:00:00Z', "
                "'actual_days', '30 days written notice', 'month_to_month', 21, 150, 'CA Civil 1950.5'),"
                "(?, ?, '2026-12-30', '2027-12-30', 235000, 'USD', 'monthly', 1, 220000, '2026-11-01T00:00:00Z', "
                "'thirty_day_month', '60 days written notice', 'renewal_required', 21, 200, 'CA Civil 1950.5'),"
                "(?, ?, '2026-01-01', '2026-12-30', 500000, 'JPY', 'monthly', 1, 500000, '2026-01-01T00:00:00Z', "
                "'actual_days', NULL, 'fixed_end', NULL, NULL, NULL),"
                "(?, ?, '2026-12-30', '2027-12-30', 520000, 'JPY', 'monthly', 1, 500000, '2026-11-01T00:00:00Z', "
                "'actual_days', NULL, 'fixed_end', NULL, NULL, NULL),"
                "(?, ?, '2025-01-01', '2026-01-01', 180000, 'USD', 'monthly', 1, 180000, '2025-01-01T00:00:00Z', "
                "'actual_days', NULL, 'fixed_end', NULL, NULL, NULL),"
                "(?, ?, '2026-01-01', '2026-07-01', 190000, 'USD', 'monthly', 1, 180000, '2026-01-01T00:00:00Z', "
                "'actual_days', NULL, 'fixed_end', NULL, NULL, NULL),"
                "(?, ?, '2026-01-01', '2026-07-01', 200000, 'USD', 'monthly', 1, 200000, '2026-01-01T00:00:00Z', "
                "'actual_days', NULL, 'fixed_end', NULL, NULL, NULL),"
                "(?, ?, '2026-07-01', '2027-01-01', 215000, 'USD', 'monthly', 1, 200000, '2026-01-01T00:00:00Z', "
                "'actual_days', NULL, 'fixed_end', NULL, NULL, NULL),"
                "(?, ?, '2025-01-01', '2026-01-01', 175000, 'USD', 'monthly', 1, 175000, '2025-01-01T00:00:00Z', "
                "'actual_days', NULL, 'month_to_month', NULL, NULL, NULL),"
                "(?, ?, '2027-02-01', NULL, 240000, 'USD', 'weekly', NULL, 0, '2026-12-20T00:00:00Z', "
                "'none', NULL, NULL, NULL, NULL, NULL)",
                (
                    TERM_LA_HIST,
                    LEASE_LA_ACTIVE,
                    TERM_LA_CURR,
                    LEASE_LA_ACTIVE,
                    TERM_LA_SCHED,
                    LEASE_LA_ACTIVE,
                    TERM_TYO_HIST,
                    LEASE_TYO_ACTIVE,
                    TERM_TYO_CURR,
                    LEASE_TYO_ACTIVE,
                    TERM_END_OLD,
                    LEASE_ENDED,
                    TERM_END_FINAL,
                    LEASE_ENDED,
                    TERM_EARLY_FINAL,
                    LEASE_TERMINATED,
                    TERM_EARLY_NEVER,
                    LEASE_TERMINATED,
                    TERM_HOLDOVER,
                    LEASE_HOLDOVER,
                    TERM_DRAFT,
                    LEASE_DRAFT,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_term_recurring_charges ("
                "id, lease_term_id, charge_kind, label, amount_minor, prorate, sort_order, created_at) VALUES "
                "(?, ?, 'parking', 'Old Parking', 10000, 1, 0, '2025-01-01T00:00:00Z'),"
                "(?, ?, 'pet_rent', 'Cat Pet Rent', 5000, 1, 1, '2026-01-01T00:00:00Z'),"
                "(?, ?, 'parking', 'Garage Stall A', 12500, 0, 2, '2026-01-01T00:00:00Z'),"
                "(?, ?, 'storage', 'Storage Locker', 7500, 1, 0, '2026-11-01T00:00:00Z')",
                (
                    CHG_HIST,
                    TERM_LA_HIST,
                    CHG_CURR_PET,
                    TERM_LA_CURR,
                    CHG_CURR_PARK,
                    TERM_LA_CURR,
                    CHG_SCHED,
                    TERM_LA_SCHED,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_participants ("
                "id, lease_id, tenant_party_id, participant_role, starts_on, ends_on, notes, created_at, updated_at) VALUES "
                "(?, ?, ?, 'primary_tenant', '2025-01-01', NULL, 'Primary private note', '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z'),"
                "(?, ?, ?, 'co_tenant', '2025-01-01', '2026-10-01', 'Co-tenant moved early', '2025-01-01T00:00:00Z', '2026-10-01T00:00:00Z')",
                (PART_1, LEASE_LA_ACTIVE, TENANT_1, PART_2, LEASE_LA_ACTIVE, TENANT_2),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_operating_notes ("
                "id, lease_id, category, effective_on, note, source_reference, actor_kind, actor_reference, "
                "recorded_at, supersedes_id, correction_reason) VALUES "
                "(?, ?, 'permission', '2026-02-01', 'Old dog permission', 'Email #1', 'hosted_operator', ?, "
                "'2026-02-01T10:00:00Z', NULL, NULL),"
                "(?, ?, 'permission', '2026-02-01', 'Corrected: 2 cats permitted', 'Email #2', 'hosted_operator', ?, "
                "'2026-02-02T10:00:00Z', ?, 'Fixed pet species'),"
                "(?, ?, 'utilities', '2026-03-01', 'Water meter check note', 'Ticket 12', 'local_operator', NULL, "
                "'2026-03-01T10:00:00Z', NULL, NULL),"
                "(?, ?, 'other', '2026-03-05', 'System migration note', NULL, 'system', 'admin:ops-1', "
                "'2026-03-05T10:00:00Z', NULL, NULL)",
                (
                    NOTE_ORIG,
                    LEASE_LA_ACTIVE,
                    MEMBER_A,
                    NOTE_CORR,
                    LEASE_LA_ACTIVE,
                    MEMBER_A,
                    NOTE_ORIG,
                    NOTE_LOCAL,
                    LEASE_LA_ACTIVE,
                    NOTE_SYS,
                    LEASE_LA_ACTIVE,
                ),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_renewal_options ("
                "id, lease_id, status, proposed_starts_on, proposed_ends_on, notice_due_on, "
                "response_due_on, decided_on, notes, created_at, updated_at) VALUES "
                "(?, ?, 'open', '2027-12-30', '2028-12-30', '2027-10-30', '2027-11-15', NULL, "
                "'Renewal private note', '2026-10-01T00:00:00Z', '2026-10-01T00:00:00Z')",
                (RENEWAL_1, LEASE_LA_ACTIVE),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_termination_cases ("
                "id, lease_id, status, reason, notice_received_on, requested_termination_on, "
                "expected_move_out_on, agreed_termination_on, accepted_on, completed_on, "
                "tenant_explanation, contract_clause_reference, operator_notes, created_at, updated_at) VALUES "
                "(?, ?, 'accepted', 'job_relocation', '2026-10-01', '2026-11-30', '2026-11-30', "
                "'2026-11-30', '2026-10-15', NULL, 'Moving to Seattle', 'Clause 14.2', 'Internal case note', "
                "'2026-10-01T00:00:00Z', '2026-10-15T00:00:00Z'),"
                "(?, ?, 'declined', 'other', '2026-04-01', '2026-05-15', '2026-05-15', "
                "NULL, NULL, NULL, 'Requested early exit', 'Clause 14.1', 'Declined internal note', "
                "'2026-04-01T00:00:00Z', '2026-04-10T00:00:00Z')",
                (CASE_REPL, LEASE_LA_ACTIVE, CASE_DECLINED, LEASE_TERMINATED),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_termination_proposals ("
                "id, termination_case_id, proposal_version, proposed_termination_on, expected_move_out_on, "
                "rent_responsibility_ends_on, termination_fee_minor, currency_code, fee_waived, "
                "replacement_tenant_condition, access_arrangement, other_terms, response_due_on, "
                "status, decided_on, created_at) VALUES "
                "(?, ?, 1, '2026-11-15', '2026-11-15', '2026-11-15', 200000, 'USD', 0, NULL, 'Key box', "
                "'Initial offer', '2026-10-10', 'countered', '2026-10-08', '2026-10-02T00:00:00Z'),"
                "(?, ?, 2, '2026-11-30', '2026-11-30', '2026-11-30', 150000, 'USD', 0, 'Cooperate with showings', "
                "'24h notice access', 'Broom clean', '2026-10-20', 'accepted', '2026-10-15', '2026-10-08T00:00:00Z'),"
                "(?, ?, 3, '2026-12-15', '2026-12-15', '2026-12-15', 0, 'USD', 1, 'Replacement signed', "
                "'Lockbox code on file', 'Fee waived if replaced', '2026-11-01', 'open', NULL, '2026-10-25T00:00:00Z'),"
                "(?, ?, 1, '2026-05-01', '2026-05-01', '2026-05-01', 100000, 'USD', 0, NULL, NULL, "
                "NULL, '2026-04-05', 'countered', '2026-04-04', '2026-04-02T00:00:00Z'),"
                "(?, ?, 2, '2026-05-15', '2026-05-15', '2026-05-15', 150000, 'USD', 0, NULL, NULL, "
                "'Final offer', '2026-04-12', 'rejected', '2026-04-10', '2026-04-04T00:00:00Z')",
                (
                    PROP_V1_COUNTERED,
                    CASE_REPL,
                    PROP_V2_ACCEPTED,
                    CASE_REPL,
                    PROP_V3_OPEN,
                    CASE_REPL,
                    PROP_D1_COUNTERED,
                    CASE_DECLINED,
                    PROP_D2_REJECTED,
                    CASE_DECLINED,
                ),
            )
    finally:
        engine.dispose()


def _parse_csv(zf: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    rows = list(csv.reader(io.StringIO(zf.read(name).decode("utf-8-sig"), newline="")))
    return [dict(zip(rows[0], r, strict=True)) for r in rows[1:]]


def _build_readers():
    return {
        **build_portfolio_export_readers(),
        **build_parties_export_readers(),
        **build_tenants_export_readers(),
        **build_vendors_export_readers(),
        **build_operator_export_readers(),
        **build_leases_export_readers(),
    }


def _run_and_read_zip(
    store: ExportsStore,
    spool: EncryptedExportSpool,
    cap: FileHostCapacityManager,
    snap_port: SQLiteSnapshotPort,
    executor: ExportPackageExecutor,
    plan,
    *,
    key: str,
    now_ms: int,
) -> bytes:
    op_id = store.admit_operation(
        AdmitOperationRequest(
            workspace_id=WS_ID,
            workspace_generation=1,
            initiating_member_id=MEMBER_A,
            authority_revision=1,
            raw_request_key=key,
            plan=plan,
            reserved_bytes=65_536,
            actor_kind=ExportActorKind.PRIMARY,
        ),
        now_ms=now_ms,
    ).operation.operation_id
    worker = SupervisedExportWorker(
        ExportWorkerConfig(workspace_id=WS_ID, wall_clock_ms=lambda: now_ms + 50),
        ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
    )
    assert worker.execute_operation(op_id).final_state == ExportJobState.COMPLETE
    op = store.get_operation(WS_ID, op_id, now_ms=now_ms + 100)
    assert op is not None and op.artifact_handle is not None
    raw_zip = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
    store.delete_artifact(
        WS_ID,
        op_id,
        actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=MEMBER_A),
        now_ms=now_ms + 150,
        release_reservation=True,
    )
    return raw_zip


def test_leases_category_terms_notes_proposals_privacy_and_leaf_closure(tmp_path: Path) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_leases_db(biz_db)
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
    registry = ExportRegistry(ExportRegistryConfig(readers=_build_readers()))
    executor = ExportPackageExecutor(
        registry, spool, PackageExecutorConfig(workspace_display_name="Cascade Rentals LLC")
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    try:
        # 1. Full Leases category with private_notes=False
        plan = registry.plan_selection(registry.expand_category("leases"))
        raw_zip = _run_and_read_zip(
            store, spool, cap, snap_port, executor, plan, key="a9-leases-default", now_ms=BASE_MS
        )
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            # Leases: signed clauses visible by default, private notes blank, inclusive move-out preserved!
            leases = {r["lease_id"]: r for r in _parse_csv(zf, "leases/leases.csv")}
            assert leases[LEASE_LA_ACTIVE]["contract_ends_on_exclusive"] == "2027-12-30"
            assert leases[LEASE_LA_ACTIVE]["contract_last_included_on"] == "2027-12-29"
            assert leases[LEASE_LA_ACTIVE]["utilities"] == (
                "electricity=tenant_paid, water=included_in_rent"
            )
            assert leases[LEASE_LA_ACTIVE]["renters_insurance_required"] == "TRUE"
            assert leases[LEASE_LA_ACTIVE]["renters_insurance_min_liability"] == "100000.00"
            assert leases[LEASE_LA_ACTIVE]["early_termination_terms"] == (
                "60 days notice plus 1 month fee"
            )
            assert leases[LEASE_LA_ACTIVE]["policy_notes"] == ""
            assert leases[LEASE_LA_ACTIVE]["notes"] == ""
            assert leases[LEASE_ENDED]["actual_move_out_on"] == "2026-06-30"
            assert leases[LEASE_TERMINATED]["actual_move_out_on"] == "2026-05-15"
            assert leases[LEASE_DRAFT]["status"] == "draft"
            assert leases[LEASE_DRAFT]["contract_ends_on_exclusive"] == ""
            assert leases[LEASE_DRAFT]["contract_last_included_on"] == ""

            # Lease terms: timezone-exact current/scheduled, final for ended/terminated/holdover, draft!
            terms = {r["term_id"]: r for r in _parse_csv(zf, "leases/lease_terms.csv")}
            assert set(terms.keys()) == {
                TERM_LA_CURR,
                TERM_LA_SCHED,
                TERM_TYO_CURR,
                TERM_END_FINAL,
                TERM_EARLY_FINAL,
                TERM_HOLDOVER,
                TERM_DRAFT,
            }
            assert terms[TERM_LA_CURR]["state_at_export"] == "current"
            assert terms[TERM_LA_CURR]["last_included_on"] == "2026-12-29"
            assert terms[TERM_LA_CURR]["base_rent"] == "2200.00"
            assert terms[TERM_LA_CURR]["deposit_interest_rate_percent"] == "1.50"
            assert terms[TERM_LA_CURR]["notice_clause"] == "30 days written notice"
            assert terms[TERM_LA_SCHED]["state_at_export"] == "scheduled"
            assert terms[TERM_TYO_CURR]["state_at_export"] == "current"
            assert terms[TERM_END_FINAL]["state_at_export"] == "final"
            assert terms[TERM_EARLY_FINAL]["state_at_export"] == "final"
            assert terms[TERM_HOLDOVER]["state_at_export"] == "final"
            assert terms[TERM_DRAFT]["state_at_export"] == "draft"
            assert terms[TERM_DRAFT]["agreed_security_deposit"] == "0.00"

            # Recurring charges: ONLY for eligible terms (CHG_HIST excluded!), inherits currency_code!
            charges = {r["charge_id"]: r for r in _parse_csv(zf, "leases/recurring_charges.csv")}
            assert set(charges.keys()) == {CHG_CURR_PET, CHG_CURR_PARK, CHG_SCHED}
            assert charges[CHG_CURR_PET]["amount"] == "50.00"
            assert charges[CHG_CURR_PET]["currency_code"] == "USD"
            assert charges[CHG_CURR_PET]["prorate"] == "TRUE"
            assert charges[CHG_CURR_PARK]["prorate"] == "FALSE"

            # Participants: inclusive last_included_on derived from exclusive ends_on, notes blank!
            parts = {
                r["participant_id"]: r for r in _parse_csv(zf, "leases/lease_participants.csv")
            }
            assert parts[PART_1]["tenant_name"] == "Alice Tenant"
            assert parts[PART_1]["ends_on_exclusive"] == ""
            assert parts[PART_1]["last_included_on"] == ""
            assert parts[PART_1]["notes"] == ""
            assert parts[PART_2]["ends_on_exclusive"] == "2026-10-01"
            assert parts[PART_2]["last_included_on"] == "2026-09-30"

            # Operating notes: NOTE_ORIG excluded; MEMBER_A resolved; local & system admin blank!
            notes = {r["note_id"]: r for r in _parse_csv(zf, "leases/lease_operating_notes.csv")}
            assert set(notes.keys()) == {NOTE_CORR, NOTE_LOCAL, NOTE_SYS}
            assert notes[NOTE_CORR]["recorded_by_member_id"] == MEMBER_A
            assert notes[NOTE_CORR]["note"] == ""
            assert notes[NOTE_CORR]["source_reference"] == ""
            assert notes[NOTE_LOCAL]["recorded_by_member_id"] == ""
            assert notes[NOTE_SYS]["recorded_by_member_id"] == ""

            # Minimal referenced workspace_members: ONLY MEMBER_A (never MEMBER_UNREF)!
            members = _parse_csv(zf, "people/workspace_members.csv")
            assert [m["member_id"] for m in members] == [MEMBER_A]

            # Minimal referenced parties & portfolio: never unused property/space/party!
            assert {r["party_id"] for r in _parse_csv(zf, "people/parties.csv")} == {
                TENANT_1,
                TENANT_2,
            }
            assert {r["space_id"] for r in _parse_csv(zf, "portfolio/spaces.csv")} == {
                SPACE_LA,
                SPACE_TYO,
            }
            assert {r["property_id"] for r in _parse_csv(zf, "portfolio/properties.csv")} == {
                PROP_LA,
                PROP_TYO,
            }

            # Renewal options
            renewals = _parse_csv(zf, "leases/renewal_options.csv")
            assert len(renewals) == 1
            assert renewals[0]["option_id"] == RENEWAL_1
            assert renewals[0]["proposed_ends_on_exclusive"] == "2028-12-30"
            assert renewals[0]["notes"] == ""

            # Termination cases: contract_clause_reference visible, private explanations/notes blank!
            cases = {r["case_id"]: r for r in _parse_csv(zf, "leases/termination_cases.csv")}
            assert cases[CASE_REPL]["agreed_termination_on"] == "2026-11-30"
            assert cases[CASE_REPL]["contract_clause_reference"] == "Clause 14.2"
            assert cases[CASE_REPL]["tenant_explanation"] == ""
            assert cases[CASE_REPL]["operator_notes"] == ""

            # Termination proposals: countered suppressed; accepted + pending_unsigned + rejected_unsigned!
            props = {
                r["proposal_id"]: r for r in _parse_csv(zf, "leases/termination_proposals.csv")
            }
            assert set(props.keys()) == {PROP_V2_ACCEPTED, PROP_V3_OPEN, PROP_D2_REJECTED}
            assert props[PROP_V2_ACCEPTED]["status"] == "accepted"
            assert props[PROP_V2_ACCEPTED]["rent_responsibility_ends_on"] == "2026-11-30"
            assert props[PROP_V2_ACCEPTED]["termination_fee"] == "1500.00"
            assert props[PROP_V2_ACCEPTED]["fee_waived"] == "FALSE"
            assert props[PROP_V2_ACCEPTED]["access_arrangement"] == ""
            assert props[PROP_V3_OPEN]["status"] == "pending_unsigned"
            assert props[PROP_V3_OPEN]["termination_fee"] == "0.00"
            assert props[PROP_V3_OPEN]["fee_waived"] == "TRUE"
            assert props[PROP_D2_REJECTED]["status"] == "rejected_unsigned"

        # 2. include_private_notes=True exposes all Leases † fields!
        plan_priv = registry.plan_selection(
            registry.expand_category("leases"),
            disclosures=DisclosureOptions(include_private_notes=True),
        )
        raw_priv = _run_and_read_zip(
            store,
            spool,
            cap,
            snap_port,
            executor,
            plan_priv,
            key="a9-leases-private-on",
            now_ms=BASE_MS + 300,
        )
        with zipfile.ZipFile(io.BytesIO(raw_priv), "r") as zf_priv:
            leases_p = {r["lease_id"]: r for r in _parse_csv(zf_priv, "leases/leases.csv")}
            assert leases_p[LEASE_LA_ACTIVE]["policy_notes"] == "Private policy note"
            assert leases_p[LEASE_LA_ACTIVE]["notes"] == "Private lease note"
            notes_p = {
                r["note_id"]: r for r in _parse_csv(zf_priv, "leases/lease_operating_notes.csv")
            }
            assert notes_p[NOTE_CORR]["note"] == "Corrected: 2 cats permitted"
            assert notes_p[NOTE_CORR]["source_reference"] == "Email #2"
            cases_p = {r["case_id"]: r for r in _parse_csv(zf_priv, "leases/termination_cases.csv")}
            assert cases_p[CASE_REPL]["tenant_explanation"] == "Moving to Seattle"
            assert cases_p[CASE_REPL]["operator_notes"] == "Internal case note"
            props_p = {
                r["proposal_id"]: r for r in _parse_csv(zf_priv, "leases/termination_proposals.csv")
            }
            assert props_p[PROP_V2_ACCEPTED]["access_arrangement"] == "24h notice access"

        # 3. Deep leaf-only closure: leases/recurring_charges pulls ONLY required-only parents!
        plan_leaf = registry.plan_selection(["leases/recurring_charges"])
        raw_leaf = _run_and_read_zip(
            store,
            spool,
            cap,
            snap_port,
            executor,
            plan_leaf,
            key="a9-leaf-recurring-charges",
            now_ms=BASE_MS + 600,
        )
        with zipfile.ZipFile(io.BytesIO(raw_leaf), "r") as zf_leaf:
            assert set(zf_leaf.namelist()) == {
                "README.txt",
                "export_summary.csv",
                "portfolio/properties.csv",
                "portfolio/spaces.csv",
                "leases/leases.csv",
                "leases/lease_terms.csv",
                "leases/recurring_charges.csv",
            }
            req_terms = _parse_csv(zf_leaf, "leases/lease_terms.csv")
            assert [r["term_id"] for r in req_terms] == [TERM_LA_CURR, TERM_LA_SCHED]
            assert all(r["base_rent"] == "" for r in req_terms)
            assert [r["state_at_export"] for r in req_terms] == ["current", "scheduled"]
            req_leases = _parse_csv(zf_leaf, "leases/leases.csv")
            assert [r["lease_id"] for r in req_leases] == [LEASE_LA_ACTIVE]
            assert req_leases[0]["utilities"] == ""
            assert [r["space_id"] for r in _parse_csv(zf_leaf, "portfolio/spaces.csv")] == [
                SPACE_LA
            ]
            assert [r["property_id"] for r in _parse_csv(zf_leaf, "portfolio/properties.csv")] == [
                PROP_LA
            ]

        # 4. Leaf-only leases/termination_proposals pulls required-only termination_cases & leases!
        plan_prop_leaf = registry.plan_selection(["leases/termination_proposals"])
        raw_prop_leaf = _run_and_read_zip(
            store,
            spool,
            cap,
            snap_port,
            executor,
            plan_prop_leaf,
            key="a9-leaf-proposals",
            now_ms=BASE_MS + 900,
        )
        with zipfile.ZipFile(io.BytesIO(raw_prop_leaf), "r") as zf_pl:
            req_cases = _parse_csv(zf_pl, "leases/termination_cases.csv")
            assert {r["case_id"] for r in req_cases} == {CASE_REPL, CASE_DECLINED}
            assert all(r["notice_received_on"] == "" for r in req_cases)
            assert {r["lease_id"] for r in _parse_csv(zf_pl, "leases/leases.csv")} == {
                LEASE_LA_ACTIVE,
                LEASE_TERMINATED,
            }
    finally:
        store.close()


def test_leases_readers_blocked_modules_warnings_and_keyset_pagination(tmp_path: Path) -> None:
    biz_db = tmp_path / "business.sqlite"
    _seed_leases_db(biz_db)
    readers = _build_readers()
    ro = create_sqlite_engine(biz_db, read_only=True)
    try:
        with ro.connect() as conn:
            # 1. Read-blocked leases fails closed on all 8 lease readers!
            leases_blocked = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(),
                read_blocked_modules=frozenset({"leases"}),
                max_batch_rows=1,
            )
            for ds_key in build_leases_export_readers():
                with pytest.raises(ExportSerializationError) as exc:
                    list(
                        readers[ds_key].read_batches(
                            conn, leases_blocked, DatasetReadScope(ds_key, SelectionOrigin.SELECTED)
                        )
                    )
                assert exc.value.code == "source_module_read_blocked"

            # 2. Read-blocked portfolio blocks leases/leases, lease_terms & recurring_charges;
            # read-blocked parties blocks lease_participants.
            port_blocked = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(),
                read_blocked_modules=frozenset({"portfolio"}),
                max_batch_rows=1,
            )
            for ds_key in ("leases/leases", "leases/lease_terms", "leases/recurring_charges"):
                with pytest.raises(ExportSerializationError) as exc:
                    list(
                        readers[ds_key].read_batches(
                            conn, port_blocked, DatasetReadScope(ds_key, SelectionOrigin.SELECTED)
                        )
                    )
                assert exc.value.code == "source_module_read_blocked"

            parties_blocked = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(),
                read_blocked_modules=frozenset({"parties"}),
                max_batch_rows=1,
            )
            with pytest.raises(ExportSerializationError) as exc:
                list(
                    readers["leases/lease_participants"].read_batches(
                        conn,
                        parties_blocked,
                        DatasetReadScope("leases/lease_participants", SelectionOrigin.SELECTED),
                    )
                )
            assert exc.value.code == "source_module_read_blocked"

            # 3. Read-blocked operator skips workspace_member_profiles join on lease_operating_notes,
            # leaves recorded_by_member_id None, and emits optional_enrichment_unavailable warning!
            op_blocked = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(),
                read_blocked_modules=frozenset({"operator"}),
                max_batch_rows=1,
            )
            note_batches = list(
                readers["leases/lease_operating_notes"].read_batches(
                    conn,
                    op_blocked,
                    DatasetReadScope("leases/lease_operating_notes", SelectionOrigin.SELECTED),
                )
            )
            note_rows = [r for b in note_batches for r in b.rows]
            assert [r["note_id"] for r in note_rows] == [NOTE_CORR, NOTE_LOCAL, NOTE_SYS]
            assert all(r["recorded_by_member_id"] is None for r in note_rows)
            assert [w for b in note_batches for w in b.warnings] == [
                "optional_enrichment_unavailable"
            ]

            # 4. Keyset pagination with max_batch_rows=1 across all 8 lease readers!
            unblocked = SnapshotContext(
                workspace_id=WS_ID,
                workspace_generation="1",
                as_of_utc="2026-12-30T03:00:00Z",
                format_version="1.0",
                disclosures=DisclosureOptions(),
                read_blocked_modules=frozenset(),
                max_batch_rows=1,
            )
            lease_ids = [
                r["lease_id"]
                for b in readers["leases/leases"].read_batches(
                    conn, unblocked, DatasetReadScope("leases/leases", SelectionOrigin.SELECTED)
                )
                for r in b.rows
            ]
            assert len(lease_ids) == 6
            term_ids = [
                r["term_id"]
                for b in readers["leases/lease_terms"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope("leases/lease_terms", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert term_ids == [
                TERM_LA_CURR,
                TERM_LA_SCHED,
                TERM_TYO_CURR,
                TERM_END_FINAL,
                TERM_EARLY_FINAL,
                TERM_HOLDOVER,
                TERM_DRAFT,
            ]
            charge_ids = [
                r["charge_id"]
                for b in readers["leases/recurring_charges"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope("leases/recurring_charges", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert charge_ids == [CHG_CURR_PET, CHG_CURR_PARK, CHG_SCHED]
            part_ids = [
                r["participant_id"]
                for b in readers["leases/lease_participants"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope("leases/lease_participants", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert part_ids == [PART_1, PART_2]
            case_ids = [
                r["case_id"]
                for b in readers["leases/termination_cases"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope("leases/termination_cases", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert case_ids == [CASE_REPL, CASE_DECLINED]
            prop_ids = [
                r["proposal_id"]
                for b in readers["leases/termination_proposals"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope("leases/termination_proposals", SelectionOrigin.SELECTED),
                )
                for r in b.rows
            ]
            assert prop_ids == [PROP_V2_ACCEPTED, PROP_V3_OPEN, PROP_D2_REJECTED]

            # 5. Direct SelectionOrigin.REQUIRED reader boundary minimization!
            req_leases = [
                r
                for b in readers["leases/leases"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope(
                        "leases/leases",
                        SelectionOrigin.REQUIRED,
                        required_keys=frozenset({(LEASE_LA_ACTIVE,)}),
                    ),
                )
                for r in b.rows
            ]
            assert len(req_leases) == 1
            assert req_leases[0]["lease_id"] == LEASE_LA_ACTIVE
            assert req_leases[0]["utilities"] is None
            assert req_leases[0]["contract_starts_on"] is None
            assert req_leases[0]["early_termination_terms"] is None
            assert req_leases[0]["notes"] is None

            req_terms = [
                r
                for b in readers["leases/lease_terms"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope(
                        "leases/lease_terms",
                        SelectionOrigin.REQUIRED,
                        required_keys=frozenset({(TERM_LA_CURR,)}),
                    ),
                )
                for r in b.rows
            ]
            assert len(req_terms) == 1
            assert req_terms[0]["state_at_export"] == "current"
            assert req_terms[0]["base_rent"] is None
            assert req_terms[0]["notice_clause"] is None

            req_cases = [
                r
                for b in readers["leases/termination_cases"].read_batches(
                    conn,
                    unblocked,
                    DatasetReadScope(
                        "leases/termination_cases",
                        SelectionOrigin.REQUIRED,
                        required_keys=frozenset({(CASE_REPL,)}),
                    ),
                )
                for r in b.rows
            ]
            assert len(req_cases) == 1
            assert req_cases[0]["case_id"] == CASE_REPL
            assert req_cases[0]["notice_received_on"] is None
            assert req_cases[0]["operator_notes"] is None
    finally:
        ro.dispose()


def test_leases_unneeded_dependencies_zero_row_leaf_holdover_gap_void_and_rescinded(
    tmp_path: Path,
) -> None:
    biz_db = tmp_path / "edge.sqlite"
    initialize_latest_schema(biz_db)
    raw = sqlite3.connect(biz_db)
    try:
        raw.execute("PRAGMA journal_mode=WAL")
    finally:
        raw.close()

    lease_gap = "50000000-0000-4000-8000-0000000000a1"
    lease_void = "50000000-0000-4000-8000-0000000000a2"
    term_gap_old = "51000000-0000-4000-8000-0000000000a1"
    term_gap_hold = "51000000-0000-4000-8000-0000000000a2"
    term_gap_sched = "51000000-0000-4000-8000-0000000000a3"
    term_void = "51000000-0000-4000-8000-0000000000a4"
    case_resc = "56000000-0000-4000-8000-0000000000a1"
    prop_resc = "57000000-0000-4000-8000-0000000000a1"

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
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 'single_family_home', 'single_space', 1)",
                (PROP_LA,),
            )
            conn.exec_driver_sql(
                "INSERT INTO spaces ("
                "id, property_id, display_name, normalized_name, space_kind, status, status_revision, "
                "created_at, updated_at) VALUES "
                "(?, ?, 'Main Home', 'main home', 'whole_home', 'active', 1, "
                "'2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (SPACE_LA, PROP_LA),
            )
            conn.exec_driver_sql(
                "INSERT INTO leases ("
                "id, lease_revision, space_id, lease_kind, status, contract_starts_on, contract_ends_on, "
                "occupancy_starts_on, executed_on, actual_move_out_on, end_reason, notes, created_at, updated_at) VALUES "
                "(?, 1, ?, 'residential', 'executed', '2024-01-01', '2028-02-01', '2024-01-01', '2023-12-15', "
                "NULL, NULL, NULL, '2024-01-01T00:00:00Z', '2026-01-01T00:00:00Z'),"
                "(?, 1, ?, 'residential', 'void', '2026-01-01', '2027-01-01', '2026-01-01', NULL, "
                "NULL, NULL, NULL, '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z')",
                (lease_gap, SPACE_LA, lease_void, SPACE_LA),
            )
            # Holdover + scheduled gap: old superseded (2024..2025), holdover (2025..2026-06), scheduled (2027..2028)!
            conn.exec_driver_sql(
                "INSERT INTO lease_term_versions ("
                "id, lease_id, effective_on, ends_on, base_rent_minor, currency_code, "
                "payment_frequency, payment_due_day, agreed_security_deposit_minor, created_at) VALUES "
                "(?, ?, '2024-01-01', '2025-01-01', 180000, 'USD', 'monthly', 1, 180000, '2024-01-01T00:00:00Z'),"
                "(?, ?, '2025-01-01', '2026-06-01', 190000, 'USD', 'monthly', 1, 180000, '2025-01-01T00:00:00Z'),"
                "(?, ?, '2027-02-01', '2028-02-01', 210000, 'USD', 'monthly', 1, 180000, '2026-12-01T00:00:00Z'),"
                "(?, ?, '2026-01-01', '2027-01-01', 200000, 'USD', 'monthly', 1, 200000, '2026-01-01T00:00:00Z')",
                (
                    term_gap_old,
                    lease_gap,
                    term_gap_hold,
                    lease_gap,
                    term_gap_sched,
                    lease_gap,
                    term_void,
                    lease_void,
                ),
            )
            # Only local_operator & system operating notes (ZERO hosted_operator refs!)
            conn.exec_driver_sql(
                "INSERT INTO lease_operating_notes ("
                "id, lease_id, category, effective_on, note, source_reference, actor_kind, actor_reference, "
                "recorded_at, supersedes_id, correction_reason) VALUES "
                "(?, ?, 'utilities', '2026-03-01', 'Local note', NULL, 'local_operator', NULL, "
                "'2026-03-01T10:00:00Z', NULL, NULL),"
                "(?, ?, 'other', '2026-03-02', 'System note', NULL, 'system', 'admin:ops-1', "
                "'2026-03-02T10:00:00Z', NULL, NULL)",
                (NOTE_LOCAL, lease_gap, NOTE_SYS, lease_gap),
            )
            # Rescinded / withdrawn termination case & withdrawn proposal
            conn.exec_driver_sql(
                "INSERT INTO lease_termination_cases ("
                "id, lease_id, status, reason, notice_received_on, requested_termination_on, "
                "expected_move_out_on, created_at, updated_at) VALUES "
                "(?, ?, 'withdrawn', 'mutual', '2026-07-01', '2026-08-31', '2026-08-31', "
                "'2026-07-01T00:00:00Z', '2026-07-10T00:00:00Z')",
                (case_resc, lease_gap),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_termination_proposals ("
                "id, termination_case_id, proposal_version, proposed_termination_on, expected_move_out_on, "
                "rent_responsibility_ends_on, termination_fee_minor, currency_code, fee_waived, "
                "status, decided_on, created_at) VALUES "
                "(?, ?, 1, '2026-08-31', '2026-08-31', '2026-08-31', 0, 'USD', 1, 'withdrawn', "
                "'2026-07-10', '2026-07-02T00:00:00Z')",
                (prop_resc, case_resc),
            )
    finally:
        engine.dispose()

    priv = tmp_path / "priv_edge"
    priv.mkdir(mode=0o700)
    os.chmod(priv, 0o700)
    spool_dir = tmp_path / "spool_edge"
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
        EncryptedSpoolConfig(spool_dir=spool_dir, workspace_id=WS_ID, master_key=b"\x55" * 32)
    )
    registry = ExportRegistry(ExportRegistryConfig(readers=_build_readers()))
    executor = ExportPackageExecutor(
        registry, spool, PackageExecutorConfig(workspace_display_name="Cascade Rentals LLC")
    )
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    try:
        # 1. local_operator/system-only lease_operating_notes succeeds when workspace_members is unneeded!
        raw_notes = _run_and_read_zip(
            store,
            spool,
            cap,
            snap_port,
            executor,
            registry.plan_selection(["leases/lease_operating_notes"]),
            key="a9-local-only-notes",
            now_ms=BASE_MS,
        )
        with zipfile.ZipFile(io.BytesIO(raw_notes), "r") as zf:
            assert "leases/lease_operating_notes.csv" in zf.namelist()
            assert "people/workspace_members.csv" not in zf.namelist()
            summary = {r["dataset"]: r for r in _parse_csv(zf, "export_summary.csv")}
            assert summary["leases/lease_operating_notes"]["status"] == "included"
            assert summary["leases/lease_operating_notes"]["row_count"] == "2"
            assert summary["people/workspace_members"]["reason_code"] == "dependency_unneeded"

        # 2. Zero-row leaf dataset (leases/renewal_options) produces header-only CSV with row_count == "0"!
        raw_zero = _run_and_read_zip(
            store,
            spool,
            cap,
            snap_port,
            executor,
            registry.plan_selection(["leases/renewal_options"]),
            key="a9-zero-row-leaf",
            now_ms=BASE_MS + 300,
        )
        with zipfile.ZipFile(io.BytesIO(raw_zero), "r") as zf:
            assert "leases/renewal_options.csv" in zf.namelist()
            assert _parse_csv(zf, "leases/renewal_options.csv") == []
            summary = {r["dataset"]: r for r in _parse_csv(zf, "export_summary.csv")}
            assert summary["leases/renewal_options"]["status"] == "included"
            assert summary["leases/renewal_options"]["row_count"] == "0"
            assert summary["leases/leases"]["reason_code"] == "dependency_unneeded"

        # 3. Holdover + scheduled gap, void lease term & withdrawn_unsigned rescinded proposal!
        raw_terms = _run_and_read_zip(
            store,
            spool,
            cap,
            snap_port,
            executor,
            registry.plan_selection(["leases/lease_terms", "leases/termination_proposals"]),
            key="a9-gap-void-rescinded",
            now_ms=BASE_MS + 600,
        )
        with zipfile.ZipFile(io.BytesIO(raw_terms), "r") as zf:
            terms = {r["term_id"]: r for r in _parse_csv(zf, "leases/lease_terms.csv")}
            assert set(terms.keys()) == {term_gap_hold, term_gap_sched, term_void}
            assert terms[term_gap_hold]["state_at_export"] == "final"
            assert terms[term_gap_sched]["state_at_export"] == "scheduled"
            assert terms[term_void]["state_at_export"] == "final"
            props = {
                r["proposal_id"]: r for r in _parse_csv(zf, "leases/termination_proposals.csv")
            }
            assert list(props.keys()) == [prop_resc]
            assert props[prop_resc]["status"] == "withdrawn_unsigned"
    finally:
        store.close()


def test_recurring_charges_sql_pruning_stays_within_query_budget(tmp_path: Path) -> None:
    biz_db = tmp_path / "budget.sqlite"
    initialize_latest_schema(biz_db)
    raw = sqlite3.connect(biz_db)
    try:
        raw.execute("PRAGMA journal_mode=WAL")
    finally:
        raw.close()

    lease_id = "50000000-0000-4000-8000-0000000000b1"
    curr_term_id = "51000000-0000-4000-8000-000000009999"
    curr_chg_id = "52000000-0000-4000-8000-000000009999"
    engine = create_sqlite_engine(biz_db)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
                "VALUES (1, ?, 1, '2020-01-01T00:00:00Z')",
                (WS_ID,),
            )
            conn.exec_driver_sql(
                "INSERT INTO properties ("
                "id, display_name, address_line_1, city, country_code, time_zone, status, "
                "created_at, updated_at, property_type, inventory_layout, property_revision) VALUES "
                "(?, 'LA House', '100 Sunset', 'Los Angeles', 'US', 'America/Los_Angeles', 'active', "
                "'2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z', 'single_family_home', 'single_space', 1)",
                (PROP_LA,),
            )
            conn.exec_driver_sql(
                "INSERT INTO spaces ("
                "id, property_id, display_name, normalized_name, space_kind, status, status_revision, "
                "created_at, updated_at) VALUES "
                "(?, ?, 'Main Home', 'main home', 'whole_home', 'active', 1, "
                "'2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z')",
                (SPACE_LA, PROP_LA),
            )
            conn.exec_driver_sql(
                "INSERT INTO leases ("
                "id, lease_revision, space_id, lease_kind, status, contract_starts_on, contract_ends_on, "
                "occupancy_starts_on, executed_on, created_at, updated_at) VALUES "
                "(?, 1, ?, 'residential', 'executed', '2020-01-01', '2028-01-01', '2020-01-01', "
                "'2019-12-15', '2020-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
                (lease_id, SPACE_LA),
            )
            # 40 historical superseded terms (80 historical recurring charges) + 1 current term!
            for idx in range(40):
                tid = f"51000000-0000-4000-8000-{idx:012d}"
                year = 2020 + (idx // 12)
                month = (idx % 12) + 1
                next_year = 2020 + ((idx + 1) // 12)
                next_month = ((idx + 1) % 12) + 1
                conn.exec_driver_sql(
                    "INSERT INTO lease_term_versions ("
                    "id, lease_id, effective_on, ends_on, base_rent_minor, currency_code, "
                    "payment_frequency, payment_due_day, agreed_security_deposit_minor, created_at) "
                    "VALUES (?, ?, ?, ?, 150000, 'USD', 'monthly', 1, 150000, '2020-01-01T00:00:00Z')",
                    (
                        tid,
                        lease_id,
                        f"{year:04d}-{month:02d}-01",
                        f"{next_year:04d}-{next_month:02d}-01",
                    ),
                )
                for sub in range(2):
                    cid = f"52000000-0000-4000-8000-{idx * 2 + sub:012d}"
                    conn.exec_driver_sql(
                        "INSERT INTO lease_term_recurring_charges ("
                        "id, lease_term_id, charge_kind, label, amount_minor, prorate, sort_order, created_at) "
                        "VALUES (?, ?, 'parking', 'Historical Parking', 5000, 1, ?, '2020-01-01T00:00:00Z')",
                        (cid, tid, sub),
                    )
            conn.exec_driver_sql(
                "INSERT INTO lease_term_versions ("
                "id, lease_id, effective_on, ends_on, base_rent_minor, currency_code, "
                "payment_frequency, payment_due_day, agreed_security_deposit_minor, created_at) "
                "VALUES (?, ?, '2026-01-01', '2028-01-01', 220000, 'USD', 'monthly', 1, 220000, '2026-01-01T00:00:00Z')",
                (curr_term_id, lease_id),
            )
            conn.exec_driver_sql(
                "INSERT INTO lease_term_recurring_charges ("
                "id, lease_term_id, charge_kind, label, amount_minor, prorate, sort_order, created_at) "
                "VALUES (?, ?, 'pet_rent', 'Active Pet Rent', 5000, 1, 0, '2026-01-01T00:00:00Z')",
                (curr_chg_id, curr_term_id),
            )
    finally:
        engine.dispose()

    from app.modules.exports.application.worker_ports import (
        DeadlineBudget,
        QueryBudgetTracker,
        SnapshotOpenRequest,
    )

    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=biz_db, utc_now_fn=lambda: AS_OF_UTC)
    )
    reader = build_leases_export_readers()["leases/recurring_charges"]
    qbudget = QueryBudgetTracker(max_queries_per_dataset=10, max_total_queries=20)
    with snap_port.open_pinned_snapshot(
        SnapshotOpenRequest(
            workspace_id=WS_ID,
            workspace_generation=1,
            budget=DeadlineBudget(clock=lambda: 0.0),
            query_budget=qbudget,
            check_cancel=lambda: None,
            check_progress=lambda: None,
        )
    ) as snap:
        qbudget.enter_dataset("leases/recurring_charges")
        ctx = SnapshotContext(
            workspace_id=WS_ID,
            workspace_generation="1",
            as_of_utc="2026-12-30T03:00:00Z",
            format_version="1.0",
            disclosures=DisclosureOptions(),
            read_blocked_modules=frozenset(),
            max_batch_rows=1,
        )
        rows = [
            r
            for b in reader.read_batches(
                snap.connection,
                ctx,
                DatasetReadScope("leases/recurring_charges", SelectionOrigin.SELECTED),
            )
            for r in b.rows
        ]
        assert [r["charge_id"] for r in rows] == [curr_chg_id]
        # 80 historical recurring charges pruned in SQL -> <= 5 total queries (2 pages + 1 joined term check)!
        assert qbudget.total_queries <= 5
