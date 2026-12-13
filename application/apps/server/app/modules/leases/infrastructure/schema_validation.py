"""Exact current LEASE-001 schema validation."""

from json import loads

from sqlalchemy import inspect

from app.modules.leases.domain.clauses import utility_json
from app.modules.leases.infrastructure.sqlalchemy_models import LEASE_NOTE_TRIGGERS
from app.modules.portfolio.application.source_timeline import SourceTimelineOperationReader
from app.platform.migration_errors import MigrationSchemaError

EXPECTED = {
    "leases": {
        "columns": {
            "utilities",
            "max_occupants",
            "pet_policy",
            "smoking_policy",
            "subletting_policy",
            "short_stay_policy",
            "renters_insurance_required",
            "renters_insurance_min_liability_minor",
            "early_termination_terms",
            "policy_notes",
            "id",
            "space_id",
            "lease_kind",
            "status",
            "contract_starts_on",
            "contract_ends_on",
            "occupancy_starts_on",
            "executed_on",
            "actual_move_out_on",
            "end_reason",
            "notes",
            "created_at",
            "updated_at",
            "lease_revision",
        },
        "nullable": {
            "contract_ends_on",
            "executed_on",
            "actual_move_out_on",
            "end_reason",
            "notes",
        }
        | {
            "subletting_policy",
            "policy_notes",
            "short_stay_policy",
            "early_termination_terms",
            "renters_insurance_min_liability_minor",
            "renters_insurance_required",
            "max_occupants",
            "pet_policy",
            "smoking_policy",
        },
        "integer": {"lease_revision"}
        | {"renters_insurance_min_liability_minor", "renters_insurance_required", "max_occupants"},
        "indexes": {
            "leases_space_status_dates": (
                ("space_id", "status", "contract_starts_on", "contract_ends_on"),
                False,
            )
        },
        "foreign_keys": {(("space_id",), "spaces", ("id",))},
        "checks": {
            "json_valid(utilities)andjson_type(utilities)='object'",
            "max_occupantsisnullor(typeof(max_occupants)='integer'andmax_occupantsbetween1and100)",
            "pet_policyisnullor(lease_kind='residential'andpet_policyin('not_allowed','allowed','allowed_with_approval'))",
            "smoking_policyisnullorsmoking_policyin('not_allowed','outdoor_only','allowed')",
            "subletting_policyisnullorsubletting_policyin('not_allowed','with_written_consent','allowed')",
            "short_stay_policyisnullorshort_stay_policyin('not_allowed','with_written_consent','allowed')",
            "renters_insurance_requiredisnullor(lease_kind='residential'andrenters_insurance_requiredin(0,1))",
            "renters_insurance_min_liability_minorisnullor(renters_insurance_requiredis1andtypeof(renters_insurance_min_liability_minor)='integer'andrenters_insurance_min_liability_minorbetween1and9999999999)",
            "early_termination_termsisnullorlength(trim(early_termination_terms))between1and1000",
            "policy_notesisnullorlength(trim(policy_notes))between1and2000",
            "typeof(lease_revision)='integer'andlease_revision>=1",
            "lease_kindin('residential','commercial')",
            "statusin('draft','executed','ended','terminated','void')",
            "end_reasonisnullorend_reasonin('contract_completed','early_termination','mutual_termination','other')",
            "contract_ends_onisnullorcontract_ends_on>contract_starts_on",
            "occupancy_starts_on>=contract_starts_on",
            "(status='draft'andexecuted_onisnullandactual_move_out_onisnullandend_reasonisnull)or(status='executed'andexecuted_onisnotnullandactual_move_out_onisnullandend_reasonisnull)or(status='ended'andexecuted_onisnotnullandactual_move_out_onisnotnullandend_reasonisnotnullandend_reason='contract_completed')or(status='terminated'andexecuted_onisnotnullandactual_move_out_onisnotnullandend_reasonisnotnullandend_reasonin('early_termination','mutual_termination','other'))or(status='void'andactual_move_out_onisnullandend_reasonisnull)",
        },
    },
    "lease_term_versions": {
        "columns": {
            "proration_method",
            "notice_clause",
            "end_of_term_behavior",
            "deposit_return_window_days",
            "deposit_interest_rate_basis_points",
            "deposit_rule_reference",
            "id",
            "lease_id",
            "effective_on",
            "ends_on",
            "base_rent_minor",
            "currency_code",
            "payment_frequency",
            "payment_due_day",
            "agreed_security_deposit_minor",
            "created_at",
        },
        "nullable": {"ends_on", "payment_due_day"}
        | {
            "deposit_rule_reference",
            "end_of_term_behavior",
            "notice_clause",
            "deposit_interest_rate_basis_points",
            "deposit_return_window_days",
        },
        "integer": {"base_rent_minor", "payment_due_day", "agreed_security_deposit_minor"}
        | {"deposit_interest_rate_basis_points", "deposit_return_window_days"},
        "indexes": {"lease_terms_lease_dates": (("lease_id", "effective_on", "ends_on"), False)},
        "foreign_keys": {(("lease_id",), "leases", ("id",))},
        "checks": {
            "proration_methodin('actual_days','thirty_day_month','none')",
            "proration_method!='thirty_day_month'orpayment_frequency='monthly'",
            "notice_clauseisnullorlength(trim(notice_clause))between1and1000",
            "end_of_term_behaviorisnullor(ends_onisnotnullandend_of_term_behaviorin('month_to_month','fixed_end','renewal_required'))",
            "deposit_return_window_daysisnullor(typeof(deposit_return_window_days)='integer'anddeposit_return_window_daysbetween0and365)",
            "deposit_interest_rate_basis_pointsisnullor(typeof(deposit_interest_rate_basis_points)='integer'anddeposit_interest_rate_basis_pointsbetween0and100000)",
            "deposit_rule_referenceisnullorlength(trim(deposit_rule_reference))between1and500",
            "ends_onisnullorends_on>effective_on",
            "typeof(base_rent_minor)='integer'andbase_rent_minor>0",
            "length(currency_code)=3andcurrency_codeglob'[A-Z][A-Z][A-Z]'",
            "payment_frequencyin('monthly','weekly')",
            "(payment_frequency='monthly'andpayment_due_daybetween1and31)or(payment_frequency='weekly'andpayment_due_dayisnull)",
            "agreed_security_deposit_minor>=0",
        },
    },
    "lease_term_recurring_charges": {
        "columns": {
            "id",
            "lease_term_id",
            "charge_kind",
            "label",
            "amount_minor",
            "prorate",
            "sort_order",
            "created_at",
        },
        "nullable": set(),
        "integer": {"amount_minor", "prorate", "sort_order"},
        "indexes": {
            "lease_term_recurring_charges_term": (("lease_term_id", "sort_order", "id"), False)
        },
        "foreign_keys": {(("lease_term_id",), "lease_term_versions", ("id",))},
        "checks": {
            "charge_kindin('pet_rent','parking','storage','utility','other')",
            "length(trim(label))between1and100",
            "typeof(amount_minor)='integer'andamount_minor>0",
            "proratein(0,1)",
            "typeof(sort_order)='integer'andsort_order>=0",
        },
    },
    "lease_operating_notes": {
        "columns": {
            "id",
            "lease_id",
            "category",
            "effective_on",
            "note",
            "source_reference",
            "actor_kind",
            "actor_reference",
            "recorded_at",
            "supersedes_id",
            "correction_reason",
        },
        "nullable": {"source_reference", "actor_reference", "supersedes_id", "correction_reason"},
        "integer": set(),
        "indexes": {
            "lease_operating_notes_history": (("lease_id", "recorded_at", "id"), False),
            "lease_operating_notes_superseded": (("supersedes_id",), True),
        },
        "foreign_keys": {
            (("lease_id",), "leases", ("id",)),
            (("supersedes_id",), "lease_operating_notes", ("id",)),
        },
        "checks": {
            "categoryin('permission','insurance','utilities','other')",
            "length(trim(note))between1and2000",
            "source_referenceisnullorlength(trim(source_reference))between1and500",
            "(supersedes_idisnullandcorrection_reasonisnull)or(supersedes_idisnotnullandcorrection_reasonisnotnullandlength(trim(correction_reason))between1and1000)",
        },
    },
    "lease_participants": {
        "columns": {
            "id",
            "lease_id",
            "tenant_party_id",
            "participant_role",
            "starts_on",
            "ends_on",
            "notes",
            "created_at",
            "updated_at",
        },
        "nullable": {"ends_on", "notes"},
        "integer": set(),
        "indexes": {
            "lease_participants_lease_dates": (("lease_id", "starts_on", "ends_on"), False),
            "lease_participants_tenant_dates": (("tenant_party_id", "starts_on", "ends_on"), False),
        },
        "foreign_keys": {
            (("lease_id",), "leases", ("id",)),
            (("tenant_party_id",), "tenant_profiles", ("party_id",)),
        },
        "checks": {
            "participant_rolein('primary_tenant','co_tenant','guarantor','business_signatory')",
            "ends_onisnullorends_on>starts_on",
        },
    },
    "lease_renewal_options": {
        "columns": {
            "id",
            "lease_id",
            "status",
            "proposed_starts_on",
            "proposed_ends_on",
            "notice_due_on",
            "response_due_on",
            "decided_on",
            "notes",
            "created_at",
            "updated_at",
        },
        "nullable": {"proposed_ends_on", "notice_due_on", "response_due_on", "decided_on", "notes"},
        "integer": set(),
        "indexes": {
            "lease_renewals_lease_status_dates": (
                ("lease_id", "status", "notice_due_on", "response_due_on"),
                False,
            )
        },
        "foreign_keys": {(("lease_id",), "leases", ("id",))},
        "checks": {
            "statusin('open','exercised','declined','expired','withdrawn')",
            "proposed_ends_onisnullorproposed_ends_on>proposed_starts_on",
            "(status='open'anddecided_onisnull)or(status!='open'anddecided_onisnotnull)",
        },
    },
    "lease_termination_cases": {
        "columns": {
            "id",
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
            "created_at",
            "updated_at",
        },
        "nullable": {
            "agreed_termination_on",
            "accepted_on",
            "completed_on",
            "tenant_explanation",
            "contract_clause_reference",
            "operator_notes",
        },
        "integer": set(),
        "indexes": {
            "lease_termination_cases_lease_status": (
                ("lease_id", "status", "requested_termination_on"),
                False,
            )
        },
        "foreign_keys": {(("lease_id",), "leases", ("id",))},
        "checks": {
            "statusin('requested','under_review','proposed','accepted','withdrawn','declined','completed')",
            "reasonin('job_relocation','military','habitability','mutual','other')",
            "(statusin('accepted','completed')andagreed_termination_onisnotnullandaccepted_onisnotnull)or(statusnotin('accepted','completed')andcompleted_onisnull)",
            "(status='completed'andcompleted_onisnotnull)orstatus!='completed'",
        },
    },
    "lease_termination_proposals": {
        "columns": {
            "id",
            "termination_case_id",
            "proposal_version",
            "proposed_termination_on",
            "expected_move_out_on",
            "rent_responsibility_ends_on",
            "termination_fee_minor",
            "currency_code",
            "fee_waived",
            "replacement_tenant_condition",
            "access_arrangement",
            "other_terms",
            "response_due_on",
            "status",
            "decided_on",
            "created_at",
        },
        "nullable": {
            "rent_responsibility_ends_on",
            "termination_fee_minor",
            "currency_code",
            "replacement_tenant_condition",
            "access_arrangement",
            "other_terms",
            "response_due_on",
            "decided_on",
        },
        "integer": {"proposal_version", "termination_fee_minor", "fee_waived"},
        "indexes": {
            "lease_termination_proposals_case_version": (
                ("termination_case_id", "proposal_version"),
                True,
            )
        },
        "foreign_keys": {(("termination_case_id",), "lease_termination_cases", ("id",))},
        "checks": {
            "proposal_version>0",
            "termination_fee_minorisnullortermination_fee_minor>=0",
            "fee_waivedin(0,1)",
            "(termination_fee_minorisnullandcurrency_codeisnull)or(termination_fee_minorisnotnullandlength(currency_code)=3andcurrency_codeglob'[A-Z][A-Z][A-Z]')",
            "statusin('open','accepted','rejected','countered','withdrawn','expired')",
            "(status='open'anddecided_onisnull)or(status!='open'anddecided_onisnotnull)",
        },
    },
}


def validate_lease_structure(connection) -> None:
    """Tier 1 DDL-only structural check for lease tables."""
    inspector = inspect(connection)
    for table, expected in EXPECTED.items():
        if not inspector.has_table(table):
            raise MigrationSchemaError(f"{table} schema is missing or incompatible with LEASE-001.")
        columns = inspector.get_columns(table)
        if {column["name"] for column in columns} != expected["columns"]:
            raise MigrationSchemaError(f"{table} columns are incompatible with LEASE-001.")
        if {column["name"] for column in columns if column["primary_key"]} != {"id"}:
            raise MigrationSchemaError(f"{table} primary key is incompatible with LEASE-001.")
        _validate_column_types(columns, expected, table)
        indexes = {
            item["name"]: (tuple(item["column_names"]), bool(item.get("unique")))
            for item in inspector.get_indexes(table)
        }
        if indexes != expected["indexes"] or inspector.get_unique_constraints(table):
            raise MigrationSchemaError(f"{table} indexes are incompatible with LEASE-001.")
        foreign_keys = {
            (
                tuple(item["constrained_columns"]),
                item["referred_table"],
                tuple(item["referred_columns"]),
            )
            for item in inspector.get_foreign_keys(table)
        }
        if foreign_keys != expected["foreign_keys"]:
            raise MigrationSchemaError(f"{table} foreign keys are incompatible with LEASE-001.")
        checks = {
            _normalise(item.get("sqltext") or "") for item in inspector.get_check_constraints(table)
        }
        if checks != expected["checks"]:
            raise MigrationSchemaError(f"{table} constraints are incompatible with LEASE-001.")
    for statement in LEASE_NOTE_TRIGGERS:
        name = statement.split()[2]
        stored = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?", (name,)
        ).scalar_one_or_none()
        if stored is None or _normalise(stored) != _normalise(statement):
            raise MigrationSchemaError("Lease operating note protection is missing.")


def validate_lease_data(connection, source_operations: SourceTimelineOperationReader) -> None:
    """Tier 2 row-level data and command-chain validation for leases."""
    for row in connection.exec_driver_sql("SELECT utilities FROM leases"):
        try:
            if row[0] != utility_json(loads(row[0])):
                raise ValueError("Noncanonical utilities")
        except (TypeError, ValueError) as error:
            raise MigrationSchemaError(
                "Stored lease utility responsibilities are invalid."
            ) from error
    wrong_lease = connection.exec_driver_sql("""
        SELECT 1 FROM lease_operating_notes note
        JOIN lease_operating_notes original ON original.id = note.supersedes_id
        WHERE note.lease_id != original.lease_id OR note.recorded_at < original.recorded_at
        LIMIT 1
    """).first()
    if wrong_lease:
        raise MigrationSchemaError("Lease operating note history is inconsistent.")
    invalid_note = connection.exec_driver_sql("""
        SELECT 1 FROM lease_operating_notes note
        WHERE NOT EXISTS (
            SELECT 1 FROM audit_events event
            JOIN lease_command_operations command ON command.correlation_id = event.correlation_id
            WHERE event.entity_type = 'lease_operating_note' AND event.entity_id = note.id
              AND event.action = 'created' AND command.action = 'record_operating_note'
              AND command.lease_id = note.lease_id
              AND json_extract(event.after_snapshot, '$.note') = note.note
              AND json_extract(event.after_snapshot, '$.effectiveOn') = note.effective_on
              AND json_extract(event.after_snapshot, '$.supersedesId') IS note.supersedes_id
        ) LIMIT 1
    """).first()
    if invalid_note:
        raise MigrationSchemaError("Lease operating notes differ from their recorded history.")
    from app.modules.leases.infrastructure.command_validation import validate_lease_commands

    validate_lease_commands(connection, source_operations)


def validate_lease_schema(connection, source_operations: SourceTimelineOperationReader) -> None:
    validate_lease_structure(connection)
    validate_lease_data(connection, source_operations)


def _normalise(value: str) -> str:
    """Normalize SQL syntax while preserving the case of quoted literals."""
    parts = value.split("'")
    return "'".join(
        part if index % 2 else "".join(part.lower().split()) for index, part in enumerate(parts)
    )


def _validate_column_types(columns, expected, table):
    for column in columns:
        name = column["name"]
        if not column["primary_key"] and bool(column["nullable"]) != (name in expected["nullable"]):
            raise MigrationSchemaError(f"{table} nullability is incompatible with LEASE-001.")
        type_name = str(column["type"]).upper()
        expects_integer = name in expected["integer"]
        if expects_integer != (
            "INT" in type_name or (name == "renters_insurance_required" and "BOOL" in type_name)
        ):
            raise MigrationSchemaError(f"{table} column types are incompatible with LEASE-001.")
        if not expects_integer and "TEXT" not in type_name and "CHAR" not in type_name:
            raise MigrationSchemaError(f"{table} column types are incompatible with LEASE-001.")
