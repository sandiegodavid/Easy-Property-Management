"""FIN-001 transaction boundaries."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, TypedDict, TypeVar, Unpack

from app.modules.finance.application.commands import FinanceCommandTransaction
from app.modules.finance.domain.models import (
    PrepaidCheck,
    RentExpectation,
    RentExpectationAdjustment,
    RentReceipt,
)

Result = TypeVar("Result")


class _RequiredReceiptWrite(TypedDict):
    expected_revision: int
    now: Callable[[], Any]
    correlation_id: str
    audit_reason: str


class ReceiptWrite(_RequiredReceiptWrite, total=False):
    duplicate_conflict: Callable[[list[RentReceipt]], Exception] | None


class _RequiredExpectationPage(TypedDict):
    lease_id: str | None
    due_from: str | None
    due_to: str | None
    include_voided: bool
    voided_only: bool
    cursor: tuple[str, str] | None
    limit: int


class ExpectationPage(_RequiredExpectationPage, total=False):
    property_id: str | None
    space_id: str | None
    open_as_of: str | None
    newest_first: bool


class _RequiredReceiptPage(TypedDict):
    lease_id: str | None
    received_from: str | None
    received_to: str | None
    received_by_party_id: str | None
    voided: bool | None
    cursor: tuple[str, str] | None
    limit: int


class ReceiptPage(_RequiredReceiptPage, total=False):
    property_id: str | None
    amount_minor: int | None
    newest_first: bool


class _RequiredChainPage(TypedDict):
    receipt_id: str
    lease_id: str | None
    received_from: str | None
    received_to: str | None
    received_by_party_id: str | None
    voided: bool | None
    cursor: tuple[str, str] | None
    limit: int


class ChainPage(_RequiredChainPage, total=False):
    property_id: str | None
    amount_minor: int | None
    newest_first: bool


class _RequiredCheckPage(TypedDict):
    lease_id: str | None
    property_id: str | None
    space_id: str | None
    payer_party_id: str | None
    expectation_id: str | None
    status: str | None
    eligibility: str | None
    work_queue: bool
    as_of: datetime
    cursor: tuple[int, str, str] | None
    limit: int


class CheckPage(_RequiredCheckPage, total=False):
    newest_first: bool


@dataclass(frozen=True)
class LeaseTermRecurringChargeSnapshot:
    id: str
    charge_kind: str
    label: str
    amount_minor: int
    prorate: bool
    sort_order: int = 0


@dataclass(frozen=True)
class LeaseTermFinanceSnapshot:
    id: str
    lease_id: str
    lease_status: str
    property_id: str
    space_id: str
    time_zone: str
    effective_on: str
    ends_on: str | None
    base_rent_minor: int
    currency_code: str
    payment_frequency: str
    payment_due_day: int | None
    actual_move_out_on: str | None
    responsibility_ends_on: str | None
    property_name: str | None = None
    rental_name: str | None = None
    rental_kind: str | None = None
    proration_method: str = "actual_days"
    occupancy_starts_on: str | None = None
    recurring_charges: tuple[LeaseTermRecurringChargeSnapshot, ...] = ()


class PartyFinanceOperations(Protocol):
    def exists(self, connection: Any, party_id: str) -> bool: ...


class ExpenseContextReader(Protocol):
    """Minimal FIN-002 facts that another aggregate may read transactionally."""

    def expense_context(self, connection: Any, expense_id: str) -> dict[str, object] | None: ...
    def expense_contexts(
        self, connection: Any, expense_ids: list[str]
    ) -> dict[str, dict[str, object]]: ...


class ReceiptTransactionOperations(Protocol):
    """Neutral FIN-001 operations on a caller-owned transaction."""

    def transaction(self, connection: Any): ...
    def command_transaction(self, connection: Any) -> FinanceCommandTransaction: ...
    def record_receipt(
        self, connection: Any, command: Any, **options: Unpack[ReceiptWrite]
    ) -> "RecordedReceipt": ...
    def receipt_contexts(
        self, connection: Any, receipt_ids: list[str]
    ) -> dict[str, RentReceipt]: ...
    def receipt_lifecycle_predicate(self, lifecycle: str, receipt_id: Any) -> Any: ...
    def replacement_receipt(self, connection: Any, receipt_id: str) -> RentReceipt | None: ...


@dataclass(frozen=True)
class RecordedReceipt:
    """Result of a caller-owned FIN-001 record attempt.

    `created` lets a composing workflow preserve an explicit "create" choice
    instead of accidentally adopting a FIN idempotency retry.
    """

    receipt: RentReceipt
    created: bool


class FinanceTransaction(Protocol):
    def money_property_contexts(
        self, property_ids: set[str], lease_ids: set[str]
    ) -> tuple[dict[str, str], dict[str, str]]: ...

    commands: FinanceCommandTransaction

    def lease_term_snapshot(
        self, lease_id: str, term_id: str
    ) -> LeaseTermFinanceSnapshot | None: ...
    def historical_term_snapshot(
        self, lease_id: str, term_id: str
    ) -> LeaseTermFinanceSnapshot | None: ...
    def historical_term_snapshots(
        self, pairs: list[tuple[str, str]]
    ) -> dict[tuple[str, str], LeaseTermFinanceSnapshot]: ...
    def party_exists(self, party_id: str) -> bool: ...
    def lease_time_zone(self, lease_id: str) -> str | None: ...
    def participant_active(self, lease_id: str, party_id: str, on: str) -> bool: ...
    def participant_periods(
        self, pairs: set[tuple[str, str]]
    ) -> dict[tuple[str, str], list[tuple[str, str | None]]]: ...
    def expectation(self, expectation_id: str) -> RentExpectation | None: ...
    def lease_exit_facts(
        self, lease_id: str, term_boundaries: dict[str, str | None]
    ) -> dict[str, Any]: ...
    def rent_coverage_extensions(self, term_id: str) -> list[dict]: ...
    def insert_rent_coverage_extension(self, item: dict) -> None: ...

    def expectations_for_term(self, term_id: str) -> list[RentExpectation]: ...
    def expectations(self, **filters: Any) -> list[RentExpectation]: ...
    def properties_with_rent(self, *, after_id: str | None, limit: int): ...
    def rent_receipt_by_batch(self, batch_id: str) -> RentReceipt | None: ...
    def expectation_page(self, **options: Unpack[ExpectationPage]) -> list[RentExpectation]: ...
    def receipt(self, receipt_id: str) -> RentReceipt | None: ...
    def receipt_relationships(self, receipt: RentReceipt) -> dict[str, object]: ...
    def latest_non_voided_receipt(self, lease_id: str) -> RentReceipt | None: ...
    def likely_duplicate_receipts(
        self,
        *,
        lease_id: str,
        received_on: str,
        amount_minor: int,
        received_by_party_id: str | None,
        limit: int = 20,
    ) -> list[RentReceipt]: ...
    def receipt_page(self, **options: Unpack[ReceiptPage]) -> list[RentReceipt]: ...
    def receipt_chain_page(self, **options: Unpack[ChainPage]) -> list[RentReceipt]: ...
    def receipt_by_key(self, key: str) -> RentReceipt | None: ...
    def receipt_allocations(self, receipt_id: str) -> list[dict[str, Any]]: ...
    def receipt_projection(self, receipt_ids: list[str]) -> dict[str, list[dict[str, Any]]]: ...
    def receipt_period_outcomes(
        self, receipt_id: str, *, through_on: str
    ) -> list[dict[str, Any]]: ...
    def expectation_projection(self, expectation_ids: list[str]) -> dict[str, dict[str, Any]]: ...
    def schedule_blocker_record_facts(
        self, expectation_ids: list[str]
    ) -> dict[str, dict[str, Any]]: ...
    def allocated_amount(self, expectation_id: str) -> int: ...
    def receipt_activity_after(self, expectation_id: str, occurred_at: str) -> bool: ...
    def replacement_exists(self, receipt_id: str) -> bool: ...
    def reviews(self, expectation_id: str) -> list[dict[str, Any]]: ...
    def insert_expectation(self, item: RentExpectation) -> None: ...
    def replace_expectation(self, item: RentExpectation) -> None: ...
    def insert_receipt(self, item: RentReceipt) -> None: ...
    def replace_receipt(self, item: RentReceipt) -> None: ...
    def insert_allocation(self, item: dict[str, Any]) -> None: ...
    def insert_review(self, item: dict[str, Any]) -> None: ...
    def adjustment(self, adjustment_id: str) -> RentExpectationAdjustment | None: ...
    def insert_adjustment(self, item: RentExpectationAdjustment) -> None: ...
    def replace_adjustment(self, item: RentExpectationAdjustment) -> None: ...
    def active_adjustment_totals(
        self, expectation_id: str, *, through_on: str
    ) -> tuple[int, int]: ...
    def expectation_has_active_adjustments(self, expectation_id: str) -> bool: ...
    def unapplied_credit_receipts(self, lease_id: str) -> list[tuple[RentReceipt, int]]: ...
    def lease_unapplied_credit_minor(self, lease_id: str) -> int: ...
    def lease_schedule_terms(self, lease_id: str) -> list[LeaseTermFinanceSnapshot]: ...
    def rent_tracking_start(self, lease_id: str) -> str | None: ...
    def prepaid_check(self, check_id: str) -> PrepaidCheck | None: ...
    def prepaid_checks(
        self, *, lease_id: str | None = None, status: str | None = None
    ) -> list[PrepaidCheck]: ...
    def prepaid_check_page(
        self, **options: Unpack[CheckPage]
    ) -> list[tuple[PrepaidCheck, int, str | None]]: ...
    def prepaid_check_by_operation_key(self, key: str) -> dict[str, Any] | None: ...
    def prepaid_check_by_receipt(self, receipt_id: str) -> PrepaidCheck | None: ...
    def prepaid_check_linked_receipt_ids(self, receipt_ids: set[str]) -> set[str]: ...
    def insert_prepaid_check(self, item: PrepaidCheck) -> None: ...
    def replace_prepaid_check(self, item: PrepaidCheck) -> None: ...
    def insert_prepaid_check_operation(self, item: dict[str, Any]) -> None: ...
    def create_prepaid_check_reminder(
        self,
        *,
        check_id: str,
        due_at_utc: str,
        due_timezone: str,
        correlation_id: str,
        committed_at: str,
    ) -> str: ...
    def dismiss_prepaid_check_reminder(
        self, task_id: str | None, *, correlation_id: str, committed_at: str
    ) -> None: ...
    def prepaid_check_reminder_status(self, task_id: str | None) -> str | None: ...
    def record_change(self, **change: Any) -> None: ...


class FinanceUnitOfWork(Protocol):
    def write(self, operation: Callable[[FinanceTransaction], Result]) -> Result: ...
    def read(self, operation: Callable[[FinanceTransaction], Result]) -> Result: ...
