"""Focused tests for DATA-004 Slice B1: Maintenance projections & Settings coverage."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
import sqlite3
import time
import zipfile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.bootstrap.api import create_app
from app.modules.exports.api.router import EXPORTS_ROUTE_PREFIX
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
from app.modules.exports.domain.models import (
    DatasetOutcomeStatus,
    DisclosureOptions,
    SelectionOrigin,
)
from app.modules.exports.infrastructure.encrypted_spool import (
    EncryptedExportSpool,
    EncryptedSpoolConfig,
)
from app.modules.exports.infrastructure.host_capacity import (
    FileHostCapacityManager,
    HostCapacityConfig,
)
from app.modules.exports.infrastructure.runtime_factory import build_runtime_registry
from app.modules.exports.infrastructure.snapshot_runner import (
    SQLiteSnapshotConfig,
    SQLiteSnapshotPort,
)
from app.modules.exports.infrastructure.store import ExportsStore
from app.modules.maintenance.infrastructure.export_readers import (
    build_maintenance_export_readers,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import application_root
from app.platform.product_migrations import initialize_latest_schema

_TS = "2026-06-15T12:00:00Z"
_AS_OF = "2026-06-20T18:00:00Z"
_AS_OF_DT = datetime(2026, 6, 20, 18, 0, 0, tzinfo=UTC)
_BASE_MS = int(_AS_OF_DT.timestamp() * 1000)
_MEMBER_ID = "b1000000-0000-4000-8000-000000000099"

_WS_ID = "b1000000-0000-4000-8000-000000000001"
_PROP_ID = "b1000000-0000-4000-8000-000000000010"
_SPACE_ID = "b1000000-0000-4000-8000-000000000020"
_TENANT_PARTY_ID = "b1000000-0000-4000-8000-000000000030"
_PROV_A_ID = "b1000000-0000-4000-8000-000000000031"
_PROV_B_ID = "b1000000-0000-4000-8000-000000000032"
_ISSUE_1 = "b1000000-0000-4000-8000-000000000101"
_ISSUE_2 = "b1000000-0000-4000-8000-000000000102"
_ISSUE_3 = "b1000000-0000-4000-8000-000000000103"
_EXP_1 = "b1000000-0000-4000-8000-000000000201"
_EXP_2 = "b1000000-0000-4000-8000-000000000202"


def _init_business_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "business.sqlite"
    initialize_latest_schema(db_path)
    return db_path


def _seed_maintenance_fixture(db_path: Path, *, insert_workspace_meta: bool = True) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    if insert_workspace_meta:
        conn.execute(
            "INSERT INTO workspace_metadata (singleton, workspace_id, format_version, created_at) "
            "VALUES (1, ?, 1, ?)",
            (_WS_ID, _TS),
        )
    conn.execute(
        "INSERT INTO properties "
        "(id, display_name, property_type, inventory_layout, country_code, "
        "address_line_1, city, region, postal_code, time_zone, status, property_revision, "
        "created_at, updated_at) "
        "VALUES (?, 'Oak Manor', 'single_family_home', 'single_space', 'US', "
        "'100 Oak St', 'Boston', 'MA', '02138', 'America/New_York', 'active', 1, ?, ?)",
        (_PROP_ID, _TS, _TS),
    )
    conn.execute(
        "INSERT INTO spaces "
        "(id, property_id, display_name, normalized_name, space_kind, status, status_revision, "
        "created_at, updated_at) "
        "VALUES (?, ?, 'Main House', 'main house', 'whole_home', 'active', 1, ?, ?)",
        (_SPACE_ID, _PROP_ID, _TS, _TS),
    )
    for pid, kind, name in [
        (_TENANT_PARTY_ID, "individual", "Taylor Tenant"),
        (_PROV_A_ID, "organization", "Apex Plumbing Co"),
        (_PROV_B_ID, "organization", "Beacon HVAC LLC"),
    ]:
        conn.execute(
            "INSERT INTO parties (id, party_kind, display_name, revision, created_at, updated_at) "
            "VALUES (?, ?, ?, 1, ?, ?)",
            (pid, kind, name, _TS, _TS),
        )

    # 3 issues: resolved (party reporter, DST summer EDT), open (local_operator, category='other'),
    # cancelled (local_operator, no space).
    conn.execute(
        "INSERT INTO maintenance_issues "
        "(id, revision, property_id, space_id, summary, description, category, category_detail, "
        "priority, status, reported_at_utc, reported_timezone, reporter_role, "
        "reporter_subject_kind, reporter_party_id, reporter_display_name_snapshot, "
        "resolution_summary, resolved_at, idempotency_key, request_fingerprint, created_at, updated_at) "
        "VALUES (?, 2, ?, ?, 'Kitchen sink leak', 'PRIVATE-DESC-1', 'plumbing', NULL, "
        "'high', 'resolved', '2026-06-10T15:30:00Z', 'America/New_York', 'tenant', "
        "'party', ?, 'Old Snapshot Name', 'PRIVATE-RES-1', '2026-06-12T18:00:00Z', "
        "'ik-i1', ?, ?, ?)",
        (_ISSUE_1, _PROP_ID, _SPACE_ID, _TENANT_PARTY_ID, "a" * 64, _TS, _TS),
    )
    conn.execute(
        "INSERT INTO maintenance_issues "
        "(id, revision, property_id, space_id, summary, description, category, category_detail, "
        "priority, status, reported_at_utc, reported_timezone, reporter_role, "
        "reporter_subject_kind, reporter_party_id, reporter_display_name_snapshot, "
        "idempotency_key, request_fingerprint, created_at, updated_at) "
        "VALUES (?, 1, ?, NULL, 'Gate sensor glitch', 'PRIVATE-DESC-2', 'other', 'PRIVATE-CAT-DETAIL', "
        "'normal', 'open', '2026-06-11T16:00:00Z', 'America/New_York', 'manager', "
        "'local_operator', NULL, 'Operator Jane', 'ik-i2', ?, ?, ?)",
        (_ISSUE_2, _PROP_ID, "b" * 64, _TS, _TS),
    )
    conn.execute(
        "INSERT INTO maintenance_issues "
        "(id, revision, property_id, space_id, summary, description, category, category_detail, "
        "priority, status, reported_at_utc, reported_timezone, reporter_role, "
        "reporter_subject_kind, reporter_party_id, reporter_display_name_snapshot, "
        "cancellation_reason, cancelled_at, idempotency_key, request_fingerprint, created_at, updated_at) "
        "VALUES (?, 2, ?, NULL, 'Duplicate report', 'PRIVATE-DESC-3', 'electrical', NULL, "
        "'low', 'cancelled', '2026-06-12T14:00:00Z', 'America/New_York', 'staff', "
        "'local_operator', NULL, 'Staff Sam', 'PRIVATE-CANCEL-3', '2026-06-12T15:00:00Z', "
        "'ik-i3', ?, ?, ?)",
        (_ISSUE_3, _PROP_ID, "c" * 64, _TS, _TS),
    )

    # Cost contexts: 1 active, 1 voided (excluded), 1 replaced predecessor (excluded) -> replacement kept.
    conn.execute(
        "INSERT INTO maintenance_cost_contexts "
        "(id, issue_id, context_kind, label, amount_minor, currency_code, observed_on, "
        "source_note, replaces_cost_context_id, voided_at, void_reason, idempotency_key, "
        "request_fingerprint, created_at) VALUES "
        "('b1000000-0000-4000-8000-000000000301', ?, 'operator_estimate', 'Voided est', "
        "10000, 'USD', '2026-06-10', 'VOID-NOTE', NULL, '2026-06-10T17:00:00Z', 'wrong', 'ik-c1', ?, ?), "
        "('b1000000-0000-4000-8000-000000000302', ?, 'operator_estimate', 'Replaced est', "
        "15000, 'USD', '2026-06-10', 'REPLACED-NOTE', NULL, NULL, NULL, 'ik-c2', ?, ?), "
        "('b1000000-0000-4000-8000-000000000303', ?, 'operator_estimate', 'Current est', "
        "25050, 'USD', '2026-06-11', 'PRIVATE-COST-NOTE', 'b1000000-0000-4000-8000-000000000302', "
        "NULL, NULL, 'ik-c3', ?, ?)",
        (_ISSUE_1, "d" * 64, _TS, _ISSUE_1, "d" * 64, _TS, _ISSUE_1, "d" * 64, _TS),
    )

    # Quotes: active, expired (valid_through < 2026-06-20), withdrawn (unreplaced),
    # declined (unreplaced), and a withdrawn quote replaced by the active quote (excluded).
    conn.execute(
        "INSERT INTO maintenance_quotes "
        "(id, issue_id, provider_party_id, provider_display_name_snapshot, label, scope_summary, "
        "amount_minor, currency_code, received_on, valid_through, earliest_work_start_on, "
        "estimated_work_finish_on, terms_notes, replaces_quote_id, withdrawn_at, withdrawal_reason, "
        "declined_at, decline_reason, idempotency_key, request_fingerprint, created_at) VALUES "
        "('b1000000-0000-4000-8000-000000000401', ?, ?, 'Apex Old', 'Superseded Q', 'OLD-SCOPE', "
        "30000, 'USD', '2026-06-10', '2026-06-30', NULL, NULL, 'OLD-TERMS', NULL, "
        "'2026-06-10T18:00:00Z', 'revised', NULL, NULL, 'ik-q1', ?, ?), "
        "('b1000000-0000-4000-8000-000000000402', ?, ?, 'Apex Old', 'Active Q', 'PRIVATE-SCOPE-ACTIVE', "
        "28500, 'USD', '2026-06-11', '2026-06-25', '2026-06-12', '2026-06-13', 'PRIVATE-TERMS', "
        "'b1000000-0000-4000-8000-000000000401', NULL, NULL, NULL, NULL, 'ik-q2', ?, ?), "
        "('b1000000-0000-4000-8000-000000000403', ?, ?, 'Beacon Old', 'Expired Q', 'EXP-SCOPE', "
        "32000, 'USD', '2026-06-01', '2026-06-19', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, "
        "'ik-q3', ?, ?), "
        "('b1000000-0000-4000-8000-000000000404', ?, ?, 'Beacon Old', 'Declined Q', 'DEC-SCOPE', "
        "45000, 'USD', '2026-06-11', NULL, NULL, NULL, NULL, NULL, NULL, NULL, "
        "'2026-06-12T10:00:00Z', 'too expensive', 'ik-q4', ?, ?), "
        "('b1000000-0000-4000-8000-000000000405', ?, ?, 'Beacon Old', 'Withdrawn Q', 'WD-SCOPE', "
        "41000, 'USD', '2026-06-11', NULL, NULL, NULL, NULL, NULL, '2026-06-12T11:00:00Z', "
        "'unavailable', NULL, NULL, 'ik-q5', ?, ?)",
        (
            _ISSUE_1,
            _PROV_A_ID,
            "e" * 64,
            _TS,
            _ISSUE_1,
            _PROV_A_ID,
            "e" * 64,
            _TS,
            _ISSUE_1,
            _PROV_B_ID,
            "e" * 64,
            _TS,
            _ISSUE_1,
            _PROV_B_ID,
            "e" * 64,
            _TS,
            _ISSUE_2,
            _PROV_B_ID,
            "e" * 64,
            _TS,
        ),
    )

    # Assignments: 1 replaced predecessor (excluded), 1 active replacement (kept),
    # 1 independently ended assignment on issue 2 (kept with ended_at_utc & end_reason).
    conn.execute(
        "INSERT INTO maintenance_assignments "
        "(id, issue_id, provider_party_id, provider_display_name_snapshot, quote_id, "
        "provider_selection_status_snapshot, selection_reason, instructions, "
        "replaces_assignment_id, assigned_at, ended_at, end_reason, idempotency_key, "
        "request_fingerprint) VALUES "
        "('b1000000-0000-4000-8000-000000000501', ?, ?, 'Beacon Old', NULL, 'neutral', "
        "'INITIAL-REASON', 'OLD-INSTR', NULL, '2026-06-10T18:00:00Z', '2026-06-11T09:00:00Z', "
        "'reassigned', 'ik-a1', ?), "
        "('b1000000-0000-4000-8000-000000000502', ?, ?, 'Apex Old', "
        "'b1000000-0000-4000-8000-000000000402', 'preferred', 'PRIVATE-SEL-REASON', "
        "'PRIVATE-ASSIGN-INSTR', 'b1000000-0000-4000-8000-000000000501', "
        "'2026-06-11T09:05:00Z', NULL, NULL, 'ik-a2', ?), "
        "('b1000000-0000-4000-8000-000000000503', ?, ?, 'Beacon Old', NULL, 'neutral', "
        "'DIRECT-SEL', NULL, NULL, '2026-06-11T17:00:00Z', '2026-06-12T10:00:00Z', "
        "'PRIVATE-END-REASON', 'ik-a3', ?)",
        (
            _ISSUE_1,
            _PROV_B_ID,
            "f" * 64,
            _ISSUE_1,
            _PROV_A_ID,
            "f" * 64,
            _ISSUE_2,
            _PROV_B_ID,
            "f" * 64,
        ),
    )

    # Appointments: completed (with end & entry notice + entry_notice_notes excluded),
    # scheduled start-only (ends_at_utc NULL), cancelled.
    conn.execute(
        "INSERT INTO maintenance_appointments "
        "(id, issue_id, assignment_id, provider_party_id, starts_at_utc, ends_at_utc, "
        "scheduled_timezone, purpose, instructions, entry_notice_sent_at, entry_notice_method, "
        "entry_notice_notes, status, completed_at, outcome_note, cancelled_at, "
        "cancellation_reason, idempotency_key, request_fingerprint, created_at, updated_at) VALUES "
        "('b1000000-0000-4000-8000-000000000601', ?, 'b1000000-0000-4000-8000-000000000502', ?, "
        "'2026-06-12T14:00:00Z', '2026-06-12T16:00:00Z', 'America/New_York', 'Repair sink trap', "
        "'PRIVATE-APPT-INSTR', '2026-06-11T12:00:00Z', 'email', 'SHOULD-NEVER-EXPORT-NOTICE-NOTES', "
        "'completed', '2026-06-12T15:45:00Z', 'PRIVATE-OUTCOME-1', NULL, NULL, 'ik-ap1', ?, ?, ?), "
        "('b1000000-0000-4000-8000-000000000602', ?, NULL, NULL, "
        "'2026-06-21T13:30:00Z', NULL, 'America/New_York', 'Inspect gate sensor', "
        "NULL, NULL, NULL, NULL, 'scheduled', NULL, NULL, NULL, NULL, 'ik-ap2', ?, ?, ?), "
        "('b1000000-0000-4000-8000-000000000603', ?, NULL, ?, "
        "'2026-06-12T18:00:00Z', NULL, 'America/New_York', 'Cancelled visit', "
        "NULL, NULL, NULL, NULL, 'cancelled', NULL, NULL, '2026-06-12T12:00:00Z', "
        "'PRIVATE-APPT-CANCEL', 'ik-ap3', ?, ?, ?)",
        (
            _ISSUE_1,
            _PROV_A_ID,
            "1" * 64,
            _TS,
            _TS,
            _ISSUE_2,
            "1" * 64,
            _TS,
            _TS,
            _ISSUE_2,
            _PROV_B_ID,
            "1" * 64,
            _TS,
            _TS,
        ),
    )

    # Work journal: 1 standalone work_started, plus a 3-step correction chain where only the latest
    # effective entry exports with entry_kind='work_completed' (never 'correction').
    conn.execute(
        "INSERT INTO maintenance_work_journal_entries "
        "(id, issue_id, assignment_id, entry_kind, corrected_entry_kind, source_kind, "
        "occurred_at_utc, occurred_timezone, summary, detail, outcome_status, outcome_summary, "
        "follow_up_required, operator_verified, corrects_entry_id, correction_reason, "
        "idempotency_key, request_fingerprint, recorded_at_utc) VALUES "
        "('b1000000-0000-4000-8000-000000000701', ?, 'b1000000-0000-4000-8000-000000000502', "
        "'work_started', NULL, 'provider_report', '2026-06-12T14:05:00Z', 'America/New_York', "
        "'Arrived on site', 'PRIVATE-DETAIL-START', NULL, NULL, NULL, NULL, NULL, NULL, "
        "'ik-wj1', ?, '2026-06-12T14:10:00Z'), "
        "('b1000000-0000-4000-8000-000000000702', ?, 'b1000000-0000-4000-8000-000000000502', "
        "'work_completed', NULL, 'operator_observation', '2026-06-12T15:30:00Z', 'America/New_York', "
        "'Original typo summary', 'SUPERSEDED-DETAIL', 'partially_completed', 'SUPERSEDED-OUTCOME', "
        "1, 0, NULL, NULL, 'ik-wj2', ?, '2026-06-12T15:35:00Z'), "
        "('b1000000-0000-4000-8000-000000000703', ?, 'b1000000-0000-4000-8000-000000000502', "
        "'correction', 'work_completed', 'operator_observation', '2026-06-12T15:40:00Z', "
        "'America/New_York', 'Intermediate correction', 'INTERM-DETAIL', 'completed', 'INTERM-OUTCOME', "
        "0, 0, 'b1000000-0000-4000-8000-000000000702', 'fixed status', 'ik-wj3', ?, "
        "'2026-06-12T15:45:00Z'), "
        "('b1000000-0000-4000-8000-000000000704', ?, 'b1000000-0000-4000-8000-000000000502', "
        "'correction', 'work_completed', 'operator_observation', '2026-06-12T15:45:00Z', "
        "'America/New_York', 'Leak repaired and tested', 'PRIVATE-DETAIL-FINAL', 'completed', "
        "'PRIVATE-OUTCOME-FINAL', 0, 1, 'b1000000-0000-4000-8000-000000000703', 'verified', "
        "'ik-wj4', ?, '2026-06-12T15:50:00Z')",
        (_ISSUE_1, "2" * 64, _ISSUE_1, "2" * 64, _ISSUE_1, "2" * 64, _ISSUE_1, "2" * 64),
    )

    # Expense category + expenses + 1 active link + 1 archived link (both on issue 1).
    exp_cat_id = "b1000000-0000-4000-8000-000000000901"
    conn.execute(
        "INSERT INTO expense_categories "
        "(id, display_name, normalized_name, display_order, created_at, updated_at, revision) "
        "VALUES (?, 'Repairs', 'repairs', 101, ?, ?, 1)",
        (exp_cat_id, _TS, _TS),
    )
    conn.execute(
        "INSERT INTO expenses "
        "(id, property_id, category_id, paid_on, amount_minor, currency_code, paid_by_kind, "
        "payee_name, description, idempotency_key, request_fingerprint, created_at, updated_at) "
        "VALUES "
        "(?, ?, ?, '2026-06-13', 28500, 'USD', 'local_operator', 'Apex Plumbing Co', "
        "'Sink repair', 'ik-e1', ?, ?, ?), "
        "(?, ?, ?, '2026-06-14', 4500, 'USD', 'local_operator', 'Hardware Store', "
        "'Parts', 'ik-e2', ?, ?, ?)",
        (
            _EXP_1,
            _PROP_ID,
            exp_cat_id,
            "3" * 64,
            _TS,
            _TS,
            _EXP_2,
            _PROP_ID,
            exp_cat_id,
            "3" * 64,
            _TS,
            _TS,
        ),
    )
    conn.execute(
        "INSERT INTO maintenance_issue_expense_links "
        "(id, issue_id, expense_id, idempotency_key, request_fingerprint, created_at, "
        "archived_at, archive_reason) VALUES "
        "('b1000000-0000-4000-8000-000000000801', ?, ?, 'ik-l1', ?, ?, NULL, NULL), "
        "('b1000000-0000-4000-8000-000000000802', ?, ?, 'ik-l2', ?, ?, "
        "'2026-06-15T10:00:00Z', 'duplicate')",
        (_ISSUE_1, _EXP_1, "4" * 64, _TS, _ISSUE_1, _EXP_2, "4" * 64, _TS),
    )
    conn.commit()
    conn.close()


def _run_package(
    tmp_path: Path,
    db_path: Path,
    registry: ExportRegistry,
    datasets: list[str],
    *,
    disclosures: DisclosureOptions | None = None,
    read_blocked_modules: frozenset[str] = frozenset(),
    money_summary_builder=None,
    store_dir=None,
    host_capacity=None,
    workspace_id=_WS_ID,
    prepared_store=None,
) -> tuple[object, dict[str, list[dict[str, str]]], bytes]:
    run_id = str(time.time_ns())
    priv_dir = store_dir or tmp_path / f"priv-{run_id}"
    priv_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(priv_dir, 0o700)
    spool_dir = tmp_path / f"spool-{run_id}"
    spool_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(spool_dir, 0o700)

    store = prepared_store or ExportsStore(
        priv_dir / "exports.sqlite", application_directory=application_root()
    )
    store.ensure_binding(workspace_id, now_ms=_BASE_MS)
    spool = EncryptedExportSpool(
        EncryptedSpoolConfig(
            spool_dir=spool_dir, workspace_id=workspace_id, master_key=b"\x33" * 32
        )
    )
    cap = host_capacity or FileHostCapacityManager(
        HostCapacityConfig(
            spool_dir=spool_dir,
            spool_budget_bytes=50 * 1024 * 1024,
            min_free_disk_bytes=1024 * 1024,
            free_disk_probe=lambda _p: 500 * 1024 * 1024,
        )
    )
    executor = ExportPackageExecutor(
        registry,
        spool,
        PackageExecutorConfig(
            workspace_display_name="Maintenance Test Portfolio",
            read_blocked_modules_reader=lambda: read_blocked_modules,
        ),
        money_summary_builder=money_summary_builder,
    )
    plan = registry.plan_selection(
        datasets,
        disclosures=disclosures or DisclosureOptions(),
        read_blocked_modules=read_blocked_modules,
    )
    op_id = store.admit_operation(
        AdmitOperationRequest(
            workspace_id=workspace_id,
            workspace_generation=1,
            initiating_member_id=_MEMBER_ID,
            authority_revision=1,
            raw_request_key=f"b1-req-{run_id}",
            plan=plan,
            reserved_bytes=65_536,
            actor_kind=ExportActorKind.PRIMARY,
        ),
        now_ms=_BASE_MS,
    ).operation.operation_id
    snap_port = SQLiteSnapshotPort(
        SQLiteSnapshotConfig(database_path=db_path, utc_now_fn=lambda: _AS_OF_DT)
    )
    worker = SupervisedExportWorker(
        ExportWorkerConfig(workspace_id=workspace_id, wall_clock_ms=lambda: _BASE_MS + 50),
        ExportWorkerDeps(store=store, snapshot_port=snap_port, capacity=cap, executor=executor),
    )
    outcome = worker.execute_operation(op_id)
    assert outcome.final_state in {ExportJobState.COMPLETE, ExportJobState.PARTIAL}
    op = store.get_operation(workspace_id, op_id, now_ms=_BASE_MS + 100)
    assert op is not None and op.artifact_handle is not None
    zip_bytes = b"".join(spool.iter_artifact_chunks(op_id, op.artifact_handle))
    store.delete_artifact(
        workspace_id,
        op_id,
        actor=ExportActor(actor_kind=ExportActorKind.PRIMARY, actor_id=_MEMBER_ID),
        now_ms=_BASE_MS + 150,
        release_reservation=True,
    )
    store.close()

    parsed: dict[str, list[dict[str, str]]] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in zf.namelist():
            if name.endswith(".csv"):
                text_body = zf.read(name).decode("utf-8-sig")
                parsed[name] = list(csv.DictReader(io.StringIO(text_body)))
    return op, parsed, zip_bytes


def test_b1_all_seven_maintenance_datasets_and_privacy_gating(tmp_path: Path) -> None:
    db_path = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db_path)
    registry, money_builder = build_runtime_registry()
    maint_keys = list(registry.expand_category("maintenance"))
    assert len(maint_keys) == 7

    # 1. Default disclosures OFF: private fields blank, zero private canary leakage in raw ZIP.
    result_off, csvs_off, zip_off = _run_package(
        tmp_path, db_path, registry, maint_keys, money_summary_builder=money_builder
    )
    assert result_off.lifecycle_state == ExportJobState.COMPLETE
    assert b"PRIVATE-" not in zip_off
    assert b"SHOULD-NEVER-EXPORT-NOTICE-NOTES" not in zip_off
    assert b"SUPERSEDED-" not in zip_off

    issues_off = csvs_off["maintenance/issues.csv"]
    assert [r["issue_id"] for r in issues_off] == [_ISSUE_1, _ISSUE_2, _ISSUE_3]
    assert issues_off[0]["property_name"] == "Oak Manor"
    assert issues_off[0]["space_name"] == "Main House"
    assert issues_off[0]["reporter_name"] == "Taylor Tenant"
    assert issues_off[0]["reported_local"] == "2026-06-10T11:30:00"
    assert issues_off[0]["description"] == ""
    assert issues_off[0]["resolution_summary"] == ""
    assert issues_off[1]["reporter_name"] == "Operator Jane"
    assert issues_off[1]["category_detail"] == ""
    assert issues_off[2]["cancellation_reason"] == ""

    # Cost contexts: only the non-void, unreplaced estimate (250.50).
    costs_off = csvs_off["maintenance/cost_contexts.csv"]
    assert len(costs_off) == 1
    assert costs_off[0]["context_id"] == "b1000000-0000-4000-8000-000000000303"
    assert costs_off[0]["amount"] == "250.50"
    assert costs_off[0]["source_note"] == ""

    # Quotes: superseded quote excluded; active/expired/declined/withdrawn dispositions exact.
    quotes_off = csvs_off["maintenance/quotes.csv"]
    assert [r["quote_id"] for r in quotes_off] == [
        "b1000000-0000-4000-8000-000000000402",
        "b1000000-0000-4000-8000-000000000403",
        "b1000000-0000-4000-8000-000000000404",
        "b1000000-0000-4000-8000-000000000405",
    ]
    assert [r["status"] for r in quotes_off] == ["active", "expired", "declined", "withdrawn"]
    assert quotes_off[0]["provider_name"] == "Apex Plumbing Co"
    assert quotes_off[0]["amount"] == "285.00"
    assert quotes_off[0]["scope_summary"] == ""
    assert quotes_off[0]["terms_notes"] == ""

    # Assignments: replaced predecessor excluded; active + independently ended retained.
    assigns_off = csvs_off["maintenance/assignments.csv"]
    assert [r["assignment_id"] for r in assigns_off] == [
        "b1000000-0000-4000-8000-000000000502",
        "b1000000-0000-4000-8000-000000000503",
    ]
    assert assigns_off[0]["provider_name"] == "Apex Plumbing Co"
    assert assigns_off[0]["selection_reason"] == ""
    assert assigns_off[1]["ended_at_utc"] == "2026-06-12T10:00:00Z"
    assert assigns_off[1]["end_reason"] == ""

    # Appointments: completed, scheduled (null end), cancelled; entry_notice_notes never exported.
    appts_off = csvs_off["maintenance/appointments.csv"]
    assert len(appts_off) == 3
    assert "entry_notice_notes" not in appts_off[0]
    assert appts_off[0]["starts_local"] == "2026-06-12T10:00:00"
    assert appts_off[0]["ends_local"] == "2026-06-12T12:00:00"
    assert appts_off[0]["outcome_note"] == ""
    assert appts_off[1]["status"] == "cancelled"
    assert appts_off[2]["status"] == "scheduled"
    assert appts_off[2]["ends_at_utc"] == ""
    assert appts_off[2]["ends_local"] == ""

    # Work journal: 2 effective entries (original + intermediate superseded excluded);
    # winning correction exports substantive effective kind 'work_completed'.
    journal_off = csvs_off["maintenance/work_journal.csv"]
    assert [r["entry_id"] for r in journal_off] == [
        "b1000000-0000-4000-8000-000000000701",
        "b1000000-0000-4000-8000-000000000704",
    ]
    assert journal_off[1]["entry_kind"] == "work_completed"
    assert journal_off[1]["occurred_local"] == "2026-06-12T11:45:00"
    assert journal_off[1]["follow_up_required"] == "FALSE"
    assert journal_off[1]["operator_verified"] == "TRUE"
    assert journal_off[1]["detail"] == ""
    assert journal_off[1]["outcome_summary"] == ""

    # Expense links: both active and archived links exported with IDs only.
    links_off = csvs_off["maintenance/issue_expenses.csv"]
    assert len(links_off) == 2
    assert links_off[0]["expense_id"] == _EXP_1
    assert links_off[0]["archived_at_utc"] == ""
    assert links_off[1]["expense_id"] == _EXP_2
    assert links_off[1]["archived_at_utc"] == "2026-06-15T10:00:00Z"

    # 2. Private notes ON: all private fields populated cleanly.
    result_on, csvs_on, _ = _run_package(
        tmp_path,
        db_path,
        registry,
        maint_keys,
        disclosures=DisclosureOptions(include_private_notes=True),
        money_summary_builder=money_builder,
    )
    assert result_on.lifecycle_state == ExportJobState.COMPLETE
    assert csvs_on["maintenance/issues.csv"][0]["description"] == "PRIVATE-DESC-1"
    assert csvs_on["maintenance/issues.csv"][0]["resolution_summary"] == "PRIVATE-RES-1"
    assert csvs_on["maintenance/issues.csv"][1]["category_detail"] == "PRIVATE-CAT-DETAIL"
    assert csvs_on["maintenance/cost_contexts.csv"][0]["source_note"] == "PRIVATE-COST-NOTE"
    assert csvs_on["maintenance/quotes.csv"][0]["scope_summary"] == "PRIVATE-SCOPE-ACTIVE"
    assert csvs_on["maintenance/quotes.csv"][0]["terms_notes"] == "PRIVATE-TERMS"
    assert csvs_on["maintenance/assignments.csv"][0]["instructions"] == "PRIVATE-ASSIGN-INSTR"
    assert csvs_on["maintenance/assignments.csv"][1]["end_reason"] == "PRIVATE-END-REASON"
    assert csvs_on["maintenance/appointments.csv"][0]["outcome_note"] == "PRIVATE-OUTCOME-1"
    assert csvs_on["maintenance/work_journal.csv"][1]["outcome_summary"] == "PRIVATE-OUTCOME-FINAL"


def test_b1_minimal_required_parent_and_money_failure_isolation(tmp_path: Path) -> None:
    db_path = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db_path)

    class _FailingMoneyValidator:
        def validate(self, connection, context, rows_by_dataset):
            _ = (connection, context, rows_by_dataset)
            return ("money_reconciliation_failed",)

    base_reg, money_builder = build_runtime_registry()
    readers = {
        desc.key: base_reg.get(desc.key).reader
        for desc in base_reg.descriptors(active_only=True)
        if base_reg.get(desc.key).reader is not None
    }
    failing_reg = ExportRegistry(
        ExportRegistryConfig(
            active_categories=frozenset({"maintenance"}),
            readers=readers,
            validators={"money/financial_activity": (_FailingMoneyValidator(),)},
            require_readers=True,
        )
    )

    result, csvs, _ = _run_package(
        tmp_path,
        db_path,
        failing_reg,
        ["maintenance/issue_expenses", "money/financial_activity"],
        money_summary_builder=money_builder,
    )
    assert result.lifecycle_state == ExportJobState.PARTIAL
    outcomes = {o.dataset_key: o for o in result.datasets}
    assert outcomes["maintenance/issue_expenses"].outcome_status == DatasetOutcomeStatus.INCLUDED
    assert outcomes["maintenance/issues"].selection_origin == SelectionOrigin.REQUIRED
    assert outcomes["maintenance/issues"].outcome_status == DatasetOutcomeStatus.INCLUDED
    assert outcomes["money/financial_activity"].outcome_status == DatasetOutcomeStatus.FAILED
    assert "money/financial_activity.csv" not in csvs

    # Only _ISSUE_1 is referenced by issue_expenses; _ISSUE_2 and _ISSUE_3 excluded!
    # Required-only parent row populates only required_when_parent columns.
    parent_rows = csvs["maintenance/issues.csv"]
    assert len(parent_rows) == 1
    assert parent_rows[0]["issue_id"] == _ISSUE_1
    assert parent_rows[0]["summary"] == "Kitchen sink leak"
    assert parent_rows[0]["reported_at_utc"] == ""
    assert parent_rows[0]["reporter_name"] == ""
    assert parent_rows[0]["description"] == ""


def test_b1_read_blocked_optional_enrichment_never_opens_blocked_tables(tmp_path: Path) -> None:
    db_path = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db_path)

    # Verify via SQLite authorizer that when portfolio & parties are read-blocked,
    # none of the 7 Maintenance readers touch properties, spaces, or parties.
    blocked_tables = {"properties", "spaces", "parties"}
    touched_blocked: list[str] = []

    raw_conn = sqlite3.connect(db_path)

    def _authorizer(action, arg1, _arg2, _dbname, _source):
        if action == sqlite3.SQLITE_READ and arg1 in blocked_tables:
            touched_blocked.append(str(arg1))
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    raw_conn.set_authorizer(_authorizer)
    engine = create_engine("sqlite://", creator=lambda: raw_conn)
    readers = build_maintenance_export_readers()
    ctx = SnapshotContext(
        workspace_id=_WS_ID,
        workspace_generation=1,
        as_of_utc=_AS_OF,
        format_version="1.0",
        disclosures=DisclosureOptions(),
        read_blocked_modules=frozenset({"portfolio", "parties"}),
    )
    try:
        with engine.connect() as conn:
            warnings_seen: dict[str, list[str]] = {}
            quote_statuses: list[str] = []
            issue_rows: list[dict[str, object]] = []
            for key, reader in readers.items():
                w_list: list[str] = []
                for batch in reader.read_batches(
                    conn,
                    ctx,
                    DatasetReadScope(dataset_key=key, selection_origin=SelectionOrigin.SELECTED),
                ):
                    w_list.extend(batch.warnings)
                    if key == "maintenance/issues":
                        issue_rows.extend(batch.rows)
                    if key == "maintenance/quotes":
                        quote_statuses.extend(str(r["status"]) for r in batch.rows)
                warnings_seen[key] = w_list
    finally:
        engine.dispose()

    assert touched_blocked == []
    assert issue_rows[0]["property_name"] is None
    assert issue_rows[0]["space_name"] is None
    assert issue_rows[0]["reporter_name"] is None  # party reporter withheld when parties blocked
    assert issue_rows[1]["reporter_name"] == "Operator Jane"  # local_operator preserved
    assert quote_statuses == ["active", "expired", "declined", "withdrawn"]
    assert "optional_enrichment_unavailable" in warnings_seen["maintenance/issues"]
    assert "optional_enrichment_unavailable" in warnings_seen["maintenance/quotes"]
    assert "optional_enrichment_unavailable" in warnings_seen["maintenance/assignments"]
    assert "optional_enrichment_unavailable" in warnings_seen["maintenance/appointments"]

    # Also verify Tier 2 read_blocked maintenance withholds all maintenance datasets cleanly.
    registry, _ = build_runtime_registry()
    plan = registry.plan_selection(
        ["portfolio/properties", "maintenance/quotes"],
        read_blocked_modules=frozenset({"maintenance"}),
    )
    assert plan.selected_datasets == ("portfolio/properties",)
    assert len(plan.blocked_datasets) == 1
    assert plan.blocked_datasets[0].dataset_key == "maintenance/quotes"


def test_b1_settings_http_catalog_preview_estimates_and_end_to_end_zip(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    cfg_path = tmp_path / "local-config.json"
    cfg_path.write_text(json.dumps({"localWorkspacePath": str(ws_dir)}), encoding="utf-8")
    svc = WorkspaceService.from_local_config(cfg_path)
    svc.initialize()
    _seed_maintenance_fixture(svc.paths.database, insert_workspace_meta=False)

    api_app = create_app(cfg_path)
    origin = "http://127.0.0.1:8000"

    with TestClient(api_app, base_url=origin, headers={"Origin": origin}) as client:
        cat_resp = client.get(f"{EXPORTS_ROUTE_PREFIX}/catalog")
        assert cat_resp.status_code == 200, cat_resp.text
        cat = cat_resp.json()
        assert cat["coverageScope"] == "full_records"
        assert [c["key"] for c in cat["categories"] if c["available"]] == [
            "portfolio",
            "people",
            "leases",
            "money",
            "maintenance",
            "inspections",
            "tasks",
            "communications",
            "owners",
            "reviews",
            "documents",
        ]
        assert cat["outstandingMilestoneBCategories"] == []

        maint_keys = [d["key"] for d in cat["datasets"] if d["category"] == "maintenance"]
        assert len(maint_keys) == 7

        prev_resp = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/preview",
            json={"formatVersion": "1.0", "datasets": maint_keys},
        )
        assert prev_resp.status_code == 200, prev_resp.text
        prev = prev_resp.json()
        assert prev["estimatesAvailable"] is True
        estimates = {i["datasetKey"]: i["estimatedRows"] for i in prev["selectedDatasets"]}
        assert estimates == {
            "maintenance/issues": 3,
            "maintenance/cost_contexts": 1,
            "maintenance/quotes": 4,
            "maintenance/assignments": 2,
            "maintenance/appointments": 3,
            "maintenance/work_journal": 2,
            "maintenance/issue_expenses": 2,
        }

        admit_resp = client.post(
            EXPORTS_ROUTE_PREFIX,
            json={
                "requestKey": "b1-maint-http-e2e-req-0001",
                "formatVersion": "1.0",
                "datasets": maint_keys,
                "disclosures": {"includePrivateNotes": False},
                "localConfirmed": True,
                "expectedSelectionDigest": prev["selectionDigest"],
            },
        )
        assert admit_resp.status_code == 202, admit_resp.text
        op_id = admit_resp.json()["operationId"]

        deadline = time.monotonic() + 10.0
        detail: dict = {}
        while time.monotonic() < deadline:
            detail_resp = client.get(f"{EXPORTS_ROUTE_PREFIX}/{op_id}")
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            if detail["lifecycleState"] in {"complete", "partial", "failed"}:
                break
            time.sleep(0.05)
        assert detail["lifecycleState"] == "complete", detail

        dl_resp = client.post(
            f"{EXPORTS_ROUTE_PREFIX}/{op_id}/download",
            json={"localConfirmed": True},
        )
        assert dl_resp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(dl_resp.content)) as zf:
            names = set(zf.namelist())
            for key in maint_keys:
                assert f"{key}.csv" in names
            readme = zf.read("README.txt").decode("utf-8")
            assert "Coverage scope: Full records (Release B)" in readme


def test_b1_orphan_quote_and_expense_link_validation_and_quote_tz_fallback_warning(
    tmp_path: Path,
) -> None:
    db_path = _init_business_db(tmp_path)
    _seed_maintenance_fixture(db_path)

    # 1. Portfolio read-blocked (parties readable): quote with valid_through emits
    #    optional_enrichment_unavailable when falling back to reported_timezone.
    readers = build_maintenance_export_readers()
    engine = create_engine(f"sqlite:///{db_path}")
    ctx_port_blocked = SnapshotContext(
        workspace_id=_WS_ID,
        workspace_generation=1,
        as_of_utc=_AS_OF,
        format_version="1.0",
        disclosures=DisclosureOptions(),
        read_blocked_modules=frozenset({"portfolio"}),
    )
    try:
        with engine.connect() as conn:
            quote_warnings: list[str] = []
            for batch in readers["maintenance/quotes"].read_batches(
                conn,
                ctx_port_blocked,
                DatasetReadScope(
                    dataset_key="maintenance/quotes",
                    selection_origin=SelectionOrigin.SELECTED,
                ),
            ):
                quote_warnings.extend(batch.warnings)
    finally:
        engine.dispose()
    # 2 active/expired quotes have valid_through IS NOT NULL -> 2 fallback warnings!
    assert quote_warnings == [
        "optional_enrichment_unavailable",
        "optional_enrichment_unavailable",
    ]

    # 2. Finance read-blocked: MaintenanceIssueExpensesExportReader never opens `expenses` table.
    touched_expenses: list[str] = []
    raw_conn = sqlite3.connect(db_path)

    def _deny_expenses(action, arg1, _arg2, _dbname, _source):
        if action == sqlite3.SQLITE_READ and arg1 == "expenses":
            touched_expenses.append(str(arg1))
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    raw_conn.set_authorizer(_deny_expenses)
    fin_blocked_engine = create_engine("sqlite://", creator=lambda: raw_conn)
    ctx_fin_blocked = SnapshotContext(
        workspace_id=_WS_ID,
        workspace_generation=1,
        as_of_utc=_AS_OF,
        format_version="1.0",
        disclosures=DisclosureOptions(),
        read_blocked_modules=frozenset({"finance"}),
    )
    try:
        with fin_blocked_engine.connect() as conn:
            link_rows = [
                row
                for batch in readers["maintenance/issue_expenses"].read_batches(
                    conn,
                    ctx_fin_blocked,
                    DatasetReadScope(
                        dataset_key="maintenance/issue_expenses",
                        selection_origin=SelectionOrigin.SELECTED,
                    ),
                )
                for row in batch.rows
            ]
    finally:
        fin_blocked_engine.dispose()
    assert touched_expenses == []
    assert len(link_rows) == 2

    # 3. Orphan quote (missing maintenance_issues row) fails explicitly instead of silently dropping.
    corrupt_conn = sqlite3.connect(db_path)
    corrupt_conn.execute("PRAGMA foreign_keys = OFF")
    corrupt_conn.execute(
        "INSERT INTO maintenance_quotes "
        "(id, issue_id, provider_party_id, provider_display_name_snapshot, label, scope_summary, "
        "amount_minor, currency_code, received_on, idempotency_key, request_fingerprint, created_at) "
        "VALUES ('b1000000-0000-4000-8000-000000000499', 'b1000000-0000-4000-8000-999999999999', "
        "?, 'Apex Old', 'Orphan Q', 'ORPHAN', 10000, 'USD', '2026-06-15', 'ik-q99', ?, ?)",
        (_PROV_A_ID, "e" * 64, _TS),
    )
    # 4. Orphan expense link (missing expenses row) fails explicitly when finance is readable.
    corrupt_conn.execute(
        "INSERT INTO maintenance_issue_expense_links "
        "(id, issue_id, expense_id, idempotency_key, request_fingerprint, created_at) "
        "VALUES ('b1000000-0000-4000-8000-000000000899', ?, "
        "'b1000000-0000-4000-8000-888888888888', 'ik-l99', ?, ?)",
        (_ISSUE_1, "4" * 64, _TS),
    )
    corrupt_conn.commit()
    corrupt_conn.close()

    engine2 = create_engine(f"sqlite:///{db_path}")
    ctx_clean = SnapshotContext(
        workspace_id=_WS_ID,
        workspace_generation=1,
        as_of_utc=_AS_OF,
        format_version="1.0",
        disclosures=DisclosureOptions(),
    )
    try:
        with engine2.connect() as conn:
            try:
                list(
                    readers["maintenance/quotes"].read_batches(
                        conn,
                        ctx_clean,
                        DatasetReadScope(
                            dataset_key="maintenance/quotes",
                            selection_origin=SelectionOrigin.SELECTED,
                        ),
                    )
                )
            except ExportSerializationError as exc:
                assert exc.code == "missing_required_reference"
            else:
                raise AssertionError("Expected missing_required_reference for orphan quote")

            try:
                list(
                    readers["maintenance/issue_expenses"].read_batches(
                        conn,
                        ctx_clean,
                        DatasetReadScope(
                            dataset_key="maintenance/issue_expenses",
                            selection_origin=SelectionOrigin.SELECTED,
                        ),
                    )
                )
            except ExportSerializationError as exc:
                assert exc.code == "missing_required_reference"
            else:
                raise AssertionError("Expected missing_required_reference for orphan expense link")
    finally:
        engine2.dispose()


def test_b1_registry_rejects_unknown_active_category() -> None:
    try:
        ExportRegistry(ExportRegistryConfig(active_categories=frozenset({"nonexistent"})))
    except Exception as exc:
        assert "unknown_active_category" in str(exc)
    else:
        raise AssertionError("Expected unknown_active_category RegistryValidationError")
