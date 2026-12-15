"""Exact current FIN-001 schema validation."""

from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from app.modules.finance.domain.models import (
    PAYMENT_METHOD_KINDS,
    FinanceError,
    validate_masked_reference,
)
from app.modules.finance.infrastructure.category_command_validation import (
    validate_category_commands,
    validate_category_triggers,
)
from app.modules.finance.infrastructure.command_models import (
    FinanceCommandOperationModel,
    FinanceCommandRevisionModel,
)
from app.modules.finance.infrastructure.command_validation import validate_finance_commands
from app.modules.finance.infrastructure.sqlalchemy_models import (
    LATE_FEE_TRIGGERS,
    ExpenseCategoryCommandOperationModel,
    ExpenseCategoryModel,
    ExpenseModel,
    ExpenseRefundModel,
    LateFeeAssessmentModel,
    LateFeeLeaseWaiverModel,
    LateFeePolicyVersionModel,
    LateFeeReceiptAllocationModel,
    LateFeeReceiptModel,
    LateFeeWaiverModel,
    PrepaidCheckModel,
    PrepaidCheckOperationModel,
    RentCoverageExtensionModel,
    RentExpectationAdjustmentModel,
    RentExpectationModel,
    RentExpectationTimelinessReviewModel,
    RentReceiptAllocationModel,
    RentReceiptModel,
    SecurityDepositAccountModel,
    SecurityDepositCreditModel,
    SecurityDepositDeductionModel,
    SecurityDepositDeductionSourceModel,
    SecurityDepositReceiptModel,
    SecurityDepositRefundModel,
    SecurityDepositSettlementModel,
    SecurityDepositSettlementReceiptModel,
    SecurityDepositTransferModel,
)
from app.platform.migration_errors import MigrationSchemaError
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint, inspect, text

MODELS = (
    FinanceCommandRevisionModel,
    FinanceCommandOperationModel,
    RentExpectationModel,
    RentCoverageExtensionModel,
    RentExpectationTimelinessReviewModel,
    RentExpectationAdjustmentModel,
    RentReceiptModel,
    RentReceiptAllocationModel,
    PrepaidCheckModel,
    PrepaidCheckOperationModel,
    ExpenseCategoryModel,
    ExpenseCategoryCommandOperationModel,
    ExpenseModel,
    ExpenseRefundModel,
    SecurityDepositAccountModel,
    SecurityDepositReceiptModel,
    SecurityDepositSettlementModel,
    SecurityDepositSettlementReceiptModel,
    SecurityDepositDeductionModel,
    SecurityDepositDeductionSourceModel,
    SecurityDepositCreditModel,
    SecurityDepositRefundModel,
    SecurityDepositTransferModel,
    LateFeePolicyVersionModel,
    LateFeeAssessmentModel,
    LateFeeWaiverModel,
    LateFeeLeaseWaiverModel,
    LateFeeReceiptModel,
    LateFeeReceiptAllocationModel,
)


def validate_finance_schema(connection):
    inspector = inspect(connection)
    for model in MODELS:
        table = model.__table__
        if not inspector.has_table(table.name):
            raise MigrationSchemaError("Finance schema is missing.")
        _validate_columns(inspector, model, table)
        expected_fks = {
            (
                tuple(element.parent.name for element in item.elements),
                item.elements[0].column.table.name,
                tuple(element.column.name for element in item.elements),
            )
            for item in table.constraints
            if isinstance(item, ForeignKeyConstraint)
        }
        actual_fks = {
            (
                tuple(item["constrained_columns"]),
                item["referred_table"],
                tuple(item["referred_columns"]),
            )
            for item in inspector.get_foreign_keys(table.name)
        }
        if actual_fks != expected_fks:
            raise MigrationSchemaError("Finance foreign keys are incompatible.")
        if model in (ExpenseCategoryModel, ExpenseCategoryCommandOperationModel) and any(
            item.get("options") for item in inspector.get_foreign_keys(table.name)
        ):
            raise MigrationSchemaError("Finance category foreign-key options are incompatible.")
        expected_indexes = {
            item.name: (
                tuple(column.name for column in item.columns),
                bool(item.unique),
                _where(item.dialect_options["sqlite"].get("where")),
            )
            for item in table.indexes
        }
        actual_indexes = {
            item["name"]: (
                tuple(item["column_names"]),
                bool(item.get("unique")),
                _where(item.get("dialect_options", {}).get("sqlite_where")),
            )
            for item in inspector.get_indexes(table.name)
        }
        if actual_indexes != expected_indexes:
            raise MigrationSchemaError("Finance indexes are incompatible.")
        expected_unique = {
            tuple(column.name for column in item.columns)
            for item in table.constraints
            if isinstance(item, UniqueConstraint)
        }
        actual_unique = {
            tuple(item["column_names"]) for item in inspector.get_unique_constraints(table.name)
        }
        if actual_unique != expected_unique:
            raise MigrationSchemaError("Finance unique constraints are incompatible.")
        expected_checks = {
            _normalise(item.sqltext.text)
            for item in table.constraints
            if isinstance(item, CheckConstraint)
        }
        actual_checks = {
            _normalise(item.get("sqltext") or "")
            for item in inspector.get_check_constraints(table.name)
        }
        if actual_checks != expected_checks:
            raise MigrationSchemaError("Finance checks are incompatible.")
    validate_category_triggers(connection)
    _validate_late_fee_triggers(connection)


def _validate_late_fee_triggers(connection):
    actual = dict(
        connection.execute(
            text(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' "
                "AND name NOT LIKE 'epm_closed_%' "
                "AND tbl_name IN ('late_fee_policy_versions', 'late_fee_assessments', 'late_fee_waivers', 'late_fee_lease_waivers')"
            )
        ).all()
    )
    if {key: _normalise(value) for key, value in actual.items()} != {
        key: _normalise(value) for key, value in LATE_FEE_TRIGGERS.items()
    }:
        raise MigrationSchemaError("Finance late-fee immutability triggers are incompatible.")


def validate_finance_data(connection):
    """Reject cross-row and cross-module FIN-008 corruption after restore/open."""
    validate_finance_commands(connection)
    validate_category_commands(connection)
    if connection.execute(text("PRAGMA foreign_key_check")).first() is not None:
        raise MigrationSchemaError("Workspace contains broken foreign-key references.")
    _validate_rent_coverage_extensions(connection)
    _validate_receipt_links(connection)
    _validate_check_links(connection)
    checks = (
        """SELECT 1 FROM prepaid_checks item JOIN rent_expectations expectation ON expectation.id = item.expectation_id
            WHERE item.lease_id != expectation.lease_id OR item.amount_minor != expectation.expected_amount_minor
               OR item.currency_code != expectation.currency_code OR expectation.is_prorated != 0
               OR expectation.occurrence_starts_on != expectation.period_starts_on
               OR expectation.occurrence_ends_on != expectation.period_ends_on LIMIT 1""",
        """SELECT 1 FROM prepaid_checks item JOIN rent_receipts receipt ON receipt.id = item.receipt_id
            WHERE (item.status = 'deposited' AND (receipt.voided_at IS NOT NULL OR receipt.payment_method_kind != 'check'))
               OR (item.status IN ('returned', 'replaced') AND item.receipt_id IS NOT NULL AND receipt.voided_at IS NULL) LIMIT 1""",
        """SELECT 1 FROM prepaid_checks item JOIN rent_receipts receipt ON receipt.id = item.receipt_id
            WHERE item.receipt_id IS NOT NULL AND (
                receipt.lease_id != item.lease_id OR receipt.amount_minor != item.amount_minor OR receipt.currency_code != item.currency_code
                OR (SELECT COUNT(*) FROM rent_receipt_allocations allocation WHERE allocation.receipt_id = item.receipt_id) != 1
                OR NOT EXISTS (SELECT 1 FROM rent_receipt_allocations allocation
                    WHERE allocation.receipt_id = item.receipt_id AND allocation.expectation_id = item.expectation_id
                      AND allocation.amount_minor = item.amount_minor)
            ) LIMIT 1""",
        """SELECT 1 FROM prepaid_checks item
            WHERE ((item.status = 'deposited' OR (item.status IN ('returned', 'replaced') AND item.receipt_id IS NOT NULL)) AND NOT EXISTS (
                SELECT 1 FROM prepaid_check_operations operation WHERE operation.target_prepaid_check_id = item.id AND operation.result_prepaid_check_id = item.id AND operation.action = 'deposit'
            )) OR (item.status IN ('returned', 'replaced') AND item.receipt_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM prepaid_check_operations operation WHERE operation.target_prepaid_check_id = item.id AND operation.result_prepaid_check_id = item.id AND operation.action = 'return'
            )) OR (item.status IN ('voided', 'replaced') AND item.receipt_id IS NULL AND NOT EXISTS (
                SELECT 1 FROM prepaid_check_operations operation WHERE operation.target_prepaid_check_id = item.id AND operation.result_prepaid_check_id = item.id AND operation.action = 'void'
            )) OR (item.replaces_prepaid_check_id IS NULL AND NOT EXISTS (
                SELECT 1 FROM prepaid_check_operations operation WHERE operation.target_prepaid_check_id = item.id AND operation.result_prepaid_check_id = item.id AND operation.action = 'create'
            )) OR (item.replaces_prepaid_check_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM prepaid_check_operations operation WHERE operation.target_prepaid_check_id = item.replaces_prepaid_check_id AND operation.result_prepaid_check_id = item.id AND operation.action = 'replace'
            )) LIMIT 1""",
        """SELECT 1 FROM prepaid_checks item
            WHERE item.reminder_task_id IS NULL OR (
                NOT EXISTS (SELECT 1 FROM tasks task WHERE task.id = item.reminder_task_id
                    AND task.related_entity_type = 'prepaid_check' AND task.related_entity_id = item.id AND task.is_all_day = 1)
                OR (SELECT COUNT(*) FROM task_reminders reminder WHERE reminder.task_id = item.reminder_task_id) != 1
                OR NOT EXISTS (SELECT 1 FROM task_reminders reminder WHERE reminder.task_id = item.reminder_task_id
                    AND reminder.remind_at_utc = (SELECT due_at_utc FROM tasks task WHERE task.id = item.reminder_task_id))
                OR (item.status != 'scheduled' AND EXISTS (SELECT 1 FROM task_reminders reminder
                    WHERE reminder.task_id = item.reminder_task_id AND reminder.status = 'pending'))
            ) LIMIT 1""",
        """SELECT 1 FROM prepaid_checks item
            JOIN leases lease ON lease.id = item.lease_id
            JOIN spaces space ON space.id = lease.space_id
            JOIN properties property ON property.id = space.property_id
            JOIN tasks task ON task.id = item.reminder_task_id
            WHERE task.due_timezone != property.time_zone LIMIT 1""",
        """SELECT 1 FROM prepaid_checks replacement JOIN prepaid_checks original
            ON original.id = replacement.replaces_prepaid_check_id
            WHERE replacement.expectation_id != original.expectation_id OR replacement.payer_party_id != original.payer_party_id
               OR original.status != 'replaced' OR original.replaced_by_prepaid_check_id != replacement.id LIMIT 1""",
        """SELECT 1 FROM prepaid_checks predecessor JOIN prepaid_checks replacement
            ON replacement.id = predecessor.replaced_by_prepaid_check_id
            WHERE replacement.replaces_prepaid_check_id != predecessor.id LIMIT 1""",
        """SELECT 1 FROM prepaid_check_operations operation
            WHERE (operation.action IN ('create', 'deposit', 'return', 'void')
                    AND operation.target_prepaid_check_id != operation.result_prepaid_check_id)
               OR (operation.action = 'replace' AND NOT EXISTS (
                    SELECT 1 FROM prepaid_checks predecessor JOIN prepaid_checks replacement
                    ON replacement.id = operation.result_prepaid_check_id
                    WHERE predecessor.id = operation.target_prepaid_check_id
                      AND predecessor.status = 'replaced'
                      AND predecessor.replaced_by_prepaid_check_id = replacement.id
                      AND replacement.replaces_prepaid_check_id = predecessor.id
               )) LIMIT 1""",
        """WITH RECURSIVE chain(start_id, next_id, path) AS (
                SELECT id, replaces_prepaid_check_id, id || ',' FROM prepaid_checks
                UNION ALL
                SELECT chain.start_id, item.replaces_prepaid_check_id, chain.path || item.id || ','
                FROM chain JOIN prepaid_checks item ON item.id = chain.next_id
                WHERE instr(chain.path, item.id || ',') = 0
            )
            SELECT 1 FROM chain JOIN prepaid_checks item ON item.id = chain.next_id
            WHERE instr(chain.path, item.id || ',') > 0 LIMIT 1""",
        """SELECT 1 FROM security_deposit_settlement_receipts captured
            JOIN security_deposit_settlements settlement ON settlement.id = captured.settlement_id
            JOIN security_deposit_receipts receipt ON receipt.id = captured.receipt_id
            WHERE settlement.account_id != receipt.account_id LIMIT 1""",
        """SELECT 1 FROM security_deposit_refunds refund
            JOIN security_deposit_settlements settlement ON settlement.id = refund.authorized_by_settlement_id
            WHERE refund.account_id != settlement.account_id LIMIT 1""",
        """SELECT 1 FROM security_deposit_receipts replacement
            JOIN security_deposit_receipts original ON original.id = replacement.replaces_receipt_id
            WHERE replacement.account_id != original.account_id OR original.voided_at IS NULL LIMIT 1""",
        """SELECT 1 FROM security_deposit_settlements replacement
            JOIN security_deposit_settlements original ON original.id = replacement.replaces_settlement_id
            WHERE replacement.account_id != original.account_id OR original.status != 'voided' LIMIT 1""",
        """SELECT 1 FROM security_deposit_refunds replacement
            JOIN security_deposit_refunds original ON original.id = replacement.replaces_refund_id
            WHERE replacement.account_id != original.account_id OR original.voided_at IS NULL LIMIT 1""",
        """WITH RECURSIVE chain(start_id, next_id, path) AS (
                SELECT id, replaces_receipt_id, id || ',' FROM security_deposit_receipts
                UNION ALL
                SELECT chain.start_id, receipt.replaces_receipt_id, chain.path || receipt.id || ','
                FROM chain JOIN security_deposit_receipts receipt ON receipt.id = chain.next_id
                WHERE instr(chain.path, receipt.id || ',') = 0
            )
            SELECT 1 FROM chain JOIN security_deposit_receipts receipt ON receipt.id = chain.next_id
            WHERE instr(chain.path, receipt.id || ',') > 0 LIMIT 1""",
        """WITH RECURSIVE chain(start_id, next_id, path) AS (
                SELECT id, replaces_settlement_id, id || ',' FROM security_deposit_settlements
                UNION ALL
                SELECT chain.start_id, settlement.replaces_settlement_id, chain.path || settlement.id || ','
                FROM chain JOIN security_deposit_settlements settlement ON settlement.id = chain.next_id
                WHERE instr(chain.path, settlement.id || ',') = 0
            )
            SELECT 1 FROM chain JOIN security_deposit_settlements settlement ON settlement.id = chain.next_id
            WHERE instr(chain.path, settlement.id || ',') > 0 LIMIT 1""",
        """WITH RECURSIVE chain(start_id, next_id, path) AS (
                SELECT id, replaces_refund_id, id || ',' FROM security_deposit_refunds
                UNION ALL
                SELECT chain.start_id, refund.replaces_refund_id, chain.path || refund.id || ','
                FROM chain JOIN security_deposit_refunds refund ON refund.id = chain.next_id
                WHERE instr(chain.path, refund.id || ',') = 0
            )
            SELECT 1 FROM chain JOIN security_deposit_refunds refund ON refund.id = chain.next_id
            WHERE instr(chain.path, refund.id || ',') > 0 LIMIT 1""",
        """SELECT 1 FROM security_deposit_settlements settlement
            WHERE settlement.status IN ('approved', 'completed') AND (
                SELECT COALESCE(SUM(refund.amount_minor), 0) FROM security_deposit_refunds refund
                WHERE refund.account_id = settlement.account_id AND refund.voided_at IS NULL
            ) > settlement.refund_due_minor LIMIT 1""",
        """SELECT 1 FROM security_deposit_settlements settlement
            LEFT JOIN audit_events approval
              ON approval.entity_type = 'security_deposit_settlement'
              AND approval.entity_id = settlement.id AND approval.action = 'approved'
            WHERE settlement.approved_at IS NOT NULL AND (
                settlement.receipt_total_minor != COALESCE((
                    SELECT SUM(receipt.amount_minor)
                    FROM security_deposit_settlement_receipts captured
                    JOIN security_deposit_receipts receipt ON receipt.id = captured.receipt_id
                    WHERE captured.settlement_id = settlement.id
                ), 0) + COALESCE((
                    SELECT SUM(CASE WHEN transfer.to_account_id = settlement.account_id
                        THEN transfer.amount_minor ELSE -transfer.amount_minor END)
                    FROM security_deposit_transfers transfer
                    WHERE (transfer.to_account_id = settlement.account_id
                        OR transfer.from_account_id = settlement.account_id)
                      AND (
                        CASE WHEN json_type(approval.after_snapshot, '$.capturedTransferIds') = 'array'
                        THEN transfer.id IN (
                            SELECT value FROM json_each(approval.after_snapshot, '$.capturedTransferIds')
                        )
                        ELSE transfer.created_at <= settlement.approved_at
                          AND (transfer.voided_at IS NULL OR transfer.voided_at > settlement.approved_at)
                        END
                      )
                ), 0)
                OR (
                    json_type(approval.after_snapshot, '$.capturedTransferIds') = 'array'
                    AND json_array_length(approval.after_snapshot, '$.capturedTransferIds') != (
                        SELECT COUNT(*) FROM security_deposit_transfers transfer
                        WHERE (transfer.to_account_id = settlement.account_id
                            OR transfer.from_account_id = settlement.account_id)
                          AND transfer.id IN (
                            SELECT value FROM json_each(approval.after_snapshot, '$.capturedTransferIds')
                          )
                    )
                )
                OR settlement.credit_total_minor != COALESCE((
                    SELECT SUM(credit.amount_minor) FROM security_deposit_credits credit
                    WHERE credit.settlement_id = settlement.id
                ), 0)
                OR settlement.deduction_total_minor != COALESCE((
                    SELECT SUM(deduction.amount_minor) FROM security_deposit_deductions deduction
                    WHERE deduction.settlement_id = settlement.id
                ), 0)
                OR settlement.refund_due_minor - settlement.tenant_owes_minor != settlement.receipt_total_minor + settlement.credit_total_minor - settlement.deduction_total_minor
            ) LIMIT 1""",
        """SELECT 1 FROM security_deposit_settlements settlement
            WHERE settlement.status = 'completed' AND settlement.refund_due_minor != COALESCE((
                SELECT SUM(refund.amount_minor) FROM security_deposit_refunds refund
                WHERE refund.account_id = settlement.account_id AND refund.voided_at IS NULL
            ), 0) LIMIT 1""",
        """SELECT 1 FROM security_deposit_deduction_sources source
            WHERE (source.source_kind = 'rent_expectation' AND NOT EXISTS (SELECT 1 FROM rent_expectations target WHERE target.id = source.source_id))
               OR (source.source_kind = 'expense' AND NOT EXISTS (SELECT 1 FROM expenses target WHERE target.id = source.source_id))
               OR (source.source_kind = 'inspection_comparison' AND NOT EXISTS (SELECT 1 FROM condition_comparisons target WHERE target.id = source.source_id))
               OR (source.source_kind = 'inspection_observation' AND NOT EXISTS (SELECT 1 FROM condition_observations target WHERE target.id = source.source_id))
               OR (source.source_kind = 'late_fee_assessment' AND NOT EXISTS (SELECT 1 FROM late_fee_assessments target WHERE target.id = source.source_id))
            LIMIT 1""",
        """SELECT 1
            FROM security_deposit_deductions deduction
            JOIN security_deposit_settlements settlement ON settlement.id = deduction.settlement_id
            JOIN security_deposit_accounts account ON account.id = settlement.account_id
            WHERE settlement.approved_at IS NOT NULL
              AND NOT EXISTS (
                SELECT 1 FROM security_deposit_deduction_sources source
                WHERE source.deduction_id = deduction.id AND (
                    (source.source_kind = 'rent_expectation' AND EXISTS (
                        SELECT 1 FROM rent_expectations expectation
                        WHERE expectation.id = source.source_id
                          AND expectation.lease_id = account.lease_id
                    )) OR
                    (source.source_kind = 'expense' AND EXISTS (
                        SELECT 1 FROM expenses expense
                        WHERE expense.id = source.source_id
                          AND expense.property_id = account.property_id
                          AND (expense.space_id IS NULL OR expense.space_id = account.space_id)
                    )) OR
                    (source.source_kind = 'inspection_observation' AND EXISTS (
                        SELECT 1 FROM condition_observations observation
                        JOIN condition_areas area ON area.id = observation.condition_area_id
                        JOIN condition_reports report ON report.id = area.condition_report_id
                        WHERE observation.id = source.source_id AND report.lease_id = account.lease_id
                    )) OR
                    (source.source_kind = 'inspection_comparison' AND EXISTS (
                        SELECT 1 FROM condition_comparisons comparison
                        JOIN condition_reports pre_report ON pre_report.id = comparison.pre_report_id
                        JOIN condition_reports post_report ON post_report.id = comparison.post_report_id
                        WHERE comparison.id = source.source_id AND comparison.lease_id = account.lease_id
                    )) OR
                    (source.source_kind = 'late_fee_assessment' AND EXISTS (
                        SELECT 1 FROM late_fee_assessments assessment
                        WHERE assessment.id = source.source_id AND assessment.lease_id = account.lease_id
                    ))
                )
              )
              AND NOT EXISTS (
                SELECT 1 FROM file_links link
                JOIN file_content_locations location ON location.file_id = link.file_id
                WHERE link.entity_type = 'security_deposit_deduction'
                  AND link.entity_id = deduction.id
                  AND link.archived_at IS NULL
                  AND location.storage_state = 'available'
              )
            LIMIT 1""",
        """SELECT 1
            FROM security_deposit_deduction_sources source
            JOIN security_deposit_deductions deduction ON deduction.id = source.deduction_id
            JOIN security_deposit_settlements settlement ON settlement.id = deduction.settlement_id
            WHERE settlement.approved_at IS NOT NULL
              AND ((source.source_kind IN ('rent_expectation', 'late_fee_assessment') AND source.outstanding_amount_minor IS NULL)
                OR (source.source_kind NOT IN ('rent_expectation', 'late_fee_assessment') AND source.outstanding_amount_minor IS NOT NULL))
            LIMIT 1""",
        """WITH RECURSIVE lineage(descendant, ancestor) AS (
                SELECT id, replaces_settlement_id FROM security_deposit_settlements
                WHERE replaces_settlement_id IS NOT NULL
                UNION
                SELECT lineage.descendant, predecessor.replaces_settlement_id
                FROM lineage JOIN security_deposit_settlements predecessor ON predecessor.id = lineage.ancestor
                WHERE predecessor.replaces_settlement_id IS NOT NULL
            ), unconfirmed AS (
                SELECT DISTINCT source.source_id AS expense, settlement.id AS settlement_id
                FROM security_deposit_deduction_sources source
                JOIN security_deposit_deductions deduction ON deduction.id = source.deduction_id
                JOIN security_deposit_settlements settlement ON settlement.id = deduction.settlement_id
                WHERE source.source_kind = 'expense' AND source.duplicate_use_confirmed = 0
                  AND settlement.approved_at IS NOT NULL
            )
            SELECT 1 FROM unconfirmed left_use JOIN unconfirmed right_use
              ON left_use.expense = right_use.expense AND left_use.settlement_id < right_use.settlement_id
            WHERE NOT EXISTS (
                SELECT 1 FROM lineage WHERE
                  (descendant = left_use.settlement_id AND ancestor = right_use.settlement_id)
                  OR (descendant = right_use.settlement_id AND ancestor = left_use.settlement_id)
            )
            LIMIT 1""",
    )
    for query in checks:
        if connection.execute(text(query)).first() is not None:
            raise MigrationSchemaError("FIN-008 data integrity is incompatible.")
    _validate_late_fee_data(connection)
    reminders = connection.execute(
        text("""
        SELECT item.check_dated_on, task.due_at_utc, task.due_timezone
        FROM prepaid_checks item JOIN tasks task ON task.id = item.reminder_task_id
        WHERE item.reminder_task_id IS NOT NULL
    """)
    ).mappings()
    for reminder in reminders:
        try:
            due_at = datetime.fromisoformat(reminder["due_at_utc"])
            if due_at.tzinfo is None:
                raise ValueError("reminder timestamp must be timezone-aware")
            due_date = due_at.astimezone(ZoneInfo(reminder["due_timezone"])).date().isoformat()
        except TypeError, ValueError:
            raise MigrationSchemaError("FIN-007 reminder scheduling is incompatible.") from None
        if due_date != reminder["check_dated_on"]:
            raise MigrationSchemaError("FIN-007 reminder scheduling is incompatible.")


def _validate_rent_coverage_extensions(connection):
    invalid = connection.exec_driver_sql("""
        WITH pieces AS (
            SELECT extension.*, expectation.occurrence_ends_on,
                   lag(extension.period_ends_on, 1, expectation.period_ends_on)
                     OVER (PARTITION BY expectation.id ORDER BY extension.period_starts_on) AS previous_end
            FROM rent_coverage_extensions extension
            JOIN rent_expectations expectation ON expectation.id = extension.expectation_id
        )
        SELECT 1 FROM pieces
        WHERE occurrence_ends_on IS NULL OR period_ends_on > occurrence_ends_on
           OR date(previous_end, '+1 day') IS NOT period_starts_on
           OR NOT EXISTS (
               SELECT 1 FROM audit_events event
               WHERE event.entity_type = 'rent_coverage_extension'
                 AND event.entity_id = pieces.id AND event.action = 'created'
                 AND json_extract(event.after_snapshot, '$.expectationId') = pieces.expectation_id
                 AND json_extract(event.after_snapshot, '$.periodStartsOn') = pieces.period_starts_on
                 AND json_extract(event.after_snapshot, '$.periodEndsOn') = pieces.period_ends_on
                 AND json_extract(event.after_snapshot, '$.createdAt') = pieces.created_at
           )
        LIMIT 1
    """).first()
    if invalid:
        raise MigrationSchemaError("Rent coverage extensions differ from their recorded history.")


def _validate_late_fee_data(connection):
    for receipt in connection.execute(
        text(
            "SELECT payment_method_kind, payment_method_label, masked_reference, other_payment_method_note FROM late_fee_receipts"
        )
    ).mappings():
        try:
            if receipt["payment_method_kind"] not in PAYMENT_METHOD_KINDS:
                raise FinanceError("Payment method kind is invalid.")
            validate_masked_reference(receipt["masked_reference"])
            if receipt["payment_method_kind"] == "other":
                note = receipt["other_payment_method_note"]
                if not isinstance(note, str) or not 1 <= len(note.strip()) <= 200:
                    raise FinanceError("Other payment method note is invalid.")
            elif receipt["other_payment_method_note"] is not None:
                raise FinanceError("Other payment method note is invalid.")
        except FinanceError as error:
            raise MigrationSchemaError("FIN-009 receipt-method data is incompatible.") from error
    late_fee_checks = (
        """SELECT 1 FROM late_fee_policy_versions policy
            JOIN lease_term_versions term ON term.id = policy.lease_term_id
            WHERE policy.lease_term_id IS NOT NULL AND term.lease_id != policy.lease_id LIMIT 1""",
        """SELECT 1 FROM late_fee_policy_versions policy
            JOIN late_fee_policy_versions prior ON prior.id = policy.supersedes_policy_version_id
            WHERE prior.lease_id != policy.lease_id LIMIT 1""",
        """SELECT 1 FROM late_fee_policy_versions a
            JOIN late_fee_policy_versions b ON b.lease_id = a.lease_id AND b.id > a.id
            WHERE a.status != 'voided' AND b.status != 'voided'
              AND (a.ends_on IS NULL OR b.effective_on < a.ends_on)
              AND (b.ends_on IS NULL OR a.effective_on < b.ends_on) LIMIT 1""",
        """WITH RECURSIVE chain(start_id, next_id, path) AS (
                SELECT id, supersedes_policy_version_id, id || ',' FROM late_fee_policy_versions
                UNION ALL
                SELECT chain.start_id, item.supersedes_policy_version_id, chain.path || item.id || ','
                FROM chain JOIN late_fee_policy_versions item ON item.id = chain.next_id
                WHERE instr(chain.path, item.id || ',') = 0
            )
            SELECT 1 FROM chain JOIN late_fee_policy_versions item ON item.id = chain.next_id
            WHERE instr(chain.path, item.id || ',') > 0 LIMIT 1""",
        """SELECT 1 FROM late_fee_assessments assessment
            JOIN rent_expectations expectation ON expectation.id = assessment.rent_expectation_id
            WHERE assessment.lease_id != expectation.lease_id LIMIT 1""",
        """SELECT 1 FROM late_fee_assessments assessment
            JOIN late_fee_policy_versions policy ON policy.id = assessment.policy_version_id
            WHERE assessment.lease_id != policy.lease_id LIMIT 1""",
        """SELECT 1 FROM late_fee_waivers waiver
            JOIN late_fee_assessments assessment ON assessment.id = waiver.assessment_id
            WHERE waiver.lease_id != assessment.lease_id LIMIT 1""",
        """SELECT 1 FROM late_fee_receipt_allocations allocation
            JOIN late_fee_receipts receipt ON receipt.id = allocation.receipt_id
            JOIN late_fee_assessments assessment ON assessment.id = allocation.assessment_id
            WHERE receipt.lease_id != assessment.lease_id LIMIT 1""",
        """SELECT 1 FROM late_fee_receipts receipt
            WHERE receipt.amount_minor != COALESCE((
                  SELECT SUM(allocation.amount_minor)
                  FROM late_fee_receipt_allocations allocation
                  WHERE allocation.receipt_id = receipt.id
              ), 0) LIMIT 1""",
        """SELECT 1 FROM late_fee_assessments assessment
            WHERE (
                COALESCE((
                    SELECT SUM(waiver.waived_amount_minor)
                    FROM late_fee_waivers waiver
                    WHERE waiver.assessment_id = assessment.id
                ), 0)
                + COALESCE((
                    SELECT SUM(allocation.amount_minor)
                    FROM late_fee_receipt_allocations allocation
                    JOIN late_fee_receipts receipt ON receipt.id = allocation.receipt_id
                    WHERE allocation.assessment_id = assessment.id
                      AND receipt.voided_at IS NULL
                ), 0)
            ) > assessment.assessed_amount_minor LIMIT 1""",
    )
    for query in late_fee_checks:
        if connection.execute(text(query)).first() is not None:
            raise MigrationSchemaError("FIN-009 data integrity is incompatible.")


def _normalise(value: str) -> str:
    parts = value.split("'")
    return "'".join(
        part if index % 2 else "".join(part.lower().split()) for index, part in enumerate(parts)
    )


def _where(value) -> str | None:
    return None if value is None else _normalise(str(value))


def _validate_columns(inspector, model, table):
    actual_columns = {item["name"]: item for item in inspector.get_columns(table.name)}
    if set(actual_columns) != {column.name for column in table.columns}:
        raise MigrationSchemaError("Finance columns are incompatible.")
    for expected in table.columns:
        actual = actual_columns[expected.name]
        if (
            bool(actual["primary_key"]) != expected.primary_key
            or bool(actual["nullable"]) != expected.nullable
        ):
            raise MigrationSchemaError(
                "Finance column nullability or primary keys are incompatible."
            )
        expected_type = str(expected.type).upper()
        actual_type = str(actual["type"]).upper()
        if model in (ExpenseCategoryModel, ExpenseCategoryCommandOperationModel):
            default = str(expected.server_default.arg) if expected.server_default else None
            if actual["default"] != default or actual_type != expected_type:
                raise MigrationSchemaError("Finance category column definitions are incompatible.")
        if ("INT" in expected_type and "INT" not in actual_type) or (
            "INT" not in expected_type and not ("TEXT" in actual_type or "CHAR" in actual_type)
        ):
            raise MigrationSchemaError("Finance column types are incompatible.")


def _stored_rent_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise MigrationSchemaError("Rent receipt or application date is invalid.") from error
    if parsed.isoformat() != value:
        raise MigrationSchemaError("Rent receipt or application date is not canonical.")
    return parsed


def _validate_receipt_links(connection):
    for received, applied in connection.exec_driver_sql("""
        SELECT receipt.received_on, allocation.applied_on
        FROM rent_receipts receipt
        LEFT JOIN rent_receipt_allocations allocation ON allocation.receipt_id = receipt.id
    """):
        received_on = _stored_rent_date(received)
        applied_on = received_on if applied is None else _stored_rent_date(applied)
        if applied_on < received_on:
            raise MigrationSchemaError("Rent application precedes receipt.")

    # Unapplied credit is valid. Allocations can never spend more than the receipt.
    if connection.exec_driver_sql("""
        SELECT 1 FROM rent_receipts receipt
        JOIN rent_receipt_allocations allocation ON allocation.receipt_id = receipt.id
        JOIN rent_expectations period ON period.id = allocation.expectation_id
        GROUP BY receipt.id
        HAVING SUM(allocation.amount_minor) > receipt.amount_minor
            OR MAX(period.lease_id != receipt.lease_id OR period.currency_code != receipt.currency_code)
        LIMIT 1
    """).first():
        raise MigrationSchemaError("Rent allocations are inconsistent with their receipt.")

    for receipt in connection.execute(
        text(
            "SELECT payment_method_kind, payment_method_label, masked_reference, other_payment_method_note FROM rent_receipts"
        )
    ).mappings():
        try:
            if receipt["payment_method_kind"] not in PAYMENT_METHOD_KINDS:
                raise FinanceError("Payment method kind is invalid.")
            validate_masked_reference(receipt["masked_reference"])
            if receipt["payment_method_kind"] == "other":
                note = receipt["other_payment_method_note"]
                if not isinstance(note, str) or not 1 <= len(note.strip()) <= 200:
                    raise FinanceError("Other payment method note is invalid.")
            elif receipt["other_payment_method_note"] is not None:
                raise FinanceError("Other payment method note is invalid.")
        except FinanceError as error:
            raise MigrationSchemaError("FIN-006 receipt-method data is incompatible.") from error


def _validate_check_links(connection):
    for check in connection.execute(
        text(
            "SELECT idempotency_key, correlation_id, request_fingerprint FROM prepaid_check_operations"
        )
    ).mappings():
        try:
            UUID(check["idempotency_key"])
            UUID(check["correlation_id"])
            if (
                not isinstance(check["request_fingerprint"], str)
                or len(check["request_fingerprint"]) != 64
                or any(value not in "0123456789abcdef" for value in check["request_fingerprint"])
            ):
                raise ValueError("request fingerprint is not canonical SHA-256")
        except (TypeError, ValueError, AttributeError) as error:
            raise MigrationSchemaError("FIN-007 operation identifiers are incompatible.") from error
    for check in connection.execute(text("SELECT masked_reference FROM prepaid_checks")).mappings():
        try:
            validate_masked_reference(check["masked_reference"])
        except FinanceError as error:
            raise MigrationSchemaError("FIN-007 prepaid-check data is incompatible.") from error
