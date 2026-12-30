"""Slice A1 tests: frozen v1.0 contract, golden headers, registry validation & ownership."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import inspect

from app.modules.exports.application.ports import DatasetBatch, DatasetReadScope, SnapshotContext
from app.modules.exports.application.registry import ExportRegistry, ExportRegistryConfig
from app.modules.exports.domain.contract_v1 import (
    CATEGORIES_V1,
    DATASETS_V1,
    SUMMARY_COLUMNS,
    frozen_contract_digest,
)
from app.modules.exports.domain.exclusions import (
    EXCLUDED_BUSINESS_TABLES,
    classify_schema_table_coverage,
)
from app.modules.exports.domain.models import (
    FORMAT_VERSION,
    CoverageScope,
    ExportDatasetDescriptor,
    ExportFieldDescriptor,
    ExportReferenceExpectation,
    FieldKind,
    FieldSensitivity,
    Milestone,
    RegistryValidationError,
)
from app.platform.product_migrations import initialize_latest_schema
from app.platform.sqlite_engine import create_sqlite_engine

# Golden column inventory directly transcribed from docs/active/DATA-004_CSV_CONTRACT.md.
GOLDEN_HEADERS_V1: dict[str, tuple[str, ...]] = {
    # Portfolio
    "portfolio/properties": (
        "property_id",
        "display_name",
        "property_type",
        "inventory_layout",
        "address_line_1",
        "address_line_2",
        "city",
        "region",
        "postal_code",
        "country_code",
        "time_zone",
        "local_date_at_export",
        "status",
        "archived_at_utc",
        "notes",
    ),
    "portfolio/spaces": (
        "space_id",
        "property_id",
        "property_name",
        "display_name",
        "space_kind",
        "suite_or_floor",
        "status",
        "archived_at_utc",
        "occupancy_at_export",
        "availability_at_export",
        "notes",
    ),
    "portfolio/property_ownerships": (
        "ownership_id",
        "property_id",
        "property_name",
        "owner_kind",
        "party_id",
        "owner_name",
        "share_percent",
        "starts_on",
        "ends_on_exclusive",
        "last_included_on",
        "state_at_export",
    ),
    "portfolio/space_occupancy": (
        "occupancy_id",
        "space_id",
        "space_name",
        "occupancy_status",
        "starts_on",
        "ends_on_exclusive",
        "last_included_on",
        "state_at_export",
        "source_kind",
        "source_id",
        "note",
    ),
    "portfolio/space_availability": (
        "space_id",
        "space_name",
        "availability_status",
        "available_on",
        "source_kind",
        "source_id",
        "note",
    ),
    # People
    "people/parties": ("party_id", "party_kind", "display_name", "status", "archived_at_utc"),
    "people/party_contacts": (
        "contact_id",
        "party_id",
        "party_name",
        "method_kind",
        "label",
        "display_value",
        "extension",
        "is_primary",
        "status",
        "archived_at_utc",
    ),
    "people/owners": ("party_id", "display_name", "status", "archived_at_utc"),
    "people/tenants": (
        "party_id",
        "display_name",
        "preferred_contact_id",
        "do_not_contact",
        "identification_recorded",
        "status",
        "archived_at_utc",
        "notes",
    ),
    "people/providers": (
        "party_id",
        "display_name",
        "selection_status",
        "selection_reason",
        "identification_recorded",
        "status",
        "archived_at_utc",
        "notes",
    ),
    "people/provider_categories": (
        "category_id",
        "display_name",
        "description",
        "display_order",
        "status",
        "archived_at_utc",
    ),
    "people/provider_category_assignments": (
        "assignment_id",
        "provider_party_id",
        "category_id",
        "category_name",
        "status",
        "archived_at_utc",
    ),
    "people/provider_services": (
        "service_id",
        "provider_party_id",
        "display_name",
        "status",
        "archived_at_utc",
    ),
    "people/provider_service_areas": (
        "area_id",
        "provider_party_id",
        "display_name",
        "country_code",
        "status",
        "archived_at_utc",
    ),
    "people/provider_work_history": (
        "work_id",
        "provider_party_id",
        "property_id",
        "property_name",
        "performed_on",
        "summary",
        "outcome_notes",
        "archived_at_utc",
    ),
    "people/provider_references": (
        "reference_id",
        "provider_party_id",
        "reference_name",
        "organization_name",
        "relationship",
        "email",
        "phone",
        "notes",
        "archived_at_utc",
    ),
    "people/provider_reputation_links": (
        "link_id",
        "provider_party_id",
        "source_kind",
        "source_name",
        "url",
        "last_checked_on",
        "notes",
        "archived_at_utc",
    ),
    "people/workspace_members": ("member_id", "display_name", "status", "archived_at_utc"),
    # Leases
    "leases/leases": (
        "lease_id",
        "space_id",
        "space_name",
        "property_id",
        "property_name",
        "lease_kind",
        "status",
        "contract_starts_on",
        "contract_ends_on_exclusive",
        "contract_last_included_on",
        "occupancy_starts_on",
        "executed_on",
        "actual_move_out_on",
        "end_reason",
        "utilities",
        "max_occupants",
        "pet_policy",
        "smoking_policy",
        "subletting_policy",
        "short_stay_policy",
        "renters_insurance_required",
        "renters_insurance_min_liability",
        "early_termination_terms",
        "policy_notes",
        "notes",
    ),
    "leases/lease_terms": (
        "term_id",
        "lease_id",
        "effective_on",
        "ends_on_exclusive",
        "last_included_on",
        "state_at_export",
        "base_rent",
        "currency_code",
        "payment_frequency",
        "payment_due_day",
        "agreed_security_deposit",
        "proration_method",
        "notice_clause",
        "end_of_term_behavior",
        "deposit_return_window_days",
        "deposit_interest_rate_percent",
        "deposit_rule_reference",
    ),
    "leases/recurring_charges": (
        "charge_id",
        "term_id",
        "charge_kind",
        "label",
        "amount",
        "currency_code",
        "prorate",
        "sort_order",
    ),
    "leases/lease_participants": (
        "participant_id",
        "lease_id",
        "tenant_party_id",
        "tenant_name",
        "participant_role",
        "starts_on",
        "ends_on_exclusive",
        "last_included_on",
        "notes",
    ),
    "leases/lease_operating_notes": (
        "note_id",
        "lease_id",
        "category",
        "effective_on",
        "note",
        "source_reference",
        "recorded_at_utc",
        "recorded_by_member_id",
    ),
    "leases/renewal_options": (
        "option_id",
        "lease_id",
        "status",
        "proposed_starts_on",
        "proposed_ends_on_exclusive",
        "notice_due_on",
        "response_due_on",
        "decided_on",
        "notes",
    ),
    "leases/termination_cases": (
        "case_id",
        "lease_id",
        "status",
        "reason",
        "notice_received_on",
        "requested_termination_on",
        "expected_move_out_on",
        "agreed_termination_on",
        "accepted_on",
        "completed_on",
        "tenant_explanation",
        "contract_clause_reference",
        "operator_notes",
    ),
    "leases/termination_proposals": (
        "proposal_id",
        "case_id",
        "status",
        "proposed_termination_on",
        "expected_move_out_on",
        "rent_responsibility_ends_on",
        "termination_fee",
        "currency_code",
        "fee_waived",
        "replacement_tenant_condition",
        "access_arrangement",
        "other_terms",
        "response_due_on",
        "decided_on",
    ),
    # Money
    "money/financial_activity": (
        "record_type",
        "record_id",
        "activity_type",
        "status",
        "activity_on",
        "due_on",
        "period_starts_on",
        "period_last_included_on",
        "time_zone",
        "local_date_at_export",
        "property_id",
        "property_name",
        "space_id",
        "space_name",
        "lease_id",
        "lease_label",
        "category_id",
        "category_name",
        "description",
        "payer_kind",
        "payer_party_id",
        "payer_name",
        "recipient_kind",
        "recipient_party_id",
        "recipient_name",
        "provider_party_id",
        "provider_name",
        "reported_by_owner_party_id",
        "source_kind",
        "source_id",
        "funding_source",
        "payment_batch_id",
        "payment_method",
        "masked_reference",
        "deposit_account_id",
        "destination_account_id",
        "destination_lease_id",
        "currency_code",
        "money_in",
        "money_out",
        "net_movement",
        "recorded_receipt_amount",
        "outstanding",
        "unapplied_credit",
        "noncash_amount",
        "scheduled_amount",
        "deposit_obligation",
        "destination_deposit_obligation",
        "coverage_status",
        "notes",
    ),
    # Maintenance
    "maintenance/issues": (
        "issue_id",
        "property_id",
        "property_name",
        "space_id",
        "space_name",
        "inspection_observation_id",
        "summary",
        "description",
        "category",
        "category_detail",
        "priority",
        "status",
        "reported_at_utc",
        "reported_local",
        "reported_time_zone",
        "reporter_role",
        "reporter_kind",
        "reporter_party_id",
        "reporter_name",
        "resolution_summary",
        "resolved_at_utc",
        "cancelled_at_utc",
        "cancellation_reason",
    ),
    "maintenance/cost_contexts": (
        "context_id",
        "issue_id",
        "context_kind",
        "label",
        "amount",
        "currency_code",
        "observed_on",
        "source_note",
    ),
    "maintenance/quotes": (
        "quote_id",
        "issue_id",
        "provider_party_id",
        "provider_name",
        "label",
        "scope_summary",
        "amount",
        "currency_code",
        "received_on",
        "valid_through",
        "earliest_work_start_on",
        "estimated_work_finish_on",
        "status",
        "terms_notes",
    ),
    "maintenance/assignments": (
        "assignment_id",
        "issue_id",
        "provider_party_id",
        "provider_name",
        "quote_id",
        "assigned_at_utc",
        "ended_at_utc",
        "selection_reason",
        "instructions",
        "end_reason",
    ),
    "maintenance/appointments": (
        "appointment_id",
        "issue_id",
        "assignment_id",
        "provider_party_id",
        "provider_name",
        "starts_at_utc",
        "starts_local",
        "ends_at_utc",
        "ends_local",
        "time_zone",
        "purpose",
        "instructions",
        "entry_notice_sent_at_utc",
        "entry_notice_method",
        "status",
        "completed_at_utc",
        "outcome_note",
        "cancelled_at_utc",
        "cancellation_reason",
    ),
    "maintenance/work_journal": (
        "entry_id",
        "issue_id",
        "assignment_id",
        "entry_kind",
        "source_kind",
        "occurred_at_utc",
        "occurred_local",
        "time_zone",
        "summary",
        "detail",
        "outcome_status",
        "outcome_summary",
        "follow_up_required",
        "operator_verified",
    ),
    "maintenance/issue_expenses": ("link_id", "issue_id", "expense_id", "archived_at_utc"),
    # Inspections
    "inspections/templates": (
        "template_id",
        "display_name",
        "applicability",
        "archived_at_utc",
        "notes",
    ),
    "inspections/template_items": (
        "item_id",
        "template_id",
        "area_name",
        "item_name",
        "sort_order",
    ),
    "inspections/reports": (
        "report_id",
        "lease_id",
        "space_id",
        "space_name",
        "report_kind",
        "status",
        "walkthrough_on",
        "conducted_by",
        "tenant_presence",
        "finalized_at_utc",
        "general_notes",
    ),
    "inspections/areas": ("area_id", "report_id", "display_name", "sort_order", "notes"),
    "inspections/observations": (
        "observation_id",
        "area_id",
        "item_name",
        "condition_state",
        "cleanliness_state",
        "observed_on",
        "is_completed",
        "completed_at_utc",
        "sort_order",
        "notes",
    ),
    "inspections/acknowledgments": (
        "acknowledgment_id",
        "report_id",
        "participant_id",
        "status",
        "acknowledged_on",
        "notes",
    ),
    "inspections/comparisons": (
        "comparison_id",
        "lease_id",
        "pre_report_id",
        "post_report_id",
        "pre_observation_id",
        "post_observation_id",
        "comparison_state",
        "operator_notes",
    ),
    # Coordination & documents
    "tasks/tasks": (
        "task_id",
        "title",
        "status",
        "priority",
        "is_all_day",
        "due_on",
        "due_at_utc",
        "due_local",
        "due_time_zone",
        "completed_at_utc",
        "cancelled_at_utc",
        "related_type",
        "related_id",
        "related_label",
        "waiting_for_kind",
        "waiting_for_label",
        "follow_up_at_utc",
        "follow_up_local",
        "follow_up_time_zone",
        "notes",
        "outcome_note",
    ),
    "tasks/reminders": (
        "reminder_id",
        "task_id",
        "remind_at_utc",
        "remind_local",
        "time_zone",
        "status",
        "acknowledged_at_utc",
        "dismissed_at_utc",
    ),
    "communications/communications": (
        "communication_id",
        "direction",
        "channel",
        "status",
        "occurred_at_utc",
        "occurred_local",
        "time_zone",
        "recorded_at_utc",
        "subject",
        "body",
    ),
    "communications/participants": (
        "participant_id",
        "communication_id",
        "party_id",
        "party_name",
        "contact_id",
        "role",
    ),
    "communications/links": (
        "link_id",
        "communication_id",
        "entity_type",
        "entity_id",
        "property_time_zone",
    ),
    "owners/concerns": (
        "concern_id",
        "owner_party_id",
        "owner_name",
        "property_id",
        "property_name",
        "space_id",
        "space_name",
        "lease_id",
        "tenant_party_id",
        "originating_communication_id",
        "concern_type",
        "summary",
        "description",
        "priority",
        "status",
        "raised_at_utc",
        "raised_local",
        "time_zone",
        "resolved_at_utc",
        "resolution_summary",
        "dismissed_at_utc",
        "dismissal_reason",
    ),
    "reviews/information_reviews": (
        "review_id",
        "subject_kind",
        "subject_id",
        "area",
        "basis",
        "reason",
        "time_zone",
        "next_review_on",
        "recorded_by_member_id",
    ),
    "documents/files": (
        "file_id",
        "category",
        "media_type",
        "size_bytes",
        "uploaded_at_utc",
        "availability_at_export",
        "original_filename",
    ),
    "documents/file_links": (
        "link_id",
        "file_id",
        "entity_type",
        "entity_id",
        "purpose",
        "archived_at_utc",
    ),
}


class _StubReader:
    def __init__(self, owning_module: str) -> None:
        self._owning_module = owning_module

    @property
    def owning_module(self) -> str:
        return self._owning_module

    def read_batches(self, connection: object, context: SnapshotContext, scope: DatasetReadScope):
        yield DatasetBatch(rows=())


def test_frozen_v1_contract_matches_golden_headers_and_counts() -> None:
    registry = ExportRegistry(
        ExportRegistryConfig(active_milestones=frozenset({Milestone.A, Milestone.B}))
    )
    descriptors = registry.descriptors(active_only=False)
    assert len(descriptors) == 50
    assert sum(1 for item in descriptors if item.milestone == Milestone.A) == 27
    assert sum(1 for item in descriptors if item.milestone == Milestone.B) == 23
    assert SUMMARY_COLUMNS == (
        "dataset",
        "category",
        "selection",
        "status",
        "row_count",
        "file",
        "reason_code",
        "warning_count",
    )
    assert {item.key for item in descriptors} == set(GOLDEN_HEADERS_V1)
    for item in descriptors:
        assert item.column_names == GOLDEN_HEADERS_V1[item.key], f"Mismatch on {item.key}"
        assert item.filename == f"{item.key}.csv"
        for col in item.fields:
            assert "†" not in col.name and "‡" not in col.name


def test_frozen_contract_digest_is_deterministic_and_sensitive_to_changes() -> None:
    registry_a1 = ExportRegistry(ExportRegistryConfig(active_milestones=frozenset({Milestone.A})))
    registry_a2 = ExportRegistry(ExportRegistryConfig(active_milestones=frozenset({Milestone.A})))
    assert registry_a1.contract_digest == registry_a2.contract_digest
    assert registry_a1.coverage_scope == CoverageScope.CORE_RECORDS

    registry_ab = ExportRegistry(
        ExportRegistryConfig(active_milestones=frozenset({Milestone.A, Milestone.B}))
    )
    assert registry_ab.coverage_scope == CoverageScope.FULL_RECORDS
    assert registry_ab.contract_digest != registry_a1.contract_digest

    # Mutating a single column sensitivity or name must alter the frozen contract digest.
    first = DATASETS_V1[0]
    altered_fields = (
        *first.fields[:-1],
        replace(first.fields[-1], sensitivity=FieldSensitivity.ORDINARY),
    )
    altered_datasets = (replace(first, fields=altered_fields), *DATASETS_V1[1:])
    assert frozen_contract_digest(altered_datasets) != frozen_contract_digest(DATASETS_V1)


def test_live_business_sqlite_schema_has_100_percent_inclusion_or_exclusion_coverage(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "business.sqlite"
    initialize_latest_schema(db_path)
    engine = create_sqlite_engine(db_path)
    try:
        live_tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    included_tables = {table for item in DATASETS_V1 for table in item.source_tables}
    unclassified, overlapping, stale = classify_schema_table_coverage(live_tables, included_tables)
    assert unclassified == frozenset(), f"Unclassified business tables: {sorted(unclassified)}"
    assert overlapping == frozenset(), f"Tables both included & excluded: {sorted(overlapping)}"
    assert stale == frozenset(), f"Stale tables absent from live schema: {sorted(stale)}"
    assert "audit_events" in EXCLUDED_BUSINESS_TABLES
    assert "intake_sources" in EXCLUDED_BUSINESS_TABLES
    assert "ai_drafts" in EXCLUDED_BUSINESS_TABLES
    assert "file_content_locations" in EXCLUDED_BUSINESS_TABLES
    assert "operator_recovery_records" in EXCLUDED_BUSINESS_TABLES


def test_registry_rejects_cycles_missing_readers_and_contract_defects() -> None:
    # 1. Dependency cycle (A -> B -> A)
    ds_a = ExportDatasetDescriptor(
        key="portfolio/alpha",
        category="portfolio",
        milestone=Milestone.A,
        label="Alpha",
        description="Alpha",
        owning_module="portfolio",
        required_modules=("portfolio",),
        source_tables=("properties",),
        row_key=("id",),
        order_by=("id",),
        dependencies=("portfolio/beta",),
        fields=(ExportFieldDescriptor("id", FieldKind.ID, required_when_parent=True),),
    )
    ds_b = replace(ds_a, key="portfolio/beta", dependencies=("portfolio/alpha",))
    with pytest.raises(RegistryValidationError) as exc_cycle:
        ExportRegistry(ExportRegistryConfig(datasets=(ds_a, ds_b)))
    assert exc_cycle.value.code == "dependency_cycle"

    # 2. Missing reader when require_readers=True
    with pytest.raises(RegistryValidationError) as exc_reader:
        ExportRegistry(ExportRegistryConfig(require_readers=True))
    assert exc_reader.value.code == "missing_reader"

    # 3. Reader owning_module mismatch
    with pytest.raises(RegistryValidationError) as exc_owner:
        ExportRegistry(
            ExportRegistryConfig(
                readers={"portfolio/properties": _StubReader("finance")},
            )
        )
    assert exc_owner.value.code == "reader_owner_mismatch"

    # 4. Duplicate dataset key
    with pytest.raises(RegistryValidationError) as exc_dup:
        ExportRegistry(ExportRegistryConfig(datasets=(DATASETS_V1[0], DATASETS_V1[0])))
    assert exc_dup.value.code == "duplicate_dataset_key"

    # 5. Undeclared row_key column
    bad_key = replace(DATASETS_V1[0], row_key=("nonexistent_id",))
    with pytest.raises(RegistryValidationError) as exc_col:
        ExportRegistry(ExportRegistryConfig(datasets=(bad_key,)))
    assert exc_col.value.code == "undeclared_row_key_column"

    # 6. Undeclared reference column
    bad_ref = replace(
        DATASETS_V1[0],
        expected_references=(ExportReferenceExpectation("missing_col", "portfolio/properties"),),
    )
    with pytest.raises(RegistryValidationError) as exc_ref:
        ExportRegistry(ExportRegistryConfig(datasets=(bad_ref,)))
    assert exc_ref.value.code == "undeclared_reference_column"

    # 7. Sensitive column marked required_when_parent
    bad_parent_col = replace(
        DATASETS_V1[0],
        fields=(
            ExportFieldDescriptor("property_id", FieldKind.ID, required_when_parent=True),
            ExportFieldDescriptor(
                "notes",
                FieldKind.TEXT,
                sensitivity=FieldSensitivity.PRIVATE_NOTE,
                required_when_parent=True,
            ),
        ),
    )
    with pytest.raises(RegistryValidationError) as exc_priv:
        ExportRegistry(ExportRegistryConfig(datasets=(bad_parent_col,)))
    assert exc_priv.value.code == "sensitive_parent_column"

    # 8. Milestone A depending on Milestone B
    bad_milestone_dep = replace(
        DATASETS_V1[0],
        dependencies=("maintenance/issues",),
    )
    with pytest.raises(RegistryValidationError) as exc_ms:
        ExportRegistry(
            ExportRegistryConfig(datasets=(bad_milestone_dep, *DATASETS_V1[1:])),
        )
    assert exc_ms.value.code == "cross_milestone_dependency"


def test_registry_accepts_full_milestone_a_readers_and_reports_catalog_coverage() -> None:
    readers = {
        item.key: _StubReader(item.owning_module)
        for item in DATASETS_V1
        if item.milestone == Milestone.A
    }
    registry = ExportRegistry(
        ExportRegistryConfig(
            active_milestones=frozenset({Milestone.A}),
            readers=readers,
            require_readers=True,
        )
    )
    catalog = registry.catalog()
    assert catalog.format_version == FORMAT_VERSION
    assert catalog.coverage_scope == CoverageScope.CORE_RECORDS
    assert catalog.outstanding_milestone_b_categories == (
        "maintenance",
        "inspections",
        "tasks",
        "communications",
        "owners",
        "reviews",
        "documents",
    )
    assert len(catalog.categories) == len(CATEGORIES_V1)
    assert [c.key for c in catalog.categories if c.available] == [
        "portfolio",
        "people",
        "leases",
        "money",
    ]
    # Reference-only dataset people/workspace_members must not appear in selectable catalog.
    people_cat = next(c for c in catalog.categories if c.key == "people")
    assert all(d.key != "people/workspace_members" for d in people_cat.datasets)


def test_exports_domain_and_application_respect_module_boundaries() -> None:
    exports_root = Path(__file__).resolve().parents[1]
    forbidden_roots = {"fastapi", "sqlalchemy", "starlette", "httpx"}
    for layer in ("domain", "application"):
        for py_file in (exports_root / layer).glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        assert top not in forbidden_roots, f"{py_file.name} imports {alias.name}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    assert top not in forbidden_roots, f"{py_file.name} imports {node.module}"
                    assert ".infrastructure" not in node.module, (
                        f"{py_file.name} couples to infrastructure: {node.module}"
                    )
