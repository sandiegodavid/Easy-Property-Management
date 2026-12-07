"""Immutable FIN-001 records and command validation."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from uuid import UUID


class FinanceError(RuntimeError):
    pass


class FinanceValidationError(FinanceError):
    pass


class FinanceNotFoundError(FinanceError):
    pass


class FinanceConflictError(FinanceError):
    """A stable, machine-readable finance lifecycle conflict."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "finance_conflict",
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


PAYMENT_METHOD_KINDS = frozenset(
    {
        "automatic_bank_payment",
        "bank_transfer",
        "check",
        "cash",
        "online_payment",
        "other",
    }
)
ADJUSTMENT_KINDS = frozenset({"credit", "charge"})
ADJUSTMENT_CATEGORIES = frozenset(
    {
        "concession",
        "repair_credit",
        "habitability_credit",
        "utility_pass_through",
        "nsf_fee",
        "deposit_applied",
        "other",
    }
)
REVERSAL_KINDS = frozenset({"operator_void", "nsf_returned"})
SAFE_MASKED_REFERENCE_PATTERN = r"^(?:[A-Za-z][A-Za-z ]{0,59} )?[•*]{2,}(?:[ -]?[0-9]{1,4})?$"
_SAFE_MASKED_REFERENCE = re.compile(SAFE_MASKED_REFERENCE_PATTERN)


def _date(value: str, label: str) -> str:
    if not isinstance(value, str):
        raise FinanceError(f"{label} must be an ISO date.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise FinanceError(f"{label} must be an ISO date.") from error


def _uuid(value: str, label: str) -> str:
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError) as error:
        raise FinanceError(f"{label} must be a UUID.") from error


def _text(value: str | None, label: str, limit: int, *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise FinanceError(f"{label} is required.")
        return None
    if not isinstance(value, str) or not (result := value.strip()) or len(result) > limit:
        raise FinanceError(f"{label} must be between 1 and {limit} characters.")
    return result


@dataclass(frozen=True)
class SynchronizeExpectationsCommand:
    lease_term_id: str
    through_on: str
    schedule_anchor_on: str | None = None
    responsibility_ends_on_override: str | None = None
    override_reason: str | None = None
    override_confirmed: bool = False
    tracking_starts_on: str | None = None
    schedule_review_fingerprint: str | None = None

    def request_payload(self):
        return {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key not in {"tracking_starts_on", "schedule_review_fingerprint"}
        }

    def __post_init__(self):
        object.__setattr__(self, "lease_term_id", _uuid(self.lease_term_id, "Lease term ID"))
        object.__setattr__(self, "through_on", _date(self.through_on, "Through date"))
        if self.tracking_starts_on is not None:
            start = _date(self.tracking_starts_on, "Rent tracking start")
            if start > self.through_on:
                raise FinanceError("Rent tracking start must be on or before Preview through.")
            object.__setattr__(self, "tracking_starts_on", start)
        if self.schedule_anchor_on is not None:
            object.__setattr__(
                self, "schedule_anchor_on", _date(self.schedule_anchor_on, "Schedule anchor")
            )
        if type(self.override_confirmed) is not bool:
            raise FinanceError("Override confirmation must be boolean.")
        if self.responsibility_ends_on_override is None:
            if self.override_reason is not None:
                raise FinanceError("An override reason requires a responsibility boundary.")
        else:
            if not self.override_confirmed:
                raise FinanceError("Explicit override confirmation is required.")
            object.__setattr__(
                self,
                "responsibility_ends_on_override",
                _date(self.responsibility_ends_on_override, "Responsibility boundary"),
            )
            object.__setattr__(
                self,
                "override_reason",
                _text(self.override_reason, "Override reason", 1000, required=True),
            )


@dataclass(frozen=True)
class ReceiptAllocationCommand:
    expectation_id: str
    amount_minor: int

    def __post_init__(self):
        object.__setattr__(self, "expectation_id", _uuid(self.expectation_id, "Expectation ID"))
        if type(self.amount_minor) is not int or self.amount_minor <= 0:
            raise FinanceError("Allocation amount must be a positive integer.")


@dataclass(frozen=True)
class RecordReceiptCommand:
    lease_id: str
    idempotency_key: str
    received_on: str
    amount_minor: int
    currency_code: str
    allocations: tuple[ReceiptAllocationCommand, ...]
    payment_method_kind: str
    payment_method_label: str | None = None
    masked_reference: str | None = None
    other_payment_method_note: str | None = None
    received_by_party_id: str | None = None
    replaces_receipt_id: str | None = None
    notes: str | None = None
    duplicate_confirmed: bool = False
    duplicate_reason: str | None = None
    allow_unapplied_credit: bool = False

    def __post_init__(self):
        object.__setattr__(self, "lease_id", _uuid(self.lease_id, "Lease ID"))
        object.__setattr__(self, "idempotency_key", _uuid(self.idempotency_key, "Idempotency key"))
        object.__setattr__(self, "received_on", _date(self.received_on, "Received date"))
        if self.currency_code != "USD":
            raise FinanceError("FIN-001 supports USD receipts only.")
        if type(self.amount_minor) is not int or self.amount_minor <= 0:
            raise FinanceError("Receipt amount must be a positive integer.")
        if type(self.allow_unapplied_credit) is not bool:
            raise FinanceValidationError("Allow unapplied credit must be boolean.")
        if (
            not isinstance(self.allocations, tuple)
            or (not self.allow_unapplied_credit and not self.allocations)
            or len(self.allocations) > 100
            or any(not isinstance(item, ReceiptAllocationCommand) for item in self.allocations)
        ):
            raise FinanceError("A receipt requires one to 100 valid allocations.")
        if len({item.expectation_id for item in self.allocations}) != len(self.allocations):
            raise FinanceError("A receipt cannot allocate an expectation twice.")
        allocated = sum(item.amount_minor for item in self.allocations)
        if self.allow_unapplied_credit:
            if allocated > self.amount_minor:
                raise FinanceError("Allocations cannot exceed the receipt amount.")
        elif allocated != self.amount_minor:
            raise FinanceError("Allocations must equal the receipt amount.")
        if self.received_by_party_id is not None:
            object.__setattr__(
                self, "received_by_party_id", _uuid(self.received_by_party_id, "Recipient party ID")
            )
        if self.replaces_receipt_id is not None:
            object.__setattr__(
                self,
                "replaces_receipt_id",
                _uuid(self.replaces_receipt_id, "Replacement receipt ID"),
            )
        object.__setattr__(self, "notes", _text(self.notes, "Receipt notes", 4000))
        if (
            not isinstance(self.payment_method_kind, str)
            or self.payment_method_kind not in PAYMENT_METHOD_KINDS
        ):
            raise FinanceValidationError("Payment method kind is invalid.")
        try:
            label = _text(self.payment_method_label, "Payment method label", 100)
        except FinanceError as error:
            raise FinanceValidationError(str(error)) from error
        object.__setattr__(self, "payment_method_label", label)
        object.__setattr__(self, "masked_reference", _masked_reference(self.masked_reference))
        if self.payment_method_kind == "other":
            try:
                note = _text(
                    self.other_payment_method_note, "Other payment method note", 200, required=True
                )
            except FinanceError as error:
                raise FinanceValidationError(str(error)) from error
            object.__setattr__(self, "other_payment_method_note", note)
        elif self.other_payment_method_note is not None:
            raise FinanceValidationError(
                "Other payment method note is allowed only for other payment methods."
            )
        if type(self.duplicate_confirmed) is not bool:
            raise FinanceValidationError("Duplicate confirmation must be boolean.")
        if self.duplicate_confirmed:
            try:
                reason = _text(
                    self.duplicate_reason, "Duplicate confirmation reason", 1000, required=True
                )
            except FinanceError as error:
                raise FinanceValidationError(str(error)) from error
            object.__setattr__(self, "duplicate_reason", reason)
        elif self.duplicate_reason is not None:
            raise FinanceValidationError("Duplicate confirmation reason requires confirmation.")


@dataclass(frozen=True)
class VoidCommand:
    confirmed: bool
    reason: str

    def __post_init__(self):
        if type(self.confirmed) is not bool or not self.confirmed:
            raise FinanceError("Explicit confirmation is required.")
        object.__setattr__(self, "reason", _text(self.reason, "Reason", 1000, required=True))


@dataclass(frozen=True)
class ReturnNsfCommand:
    confirmed: bool
    returned_on: str
    reason: str

    def __post_init__(self):
        if type(self.confirmed) is not bool or not self.confirmed:
            raise FinanceValidationError("Explicit confirmation is required.")
        object.__setattr__(self, "returned_on", _date(self.returned_on, "Returned date"))
        try:
            reason = _text(self.reason, "Reason", 1000, required=True)
        except FinanceError as error:
            raise FinanceValidationError(str(error)) from error
        object.__setattr__(self, "reason", reason)


@dataclass(frozen=True)
class RentAdjustmentCommand:
    adjustment_kind: str
    category: str
    amount_minor: int
    effective_on: str
    reason: str
    notes: str | None = None

    def __post_init__(self):
        if self.adjustment_kind not in ADJUSTMENT_KINDS:
            raise FinanceValidationError("Adjustment kind must be credit or charge.")
        if self.category not in ADJUSTMENT_CATEGORIES:
            raise FinanceValidationError("Adjustment category is invalid.")
        if type(self.amount_minor) is not int or self.amount_minor <= 0:
            raise FinanceValidationError("Adjustment amount must be a positive integer.")
        try:
            effective_on = _date(self.effective_on, "Effective date")
            reason = _text(self.reason, "Reason", 500, required=True)
            notes = _text(self.notes, "Notes", 2000)
        except FinanceError as error:
            raise FinanceValidationError(str(error)) from error
        object.__setattr__(self, "effective_on", effective_on)
        object.__setattr__(self, "reason", reason)
        object.__setattr__(self, "notes", notes)


@dataclass(frozen=True)
class ApplyCreditCommand:
    lease_id: str
    idempotency_key: str
    applied_on: str
    allocations: tuple[ReceiptAllocationCommand, ...]

    def __post_init__(self):
        try:
            object.__setattr__(self, "lease_id", _uuid(self.lease_id, "Lease ID"))
            object.__setattr__(
                self, "idempotency_key", _uuid(self.idempotency_key, "Idempotency key")
            )
            object.__setattr__(self, "applied_on", _date(self.applied_on, "Applied date"))
        except FinanceError as error:
            raise FinanceValidationError(str(error)) from error
        if (
            not isinstance(self.allocations, tuple)
            or not self.allocations
            or len(self.allocations) > 100
            or any(not isinstance(item, ReceiptAllocationCommand) for item in self.allocations)
        ):
            raise FinanceValidationError("Applying credit requires one to 100 valid allocations.")
        if len({item.expectation_id for item in self.allocations}) != len(self.allocations):
            raise FinanceValidationError("Credit application cannot target an expectation twice.")


@dataclass(frozen=True)
class RentExpectationAdjustment:
    id: str
    lease_id: str
    expectation_id: str
    adjustment_kind: str
    category: str
    amount_minor: int
    effective_on: str
    reason: str
    notes: str | None
    voided_at: str | None
    void_reason: str | None
    created_at: str

    def to_dict(self):
        return _camel(asdict(self))


@dataclass(frozen=True)
class TimelinessReviewCommand:
    decision: str
    reason: str
    confirmed: bool

    def __post_init__(self):
        if self.decision not in {"mark_missed", "clear_missed"}:
            raise FinanceError("Timeliness decision is invalid.")
        if type(self.confirmed) is not bool or not self.confirmed:
            raise FinanceError("Explicit confirmation is required.")
        object.__setattr__(self, "reason", _text(self.reason, "Reason", 1000, required=True))


@dataclass(frozen=True)
class RentExpectation:
    id: str
    lease_id: str
    lease_term_id: str
    period_starts_on: str
    period_ends_on: str
    due_on: str
    expected_amount_minor: int
    currency_code: str
    payment_frequency: str
    schedule_anchor_on: str
    is_prorated: bool
    proration_numerator_days: int | None
    proration_denominator_days: int | None
    responsibility_boundary_on: str | None
    responsibility_override_reason: str | None
    voided_at: str | None
    void_reason: str | None
    created_at: str

    proration_method: str = "actual_days"
    occurrence_starts_on: str | None = None
    occurrence_ends_on: str | None = None
    recurring_charges_minor: int = 0
    charge_breakdown_json: str | None = None

    @property
    def is_partial_period(self) -> bool:
        return bool(
            self.is_prorated
            or (
                self.occurrence_starts_on
                and (
                    self.occurrence_starts_on != self.period_starts_on
                    or self.occurrence_ends_on != self.period_ends_on
                )
            )
        )

    def to_dict(self):
        return {**_camel(asdict(self)), "isPartialPeriod": self.is_partial_period}


@dataclass(frozen=True)
class RentReceipt:
    id: str
    lease_id: str
    idempotency_key: str
    received_on: str
    amount_minor: int
    currency_code: str
    payment_method_kind: str
    payment_method_label: str | None
    masked_reference: str | None
    other_payment_method_note: str | None
    received_by_party_id: str | None
    replaces_receipt_id: str | None
    notes: str | None
    voided_at: str | None
    void_reason: str | None
    created_at: str
    payment_batch_id: str | None = None
    reversal_kind: str | None = None
    returned_on: str | None = None

    def to_dict(self):
        data = _camel(asdict(self))
        if self.payment_batch_id is None:
            data.pop("paymentBatchId", None)
        return data


PREPAID_CHECK_STATES = frozenset({"scheduled", "deposited", "returned", "voided", "replaced"})


@dataclass(frozen=True)
class PrepaidCheckCommand:
    expectation_id: str
    payer_party_id: str
    received_on: str
    check_dated_on: str
    masked_reference: str | None
    idempotency_key: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "expectation_id", _uuid(self.expectation_id, "Expectation ID"))
        object.__setattr__(self, "payer_party_id", _uuid(self.payer_party_id, "Payer party ID"))
        object.__setattr__(self, "received_on", _date(self.received_on, "Received date"))
        object.__setattr__(self, "check_dated_on", _date(self.check_dated_on, "Check date"))
        if self.check_dated_on <= self.received_on:
            raise FinanceValidationError("Check date must be after the received date.")
        object.__setattr__(self, "masked_reference", _masked_reference(self.masked_reference))
        object.__setattr__(self, "idempotency_key", _uuid(self.idempotency_key, "Idempotency key"))


@dataclass(frozen=True)
class PrepaidCheckTransitionCommand:
    idempotency_key: str
    confirmed: bool
    reason: str | None = None
    occurred_on: str | None = None
    existing_receipt_id: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "idempotency_key", _uuid(self.idempotency_key, "Idempotency key"))
        if type(self.confirmed) is not bool or not self.confirmed:
            raise FinanceValidationError("Explicit confirmation is required.")
        if self.reason is not None:
            object.__setattr__(self, "reason", _text(self.reason, "Reason", 1000, required=True))
        if self.occurred_on is not None:
            object.__setattr__(self, "occurred_on", _date(self.occurred_on, "Occurred date"))
        if self.existing_receipt_id is not None:
            object.__setattr__(
                self, "existing_receipt_id", _uuid(self.existing_receipt_id, "Receipt ID")
            )


@dataclass(frozen=True)
class PrepaidCheck:
    id: str
    expectation_id: str
    lease_id: str
    payer_party_id: str
    received_on: str
    check_dated_on: str
    amount_minor: int
    currency_code: str
    masked_reference: str | None
    status: str
    receipt_id: str | None
    deposited_on: str | None
    returned_on: str | None
    returned_reason: str | None
    voided_at: str | None
    void_reason: str | None
    replaces_prepaid_check_id: str | None
    replaced_by_prepaid_check_id: str | None
    replacement_reason: str | None
    reminder_task_id: str | None
    created_at: str
    updated_at: str

    def to_dict(self):
        return _camel(asdict(self))


def _camel(values):
    return {
        key.split("_")[0] + "".join(word.title() for word in key.split("_")[1:]): value
        for key, value in values.items()
    }


def _masked_reference(value: str | None) -> str | None:
    try:
        value = _text(value, "Masked reference", 80)
    except FinanceError as error:
        raise FinanceValidationError(str(error)) from error
    if value is None:
        return None
    if not _SAFE_MASKED_REFERENCE.fullmatch(value):
        raise FinanceValidationError(
            "Masked reference must use a safe masked label and reveal at most four final digits."
        )
    return value


def validate_masked_reference(value: str | None) -> str | None:
    """Public validation boundary used by schema/data integrity checks."""
    return _masked_reference(value)
