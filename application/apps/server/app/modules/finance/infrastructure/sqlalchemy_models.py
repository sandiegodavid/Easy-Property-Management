"""SQLAlchemy metadata owned by FIN-001."""

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.modules.finance.infrastructure.command_models import _uuid_check
from app.platform.sqlalchemy_models import LocalBase


class RentExpectationModel(LocalBase):
    __tablename__ = "rent_expectations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    lease_term_id: Mapped[str] = mapped_column(ForeignKey("lease_term_versions.id"), nullable=False)
    period_starts_on: Mapped[str] = mapped_column(String, nullable=False)
    period_ends_on: Mapped[str] = mapped_column(String, nullable=False)
    due_on: Mapped[str] = mapped_column(String, nullable=False)
    expected_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    payment_frequency: Mapped[str] = mapped_column(String, nullable=False)
    schedule_anchor_on: Mapped[str] = mapped_column(String, nullable=False)
    is_prorated: Mapped[bool] = mapped_column(Integer, nullable=False)
    proration_numerator_days: Mapped[int | None] = mapped_column(Integer)
    proration_denominator_days: Mapped[int | None] = mapped_column(Integer)
    responsibility_boundary_on: Mapped[str | None] = mapped_column(String)
    responsibility_override_reason: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    proration_method: Mapped[str] = mapped_column(
        String, nullable=False, server_default="actual_days"
    )
    occurrence_starts_on: Mapped[str | None] = mapped_column(String)
    occurrence_ends_on: Mapped[str | None] = mapped_column(String)
    recurring_charges_minor: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    charge_breakdown_json: Mapped[str | None] = mapped_column(String)
    __table_args__ = (
        CheckConstraint("proration_method IN ('actual_days', 'thirty_day_month', 'none')"),
        CheckConstraint("proration_method != 'thirty_day_month' OR payment_frequency = 'monthly'"),
        CheckConstraint(
            "(occurrence_starts_on IS NULL AND occurrence_ends_on IS NULL) OR (occurrence_starts_on IS NOT NULL AND occurrence_ends_on IS NOT NULL AND occurrence_starts_on <= period_starts_on AND occurrence_ends_on >= period_ends_on)"
        ),
        CheckConstraint(
            "typeof(recurring_charges_minor) = 'integer' AND recurring_charges_minor >= 0"
        ),
        CheckConstraint("typeof(expected_amount_minor) = 'integer' AND expected_amount_minor > 0"),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint("payment_frequency IN ('monthly', 'weekly')"),
        CheckConstraint(
            "period_ends_on > period_starts_on AND due_on >= period_starts_on AND due_on <= period_ends_on"
        ),
        CheckConstraint("is_prorated IN (0, 1)"),
        CheckConstraint(
            "(is_prorated = 0 AND proration_numerator_days IS NULL AND proration_denominator_days IS NULL) OR (is_prorated = 1 AND proration_numerator_days IS NOT NULL AND proration_denominator_days IS NOT NULL AND typeof(proration_numerator_days) = 'integer' AND typeof(proration_denominator_days) = 'integer' AND proration_numerator_days > 0 AND (proration_denominator_days > proration_numerator_days OR (proration_method = 'thirty_day_month' AND proration_denominator_days = 30 AND proration_numerator_days = 30)))"
        ),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0)"
        ),
        Index("rent_expectations_term_due", "lease_term_id", "due_on", unique=True),
        Index("rent_expectations_lease_due", "lease_id", "due_on"),
    )


class RentCoverageExtensionModel(LocalBase):
    __tablename__ = "rent_coverage_extensions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    expectation_id: Mapped[str] = mapped_column(ForeignKey("rent_expectations.id"), nullable=False)
    period_starts_on: Mapped[str] = mapped_column(String, nullable=False)
    period_ends_on: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("period_ends_on >= period_starts_on"),
        Index("rent_coverage_extension_start", "expectation_id", "period_starts_on", unique=True),
    )


class RentExpectationTimelinessReviewModel(LocalBase):
    __tablename__ = "rent_expectation_timeliness_reviews"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    expectation_id: Mapped[str] = mapped_column(ForeignKey("rent_expectations.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("decision IN ('mark_missed', 'clear_missed')"),
        CheckConstraint("length(trim(reason)) > 0"),
        Index("rent_expectation_reviews_order", "expectation_id", "created_at", "id"),
    )


class RentExpectationAdjustmentModel(LocalBase):
    __tablename__ = "rent_expectation_adjustments"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    expectation_id: Mapped[str] = mapped_column(ForeignKey("rent_expectations.id"), nullable=False)
    adjustment_kind: Mapped[str] = mapped_column(String, nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_on: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    notes: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("adjustment_kind IN ('credit', 'charge')"),
        CheckConstraint(
            "category IN ('concession', 'repair_credit', 'habitability_credit', 'utility_pass_through', 'nsf_fee', 'deposit_applied', 'other')"
        ),
        CheckConstraint("typeof(amount_minor) = 'integer' AND amount_minor > 0"),
        CheckConstraint("length(trim(reason)) BETWEEN 1 AND 500"),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 2000"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0)"
        ),
        Index(
            "rent_expectation_adjustments_expectation",
            "expectation_id",
            "effective_on",
            "created_at",
            "id",
        ),
        Index("rent_expectation_adjustments_lease", "lease_id", "effective_on"),
    )


class RentReceiptModel(LocalBase):
    __tablename__ = "rent_receipts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    payment_batch_id: Mapped[str | None] = mapped_column(String)
    received_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    payment_method_kind: Mapped[str] = mapped_column(String, nullable=False)
    payment_method_label: Mapped[str | None] = mapped_column(String)
    masked_reference: Mapped[str | None] = mapped_column(String)
    other_payment_method_note: Mapped[str | None] = mapped_column(String)
    received_by_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"))
    replaces_receipt_id: Mapped[str | None] = mapped_column(
        ForeignKey("rent_receipts.id"), unique=True
    )
    notes: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    reversal_kind: Mapped[str | None] = mapped_column(String)
    returned_on: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("typeof(amount_minor) = 'integer' AND amount_minor > 0"),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint(
            "payment_method_kind IN ('automatic_bank_payment', 'bank_transfer', 'check', 'cash', 'online_payment', 'other')"
        ),
        CheckConstraint(
            "payment_method_label IS NULL OR length(trim(payment_method_label)) BETWEEN 1 AND 100"
        ),
        CheckConstraint(
            "masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 80"
        ),
        CheckConstraint(
            "(payment_method_kind = 'other' AND other_payment_method_note IS NOT NULL AND length(trim(other_payment_method_note)) BETWEEN 1 AND 200) OR (payment_method_kind != 'other' AND other_payment_method_note IS NULL)"
        ),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL AND reversal_kind IS NULL AND returned_on IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) > 0 AND (reversal_kind IS NULL OR reversal_kind IN ('operator_void', 'nsf_returned')) AND (reversal_kind != 'nsf_returned' OR (returned_on IS NOT NULL AND returned_on >= received_on)))"
        ),
        CheckConstraint(f"payment_batch_id IS NULL OR ({_uuid_check('payment_batch_id')})"),
        Index("rent_receipts_lease_received", "lease_id", "received_on"),
        Index("rent_receipts_lifecycle_received", "voided_at", "received_on", "lease_id", "id"),
    )


class RentReceiptAllocationModel(LocalBase):
    __tablename__ = "rent_receipt_allocations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    receipt_id: Mapped[str] = mapped_column(ForeignKey("rent_receipts.id"), nullable=False)
    expectation_id: Mapped[str] = mapped_column(ForeignKey("rent_expectations.id"), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    applied_on: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("typeof(amount_minor) = 'integer' AND amount_minor > 0"),
        Index(
            "rent_receipt_allocations_one_receipt_expectation",
            "receipt_id",
            "expectation_id",
            unique=True,
        ),
        Index("rent_receipt_allocations_expectation", "expectation_id"),
    )


class PrepaidCheckModel(LocalBase):
    __tablename__ = "prepaid_checks"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    expectation_id: Mapped[str] = mapped_column(ForeignKey("rent_expectations.id"), nullable=False)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    payer_party_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    received_on: Mapped[str] = mapped_column(String, nullable=False)
    check_dated_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    masked_reference: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, nullable=False)
    receipt_id: Mapped[str | None] = mapped_column(ForeignKey("rent_receipts.id"), unique=True)
    deposited_on: Mapped[str | None] = mapped_column(String)
    returned_on: Mapped[str | None] = mapped_column(String)
    returned_reason: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    replaces_prepaid_check_id: Mapped[str | None] = mapped_column(
        ForeignKey("prepaid_checks.id"), unique=True
    )
    replaced_by_prepaid_check_id: Mapped[str | None] = mapped_column(
        ForeignKey("prepaid_checks.id"), unique=True
    )
    replacement_reason: Mapped[str | None] = mapped_column(String)
    reminder_task_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("tasks.id"), unique=True
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint(
            "received_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND received_on >= '1900-01-01' AND date(received_on, '+0 days') = received_on"
        ),
        CheckConstraint(
            "check_dated_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND check_dated_on >= '1900-01-01' AND date(check_dated_on, '+0 days') = check_dated_on"
        ),
        CheckConstraint(
            "deposited_on IS NULL OR (deposited_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND deposited_on >= '1900-01-01' AND date(deposited_on, '+0 days') = deposited_on)"
        ),
        CheckConstraint(
            "returned_on IS NULL OR (returned_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND returned_on >= '1900-01-01' AND date(returned_on, '+0 days') = returned_on)"
        ),
        CheckConstraint("check_dated_on > received_on"),
        CheckConstraint(
            "masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 80"
        ),
        CheckConstraint("status IN ('scheduled', 'deposited', 'returned', 'voided', 'replaced')"),
        CheckConstraint(
            "(status = 'scheduled' AND receipt_id IS NULL AND deposited_on IS NULL AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NULL AND void_reason IS NULL AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'deposited' AND receipt_id IS NOT NULL AND deposited_on IS NOT NULL AND deposited_on >= check_dated_on AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NULL AND void_reason IS NULL AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'returned' AND receipt_id IS NOT NULL AND deposited_on IS NOT NULL AND deposited_on >= check_dated_on AND returned_on IS NOT NULL AND returned_on >= deposited_on AND returned_reason IS NOT NULL AND length(trim(returned_reason)) BETWEEN 1 AND 1000 AND voided_at IS NULL AND void_reason IS NULL AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'voided' AND receipt_id IS NULL AND deposited_on IS NULL AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000 AND replaced_by_prepaid_check_id IS NULL AND replacement_reason IS NULL) OR (status = 'replaced' AND replaced_by_prepaid_check_id IS NOT NULL AND replacement_reason IS NOT NULL AND length(trim(replacement_reason)) BETWEEN 1 AND 1000 AND ((receipt_id IS NOT NULL AND deposited_on IS NOT NULL AND deposited_on >= check_dated_on AND returned_on IS NOT NULL AND returned_on >= deposited_on AND returned_reason IS NOT NULL AND voided_at IS NULL AND void_reason IS NULL) OR (receipt_id IS NULL AND deposited_on IS NULL AND returned_on IS NULL AND returned_reason IS NULL AND voided_at IS NOT NULL AND void_reason IS NOT NULL)))"
        ),
        Index("prepaid_checks_expectation", "expectation_id", "created_at"),
        Index("prepaid_checks_lease_state_date", "lease_id", "status", "check_dated_on"),
        Index(
            "prepaid_checks_one_scheduled_expectation",
            "expectation_id",
            unique=True,
            sqlite_where=text("status = 'scheduled'"),
        ),
    )


class PrepaidCheckOperationModel(LocalBase):
    __tablename__ = "prepaid_check_operations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    target_prepaid_check_id: Mapped[str] = mapped_column(
        ForeignKey("prepaid_checks.id"), nullable=False
    )
    result_prepaid_check_id: Mapped[str] = mapped_column(
        ForeignKey("prepaid_checks.id"), nullable=False
    )
    action: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("action IN ('create', 'deposit', 'return', 'void', 'replace')"),
        CheckConstraint(
            "length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0123456789abcdef]*'"
        ),
        UniqueConstraint("target_prepaid_check_id", "action"),
        Index("prepaid_check_operations_target", "target_prepaid_check_id", "created_at"),
    )


class ExpenseCategoryModel(LocalBase):
    __tablename__ = "expense_categories"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    normalized_name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False)
    archived_at: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    __table_args__ = (
        CheckConstraint("length(trim(display_name)) BETWEEN 1 AND 100"),
        CheckConstraint("typeof(revision) = 'integer' AND revision >= 1"),
        CheckConstraint("length(trim(normalized_name)) BETWEEN 1 AND 100"),
        CheckConstraint("description IS NULL OR length(trim(description)) BETWEEN 1 AND 1000"),
        CheckConstraint("typeof(display_order) = 'integer' AND display_order BETWEEN 0 AND 10000"),
        Index("expense_categories_active_order", "archived_at", "display_order", "display_name"),
        Index(
            "expense_categories_one_active_name",
            "normalized_name",
            unique=True,
            sqlite_where=text("archived_at IS NULL"),
        ),
    )


class ExpenseCategoryCommandOperationModel(LocalBase):
    __tablename__ = "expense_category_command_operations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("expense_categories.id"), nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_json: Mapped[str] = mapped_column(String, nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    result_json: Mapped[str] = mapped_column(String, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("action IN ('create','patch','archive','restore')"),
        CheckConstraint("typeof(expected_revision) = 'integer' AND expected_revision >= 0"),
        CheckConstraint(
            "typeof(resulting_revision) = 'integer' AND resulting_revision >= 1 "
            "AND resulting_revision IN (expected_revision, expected_revision + 1)"
        ),
        CheckConstraint(
            "(action = 'create' AND expected_revision = 0 AND resulting_revision = 1) OR "
            "(action = 'patch' AND expected_revision >= 1) OR "
            "(action IN ('archive','restore') AND expected_revision >= 1 AND resulting_revision = expected_revision + 1)"
        ),
        CheckConstraint(
            "length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'"
        ),
        CheckConstraint("json_valid(request_json) AND json_valid(result_json)"),
        CheckConstraint("json_type(request_json) = 'object' AND json_type(result_json) = 'object'"),
        *(
            CheckConstraint(_uuid_check(column))
            for column in ("id", "category_id", "idempotency_key", "correlation_id")
        ),
        Index("expense_category_command_operations_category", "category_id", "created_at"),
    )


CATEGORY_COMMAND_TRIGGERS = {
    f"expense_category_command_operations_no_{action}": (
        f"CREATE TRIGGER expense_category_command_operations_no_{action} BEFORE {action.upper()} "
        "ON expense_category_command_operations BEGIN SELECT RAISE(ABORT, 'category operations are immutable'); END"
    )
    for action in ("update", "delete")
}
CATEGORY_COMMAND_TRIGGERS["expense_category_command_operations_no_replace"] = """
CREATE TRIGGER expense_category_command_operations_no_replace BEFORE INSERT ON expense_category_command_operations
WHEN EXISTS (SELECT 1 FROM expense_category_command_operations WHERE id = NEW.id OR idempotency_key = NEW.idempotency_key)
BEGIN SELECT RAISE(ABORT, 'category operations are immutable'); END
"""


class ExpenseModel(LocalBase):
    __tablename__ = "expenses"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=False)
    space_id: Mapped[str | None] = mapped_column(ForeignKey("spaces.id"))
    category_id: Mapped[str] = mapped_column(ForeignKey("expense_categories.id"), nullable=False)
    provider_party_id: Mapped[str | None] = mapped_column(ForeignKey("provider_profiles.party_id"))
    payee_name: Mapped[str] = mapped_column(String, nullable=False)
    paid_by_kind: Mapped[str] = mapped_column(String, nullable=False)
    paid_by_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"))
    paid_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False)
    reference: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(String)
    replaces_expense_id: Mapped[str | None] = mapped_column(ForeignKey("expenses.id"), unique=True)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("length(request_fingerprint) = 64"),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint("paid_by_kind IN ('local_operator', 'party')"),
        CheckConstraint(
            "(paid_by_kind = 'local_operator' AND paid_by_party_id IS NULL) OR (paid_by_kind = 'party' AND paid_by_party_id IS NOT NULL)"
        ),
        CheckConstraint("length(trim(payee_name)) BETWEEN 1 AND 200"),
        CheckConstraint("length(trim(description)) BETWEEN 1 AND 500"),
        CheckConstraint("reference IS NULL OR length(trim(reference)) BETWEEN 1 AND 200"),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000"),
        CheckConstraint("replaces_expense_id IS NULL OR replaces_expense_id != id"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)"
        ),
        Index("expenses_property_paid", "property_id", "paid_on", "id"),
        Index("expenses_space_paid", "space_id", "paid_on", "id"),
        Index("expenses_category_paid", "category_id", "paid_on", "id"),
        Index("expenses_provider_paid", "provider_party_id", "paid_on", "id"),
        Index("expenses_payer_paid", "paid_by_party_id", "paid_on", "id"),
        Index("expenses_lifecycle_paid", "voided_at", "paid_on", "id"),
        Index(
            "expenses_duplicate_lookup",
            "property_id",
            "paid_on",
            "amount_minor",
            "currency_code",
            "payee_name",
        ),
    )


class ExpenseRefundModel(LocalBase):
    __tablename__ = "expense_refunds"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    expense_id: Mapped[str] = mapped_column(ForeignKey("expenses.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    received_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    notes: Mapped[str | None] = mapped_column(String)
    replaces_refund_id: Mapped[str | None] = mapped_column(
        ForeignKey("expense_refunds.id"), unique=True
    )
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000"),
        CheckConstraint("replaces_refund_id IS NULL OR replaces_refund_id != id"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)"
        ),
        Index("expense_refunds_expense_received", "expense_id", "received_on", "id"),
        Index("expense_refunds_lifecycle", "voided_at", "received_on", "id"),
    )


# FIN-008.  These records intentionally live beside the other finance facts;
# they are not rent receipts or operating expenses.
class SecurityDepositAccountModel(LocalBase):
    __tablename__ = "security_deposit_accounts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False, unique=True)
    lease_term_id: Mapped[str] = mapped_column(ForeignKey("lease_term_versions.id"), nullable=False)
    property_id: Mapped[str] = mapped_column(ForeignKey("properties.id"), nullable=False)
    space_id: Mapped[str] = mapped_column(ForeignKey("spaces.id"), nullable=False)
    agreed_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "typeof(agreed_amount_minor) = 'integer' AND agreed_amount_minor BETWEEN 0 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        Index("security_deposit_accounts_property", "property_id", "space_id"),
    )


class SecurityDepositReceiptModel(LocalBase):
    __tablename__ = "security_deposit_receipts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_accounts.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    received_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    received_from_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"))
    received_from_name: Mapped[str | None] = mapped_column(String)
    received_by_kind: Mapped[str] = mapped_column(String, nullable=False)
    received_by_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"))
    received_by_name: Mapped[str | None] = mapped_column(String)
    reference: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(String)
    replaces_receipt_id: Mapped[str | None] = mapped_column(
        ForeignKey("security_deposit_receipts.id"), unique=True
    )
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    reversal_kind: Mapped[str | None] = mapped_column(String)
    returned_on: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("length(request_fingerprint) = 64"),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint(
            "received_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND received_on >= '1900-01-01' AND date(received_on, '+0 days') = received_on"
        ),
        CheckConstraint(
            "(received_from_party_id IS NULL AND received_from_name IS NULL) OR (received_from_party_id IS NOT NULL AND length(trim(received_from_name)) BETWEEN 1 AND 200)"
        ),
        CheckConstraint(
            "(received_by_kind = 'local_operator' AND received_by_party_id IS NULL AND received_by_name IS NULL) OR (received_by_kind = 'party' AND received_by_party_id IS NOT NULL AND length(trim(received_by_name)) BETWEEN 1 AND 200)"
        ),
        CheckConstraint("received_by_kind IN ('local_operator', 'party')"),
        CheckConstraint("reference IS NULL OR length(trim(reference)) BETWEEN 1 AND 200"),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000"),
        CheckConstraint("replaces_receipt_id IS NULL OR replaces_receipt_id != id"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL AND reversal_kind IS NULL AND returned_on IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000 AND ((reversal_kind IS NULL AND returned_on IS NULL) OR (reversal_kind = 'void' AND returned_on IS NULL) OR (reversal_kind = 'nsf_return' AND returned_on IS NOT NULL AND returned_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND returned_on >= '1900-01-01' AND date(returned_on, '+0 days') = returned_on)))"
        ),
        Index("security_deposit_receipts_account_date", "account_id", "received_on", "id"),
        Index(
            "security_deposit_receipts_lifecycle_date",
            "voided_at",
            "received_on",
            "account_id",
            "id",
        ),
        Index(
            "security_deposit_receipts_duplicate",
            "account_id",
            "received_on",
            "amount_minor",
            "received_from_party_id",
            sqlite_where=text("voided_at IS NULL"),
        ),
    )


class SecurityDepositSettlementModel(LocalBase):
    __tablename__ = "security_deposit_settlements"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_accounts.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String, nullable=False)
    settlement_due_on: Mapped[str] = mapped_column(String, nullable=False)
    legal_rule_reference: Mapped[str | None] = mapped_column(String)
    review_notes: Mapped[str | None] = mapped_column(String)
    eligibility_override_reason: Mapped[str | None] = mapped_column(String)
    deadline_override_reason: Mapped[str | None] = mapped_column(String)
    receipt_total_minor: Mapped[int | None] = mapped_column(Integer)
    credit_total_minor: Mapped[int | None] = mapped_column(Integer)
    deduction_total_minor: Mapped[int | None] = mapped_column(Integer)
    refund_due_minor: Mapped[int | None] = mapped_column(Integer)
    tenant_owes_minor: Mapped[int | None] = mapped_column(Integer)
    deficiency_acknowledged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    forwarding_address: Mapped[str | None] = mapped_column(String)
    notice_sent_on: Mapped[str | None] = mapped_column(String)
    notice_delivery_method: Mapped[str | None] = mapped_column(String)
    notice_reference: Mapped[str | None] = mapped_column(String)
    dispute_status: Mapped[str] = mapped_column(String, nullable=False, default="none")
    dispute_recorded_on: Mapped[str | None] = mapped_column(String)
    dispute_notes: Mapped[str | None] = mapped_column(String)
    dispute_resolved_on: Mapped[str | None] = mapped_column(String)
    replaces_settlement_id: Mapped[str | None] = mapped_column(
        ForeignKey("security_deposit_settlements.id"), unique=True
    )
    approved_at: Mapped[str | None] = mapped_column(String)
    completed_at: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'approved', 'completed', 'voided')"),
        CheckConstraint(
            "settlement_due_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND settlement_due_on >= '1900-01-01' AND date(settlement_due_on, '+0 days') = settlement_due_on"
        ),
        CheckConstraint(
            "legal_rule_reference IS NULL OR length(trim(legal_rule_reference)) BETWEEN 1 AND 500"
        ),
        CheckConstraint("review_notes IS NULL OR length(trim(review_notes)) BETWEEN 1 AND 4000"),
        CheckConstraint("deficiency_acknowledged IN (0, 1)"),
        CheckConstraint(
            "forwarding_address IS NULL OR length(trim(forwarding_address)) BETWEEN 1 AND 500"
        ),
        CheckConstraint(
            "notice_sent_on IS NULL OR (notice_sent_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND notice_sent_on >= '1900-01-01' AND date(notice_sent_on, '+0 days') = notice_sent_on)"
        ),
        CheckConstraint(
            "notice_delivery_method IS NULL OR notice_delivery_method IN ('mail', 'certified_mail', 'email', 'hand_delivered', 'portal', 'other')"
        ),
        CheckConstraint(
            "notice_reference IS NULL OR length(trim(notice_reference)) BETWEEN 1 AND 200"
        ),
        CheckConstraint("dispute_status IN ('none', 'open', 'resolved')"),
        CheckConstraint(
            "dispute_recorded_on IS NULL OR (dispute_recorded_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND dispute_recorded_on >= '1900-01-01' AND date(dispute_recorded_on, '+0 days') = dispute_recorded_on)"
        ),
        CheckConstraint("dispute_notes IS NULL OR length(trim(dispute_notes)) BETWEEN 1 AND 2000"),
        CheckConstraint(
            "dispute_resolved_on IS NULL OR (dispute_resolved_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND dispute_resolved_on >= '1900-01-01' AND date(dispute_resolved_on, '+0 days') = dispute_resolved_on)"
        ),
        CheckConstraint(
            "(status = 'draft' AND receipt_total_minor IS NULL AND credit_total_minor IS NULL AND deduction_total_minor IS NULL AND refund_due_minor IS NULL AND tenant_owes_minor IS NULL AND approved_at IS NULL AND completed_at IS NULL AND voided_at IS NULL AND void_reason IS NULL) OR (status = 'approved' AND receipt_total_minor IS NOT NULL AND credit_total_minor IS NOT NULL AND deduction_total_minor IS NOT NULL AND refund_due_minor IS NOT NULL AND tenant_owes_minor IS NOT NULL AND approved_at IS NOT NULL AND completed_at IS NULL AND voided_at IS NULL AND void_reason IS NULL) OR (status = 'completed' AND receipt_total_minor IS NOT NULL AND credit_total_minor IS NOT NULL AND deduction_total_minor IS NOT NULL AND refund_due_minor IS NOT NULL AND tenant_owes_minor IS NOT NULL AND approved_at IS NOT NULL AND completed_at IS NOT NULL AND voided_at IS NULL AND void_reason IS NULL) OR (status = 'voided' AND voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000 AND ((approved_at IS NULL AND completed_at IS NULL AND receipt_total_minor IS NULL AND credit_total_minor IS NULL AND deduction_total_minor IS NULL AND refund_due_minor IS NULL AND tenant_owes_minor IS NULL) OR (approved_at IS NOT NULL AND receipt_total_minor IS NOT NULL AND credit_total_minor IS NOT NULL AND deduction_total_minor IS NOT NULL AND refund_due_minor IS NOT NULL AND tenant_owes_minor IS NOT NULL)))"
        ),
        CheckConstraint(
            "receipt_total_minor IS NULL OR (typeof(receipt_total_minor) = 'integer' AND typeof(credit_total_minor) = 'integer' AND typeof(deduction_total_minor) = 'integer' AND typeof(refund_due_minor) = 'integer' AND typeof(tenant_owes_minor) = 'integer' AND receipt_total_minor BETWEEN 0 AND 9999999999 AND credit_total_minor BETWEEN 0 AND 9999999999 AND deduction_total_minor BETWEEN 0 AND 9999999999 AND refund_due_minor BETWEEN 0 AND 9999999999 AND tenant_owes_minor BETWEEN 0 AND 9999999999 AND (refund_due_minor = 0 OR tenant_owes_minor = 0) AND refund_due_minor - tenant_owes_minor = receipt_total_minor + credit_total_minor - deduction_total_minor)"
        ),
        Index(
            "security_deposit_settlements_one_current",
            "account_id",
            unique=True,
            sqlite_where=text("status != 'voided'"),
        ),
        Index(
            "security_deposit_settlements_status_approval", "status", "approved_at", "account_id"
        ),
    )


class SecurityDepositSettlementReceiptModel(LocalBase):
    __tablename__ = "security_deposit_settlement_receipts"
    settlement_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_settlements.id"), primary_key=True
    )
    receipt_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_receipts.id"), primary_key=True
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class SecurityDepositDeductionModel(LocalBase):
    __tablename__ = "security_deposit_deductions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    settlement_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_settlements.id"), nullable=False
    )
    category: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False)
    rationale: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "category IN ('unpaid_rent', 'damage', 'cleaning', 'missing_property', 'contractual_fee', 'other')"
        ),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("length(trim(description)) BETWEEN 1 AND 500"),
        CheckConstraint("length(trim(rationale)) BETWEEN 1 AND 2000"),
        Index("security_deposit_deductions_settlement", "settlement_id"),
    )


class SecurityDepositDeductionSourceModel(LocalBase):
    __tablename__ = "security_deposit_deduction_sources"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    deduction_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_deductions.id"), nullable=False
    )
    source_kind: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[str] = mapped_column(String, nullable=False)
    source_summary: Mapped[str] = mapped_column(String, nullable=False)
    outstanding_amount_minor: Mapped[int | None] = mapped_column(Integer)
    historical_confirmed: Mapped[bool] = mapped_column(Integer, nullable=False)
    historical_reason: Mapped[str | None] = mapped_column(String)
    duplicate_use_confirmed: Mapped[bool] = mapped_column(Integer, nullable=False)
    apply_to_ledger: Mapped[bool] = mapped_column(Integer, nullable=False, default=0)
    application_status: Mapped[str] = mapped_column(
        String, nullable=False, default="not_applicable"
    )
    applied_rent_adjustment_id: Mapped[str | None] = mapped_column(
        ForeignKey("rent_expectation_adjustments.id")
    )
    applied_late_fee_receipt_id: Mapped[str | None] = mapped_column(
        ForeignKey("late_fee_receipts.id")
    )
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(
            "source_kind IN ('inspection_comparison', 'inspection_observation', 'rent_expectation', 'expense', 'late_fee_assessment')"
        ),
        CheckConstraint("length(trim(source_summary)) BETWEEN 1 AND 4000"),
        CheckConstraint(
            "outstanding_amount_minor IS NULL OR (typeof(outstanding_amount_minor) = 'integer' AND outstanding_amount_minor >= 0)"
        ),
        CheckConstraint(
            "historical_confirmed IN (0, 1) AND duplicate_use_confirmed IN (0, 1) AND apply_to_ledger IN (0, 1)"
        ),
        CheckConstraint("application_status IN ('not_applicable', 'applied', 'reversed')"),
        CheckConstraint(
            "(historical_confirmed = 0 AND historical_reason IS NULL) OR (historical_confirmed = 1 AND historical_reason IS NOT NULL AND length(trim(historical_reason)) BETWEEN 1 AND 1000)"
        ),
        Index(
            "security_deposit_deduction_sources_unique",
            "deduction_id",
            "source_kind",
            "source_id",
            unique=True,
        ),
    )


class SecurityDepositCreditModel(LocalBase):
    __tablename__ = "security_deposit_credits"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    settlement_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_settlements.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String, nullable=False)
    calculator_principal_minor: Mapped[int | None] = mapped_column(Integer)
    annual_rate_basis_points: Mapped[int | None] = mapped_column(Integer)
    starts_on: Mapped[str | None] = mapped_column(String)
    ends_on: Mapped[str | None] = mapped_column(String)
    day_count: Mapped[int | None] = mapped_column(Integer)
    calculated_amount_minor: Mapped[int | None] = mapped_column(Integer)
    override_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("kind IN ('interest', 'other')"),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("length(trim(description)) BETWEEN 1 AND 500"),
        CheckConstraint(
            "(calculator_principal_minor IS NULL AND annual_rate_basis_points IS NULL AND starts_on IS NULL AND ends_on IS NULL AND day_count IS NULL AND calculated_amount_minor IS NULL) OR (calculator_principal_minor IS NOT NULL AND annual_rate_basis_points BETWEEN 1 AND 100000 AND starts_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND starts_on >= '1900-01-01' AND date(starts_on, '+0 days') = starts_on AND ends_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND ends_on >= '1900-01-01' AND date(ends_on, '+0 days') = ends_on AND ends_on > starts_on AND day_count BETWEEN 1 AND 36600 AND calculated_amount_minor >= 0)"
        ),
        CheckConstraint(
            "override_reason IS NULL OR length(trim(override_reason)) BETWEEN 1 AND 1000"
        ),
        Index("security_deposit_credits_settlement", "settlement_id"),
    )


class SecurityDepositRefundModel(LocalBase):
    __tablename__ = "security_deposit_refunds"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_accounts.id"), nullable=False
    )
    authorized_by_settlement_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_settlements.id"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    recipient_party_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    recipient_name: Mapped[str] = mapped_column(String, nullable=False)
    paid_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    reference: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(String)
    recipient_override_reason: Mapped[str | None] = mapped_column(String)
    replaces_refund_id: Mapped[str | None] = mapped_column(
        ForeignKey("security_deposit_refunds.id"), unique=True
    )
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    delivery_status: Mapped[str] = mapped_column(String, nullable=False, default="issued")
    delivery_status_updated_on: Mapped[str | None] = mapped_column(String)
    delivery_status_notes: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("length(request_fingerprint) = 64"),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint(
            "paid_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND paid_on >= '1900-01-01' AND date(paid_on, '+0 days') = paid_on"
        ),
        CheckConstraint("length(trim(recipient_name)) BETWEEN 1 AND 200"),
        CheckConstraint("reference IS NULL OR length(trim(reference)) BETWEEN 1 AND 200"),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000"),
        CheckConstraint(
            "recipient_override_reason IS NULL OR length(trim(recipient_override_reason)) BETWEEN 1 AND 1000"
        ),
        CheckConstraint("replaces_refund_id IS NULL OR replaces_refund_id != id"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)"
        ),
        CheckConstraint(
            "delivery_status IN ('issued', 'cleared', 'returned_unclaimed', 'escheated')"
        ),
        CheckConstraint(
            "delivery_status_updated_on IS NULL OR (delivery_status_updated_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND delivery_status_updated_on >= '1900-01-01' AND date(delivery_status_updated_on, '+0 days') = delivery_status_updated_on)"
        ),
        CheckConstraint(
            "delivery_status_notes IS NULL OR length(trim(delivery_status_notes)) BETWEEN 1 AND 1000"
        ),
        Index("security_deposit_refunds_account_paid", "account_id", "paid_on", "id"),
        Index(
            "security_deposit_refunds_lifecycle_paid", "voided_at", "paid_on", "account_id", "id"
        ),
    )


class SecurityDepositTransferModel(LocalBase):
    __tablename__ = "security_deposit_transfers"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    from_account_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_accounts.id"), nullable=False
    )
    to_account_id: Mapped[str] = mapped_column(
        ForeignKey("security_deposit_accounts.id"), nullable=False
    )
    from_lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    to_lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    transferred_on: Mapped[str] = mapped_column(String, nullable=False)
    notes: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("from_account_id != to_account_id"),
        CheckConstraint("from_lease_id != to_lease_id"),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint(
            "transferred_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND transferred_on >= '1900-01-01' AND date(transferred_on, '+0 days') = transferred_on"
        ),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 1000"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR (voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)"
        ),
        Index("security_deposit_transfers_from", "from_account_id", "transferred_on"),
        Index("security_deposit_transfers_to", "to_account_id", "transferred_on"),
    )


def _iso_date_check(column: str, *, nullable: bool = False) -> str:
    check = (
        f"{column} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' "
        f"AND {column} >= '1900-01-01' AND date({column}, '+0 days') = {column}"
    )
    return f"{column} IS NULL OR ({check})" if nullable else check


# FIN-009. Late-fee policies, immutable assessments, append-only waivers, and
# separate late-fee receipts/allocations.
class LateFeePolicyVersionModel(LocalBase):
    __tablename__ = "late_fee_policy_versions"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    lease_term_id: Mapped[str | None] = mapped_column(ForeignKey("lease_term_versions.id"))
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_on: Mapped[str] = mapped_column(String, nullable=False)
    ends_on: Mapped[str | None] = mapped_column(String)
    rule_basis: Mapped[str] = mapped_column(String, nullable=False)
    grace_period_days: Mapped[int] = mapped_column(Integer, nullable=False)
    calculation_basis: Mapped[str] = mapped_column(String, nullable=False)
    formula_kind: Mapped[str] = mapped_column(String, nullable=False)
    flat_amount_minor: Mapped[int | None] = mapped_column(Integer)
    percentage_bps: Mapped[int | None] = mapped_column(Integer)
    daily_amount_minor: Mapped[int | None] = mapped_column(Integer)
    max_accrual_days: Mapped[int | None] = mapped_column(Integer)
    per_period_cap_minor: Mapped[int | None] = mapped_column(Integer)
    per_period_min_minor: Mapped[int | None] = mapped_column(Integer)
    minimum_unpaid_threshold_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    rounding_mode: Mapped[str] = mapped_column(String, nullable=False)
    applies_to_prorated_periods: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    supersedes_policy_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("late_fee_policy_versions.id"), unique=True
    )
    notes: Mapped[str | None] = mapped_column(String)
    operator_confirmed_at: Mapped[str] = mapped_column(String, nullable=False)
    operator_confirmed_by_actor: Mapped[str] = mapped_column(String, nullable=False)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(_uuid_check("id")),
        CheckConstraint(_uuid_check("lease_id")),
        CheckConstraint(f"lease_term_id IS NULL OR ({_uuid_check('lease_term_id')})"),
        CheckConstraint(
            f"supersedes_policy_version_id IS NULL OR ({_uuid_check('supersedes_policy_version_id')} AND supersedes_policy_version_id != id)"
        ),
        CheckConstraint("typeof(version_number) = 'integer' AND version_number >= 1"),
        CheckConstraint(_iso_date_check("effective_on")),
        CheckConstraint(_iso_date_check("ends_on", nullable=True)),
        CheckConstraint("ends_on IS NULL OR ends_on > effective_on"),
        CheckConstraint("length(trim(rule_basis)) BETWEEN 1 AND 500"),
        CheckConstraint(
            "typeof(grace_period_days) = 'integer' AND grace_period_days BETWEEN 0 AND 60"
        ),
        CheckConstraint(
            "calculation_basis IN ('unpaid_rent_at_grace_end', 'current_unpaid_rent', 'scheduled_rent')"
        ),
        CheckConstraint(
            "formula_kind IN ('fixed_flat', 'percentage_once', 'daily_flat', 'fixed_plus_daily_flat')"
        ),
        CheckConstraint(
            "flat_amount_minor IS NULL OR (typeof(flat_amount_minor) = 'integer' AND flat_amount_minor BETWEEN 1 AND 9999999999)"
        ),
        CheckConstraint(
            "percentage_bps IS NULL OR (typeof(percentage_bps) = 'integer' AND percentage_bps BETWEEN 1 AND 10000)"
        ),
        CheckConstraint(
            "daily_amount_minor IS NULL OR (typeof(daily_amount_minor) = 'integer' AND daily_amount_minor BETWEEN 1 AND 9999999999)"
        ),
        CheckConstraint(
            "max_accrual_days IS NULL OR (typeof(max_accrual_days) = 'integer' AND max_accrual_days BETWEEN 1 AND 365)"
        ),
        CheckConstraint(
            "per_period_cap_minor IS NULL OR (typeof(per_period_cap_minor) = 'integer' AND per_period_cap_minor BETWEEN 1 AND 9999999999)"
        ),
        CheckConstraint(
            "per_period_min_minor IS NULL OR (typeof(per_period_min_minor) = 'integer' AND per_period_min_minor BETWEEN 1 AND 9999999999)"
        ),
        CheckConstraint(
            "typeof(minimum_unpaid_threshold_minor) = 'integer' AND minimum_unpaid_threshold_minor BETWEEN 0 AND 9999999999"
        ),
        CheckConstraint("rounding_mode IN ('half_up', 'floor')"),
        CheckConstraint("applies_to_prorated_periods IN (0, 1)"),
        CheckConstraint("status IN ('active', 'superseded', 'voided')"),
        CheckConstraint(
            "(formula_kind = 'fixed_flat' AND flat_amount_minor IS NOT NULL AND percentage_bps IS NULL AND daily_amount_minor IS NULL AND max_accrual_days IS NULL) OR "
            "(formula_kind = 'percentage_once' AND flat_amount_minor IS NULL AND percentage_bps IS NOT NULL AND daily_amount_minor IS NULL AND max_accrual_days IS NULL) OR "
            "(formula_kind = 'daily_flat' AND flat_amount_minor IS NULL AND percentage_bps IS NULL AND daily_amount_minor IS NOT NULL AND (per_period_cap_minor IS NOT NULL OR max_accrual_days IS NOT NULL)) OR "
            "(formula_kind = 'fixed_plus_daily_flat' AND flat_amount_minor IS NOT NULL AND percentage_bps IS NULL AND daily_amount_minor IS NOT NULL AND (per_period_cap_minor IS NOT NULL OR max_accrual_days IS NOT NULL))"
        ),
        CheckConstraint(
            "per_period_min_minor IS NULL OR per_period_cap_minor IS NULL OR per_period_min_minor <= per_period_cap_minor"
        ),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 1000"),
        CheckConstraint("length(trim(operator_confirmed_by_actor)) BETWEEN 1 AND 200"),
        CheckConstraint(
            "(status = 'voided' AND voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000) OR "
            "(status IN ('active', 'superseded') AND voided_at IS NULL AND void_reason IS NULL)"
        ),
        UniqueConstraint("lease_id", "version_number"),
        Index("late_fee_policies_lease_effective", "lease_id", "status", "effective_on", "ends_on"),
    )


class LateFeeAssessmentModel(LocalBase):
    __tablename__ = "late_fee_assessments"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    rent_expectation_id: Mapped[str] = mapped_column(
        ForeignKey("rent_expectations.id"), nullable=False
    )
    policy_version_id: Mapped[str] = mapped_column(
        ForeignKey("late_fee_policy_versions.id"), nullable=False
    )
    occurrence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    as_of_date: Mapped[str] = mapped_column(String, nullable=False)
    accrual_starts_on: Mapped[str] = mapped_column(String, nullable=False)
    accrual_ends_on: Mapped[str] = mapped_column(String, nullable=False)
    accrual_days: Mapped[int] = mapped_column(Integer, nullable=False)
    assessed_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    time_zone: Mapped[str] = mapped_column(String, nullable=False)
    rule_basis_snapshot: Mapped[str] = mapped_column(String, nullable=False)
    calculation_snapshot_json: Mapped[str] = mapped_column(String, nullable=False)
    calculation_snapshot_hash: Mapped[str] = mapped_column(String, nullable=False)
    processing_acknowledged: Mapped[int] = mapped_column(Integer, nullable=False)
    processing_acknowledgment_reason: Mapped[str | None] = mapped_column(String)
    internal_notes: Mapped[str | None] = mapped_column(String)
    replaces_assessment_id: Mapped[str | None] = mapped_column(
        ForeignKey("late_fee_assessments.id"), unique=True
    )
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    assessed_at: Mapped[str] = mapped_column(String, nullable=False)
    assessed_by_actor: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(_uuid_check("id")),
        CheckConstraint(_uuid_check("lease_id")),
        CheckConstraint(_uuid_check("rent_expectation_id")),
        CheckConstraint(_uuid_check("policy_version_id")),
        CheckConstraint(
            f"replaces_assessment_id IS NULL OR ({_uuid_check('replaces_assessment_id')} AND replaces_assessment_id != id)"
        ),
        CheckConstraint("typeof(occurrence_number) = 'integer' AND occurrence_number >= 1"),
        CheckConstraint(_iso_date_check("as_of_date")),
        CheckConstraint(_iso_date_check("accrual_starts_on")),
        CheckConstraint(_iso_date_check("accrual_ends_on")),
        CheckConstraint("accrual_ends_on >= accrual_starts_on"),
        CheckConstraint("typeof(accrual_days) = 'integer' AND accrual_days >= 1"),
        CheckConstraint(
            "typeof(assessed_amount_minor) = 'integer' AND assessed_amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint("length(trim(time_zone)) BETWEEN 1 AND 100"),
        CheckConstraint("length(trim(rule_basis_snapshot)) BETWEEN 1 AND 500"),
        CheckConstraint(
            "json_valid(calculation_snapshot_json) AND json_type(calculation_snapshot_json) = 'object' AND length(calculation_snapshot_json) <= 16384"
        ),
        CheckConstraint(
            "length(calculation_snapshot_hash) = 64 AND calculation_snapshot_hash NOT GLOB '*[^0-9a-f]*'"
        ),
        CheckConstraint("processing_acknowledged IN (0, 1)"),
        CheckConstraint(
            "(processing_acknowledged = 0 AND processing_acknowledgment_reason IS NULL) OR "
            "(processing_acknowledged = 1 AND processing_acknowledgment_reason IS NOT NULL AND length(trim(processing_acknowledgment_reason)) BETWEEN 1 AND 1000)"
        ),
        CheckConstraint(
            "internal_notes IS NULL OR length(trim(internal_notes)) BETWEEN 1 AND 1000"
        ),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR "
            "(voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)"
        ),
        CheckConstraint("length(trim(assessed_by_actor)) BETWEEN 1 AND 200"),
        Index(
            "late_fee_assessments_one_active_occurrence",
            "rent_expectation_id",
            "occurrence_number",
            unique=True,
            sqlite_where=text("voided_at IS NULL"),
        ),
        Index("late_fee_assessments_lease_date", "lease_id", "voided_at", "as_of_date", "id"),
        Index(
            "late_fee_assessments_expectation",
            "rent_expectation_id",
            "voided_at",
            "occurrence_number",
        ),
    )


class LateFeeWaiverModel(LocalBase):
    __tablename__ = "late_fee_waivers"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    assessment_id: Mapped[str] = mapped_column(
        ForeignKey("late_fee_assessments.id"), nullable=False
    )
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    waived_amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    internal_notes: Mapped[str | None] = mapped_column(String)
    waived_on: Mapped[str] = mapped_column(String, nullable=False)
    waived_at: Mapped[str] = mapped_column(String, nullable=False)
    waived_by_actor: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(_uuid_check("id")),
        CheckConstraint(_uuid_check("assessment_id")),
        CheckConstraint(_uuid_check("lease_id")),
        CheckConstraint(
            "typeof(waived_amount_minor) = 'integer' AND waived_amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint("length(trim(reason)) BETWEEN 1 AND 1000"),
        CheckConstraint(
            "internal_notes IS NULL OR length(trim(internal_notes)) BETWEEN 1 AND 1000"
        ),
        CheckConstraint(_iso_date_check("waived_on")),
        CheckConstraint("length(trim(waived_by_actor)) BETWEEN 1 AND 200"),
        Index("late_fee_waivers_assessment", "assessment_id", "waived_at", "id"),
    )


class LateFeeLeaseWaiverModel(LocalBase):
    __tablename__ = "late_fee_lease_waivers"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    internal_notes: Mapped[str | None] = mapped_column(String)
    waived_at: Mapped[str] = mapped_column(String, nullable=False)
    waived_by_actor: Mapped[str] = mapped_column(String, nullable=False)
    waived_open_assessments_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked_at: Mapped[str | None] = mapped_column(String)
    revoked_by_actor: Mapped[str | None] = mapped_column(String)
    revoke_reason: Mapped[str | None] = mapped_column(String)
    __table_args__ = (
        CheckConstraint(_uuid_check("id")),
        CheckConstraint(_uuid_check("lease_id")),
        CheckConstraint("status IN ('active', 'revoked')"),
        CheckConstraint("length(trim(reason)) BETWEEN 1 AND 1000"),
        CheckConstraint(
            "internal_notes IS NULL OR length(trim(internal_notes)) BETWEEN 1 AND 1000"
        ),
        CheckConstraint("length(trim(waived_by_actor)) BETWEEN 1 AND 200"),
        CheckConstraint(
            "typeof(waived_open_assessments_count) = 'integer' AND waived_open_assessments_count >= 0"
        ),
        CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL AND revoked_by_actor IS NULL AND revoke_reason IS NULL) OR "
            "(status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by_actor IS NOT NULL AND "
            "length(trim(revoked_by_actor)) BETWEEN 1 AND 200 AND revoke_reason IS NOT NULL AND "
            "length(trim(revoke_reason)) BETWEEN 1 AND 1000)"
        ),
        Index(
            "late_fee_lease_waivers_one_active",
            "lease_id",
            unique=True,
            sqlite_where=text("status = 'active'"),
        ),
        Index("late_fee_lease_waivers_lease", "lease_id", "waived_at", "id"),
    )


class LateFeeReceiptModel(LocalBase):
    __tablename__ = "late_fee_receipts"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    payment_batch_id: Mapped[str | None] = mapped_column(String)
    received_on: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    payment_method_kind: Mapped[str] = mapped_column(String, nullable=False)
    payment_method_label: Mapped[str | None] = mapped_column(String)
    masked_reference: Mapped[str | None] = mapped_column(String)
    other_payment_method_note: Mapped[str | None] = mapped_column(String)
    received_by_party_id: Mapped[str | None] = mapped_column(ForeignKey("parties.id"))
    replaces_receipt_id: Mapped[str | None] = mapped_column(
        ForeignKey("late_fee_receipts.id"), unique=True
    )
    notes: Mapped[str | None] = mapped_column(String)
    voided_at: Mapped[str | None] = mapped_column(String)
    void_reason: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(_uuid_check("id")),
        CheckConstraint(_uuid_check("lease_id")),
        CheckConstraint(_uuid_check("idempotency_key")),
        CheckConstraint(f"payment_batch_id IS NULL OR ({_uuid_check('payment_batch_id')})"),
        CheckConstraint(
            f"replaces_receipt_id IS NULL OR ({_uuid_check('replaces_receipt_id')} AND replaces_receipt_id != id)"
        ),
        CheckConstraint(_iso_date_check("received_on")),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        CheckConstraint("currency_code = 'USD'"),
        CheckConstraint(
            "payment_method_kind IN ('automatic_bank_payment', 'bank_transfer', 'check', 'cash', 'online_payment', 'other')"
        ),
        CheckConstraint(
            "payment_method_label IS NULL OR length(trim(payment_method_label)) BETWEEN 1 AND 100"
        ),
        CheckConstraint(
            "masked_reference IS NULL OR length(trim(masked_reference)) BETWEEN 1 AND 80"
        ),
        CheckConstraint(
            "(payment_method_kind = 'other' AND other_payment_method_note IS NOT NULL AND length(trim(other_payment_method_note)) BETWEEN 1 AND 200) OR "
            "(payment_method_kind != 'other' AND other_payment_method_note IS NULL)"
        ),
        CheckConstraint("notes IS NULL OR length(trim(notes)) BETWEEN 1 AND 4000"),
        CheckConstraint(
            "(voided_at IS NULL AND void_reason IS NULL) OR "
            "(voided_at IS NOT NULL AND void_reason IS NOT NULL AND length(trim(void_reason)) BETWEEN 1 AND 1000)"
        ),
        Index("late_fee_receipts_lease_received", "lease_id", "received_on"),
        Index("late_fee_receipts_lifecycle_received", "voided_at", "received_on", "lease_id", "id"),
    )


class LateFeeReceiptAllocationModel(LocalBase):
    __tablename__ = "late_fee_receipt_allocations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    receipt_id: Mapped[str] = mapped_column(ForeignKey("late_fee_receipts.id"), nullable=False)
    assessment_id: Mapped[str] = mapped_column(
        ForeignKey("late_fee_assessments.id"), nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint(_uuid_check("id")),
        CheckConstraint(_uuid_check("receipt_id")),
        CheckConstraint(_uuid_check("assessment_id")),
        CheckConstraint(
            "typeof(amount_minor) = 'integer' AND amount_minor BETWEEN 1 AND 9999999999"
        ),
        UniqueConstraint("receipt_id", "assessment_id"),
        Index("late_fee_receipt_allocations_assessment", "assessment_id"),
    )


_POLICY_IMMUTABLE_COLUMNS = (
    "id",
    "lease_id",
    "lease_term_id",
    "version_number",
    "effective_on",
    "rule_basis",
    "grace_period_days",
    "calculation_basis",
    "formula_kind",
    "flat_amount_minor",
    "percentage_bps",
    "daily_amount_minor",
    "max_accrual_days",
    "per_period_cap_minor",
    "per_period_min_minor",
    "minimum_unpaid_threshold_minor",
    "rounding_mode",
    "applies_to_prorated_periods",
    "supersedes_policy_version_id",
    "notes",
    "operator_confirmed_at",
    "operator_confirmed_by_actor",
    "created_at",
)
_ASSESSMENT_IMMUTABLE_COLUMNS = (
    "id",
    "lease_id",
    "rent_expectation_id",
    "policy_version_id",
    "occurrence_number",
    "as_of_date",
    "accrual_starts_on",
    "accrual_ends_on",
    "accrual_days",
    "assessed_amount_minor",
    "currency_code",
    "time_zone",
    "rule_basis_snapshot",
    "calculation_snapshot_json",
    "calculation_snapshot_hash",
    "processing_acknowledged",
    "processing_acknowledgment_reason",
    "internal_notes",
    "replaces_assessment_id",
    "assessed_at",
    "assessed_by_actor",
)

_LEASE_WAIVER_IMMUTABLE_COLUMNS = (
    "id",
    "lease_id",
    "reason",
    "internal_notes",
    "waived_at",
    "waived_by_actor",
    "waived_open_assessments_count",
)

LATE_FEE_TRIGGERS = {
    "late_fee_policy_versions_no_delete": (
        "CREATE TRIGGER late_fee_policy_versions_no_delete BEFORE DELETE "
        "ON late_fee_policy_versions BEGIN SELECT RAISE(ABORT, 'late fee policy versions are immutable'); END"
    ),
    "late_fee_policy_versions_immutable": (
        "CREATE TRIGGER late_fee_policy_versions_immutable BEFORE UPDATE "
        "ON late_fee_policy_versions WHEN "
        + " OR ".join(f"OLD.{col} IS NOT NEW.{col}" for col in _POLICY_IMMUTABLE_COLUMNS)
        + " OR NOT ("
        "(OLD.status = 'active' AND NEW.status = 'superseded' AND NEW.voided_at IS NULL AND NEW.void_reason IS NULL) OR "
        "(OLD.status IN ('active', 'superseded') AND NEW.status = 'voided' AND OLD.ends_on IS NEW.ends_on AND NEW.voided_at IS NOT NULL AND NEW.void_reason IS NOT NULL)"
        ") BEGIN SELECT RAISE(ABORT, 'late fee policy versions are immutable'); END"
    ),
    "late_fee_assessments_no_delete": (
        "CREATE TRIGGER late_fee_assessments_no_delete BEFORE DELETE "
        "ON late_fee_assessments BEGIN SELECT RAISE(ABORT, 'late fee assessments are immutable'); END"
    ),
    "late_fee_assessments_immutable": (
        "CREATE TRIGGER late_fee_assessments_immutable BEFORE UPDATE "
        "ON late_fee_assessments WHEN "
        "OLD.voided_at IS NOT NULL OR NEW.voided_at IS NULL OR NEW.void_reason IS NULL OR "
        + " OR ".join(f"OLD.{col} IS NOT NEW.{col}" for col in _ASSESSMENT_IMMUTABLE_COLUMNS)
        + " BEGIN SELECT RAISE(ABORT, 'late fee assessments are immutable'); END"
    ),
    "late_fee_waivers_no_update": (
        "CREATE TRIGGER late_fee_waivers_no_update BEFORE UPDATE "
        "ON late_fee_waivers BEGIN SELECT RAISE(ABORT, 'late fee waivers are append-only'); END"
    ),
    "late_fee_waivers_no_delete": (
        "CREATE TRIGGER late_fee_waivers_no_delete BEFORE DELETE "
        "ON late_fee_waivers BEGIN SELECT RAISE(ABORT, 'late fee waivers are append-only'); END"
    ),
    "late_fee_lease_waivers_no_delete": (
        "CREATE TRIGGER late_fee_lease_waivers_no_delete BEFORE DELETE "
        "ON late_fee_lease_waivers BEGIN SELECT RAISE(ABORT, 'late fee lease waivers are immutable'); END"
    ),
    "late_fee_lease_waivers_immutable": (
        "CREATE TRIGGER late_fee_lease_waivers_immutable BEFORE UPDATE "
        "ON late_fee_lease_waivers WHEN "
        "OLD.status != 'active' OR NEW.status != 'revoked' OR "
        "NEW.revoked_at IS NULL OR NEW.revoked_by_actor IS NULL OR NEW.revoke_reason IS NULL OR "
        + " OR ".join(f"OLD.{col} IS NOT NEW.{col}" for col in _LEASE_WAIVER_IMMUTABLE_COLUMNS)
        + " BEGIN SELECT RAISE(ABORT, 'late fee lease waivers are immutable'); END"
    ),
}
