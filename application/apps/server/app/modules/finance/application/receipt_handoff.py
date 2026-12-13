"""Transaction-scoped FIN-001 receipt operations shared by finance workflows."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TypedDict, Unpack
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    PrepaidCheck,
    RecordReceiptCommand,
    RentReceipt,
)
from app.platform.keyword_inputs import validate_keywords

DUPLICATE_CANDIDATE_LIMIT = 20


class _RequiredReceiptHandoff(TypedDict):
    now: Callable[[], datetime]
    correlation_id: str
    audit_reason: str


class ReceiptHandoff(_RequiredReceiptHandoff, total=False):
    duplicate_conflict: Callable[[list[RentReceipt]], FinanceConflictError] | None
    payment_batch_id: str | None
    skip_duplicate_check: bool
    allow_scheduled_prepaid_check: bool


class _RequiredReceiptVoid(TypedDict):
    now: Callable[[], datetime]
    reason: str
    correlation_id: str


class ReceiptVoid(_RequiredReceiptVoid, total=False):
    reversal_kind: str
    returned_on: str | None


def record_receipt_in_transaction(
    tx, command: RecordReceiptCommand, **options: Unpack[ReceiptHandoff]
) -> RentReceipt:
    """Apply the FIN-001 receipt policy without opening a second transaction."""
    validate_keywords(ReceiptHandoff, options)
    now = options["now"]
    correlation_id = options["correlation_id"]
    audit_reason = options["audit_reason"]
    duplicate_conflict = options.get("duplicate_conflict", None)
    payment_batch_id = options.get("payment_batch_id", None)
    skip_duplicate_check = options.get("skip_duplicate_check", False)
    allow_scheduled_prepaid_check = options.get("allow_scheduled_prepaid_check", False)
    if command.received_by_party_id and not tx.party_exists(command.received_by_party_id):
        raise FinanceNotFoundError("Recipient party was not found.")
    duplicates = _receipt_duplicates(command, duplicate_conflict, skip_duplicate_check, tx)
    zone = tx.lease_time_zone(command.lease_id)
    if zone is None:
        raise FinanceConflictError("Receipt lease property is unavailable.")
    today = now().astimezone(ZoneInfo(zone)).date().isoformat()
    if command.received_on > today:
        raise FinanceError("Received date cannot be in the future.")

    _validate_rent_allocations(allow_scheduled_prepaid_check, command, today, tx)
    if command.replaces_receipt_id:
        replaced = tx.receipt(command.replaces_receipt_id)
        if not replaced:
            raise FinanceNotFoundError("Replaced receipt was not found.")
        if (
            not replaced.voided_at
            or replaced.lease_id != command.lease_id
            or replaced.currency_code != "USD"
        ):
            raise FinanceConflictError(
                "Replacement must target a voided receipt on the same lease."
            )
        if tx.replacement_exists(replaced.id):
            raise FinanceConflictError("A replacement receipt already exists.")

    created_at = now().astimezone(UTC).isoformat()
    receipt = RentReceipt(
        id=str(uuid4()),
        lease_id=command.lease_id,
        idempotency_key=command.idempotency_key,
        received_on=command.received_on,
        amount_minor=command.amount_minor,
        currency_code="USD",
        payment_method_kind=command.payment_method_kind,
        payment_method_label=command.payment_method_label,
        masked_reference=command.masked_reference,
        other_payment_method_note=command.other_payment_method_note,
        received_by_party_id=command.received_by_party_id,
        replaces_receipt_id=command.replaces_receipt_id,
        notes=command.notes,
        voided_at=None,
        void_reason=None,
        created_at=created_at,
        payment_batch_id=payment_batch_id,
    )
    tx.insert_receipt(receipt)
    audit_snapshot = receipt.to_dict()
    if duplicates:
        audit_snapshot = {
            **audit_snapshot,
            "duplicateConfirmed": True,
            "duplicateReason": command.duplicate_reason,
            "duplicateCandidateReceiptIds": [item.id for item in duplicates],
        }
    tx.record_change(
        entity_type="rent_receipt",
        entity_id=receipt.id,
        action="recorded",
        before=None,
        after=audit_snapshot,
        reason=audit_reason,
        correlation_id=correlation_id,
    )
    for allocation in command.allocations:
        row = {
            "id": str(uuid4()),
            "receipt_id": receipt.id,
            "expectation_id": allocation.expectation_id,
            "amount_minor": allocation.amount_minor,
            "applied_on": command.received_on,
            "created_at": created_at,
        }
        tx.insert_allocation(row)
        tx.record_change(
            entity_type="rent_receipt_allocation",
            entity_id=row["id"],
            action="created",
            before=None,
            after={
                "id": row["id"],
                "receiptId": receipt.id,
                "expectationId": allocation.expectation_id,
                "amountMinor": allocation.amount_minor,
                "appliedOn": command.received_on,
                "createdAt": created_at,
            },
            reason=audit_reason,
            correlation_id=correlation_id,
        )
    return receipt


def void_receipt_in_transaction(
    tx, receipt: RentReceipt, **options: Unpack[ReceiptVoid]
) -> RentReceipt:
    validate_keywords(ReceiptVoid, options)
    now = options["now"]
    reason = options["reason"]
    correlation_id = options["correlation_id"]
    reversal_kind = options.get("reversal_kind", "operator_void")
    returned_on = options.get("returned_on", None)
    if receipt.voided_at is not None:
        raise FinanceConflictError("Receipt is already voided.")
    updated = RentReceipt(
        **{
            **receipt.__dict__,
            "voided_at": now().astimezone(UTC).isoformat(),
            "void_reason": reason,
            "reversal_kind": reversal_kind,
            "returned_on": returned_on,
        }
    )
    tx.replace_receipt(updated)
    tx.record_change(
        entity_type="rent_receipt",
        entity_id=updated.id,
        action="returned_nsf" if reversal_kind == "nsf_returned" else "voided",
        before=receipt.to_dict(),
        after=updated.to_dict(),
        reason=None,
        correlation_id=correlation_id,
    )
    return updated


def compatible_prepaid_receipt(tx, *, receipt_id: str, check: PrepaidCheck) -> RentReceipt:
    receipt = tx.receipt(receipt_id)
    return validate_prepaid_receipt_match(
        receipt,
        allocations=tx.receipt_allocations(receipt_id) if receipt is not None else [],
        already_linked=tx.prepaid_check_by_receipt(receipt_id) is not None,
        check=check,
    )


def validate_prepaid_receipt_match(
    receipt, *, allocations, already_linked, check: PrepaidCheck
) -> RentReceipt:
    if (
        receipt is None
        or receipt.voided_at is not None
        or receipt.lease_id != check.lease_id
        or receipt.amount_minor != check.amount_minor
        or receipt.currency_code != "USD"
        or receipt.payment_method_kind != "check"
        or already_linked
    ):
        raise FinanceConflictError(
            "Selected receipt is not compatible with this prepaid check.",
            code="prepaid_check_lifecycle_conflict",
        )
    if (
        len(allocations) != 1
        or allocations[0]["expectation_id"] != check.expectation_id
        or allocations[0]["amount_minor"] != check.amount_minor
    ):
        raise FinanceConflictError(
            "Selected receipt must fully allocate this expectation exactly once.",
            code="prepaid_check_lifecycle_conflict",
        )
    if receipt.received_on < check.check_dated_on:
        raise FinanceConflictError(
            "The receipt was recorded before the check date. Review and correct the receipt before linking.",
            code="prepaid_check_receipt_mismatch",
        )
    receipt_tail = re.search(r"[0-9]+$", receipt.masked_reference or "")
    check_tail = re.search(r"[0-9]+$", check.masked_reference or "")
    if receipt_tail and check_tail:
        left, right = receipt_tail.group(), check_tail.group()
        if not (left.endswith(right) or right.endswith(left)):
            raise FinanceConflictError(
                "The masked references identify different checks. Review the receipt before linking.",
                code="prepaid_check_receipt_mismatch",
            )
    return receipt


def _receipt_duplicates(command, duplicate_conflict, skip_duplicate_check, tx):
    duplicates: list[RentReceipt] = []
    if not skip_duplicate_check:
        duplicates = tx.likely_duplicate_receipts(
            lease_id=command.lease_id,
            received_on=command.received_on,
            amount_minor=command.amount_minor,
            received_by_party_id=command.received_by_party_id,
            limit=DUPLICATE_CANDIDATE_LIMIT,
        )
        if duplicates and not command.duplicate_confirmed:
            if duplicate_conflict is not None:
                raise duplicate_conflict(duplicates)
            raise FinanceConflictError(
                "A matching active receipt already exists; explicit duplicate confirmation is required."
            )
        if not duplicates and command.duplicate_confirmed:
            raise FinanceConflictError(
                "Duplicate confirmation is not applicable because no matching receipt exists."
            )
    return duplicates


def _validate_rent_allocations(allow_scheduled_prepaid_check, command, today, tx):
    scheduled_expectation_ids = (
        set()
        if allow_scheduled_prepaid_check or not command.allocations
        else {
            check.expectation_id
            for check in tx.prepaid_checks(lease_id=command.lease_id, status="scheduled")
        }
    )
    for allocation in command.allocations:
        expectation = tx.expectation(allocation.expectation_id)
        if expectation is None:
            raise FinanceNotFoundError("Allocated expectation was not found.")
        if (
            expectation.lease_id != command.lease_id
            or expectation.currency_code != "USD"
            or expectation.voided_at
        ):
            raise FinanceConflictError("Allocation target is not eligible.")
        if (
            not allow_scheduled_prepaid_check
            and command.payment_method_kind != "check"
            and expectation.id in scheduled_expectation_ids
        ):
            raise FinanceConflictError(
                "This rent period has a scheduled prepaid check. "
                "Deposit, return, or void the prepaid check before recording another rent payment."
            )
        credits_minor, charges_minor = tx.active_adjustment_totals(expectation.id, through_on=today)
        net_expected_minor = max(
            0, expectation.expected_amount_minor + charges_minor - credits_minor
        )
        if tx.allocated_amount(expectation.id) + allocation.amount_minor > net_expected_minor:
            raise FinanceConflictError("Allocation exceeds expected rent.")
