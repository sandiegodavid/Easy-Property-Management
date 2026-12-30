"""Explicit business table exclusions and prohibited entity boundaries for DATA-004."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType


class ExclusionCategory(StrEnum):
    """Reason a business SQLite table or target kind is excluded from CSV export."""

    AUDIT_AND_HISTORY = "audit_and_history"
    COMMAND_AND_PLATFORM = "command_and_platform"
    RAW_INTAKE_EVIDENCE = "raw_intake_evidence"
    AI_GOVERNANCE_AND_DRAFTS = "ai_governance_and_drafts"
    STORAGE_LOCATORS_AND_CLEANUP = "storage_locators_and_cleanup"
    FINANCE_INTERNAL_WORKINGS = "finance_internal_workings"


@dataclass(frozen=True)
class ExcludedTableRule:
    """Explicit exclusion decision for a non-exported SQLite business table."""

    table_name: str
    category: ExclusionCategory
    rationale: str


def _rule(table: str, category: ExclusionCategory, rationale: str) -> tuple[str, ExcludedTableRule]:
    return table, ExcludedTableRule(table_name=table, category=category, rationale=rationale)


_AUDIT_REASON = "Change history and audit trails are excluded from current-state CSV snapshots."
_COMMAND_REASON = "Command idempotency receipts and internal runtime state are excluded."
_INTAKE_REASON = "Raw Intake evidence, revisions and duplicate candidates are prohibited."
_AI_REASON = "AI model connections, tokens, runs, machine drafts and reviews are prohibited."
_STORAGE_REASON = "Content hashes, object storage locators and cleanup queues are prohibited."
_FINANCE_INTERNAL_REASON = (
    "Internal financial allocations, policy workings and schedules are excluded from DATA-004 "
    "and deferred to DATA-005."
)


EXCLUDED_BUSINESS_TABLES: Mapping[str, ExcludedTableRule] = MappingProxyType(
    dict(
        [
            # Audit & history
            _rule("audit_events", ExclusionCategory.AUDIT_AND_HISTORY, _AUDIT_REASON),
            # Command receipts & platform plumbing
            _rule("alembic_version", ExclusionCategory.COMMAND_AND_PLATFORM, _COMMAND_REASON),
            _rule(
                "command_attempt_fences",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule("workspace_metadata", ExclusionCategory.COMMAND_AND_PLATFORM, _COMMAND_REASON),
            _rule("operator_operations", ExclusionCategory.COMMAND_AND_PLATFORM, _COMMAND_REASON),
            _rule("operator_preferences", ExclusionCategory.COMMAND_AND_PLATFORM, _COMMAND_REASON),
            _rule(
                "operator_recovery_records",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                "Unfinished forms and hidden recovery records are excluded from CSV export.",
            ),
            _rule(
                "portfolio_inventory_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "space_status_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "party_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "tenant_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "provider_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "provider_category_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "lease_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "finance_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "finance_command_revisions",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "expense_category_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "prepaid_check_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "owner_rent_report_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "maintenance_command_receipts",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "maintenance_follow_up_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "inspection_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "task_creation_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "task_mutation_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "task_waiting_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "communication_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "owner_concern_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "owner_concern_follow_up_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "file_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "intake_source_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "ai_command_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            _rule(
                "ai_external_operations",
                ExclusionCategory.COMMAND_AND_PLATFORM,
                _COMMAND_REASON,
            ),
            # Raw Intake evidence
            _rule("intake_sources", ExclusionCategory.RAW_INTAKE_EVIDENCE, _INTAKE_REASON),
            _rule(
                "intake_evidence_revisions",
                ExclusionCategory.RAW_INTAKE_EVIDENCE,
                _INTAKE_REASON,
            ),
            _rule(
                "intake_revision_file_links",
                ExclusionCategory.RAW_INTAKE_EVIDENCE,
                _INTAKE_REASON,
            ),
            _rule(
                "intake_source_duplicate_candidates",
                ExclusionCategory.RAW_INTAKE_EVIDENCE,
                _INTAKE_REASON,
            ),
            # AI governance & machine drafts
            _rule("ai_settings", ExclusionCategory.AI_GOVERNANCE_AND_DRAFTS, _AI_REASON),
            _rule(
                "ai_model_connections",
                ExclusionCategory.AI_GOVERNANCE_AND_DRAFTS,
                _AI_REASON,
            ),
            _rule("ai_action_limits", ExclusionCategory.AI_GOVERNANCE_AND_DRAFTS, _AI_REASON),
            _rule("ai_runs", ExclusionCategory.AI_GOVERNANCE_AND_DRAFTS, _AI_REASON),
            _rule("ai_drafts", ExclusionCategory.AI_GOVERNANCE_AND_DRAFTS, _AI_REASON),
            _rule("ai_review_decisions", ExclusionCategory.AI_GOVERNANCE_AND_DRAFTS, _AI_REASON),
            # Storage locators & cleanup queues
            _rule(
                "file_content_locations",
                ExclusionCategory.STORAGE_LOCATORS_AND_CLEANUP,
                _STORAGE_REASON,
            ),
            _rule(
                "file_publication_cleanup_attentions",
                ExclusionCategory.STORAGE_LOCATORS_AND_CLEANUP,
                _STORAGE_REASON,
            ),
            # Finance internal workings deferred to DATA-005
            _rule(
                "rent_receipt_allocations",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "late_fee_receipt_allocations",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "late_fee_policy_versions",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "late_fee_waivers",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "late_fee_lease_waivers",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "rent_expectation_timeliness_reviews",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "rent_coverage_extensions",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "security_deposit_settlement_receipts",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
            _rule(
                "security_deposit_deduction_sources",
                ExclusionCategory.FINANCE_INTERNAL_WORKINGS,
                _FINANCE_INTERNAL_REASON,
            ),
        ]
    )
)

# Entity types that must never be exported as link targets, related records, or document owners.
PROHIBITED_LINK_ENTITY_TYPES: frozenset[str] = frozenset(
    {
        "intake_source",
        "intake_evidence_revision",
        "intake_revision",
        "intake",
        "ai_run",
        "ai_draft",
        "ai_model_connection",
        "ai_review_decision",
        "ai_settings",
        "operator_recovery_record",
        "operator_operation",
        "operator_preference",
        "audit_event",
        "business_event",
        "waiting_history",
        "access_session",
        "workspace_member_invite",
        "primary_transfer_request",
        "file_content_location",
        "workspace_metadata",
    }
)

# Non-business control stores that export readers must never open or join.
PROHIBITED_STORES: frozenset[str] = frozenset(
    {
        "access.sqlite",
        "admin.sqlite",
        "admin-recovery.sqlite",
        "host-inventory.sqlite",
        "recovery.sqlite",
        "exports.sqlite",
    }
)


def is_prohibited_entity_type(entity_type: str | None) -> bool:
    """Return True when an entity type is prohibited from export links or references."""
    if not entity_type:
        return False
    normalized = entity_type.strip().lower()
    if normalized in PROHIBITED_LINK_ENTITY_TYPES:
        return True
    return normalized.startswith(("intake_", "ai_", "audit_", "access_"))


def classify_schema_table_coverage(
    schema_tables: Iterable[str],
    included_tables: Iterable[str],
) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Compare live schema tables against included datasets and explicit exclusions.

    Returns ``(unclassified_tables, overlapping_tables, stale_tables)``.
    """
    live = frozenset(schema_tables)
    included = frozenset(included_tables)
    excluded = frozenset(EXCLUDED_BUSINESS_TABLES)
    known = included | excluded
    unclassified = live - known
    overlapping = included & excluded
    stale = known - live
    return unclassified, overlapping, stale
