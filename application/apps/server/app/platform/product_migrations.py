"""Latest-format-only Alembic schema initialization and validation."""

from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from app.platform.attempt_fences import validate_attempt_fences

from app.bootstrap.communication_context import SQLiteCommunicationContextOperations
from app.bootstrap.file_link_policies import build_file_link_policy_registry
from app.modules.ai_governance.application.registry import (
    ACTION_REGISTRY,
    ADAPTER_REGISTRY,
    APPROVAL_EVIDENCE_VALIDATORS,
    REDACTION_PROFILE_REGISTRY,
    SOURCE_VALIDATORS,
)
from app.modules.ai_governance.infrastructure.schema_validation import (
    validate_ai_governance_data,
    validate_ai_governance_structure,
)
from app.modules.audit.infrastructure.schema_validation import validate_audit_schema
from app.modules.communications.infrastructure.schema_validation import (
    validate_communication_data,
    validate_communication_structure,
)
from app.modules.files.infrastructure.command_validation import validate_file_commands
from app.modules.files.infrastructure.schema_validation import (
    validate_file_data,
    validate_file_structure,
)
from app.modules.finance.infrastructure.schema_validation import (
    validate_finance_data,
    validate_finance_schema,
)
from app.modules.inspections.infrastructure.schema_validation import (
    validate_inspection_data,
    validate_inspection_structure,
)
from app.modules.intake.infrastructure.schema_validation import (
    validate_intake_data,
    validate_intake_structure,
)
from app.modules.intake.infrastructure.source_reader import SQLiteIntakeSourceReader
from app.modules.leases.infrastructure.schema_validation import (
    validate_lease_data,
    validate_lease_structure,
)
from app.modules.maintenance.infrastructure.schema_validation import (
    validate_maintenance_data,
    validate_maintenance_structure,
)
from app.modules.owner_accounting.infrastructure.schema_validation import (
    validate_owner_accounting_data,
    validate_owner_accounting_structure,
)
from app.modules.owner_management.infrastructure.schema_validation import (
    validate_owner_concern_data,
    validate_owner_concern_structure,
)
from app.modules.operator.infrastructure.schema_validation import (
    validate_command_recovery,
    validate_coverage_targets,
    validate_operator_coverage_data,
    validate_operator_preferences_data,
    validate_operator_recovery_data,
    validate_operator_structure,
    validate_workspace_member_profiles_data,
)
from app.modules.operator.infrastructure.coverage_recovery import validate_coverage_recovery
from app.bootstrap.operator_recovery_composition import (
    compose_recovery_bindings,
    compose_attempt_namespaces,
)
from app.bootstrap.operator_coverage import compose_coverage_sources
from app.modules.portfolio.infrastructure.schema_validation import (
    validate_portfolio_data,
    validate_portfolio_structure,
)
from app.modules.portfolio.infrastructure.unit_of_work import SQLiteSourceTimelineReader
from app.modules.tasks.infrastructure.schema_validation import (
    validate_task_all_data,
    validate_task_structure,
)
from app.modules.parties.infrastructure.schema_validation import (
    validate_party_data,
    validate_party_structure,
)
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.tenants.infrastructure.schema_validation import (
    validate_tenant_data,
    validate_tenant_structure,
)
from app.modules.vendors.infrastructure.schema_validation import (
    validate_vendor_all_data,
    validate_vendor_structure,
)
from app.modules.workspace.infrastructure.schema_validation import validate_workspace_schema
from app.platform.migration_errors import MigrationSchemaError
from app.platform.module_integrity import ModuleIntegrityReport, build_module_report
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

logger = logging.getLogger(__name__)


class ProductSchemaError(MigrationSchemaError):
    """Raised when a workspace is not exactly the supported product schema."""


class ForeignKeyIntegrityError(ProductSchemaError):
    """A retained row references a missing parent."""


def _config(application_directory: Path | None = None) -> Config:
    root = (
        application_directory
        if application_directory is not None
        else Path(__file__).resolve().parents[4]
    )
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "database" / "sqlite-migrations"))
    return config


def current_revision(*, application_directory: Path | None = None) -> str:
    return ScriptDirectory.from_config(_config(application_directory)).get_current_head()


def initialize_latest_schema(
    database_path: Path, *, application_directory: Path | None = None
) -> None:
    """Apply the current baseline to a newly created, empty database."""
    engine = create_sqlite_engine(database_path)
    try:
        with immediate_transaction(engine) as connection:
            config = _config(application_directory)
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    except Exception as error:
        raise ProductSchemaError(
            f"Unable to apply the current workspace schema: {error}"
        ) from error
    finally:
        engine.dispose()


def validate_tier1_structure(connection, *, application_directory: Path | None = None) -> None:
    """Tier 1 hard workspace structural gates (DDL-only + foundational audit/preferences)."""
    if connection.execute(text("PRAGMA foreign_key_check")).first() is not None:
        raise ForeignKeyIntegrityError("Workspace database failed foreign-key integrity check.")
    actual_tables = set(
        connection.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
        ).scalars()
    )
    expected_tables = {
        "command_attempt_fences",
        "workspace_member_profiles",
        "operator_preferences",
        "operator_recovery_records",
        "operator_operations",
        "operator_coverage_reviews",
        "alembic_version",
        "workspace_metadata",
        "audit_events",
        "file_records",
        "file_content_locations",
        "file_links",
        "file_publication_cleanup_attentions",
        "file_command_operations",
        "tasks",
        "task_reminders",
        "task_waiting_operations",
        "task_creation_operations",
        "task_mutation_operations",
        "parties",
        "party_command_operations",
        "properties",
        "portfolio_inventory_operations",
        "property_ownerships",
        "spaces",
        "space_occupancy_periods",
        "space_availability",
        "space_status_operations",
        "tenant_profiles",
        "tenant_command_operations",
        "party_contact_methods",
        "leases",
        "lease_command_operations",
        "lease_term_versions",
        "lease_term_recurring_charges",
        "lease_operating_notes",
        "lease_participants",
        "lease_renewal_options",
        "lease_termination_cases",
        "lease_termination_proposals",
        "condition_reports",
        "inspection_command_operations",
        "condition_areas",
        "condition_observations",
        "condition_report_acknowledgments",
        "condition_comparisons",
        "condition_checklist_templates",
        "condition_checklist_template_items",
        "provider_profiles",
        "provider_command_operations",
        "provider_category_command_operations",
        "provider_categories",
        "provider_category_assignments",
        "provider_services",
        "provider_service_areas",
        "provider_work_history",
        "provider_references",
        "provider_reputation_links",
        "rent_expectations",
        "rent_coverage_extensions",
        "finance_command_operations",
        "finance_command_revisions",
        "rent_expectation_timeliness_reviews",
        "rent_expectation_adjustments",
        "rent_receipts",
        "rent_receipt_allocations",
        "prepaid_checks",
        "prepaid_check_operations",
        "expense_categories",
        "expense_category_command_operations",
        "expenses",
        "expense_refunds",
        "security_deposit_accounts",
        "security_deposit_receipts",
        "security_deposit_settlements",
        "security_deposit_settlement_receipts",
        "security_deposit_deductions",
        "security_deposit_deduction_sources",
        "security_deposit_credits",
        "security_deposit_refunds",
        "security_deposit_transfers",
        "late_fee_policy_versions",
        "late_fee_assessments",
        "late_fee_waivers",
        "late_fee_lease_waivers",
        "late_fee_receipts",
        "late_fee_receipt_allocations",
        "communications",
        "communication_participants",
        "communication_links",
        "communication_operations",
        "maintenance_issues",
        "maintenance_command_receipts",
        "maintenance_appointments",
        "maintenance_cost_contexts",
        "maintenance_issue_expense_links",
        "maintenance_follow_up_operations",
        "maintenance_quotes",
        "maintenance_assignments",
        "maintenance_work_journal_entries",
        "owner_rent_reports",
        "owner_rent_report_operations",
        "owner_concerns",
        "owner_concern_follow_up_operations",
        "owner_concern_command_operations",
        "ai_settings",
        "ai_command_operations",
        "ai_external_operations",
        "ai_model_connections",
        "ai_action_limits",
        "ai_runs",
        "ai_drafts",
        "ai_review_decisions",
        "intake_sources",
        "intake_evidence_revisions",
        "intake_revision_file_links",
        "intake_source_operations",
        "intake_source_duplicate_candidates",
    }
    if actual_tables != expected_tables:
        raise ProductSchemaError("Workspace database contains unsupported application tables.")
    revisions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    if revisions != [current_revision(application_directory=application_directory)]:
        raise ProductSchemaError("Workspace database is not at the current schema revision.")
    for validator in (
        validate_workspace_schema,
        validate_audit_schema,
        validate_file_structure,
        validate_task_structure,
        validate_party_structure,
        validate_portfolio_structure,
        validate_tenant_structure,
        validate_lease_structure,
        validate_inspection_structure,
        validate_vendor_structure,
        validate_finance_schema,
        validate_maintenance_structure,
        validate_owner_accounting_structure,
        validate_owner_concern_structure,
        validate_communication_structure,
        validate_intake_structure,
        validate_ai_governance_structure,
        validate_operator_structure,
        validate_operator_preferences_data,
        validate_workspace_member_profiles_data,
    ):
        validator(connection)


def tier2_validators(connection) -> list[tuple[str, Callable[[], None]]]:
    def _validate_leases() -> None:
        validate_lease_data(connection, SQLiteSourceTimelineReader())

    def _validate_files() -> None:
        validate_file_commands(connection)
        validate_file_data(connection, build_file_link_policy_registry().as_mapping())

    def _validate_operator_recovery() -> None:
        validate_attempt_fences(connection, compose_attempt_namespaces())
        validate_operator_recovery_data(connection)
        validate_command_recovery(connection, compose_recovery_bindings())

    def _validate_operator_coverage() -> None:
        validate_operator_coverage_data(connection)
        validate_coverage_targets(connection, compose_coverage_sources().portfolio)
        validate_coverage_recovery(connection)

    return [
        ("files", _validate_files),
        ("tasks", lambda: validate_task_all_data(connection)),
        ("parties", lambda: validate_party_data(connection)),
        ("portfolio", lambda: validate_portfolio_data(connection)),
        ("tenants", lambda: validate_tenant_data(connection)),
        ("leases", _validate_leases),
        ("inspections", lambda: validate_inspection_data(connection)),
        ("vendors", lambda: validate_vendor_all_data(connection)),
        ("finance", lambda: validate_finance_data(connection)),
        ("maintenance", lambda: validate_maintenance_data(connection)),
        ("owner_accounting", lambda: validate_owner_accounting_data(connection)),
        ("owner_management", lambda: validate_owner_concern_data(connection)),
        (
            "communications",
            lambda: validate_communication_data(
                connection,
                SQLiteCommunicationContextOperations(
                    SQLiteTaskTransactionOperations(),
                    SQLiteIntakeSourceReader(),
                ),
            ),
        ),
        ("intake", lambda: validate_intake_data(connection)),
        (
            "ai_governance",
            lambda: validate_ai_governance_data(
                connection,
                ACTION_REGISTRY,
                REDACTION_PROFILE_REGISTRY,
                ADAPTER_REGISTRY,
                APPROVAL_EVIDENCE_VALIDATORS,
                SOURCE_VALIDATORS,
            ),
        ),
        ("operator_recovery", _validate_operator_recovery),
        ("operator_coverage", _validate_operator_coverage),
    ]


def validate_latest_schema(
    database_path: Path, *, application_directory: Path | None = None
) -> None:
    """Strict validation: accept only exact Tier 1 structure and all Tier 2 data invariants."""
    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as connection:
            validate_tier1_structure(connection, application_directory=application_directory)
            for _module_key, check in tier2_validators(connection):
                check()
    except ProductSchemaError:
        raise
    except Exception as error:
        raise ProductSchemaError(f"Unable to validate workspace schema: {error}") from error
    finally:
        engine.dispose()


def validate_tiered_schema(
    database_path: Path,
    *,
    modules: set[str] | None = None,
    application_directory: Path | None = None,
) -> dict[str, ModuleIntegrityReport]:
    """Enforce Tier 1 structure strictly; isolate Tier 2 data-integrity failures per module."""
    degraded: dict[str, ModuleIntegrityReport] = {}
    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as connection:
            try:
                validate_tier1_structure(connection, application_directory=application_directory)
            except ProductSchemaError:
                raise
            except Exception as error:
                raise ProductSchemaError(f"Unable to validate workspace schema: {error}") from error
            for module_key, check in tier2_validators(connection):
                if modules is not None and module_key not in modules:
                    continue
                try:
                    check()
                except Exception as error:
                    report = build_module_report(module_key, connection)
                    degraded[module_key] = report
                    logger.error(
                        "module_integrity_degraded module=%s access_mode=%s diagnostic_code=%s "
                        "finding_digest=%s finding_count=%d suggested_action_count=%d "
                        "error_type=%s",
                        module_key,
                        report.access_mode,
                        report.diagnostic_code,
                        report.finding_digest,
                        len(report.findings),
                        len(report.suggested_actions),
                        type(error).__name__,
                    )
    finally:
        engine.dispose()
    return degraded
