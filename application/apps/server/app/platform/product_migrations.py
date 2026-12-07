"""Latest-format-only Alembic schema initialization and validation."""

from __future__ import annotations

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
from app.modules.ai_governance.infrastructure.schema_validation import validate_ai_governance_schema
from app.modules.audit.infrastructure.schema_validation import validate_audit_schema
from app.modules.communications.infrastructure.schema_validation import (
    validate_communication_schema,
)
from app.modules.files.infrastructure.schema_validation import (
    validate_file_data,
    validate_file_schema,
)
from app.modules.finance.infrastructure.schema_validation import (
    validate_finance_data,
    validate_finance_schema,
)
from app.modules.inspections.infrastructure.schema_validation import validate_inspection_schema
from app.modules.intake.infrastructure.schema_validation import validate_intake_schema
from app.modules.intake.infrastructure.source_reader import SQLiteIntakeSourceReader
from app.modules.leases.infrastructure.schema_validation import validate_lease_schema
from app.modules.maintenance.infrastructure.schema_validation import validate_maintenance_schema
from app.modules.owner_accounting.infrastructure.schema_validation import (
    validate_owner_accounting_schema,
)
from app.modules.owner_management.infrastructure.schema_validation import (
    validate_owner_concern_schema,
)
from app.modules.operator.infrastructure.schema_validation import validate_operator_schema
from app.modules.operator.infrastructure.schema_validation import validate_coverage_targets
from app.modules.operator.infrastructure.schema_validation import validate_command_recovery
from app.modules.operator.infrastructure.coverage_recovery import validate_coverage_recovery
from app.bootstrap.operator_recovery_composition import (
    compose_recovery_bindings,
    compose_attempt_namespaces,
)
from app.bootstrap.operator_coverage import compose_coverage_sources
from app.modules.portfolio.infrastructure.schema_validation import validate_portfolio_schema
from app.modules.portfolio.infrastructure.unit_of_work import SQLitePortfolioLeaseOperations
from app.modules.tasks.infrastructure.schema_validation import validate_task_schema
from app.modules.parties.infrastructure.schema_validation import validate_party_schema
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.tenants.infrastructure.schema_validation import validate_tenant_schema
from app.modules.vendors.infrastructure.schema_validation import (
    validate_vendor_data,
    validate_vendor_schema,
)
from app.modules.workspace.infrastructure.schema_validation import validate_workspace_schema
from app.platform.migration_errors import MigrationSchemaError
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


class ProductSchemaError(MigrationSchemaError):
    """Raised when a workspace is not exactly the supported product schema."""


def _config() -> Config:
    root = Path(__file__).resolve().parents[4]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "database" / "sqlite-migrations"))
    return config


def current_revision() -> str:
    return ScriptDirectory.from_config(_config()).get_current_head()


def initialize_latest_schema(database_path: Path) -> None:
    """Apply the current baseline to a newly created, empty database."""
    engine = create_sqlite_engine(database_path)
    try:
        with immediate_transaction(engine) as connection:
            config = _config()
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    except Exception as error:
        raise ProductSchemaError(
            f"Unable to apply the current workspace schema: {error}"
        ) from error
    finally:
        engine.dispose()


def validate_latest_schema(database_path: Path) -> None:
    """Accept only the exact current Alembic revision and complete module schemas."""

    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as connection:
            validate_attempt_fences(connection, compose_attempt_namespaces())
            actual_tables = set(
                connection.execute(
                    text(
                        "SELECT name FROM sqlite_master "
                        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                    )
                ).scalars()
            )
            expected_tables = {
                "command_attempt_fences",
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
                raise ProductSchemaError(
                    "Workspace database contains unsupported application tables."
                )
            revisions = (
                connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            )
            if revisions != [current_revision()]:
                raise ProductSchemaError(
                    "Workspace database is not at the current schema revision."
                )
            for validator in (
                validate_workspace_schema,
                validate_audit_schema,
                validate_file_schema,
                validate_task_schema,
                validate_party_schema,
                validate_portfolio_schema,
                validate_tenant_schema,
                validate_inspection_schema,
                validate_vendor_schema,
                validate_finance_schema,
                validate_maintenance_schema,
                validate_owner_accounting_schema,
                validate_owner_concern_schema,
                validate_operator_schema,
            ):
                validator(connection)
            lease_operations = SQLitePortfolioLeaseOperations(database_path)
            try:
                validate_lease_schema(connection, lease_operations)
            finally:
                lease_operations.engine.dispose()
            validate_file_data(connection, build_file_link_policy_registry().as_mapping())
            validate_coverage_targets(connection, compose_coverage_sources().portfolio)
            validate_command_recovery(connection, compose_recovery_bindings())
            validate_coverage_recovery(connection)
            validate_intake_schema(connection)
            validate_ai_governance_schema(
                connection,
                ACTION_REGISTRY,
                REDACTION_PROFILE_REGISTRY,
                ADAPTER_REGISTRY,
                APPROVAL_EVIDENCE_VALIDATORS,
                SOURCE_VALIDATORS,
            )
            validate_communication_schema(
                connection,
                SQLiteCommunicationContextOperations(
                    SQLiteTaskTransactionOperations(),
                    SQLiteIntakeSourceReader(),
                ),
            )
            validate_finance_data(connection)
            validate_vendor_data(connection)
    except ProductSchemaError:
        raise
    except Exception as error:
        raise ProductSchemaError(f"Unable to validate workspace schema: {error}") from error
    finally:
        engine.dispose()
