"""FIN-007 prepaid-check lifecycle and FIN-001 handoff."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, time
from typing import TypedDict, Unpack
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.finance.application.commands import (
    FinanceCommandIdentity,
    FinanceCommandOutcome,
    FinanceScope,
    apply_finance_command,
    validate_command_concurrency,
)
from app.modules.finance.application.ports import FinanceUnitOfWork
from app.modules.finance.application.receipt_handoff import (
    compatible_prepaid_receipt,
    record_receipt_in_transaction,
    validate_prepaid_receipt_match,
    void_receipt_in_transaction,
)
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    PrepaidCheck,
    PrepaidCheckCommand,
    PrepaidCheckTransitionCommand,
    ReceiptAllocationCommand,
    RecordReceiptCommand,
    RentExpectation,
    RentReceipt,
)
from app.platform.date_page_cursor import decode_date_cursor, encode_date_cursor
from app.platform.keyword_inputs import validate_keywords

_REMINDER_TITLES = {
    "link_receipt": "Review prepaid check · receipt available to link",
    "receipt_mismatch": "Review prepaid check · receipt details differ",
    "rent_paid": "Review prepaid check · rent already paid",
    "rent_partially_paid": "Review prepaid check · rent partly paid",
    "payer_inactive": "Review prepaid check · payer no longer eligible",
    "rent_amount_changed": "Review prepaid check · rent amount changed",
    "rent_unavailable": "Review prepaid check · rent period unavailable",
}


@dataclass(frozen=True, slots=True, repr=False)
class _CheckDeposit:
    item: PrepaidCheck
    command: PrepaidCheckTransitionCommand
    deposited_on: str
    existing_receipt: RentReceipt | None


@dataclass(frozen=True, slots=True, repr=False)
class _CheckOperation:
    target_check_id: str
    result_check_id: str
    action: str
    key: str
    fingerprint: str
    correlation: str
    operation_id: str
    committed_at: str


@dataclass(frozen=True, slots=True, repr=False)
class _DepositEligibility:
    allocations: object
    matching_receipt: RentReceipt | None
    net_adjustment: int
    payer_active: bool
    rent_paid: bool


class CheckWrite(TypedDict):
    action: str
    target_id: str
    command: object
    expected_revision: int
    instant: datetime
    extra: object


class CheckFilters(TypedDict, total=False):
    lease_id: str | None
    property_id: str | None
    space_id: str | None
    payer_party_id: str | None
    expectation_id: str | None
    status: str | None
    eligibility: str | None
    include_action_context: bool
    work_queue: bool
    newest_first: bool
    cursor: str | None
    page_size: int


class PrepaidCheckService:
    def __init__(self, unit_of_work: FinanceUnitOfWork, *, now=lambda: datetime.now(UTC)) -> None:
        self.unit_of_work = unit_of_work
        self.now = now

    def create(self, command: PrepaidCheckCommand, *, expected_revision: int) -> dict[str, object]:
        instant = self.now()

        def operation(tx, context):
            self._ensure_unused_operation_key(tx, command.idempotency_key)
            expectation, zone = self._eligible_expectation(
                tx, command, require_open_balance=True, instant=instant
            )
            if any(
                item.expectation_id == expectation.id
                for item in tx.prepaid_checks(lease_id=expectation.lease_id)
            ):
                raise self._conflict(
                    "An expectation with prepaid-check history must use explicit replacement.",
                    "prepaid_check_replacement_required",
                )
            correlation = context.correlation_id
            now = context.committed_at
            item = PrepaidCheck(
                str(uuid4()),
                expectation.id,
                expectation.lease_id,
                command.payer_party_id,
                command.received_on,
                command.check_dated_on,
                expectation.expected_amount_minor,
                "USD",
                command.masked_reference,
                "scheduled",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                now,
                now,
            )
            tx.insert_prepaid_check(item)
            local_due = (
                datetime.combine(date.fromisoformat(item.check_dated_on), time.min, ZoneInfo(zone))
                .astimezone(UTC)
                .isoformat()
            )
            task_id = tx.create_prepaid_check_reminder(
                check_id=item.id,
                due_at_utc=local_due,
                due_timezone=zone,
                correlation_id=correlation,
                committed_at=context.committed_at,
            )
            item = replace(item, reminder_task_id=task_id, updated_at=context.committed_at)
            tx.replace_prepaid_check(item)
            self._record_operation(
                tx,
                _CheckOperation(
                    target_check_id=item.id,
                    result_check_id=item.id,
                    action="create",
                    key=command.idempotency_key,
                    fingerprint=_fingerprint(command.__dict__),
                    correlation=correlation,
                    operation_id=context.operation_id,
                    committed_at=context.committed_at,
                ),
            )
            tx.record_change(
                entity_type="prepaid_check",
                entity_id=item.id,
                action="created",
                before=None,
                after=item.to_dict(),
                reason="prepaid_check_created",
                correlation_id=correlation,
            )
            return self._view(tx, item, instant)

        return self._command_write(
            operation,
            action="create_prepaid_check",
            target_id=command.expectation_id,
            command=command,
            expected_revision=expected_revision,
            instant=instant,
            extra={},
        )

    def _command_write(self, operation, **options: Unpack[CheckWrite]):
        validate_keywords(CheckWrite, options)
        action = options["action"]
        target_id = options["target_id"]
        command = options["command"]
        expected_revision = options["expected_revision"]
        instant = options["instant"]
        extra = options["extra"]
        validate_command_concurrency(expected_revision, command.idempotency_key)

        def write(tx):
            prior = tx.commands.command_operation(command.idempotency_key)
            if prior is not None:
                lease_id = prior["scope_id"]
            elif action == "create_prepaid_check":
                expectation = tx.expectation(command.expectation_id)
                if expectation is None:
                    raise FinanceNotFoundError("Rent expectation was not found.")
                lease_id = expectation.lease_id
            else:
                lease_id = self._require(tx, target_id).lease_id
            identity = FinanceCommandIdentity(
                FinanceScope("rent_ledger", lease_id),
                action,
                target_id,
                expected_revision,
                command.idempotency_key,
                {**asdict(command), **extra},
            )
            return apply_finance_command(
                tx.commands,
                identity,
                lambda context: FinanceCommandOutcome(operation(tx, context), True),
                instant=instant,
            )

        return self.unit_of_work.write(write)

    def get(self, check_id: str) -> dict[str, object]:
        def operation(tx):
            item = tx.prepaid_check(check_id)
            if item is None:
                raise FinanceNotFoundError("Prepaid check was not found.")
            instant = self.now()
            preloaded = self._preload_views(tx, [item])
            actions = self._deposit_actions(tx, [item], preloaded, instant)
            return {
                **self._view(tx, item, instant, preloaded=preloaded),
                **actions[item.id],
                "reminderReviewTitle": _REMINDER_TITLES.get(actions[item.id]["nextDepositAction"]),
            }

        return self.unit_of_work.read(operation)

    def list(self, **options: Unpack[CheckFilters]) -> dict[str, object]:
        validate_keywords(CheckFilters, options)
        lease_id = options.get("lease_id", None)
        property_id = options.get("property_id", None)
        space_id = options.get("space_id", None)
        payer_party_id = options.get("payer_party_id", None)
        expectation_id = options.get("expectation_id", None)
        status = options.get("status", None)
        eligibility = options.get("eligibility", None)
        include_action_context = options.get("include_action_context", False)
        work_queue = options.get("work_queue", False)
        newest_first = options.get("newest_first", False)
        cursor = options.get("cursor", None)
        page_size = options.get("page_size", 100)
        _validate_check_filters(eligibility, page_size, status)
        scope = (
            lease_id,
            property_id,
            space_id,
            payer_party_id,
            expectation_id,
            status,
            eligibility,
        )
        cursor_kind = "prepaid-check-work-" + _fingerprint(scope) if work_queue else "prepaid-check"
        cursor_key = _check_cursor(cursor_kind, newest_first, work_queue, cursor)

        def operation(tx):
            instant = self.now()
            candidates = tx.prepaid_check_page(
                lease_id=lease_id,
                property_id=property_id,
                space_id=space_id,
                payer_party_id=payer_party_id,
                expectation_id=expectation_id,
                status=status,
                eligibility=eligibility,
                work_queue=work_queue,
                as_of=instant,
                cursor=cursor_key,
                newest_first=newest_first,
                limit=page_size + 1,
            )
            page = candidates[:page_size]
            if not page:
                return {"items": [], "nextCursor": None}
            rows = [item for item, _, _ in page]
            preloaded = self._preload_views(tx, rows)
            actions = (
                self._deposit_actions(tx, rows, preloaded, instant)
                if include_action_context
                else {}
            )
            next_cursor = None
            if len(candidates) > page_size:
                last, rank, _ = page[-1]
                next_cursor = encode_date_cursor(
                    cursor_kind, newest_first, last.check_dated_on, last.id
                )
                if work_queue:
                    next_cursor = f"{rank}|{next_cursor}"
            views = []
            for item, _, rental_name in page:
                view = self._view(tx, item, instant, preloaded=preloaded)
                if rental_name is not None:
                    view["rentalName"] = rental_name
                if include_action_context:
                    view["nextDepositAction"] = actions[item.id]["nextDepositAction"]
                views.append(view)
            return {"items": views, "nextCursor": next_cursor}

        return self.unit_of_work.read(operation)

    def deposit(
        self, check_id: str, command: PrepaidCheckTransitionCommand, *, expected_revision: int
    ) -> dict[str, object]:
        instant = self.now()

        def operation(tx, context):
            item = self._require(tx, check_id)
            fingerprint = _fingerprint({"id": check_id, "action": "deposit", **command.__dict__})
            self._ensure_unused_operation_key(tx, command.idempotency_key)
            if item.status != "scheduled":
                raise self._conflict("Only scheduled prepaid checks may be deposited.")
            zone, expectation = self._require_deposit_period(instant, item, tx)
            existing_receipt = (
                compatible_prepaid_receipt(tx, receipt_id=command.existing_receipt_id, check=item)
                if command.existing_receipt_id is not None
                else None
            )
            allocated = tx.allocated_amount(item.expectation_id)
            if existing_receipt is None:
                self._require_matching_balance(tx, expectation, self._today(zone, instant))
            if existing_receipt is None and allocated:
                raise self._conflict("Prepaid-check expectation is no longer open.")
            if existing_receipt is not None and allocated != item.amount_minor:
                raise self._conflict(
                    "Selected receipt does not represent the complete expectation balance."
                )
            deposited_on = command.occurred_on or (
                existing_receipt.received_on
                if existing_receipt is not None
                else self._today(zone, instant).isoformat()
            )
            if date.fromisoformat(deposited_on) > self._today(zone, instant):
                raise FinanceError("Deposit date cannot be in the future.")
            if deposited_on < item.check_dated_on:
                raise FinanceError("Deposit date cannot be before the check date.")
            if existing_receipt is not None and deposited_on != existing_receipt.received_on:
                raise self._conflict(
                    "Deposit date must match the date of the linked receipt. Correct the receipt first if that date is wrong.",
                    "prepaid_check_receipt_mismatch",
                )
            correlation = context.correlation_id
            receipt, _created_receipt = self._select_or_create_receipt(
                tx,
                _CheckDeposit(
                    item=item,
                    command=command,
                    deposited_on=deposited_on,
                    existing_receipt=existing_receipt,
                ),
                correlation,
                instant,
            )
            updated = replace(
                item,
                status="deposited",
                receipt_id=receipt.id,
                deposited_on=deposited_on,
                updated_at=context.committed_at,
            )
            tx.replace_prepaid_check(updated)
            tx.dismiss_prepaid_check_reminder(
                updated.reminder_task_id,
                correlation_id=correlation,
                committed_at=context.committed_at,
            )
            self._record_operation(
                tx,
                _CheckOperation(
                    target_check_id=updated.id,
                    result_check_id=updated.id,
                    action="deposit",
                    key=command.idempotency_key,
                    fingerprint=fingerprint,
                    correlation=correlation,
                    operation_id=context.operation_id,
                    committed_at=context.committed_at,
                ),
            )
            tx.record_change(
                entity_type="prepaid_check",
                entity_id=updated.id,
                action="deposited",
                before=item.to_dict(),
                after=updated.to_dict(),
                reason="prepaid_check_deposited",
                correlation_id=correlation,
            )
            return self._view(tx, updated, instant)

        return self._command_write(
            operation,
            action="deposit_prepaid_check",
            target_id=check_id,
            command=command,
            expected_revision=expected_revision,
            instant=instant,
            extra={},
        )

    def _require_deposit_period(self, instant, item, tx):
        zone = tx.lease_time_zone(item.lease_id)
        if zone is None or self._eligibility(item, zone, instant) != "eligible":
            raise self._conflict("Prepaid check is not eligible for deposit.")
        if not tx.participant_active(
            item.lease_id, item.payer_party_id, self._today(zone, instant).isoformat()
        ):
            raise self._conflict(
                "Prepaid-check payer must still be an active lease participant.",
                "prepaid_check_inactive_payer",
            )
        expectation = tx.expectation(item.expectation_id)
        if (
            expectation is None
            or expectation.voided_at is not None
            or expectation.is_partial_period
        ):
            raise self._conflict("Prepaid-check expectation is no longer eligible.")
        # A supplied compatible receipt necessarily has one allocation.  Validate it
        # before asking whether the expectation is otherwise open.
        return zone, expectation

    def return_check(
        self, check_id: str, command: PrepaidCheckTransitionCommand, *, expected_revision: int
    ) -> dict[str, object]:
        if command.reason is None:
            raise FinanceError("A return reason is required.")

        instant = self.now()

        def operation(tx, context):
            item = self._require(tx, check_id)
            fingerprint = _fingerprint({"id": check_id, "action": "return", **command.__dict__})
            self._ensure_unused_operation_key(tx, command.idempotency_key)
            if item.status != "deposited" or item.receipt_id is None:
                raise self._conflict("Only deposited prepaid checks may be returned.")
            receipt = tx.receipt(item.receipt_id)
            if receipt is None or receipt.voided_at is not None:
                raise self._conflict("The linked receipt cannot be returned.")
            zone = tx.lease_time_zone(item.lease_id)
            if zone is None:
                raise FinanceConflictError("Prepaid-check lease context is unavailable.")
            returned_on = command.occurred_on or self._today(zone, instant).isoformat()
            if date.fromisoformat(returned_on) > self._today(zone, instant):
                raise FinanceError("Return date cannot be in the future.")
            if item.deposited_on is None or returned_on < item.deposited_on:
                raise FinanceError("Return date cannot be before the deposit date.")
            correlation = context.correlation_id
            void_receipt_in_transaction(
                tx,
                receipt,
                now=lambda: instant,
                reason="Prepaid check returned: " + command.reason,
                correlation_id=correlation,
            )
            updated = replace(
                item,
                status="returned",
                returned_on=returned_on,
                returned_reason=command.reason,
                updated_at=context.committed_at,
            )
            tx.replace_prepaid_check(updated)
            self._record_operation(
                tx,
                _CheckOperation(
                    target_check_id=updated.id,
                    result_check_id=updated.id,
                    action="return",
                    key=command.idempotency_key,
                    fingerprint=fingerprint,
                    correlation=correlation,
                    operation_id=context.operation_id,
                    committed_at=context.committed_at,
                ),
            )
            tx.record_change(
                entity_type="prepaid_check",
                entity_id=updated.id,
                action="returned",
                before=item.to_dict(),
                after=updated.to_dict(),
                reason="prepaid_check_returned",
                correlation_id=correlation,
            )
            return self._view(tx, updated, instant)

        return self._command_write(
            operation,
            action="return_prepaid_check",
            target_id=check_id,
            command=command,
            expected_revision=expected_revision,
            instant=instant,
            extra={},
        )

    def void(
        self,
        check_id: str,
        command: PrepaidCheckTransitionCommand,
        *,
        expected_revision: int,
        on_void=None,
        command_context: dict[str, object] | None = None,
    ) -> dict[str, object]:
        if command.reason is None:
            raise FinanceError("A void reason is required.")

        instant = self.now()

        def operation(tx, context):
            item = self._require(tx, check_id)
            fingerprint = _fingerprint({"id": check_id, "action": "void", **command.__dict__})
            self._ensure_unused_operation_key(tx, command.idempotency_key)
            if item.status != "scheduled":
                raise self._conflict("Only scheduled prepaid checks may be voided.")
            correlation = context.correlation_id
            updated = replace(
                item,
                status="voided",
                voided_at=context.committed_at,
                void_reason=command.reason,
                updated_at=context.committed_at,
            )
            tx.replace_prepaid_check(updated)
            tx.dismiss_prepaid_check_reminder(
                updated.reminder_task_id,
                correlation_id=correlation,
                committed_at=context.committed_at,
            )
            self._record_operation(
                tx,
                _CheckOperation(
                    target_check_id=updated.id,
                    result_check_id=updated.id,
                    action="void",
                    key=command.idempotency_key,
                    fingerprint=fingerprint,
                    correlation=correlation,
                    operation_id=context.operation_id,
                    committed_at=context.committed_at,
                ),
            )
            tx.record_change(
                entity_type="prepaid_check",
                entity_id=updated.id,
                action="voided",
                before=item.to_dict(),
                after=updated.to_dict(),
                reason="prepaid_check_voided",
                correlation_id=correlation,
            )
            if on_void is not None:
                on_void(tx, context)
            return self._view(tx, updated, instant)

        return self._command_write(
            operation,
            action="void_prepaid_check",
            target_id=check_id,
            command=command,
            expected_revision=expected_revision,
            instant=instant,
            extra=command_context or {},
        )

    def replace(
        self,
        check_id: str,
        command: PrepaidCheckCommand,
        *,
        expected_revision: int,
        confirmed: bool,
        reason: str | None = None,
    ) -> dict[str, object]:
        if type(confirmed) is not bool or not confirmed:
            raise FinanceError("Explicit confirmation is required.")
        if (
            reason is None
            or not isinstance(reason, str)
            or not (reason := reason.strip())
            or len(reason) > 1000
        ):
            raise FinanceError("A replacement reason between 1 and 1000 characters is required.")

        instant = self.now()

        def operation(tx, context):
            previous = self._require(tx, check_id)
            fingerprint = _fingerprint(
                {"id": check_id, "action": "replace", "reason": reason, **command.__dict__}
            )
            self._ensure_unused_operation_key(tx, command.idempotency_key)
            if (
                previous.status not in {"returned", "voided"}
                or previous.replaced_by_prepaid_check_id is not None
            ):
                raise self._conflict("Only un-replaced returned or voided checks may be replaced.")
            if (
                command.expectation_id != previous.expectation_id
                or command.payer_party_id != previous.payer_party_id
            ):
                raise self._conflict("Replacement must retain the original expectation and payer.")
            expectation, zone = self._eligible_expectation(
                tx, command, require_open_balance=True, instant=instant
            )
            if expectation.id != previous.expectation_id or zone is None:
                raise self._conflict("Replacement expectation is no longer eligible.")
            correlation = context.correlation_id
            now = context.committed_at
            replacement = PrepaidCheck(
                str(uuid4()),
                previous.expectation_id,
                previous.lease_id,
                previous.payer_party_id,
                command.received_on,
                command.check_dated_on,
                previous.amount_minor,
                "USD",
                command.masked_reference,
                "scheduled",
                None,
                None,
                None,
                None,
                None,
                None,
                previous.id,
                None,
                None,
                None,
                now,
                now,
            )
            tx.insert_prepaid_check(replacement)
            due = (
                datetime.combine(
                    date.fromisoformat(replacement.check_dated_on), time.min, ZoneInfo(zone)
                )
                .astimezone(UTC)
                .isoformat()
            )
            replacement = replace(
                replacement,
                reminder_task_id=tx.create_prepaid_check_reminder(
                    check_id=replacement.id,
                    due_at_utc=due,
                    due_timezone=zone,
                    correlation_id=correlation,
                    committed_at=context.committed_at,
                ),
            )
            tx.replace_prepaid_check(replacement)
            previous_updated = replace(
                previous,
                status="replaced",
                replaced_by_prepaid_check_id=replacement.id,
                replacement_reason=reason,
                updated_at=context.committed_at,
            )
            tx.replace_prepaid_check(previous_updated)
            self._record_operation(
                tx,
                _CheckOperation(
                    target_check_id=previous.id,
                    result_check_id=replacement.id,
                    action="replace",
                    key=command.idempotency_key,
                    fingerprint=fingerprint,
                    correlation=correlation,
                    operation_id=context.operation_id,
                    committed_at=context.committed_at,
                ),
            )
            tx.record_change(
                entity_type="prepaid_check",
                entity_id=previous_updated.id,
                action="replaced",
                before=previous.to_dict(),
                after=previous_updated.to_dict(),
                reason="prepaid_check_replaced",
                correlation_id=correlation,
            )
            tx.record_change(
                entity_type="prepaid_check",
                entity_id=replacement.id,
                action="created",
                before=None,
                after=replacement.to_dict(),
                reason="prepaid_check_replacement_created",
                correlation_id=correlation,
            )
            return self._view(tx, replacement, instant)

        return self._command_write(
            operation,
            action="replace_prepaid_check",
            target_id=check_id,
            command=command,
            expected_revision=expected_revision,
            instant=instant,
            extra={"confirmed": confirmed, "reason": reason},
        )

    def _select_or_create_receipt(
        self, tx, check_deposit: _CheckDeposit, correlation_id: str, instant: datetime
    ) -> tuple[RentReceipt, bool]:
        if check_deposit.existing_receipt is not None:
            return check_deposit.existing_receipt, False
        internal = RecordReceiptCommand(
            lease_id=check_deposit.item.lease_id,
            idempotency_key=check_deposit.command.idempotency_key,
            received_on=check_deposit.deposited_on,
            amount_minor=check_deposit.item.amount_minor,
            currency_code="USD",
            allocations=(
                ReceiptAllocationCommand(
                    check_deposit.item.expectation_id, check_deposit.item.amount_minor
                ),
            ),
            payment_method_kind="check",
            masked_reference=check_deposit.item.masked_reference,
        )
        receipt = record_receipt_in_transaction(
            tx,
            internal,
            now=lambda: instant,
            correlation_id=correlation_id,
            audit_reason="prepaid_check_deposited",
            allow_scheduled_prepaid_check=True,
            duplicate_conflict=lambda duplicates: self._conflict(
                "A likely duplicate receipt exists; select a compatible receipt explicitly.",
                "prepaid_check_likely_duplicate",
                candidateReceiptIds=[candidate.id for candidate in duplicates[:20]],
            ),
        )
        return receipt, True

    def _eligible_expectation(
        self, tx, command: PrepaidCheckCommand, *, require_open_balance: bool, instant: datetime
    ) -> tuple[RentExpectation, str]:
        expectation = tx.expectation(command.expectation_id)
        if expectation is None:
            raise FinanceNotFoundError("Rent expectation was not found.")
        if (
            expectation.voided_at is not None
            or expectation.currency_code != "USD"
            or expectation.is_partial_period
        ):
            raise self._conflict(
                "A prepaid check requires a current complete USD expectation.",
                "prepaid_check_ineligible_expectation",
            )
        zone = tx.lease_time_zone(expectation.lease_id)
        if zone is None:
            raise self._conflict("Prepaid-check lease context is unavailable.")
        if not tx.participant_active(
            expectation.lease_id, command.payer_party_id, self._today(zone, instant).isoformat()
        ):
            raise self._conflict(
                "Prepaid-check payer must be an active lease participant.",
                "prepaid_check_inactive_payer",
            )
        if date.fromisoformat(command.received_on) > self._today(zone, instant):
            raise FinanceError("Received date cannot be in the future.")
        if require_open_balance and tx.allocated_amount(expectation.id):
            raise self._conflict(
                "A prepaid check requires a fully open expectation.",
                "prepaid_check_expectation_not_open",
            )
        self._require_matching_balance(tx, expectation, self._today(zone, instant))
        return expectation, zone

    def _require_matching_balance(self, tx, expectation, today):
        credit, charge = tx.active_adjustment_totals(expectation.id, through_on=today.isoformat())
        if credit != charge:
            raise self._conflict(
                "The prepaid check must match the full rent amount after credits and charges.",
                "prepaid_check_ineligible_expectation",
            )

    @staticmethod
    def _conflict(
        message: str, code: str = "prepaid_check_lifecycle_conflict", **details: object
    ) -> FinanceConflictError:
        return FinanceConflictError(message, code=code, details=details)

    def _require(self, tx, check_id: str) -> PrepaidCheck:
        item = tx.prepaid_check(check_id)
        if item is None:
            raise FinanceNotFoundError("Prepaid check was not found.")
        return item

    def _ensure_unused_operation_key(self, tx, key: str) -> None:
        if tx.prepaid_check_by_operation_key(key) is not None:
            raise self._conflict(
                "Prepaid-check key has no corresponding command result.",
                "prepaid_check_idempotency_conflict",
            )

    def _record_operation(self, tx, check_operation: _CheckOperation) -> None:
        tx.insert_prepaid_check_operation(
            {
                "id": check_operation.operation_id,
                "target_prepaid_check_id": check_operation.target_check_id,
                "result_prepaid_check_id": check_operation.result_check_id,
                "action": check_operation.action,
                "idempotency_key": check_operation.key,
                "request_fingerprint": check_operation.fingerprint,
                "correlation_id": check_operation.correlation,
                "created_at": check_operation.committed_at,
            }
        )

    @staticmethod
    def _preload_deposit_context(tx, rows: list[PrepaidCheck]) -> dict[str, object]:
        expectations = tx.expectations_by_ids({item.expectation_id for item in rows})
        pairs = {(exp.lease_id, exp.lease_term_id) for exp in expectations.values()}
        snapshots = tx.historical_term_snapshots(pairs) if pairs else {}
        return {"expectations": expectations, "snapshots": snapshots}

    @classmethod
    def reminder_review_titles(cls, tx, rows: list[PrepaidCheck], instant) -> dict[str, str]:
        if not rows:
            return {}
        actions = cls._deposit_actions(tx, rows, cls._preload_deposit_context(tx, rows), instant)
        return {
            item.reminder_task_id: _REMINDER_TITLES[action]
            for item in rows
            if item.reminder_task_id
            and (action := actions[item.id]["nextDepositAction"]) in _REMINDER_TITLES
        }

    @classmethod
    def _preload_views(cls, tx, rows: list[PrepaidCheck]) -> dict[str, object]:
        receipts = tx.receipts_by_ids(
            {item.receipt_id for item in rows if item.receipt_id is not None}
        )
        reminders = tx.prepaid_check_reminder_statuses(
            {item.reminder_task_id for item in rows if item.reminder_task_id is not None}
        )
        return {
            **cls._preload_deposit_context(tx, rows),
            "receipts": receipts,
            "reminders": reminders,
        }

    @staticmethod
    def _deposit_actions(tx, rows, preloaded, instant):
        actions = {
            item.id: {
                "canDeposit": False,
                "linkableReceipt": None,
                "receiptToReview": None,
                "rentPaid": False,
                "nextDepositAction": None,
            }
            for item in rows
        }
        scheduled = [item for item in rows if item.status == "scheduled"]
        if not scheduled:
            return actions
        projection = tx.expectation_projection([item.expectation_id for item in scheduled])
        active_allocations = {
            expectation_id: [
                row for row in data["summaries"] if row["receiptLifecycleStatus"] == "active"
            ]
            for expectation_id, data in projection.items()
        }
        candidate_ids = {
            allocations[0]["receiptId"]
            for allocations in active_allocations.values()
            if len(allocations) == 1
        }
        receipts = tx.receipts_by_ids(candidate_ids)
        receipt_allocations = tx.receipt_projection(candidate_ids)
        linked_ids = tx.prepaid_check_linked_receipt_ids(candidate_ids)
        periods = tx.participant_periods(
            {(item.lease_id, item.payer_party_id) for item in scheduled}
        )
        for item in scheduled:
            action = actions[item.id]
            expectation = preloaded["expectations"].get(item.expectation_id)
            context = (
                preloaded["snapshots"].get((item.lease_id, expectation.lease_term_id))
                if expectation is not None
                else None
            )
            if (
                expectation is None
                or context is None
                or expectation.voided_at
                or expectation.is_partial_period
            ):
                action["nextDepositAction"] = "rent_unavailable"
                continue
            allocations = active_allocations[item.expectation_id]
            local_date = instant.astimezone(ZoneInfo(context.time_zone)).date().isoformat()
            net_adjustment = sum(
                adjustment.amount_minor
                if adjustment.adjustment_kind == "charge"
                else -adjustment.amount_minor
                for adjustment in projection[expectation.id]["adjustments"]
                if not adjustment.voided_at and adjustment.effective_on <= local_date
            )
            rent_paid = sum(row["amountMinor"] for row in allocations) >= max(
                0, expectation.expected_amount_minor + net_adjustment
            )
            action["rentPaid"] = rent_paid
            matching_receipt = None
            if len(allocations) == 1:
                receipt_id = allocations[0]["receiptId"]
                try:
                    matching_receipt = validate_prepaid_receipt_match(
                        receipts.get(receipt_id),
                        allocations=[
                            {
                                "expectation_id": row["expectationId"],
                                "amount_minor": row["amountMinor"],
                            }
                            for row in receipt_allocations.get(receipt_id, [])
                        ],
                        already_linked=receipt_id in linked_ids,
                        check=item,
                    )
                except FinanceConflictError as error:
                    if error.code == "prepaid_check_receipt_mismatch":
                        action["receiptToReview"] = {
                            **_receipt_summary(receipts[receipt_id]),
                            "reason": str(error),
                        }
            if matching_receipt:
                action["linkableReceipt"] = _receipt_summary(matching_receipt)
            payer_active = any(
                starts_on <= local_date and (ends_on is None or local_date < ends_on)
                for starts_on, ends_on in periods.get((item.lease_id, item.payer_party_id), [])
            )
            _set_deposit_action(
                action,
                _DepositEligibility(
                    allocations=allocations,
                    matching_receipt=matching_receipt,
                    net_adjustment=net_adjustment,
                    payer_active=payer_active,
                    rent_paid=rent_paid,
                ),
                item,
                local_date,
            )
        return actions

    def _view(
        self, tx, item: PrepaidCheck, instant=None, *, preloaded: dict[str, object] | None = None
    ) -> dict[str, object]:
        if preloaded is not None:
            expectation = preloaded["expectations"].get(item.expectation_id)
            context = (
                None
                if expectation is None
                else preloaded["snapshots"].get((expectation.lease_id, expectation.lease_term_id))
            )
            zone = None if context is None else context.time_zone
            receipt = preloaded["receipts"].get(item.receipt_id) if item.receipt_id else None
            reminder_status = (
                None
                if item.reminder_task_id is None
                else preloaded["reminders"].get(item.reminder_task_id)
            )
        else:
            expectation = tx.expectation(item.expectation_id)
            zone = tx.lease_time_zone(item.lease_id)
            context = (
                None
                if expectation is None
                else tx.historical_term_snapshot(expectation.lease_id, expectation.lease_term_id)
            )
            receipt = tx.receipt(item.receipt_id) if item.receipt_id else None
            reminder_status = tx.prepaid_check_reminder_status(item.reminder_task_id)
        if expectation is None or zone is None or context is None:
            raise FinanceConflictError("Prepaid-check context is unavailable.")
        return {
            **item.to_dict(),
            "propertyId": context.property_id,
            "spaceId": context.space_id,
            "depositEligibility": self._eligibility(item, zone, instant),
            "reminderStatus": reminder_status,
            "expectation": {
                "id": expectation.id,
                "periodStartsOn": expectation.period_starts_on,
                "periodEndsOn": expectation.period_ends_on,
                "dueOn": expectation.due_on,
                "amountMinor": expectation.expected_amount_minor,
            },
            "receipt": None if receipt is None else _receipt_summary(receipt),
        }

    def _eligibility(self, item: PrepaidCheck, zone: str, instant=None) -> str:
        if item.status != "scheduled":
            return "not_applicable"
        return (
            "eligible"
            if date.fromisoformat(item.check_dated_on) <= self._today(zone, instant)
            else "not_yet_eligible"
        )

    def _today(self, zone: str, instant=None) -> date:
        return (instant or self.now()).astimezone(ZoneInfo(zone)).date()


def _receipt_summary(receipt: RentReceipt) -> dict[str, object]:
    return {
        "id": receipt.id,
        "receivedOn": receipt.received_on,
        "voidedAt": receipt.voided_at,
        "maskedReference": receipt.masked_reference,
    }


def _fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def _validate_check_filters(eligibility, page_size, status):
    if status is not None and status not in {
        "scheduled",
        "deposited",
        "returned",
        "voided",
        "replaced",
    }:
        raise FinanceError("Prepaid-check status is invalid.")
    if eligibility is not None and eligibility not in {
        "not_yet_eligible",
        "eligible",
        "not_applicable",
    }:
        raise FinanceError("Prepaid-check eligibility is invalid.")
    if type(page_size) is not int or not 1 <= page_size <= 500:
        raise FinanceError("Page size must be between 1 and 500.")


def _check_cursor(cursor_kind, newest_first, work_queue, cursor):
    cursor_key = None
    if cursor is not None:
        try:
            rank = 0
            if work_queue:
                rank_text, _, cursor = cursor.partition("|")
                if rank_text not in {"0", "1", "2"}:
                    raise ValueError(
                        "The cursor is invalid for this queue. Start at the first page."
                    )
                rank = int(rank_text)
            cursor_key = (rank, *decode_date_cursor(cursor, cursor_kind, newest_first))
        except ValueError as error:
            raise FinanceError(str(error)) from error
    return cursor_key


def _set_deposit_action(action, deposit_eligibility: _DepositEligibility, item, local_date):
    if action["receiptToReview"]:
        action["nextDepositAction"] = "receipt_mismatch"
    elif deposit_eligibility.allocations and not deposit_eligibility.matching_receipt:
        action["nextDepositAction"] = (
            "rent_paid" if deposit_eligibility.rent_paid else "rent_partially_paid"
        )
    elif deposit_eligibility.net_adjustment and not deposit_eligibility.matching_receipt:
        action["nextDepositAction"] = "rent_amount_changed"
    elif not deposit_eligibility.payer_active:
        action["nextDepositAction"] = "payer_inactive"
    elif item.check_dated_on > local_date:
        action["nextDepositAction"] = "upcoming"
    else:
        action["nextDepositAction"] = (
            "link_receipt" if deposit_eligibility.matching_receipt else "deposit"
        )
        action["canDeposit"] = True
