"""FIN-008 security-deposit workflows.

All state-changing rules deliberately run through one immediate Finance
transaction; this keeps account aggregates and audit records coherent.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from json import dumps, loads
from typing import TypedDict, Unpack
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from app.modules.finance.application.commands import (
    FinanceCommandContext,
    FinanceCommandIdentity,
    FinanceCommandOutcome,
    FinanceScope,
    apply_finance_command,
    validate_command_concurrency,
)
from app.modules.finance.application.deposit_ports import DepositUnitOfWork
from app.modules.finance.domain.deposit_models import (
    CreditCommand,
    DeductionCommand,
    DepositAccountCreateCommand,
    DepositReceiptCommand,
    DepositRefundCommand,
    SettlementCreateCommand,
    money,
    signed_money,
)
from app.modules.finance.domain.expense_models import amount_minor, identifier
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    VoidCommand,
)
from app.platform.keyword_inputs import validate_keywords

_QUEUE_ORDER = {
    stage: index
    for index, stage in enumerate(
        (
            "needs_review",
            "refund_due",
            "ready_to_complete",
            "ready_for_settlement",
            "to_collect",
            "holding",
            "completed",
        )
    )
}


@dataclass(frozen=True, slots=True, repr=False)
class _LedgerChange:
    lease_id: str
    settlement_id: str
    entries: list
    phase: str


@dataclass(frozen=True, slots=True, repr=False)
class _DraftReview:
    item: dict
    settlement: dict | None
    context: dict | None


@dataclass(frozen=True, slots=True, repr=False)
class _QueueAccount:
    item: dict
    settlement: dict | None
    replacement: dict | None
    context: dict | None
    instant: datetime
    revision: int
    draft_review_reason: str | None


@dataclass(frozen=True, slots=True, repr=False)
class _DepositChange:
    entity_type: str
    entity_id: str
    action: str
    before: object
    after: object


@dataclass(frozen=True, slots=True, repr=False)
class _SourceReview:
    source: dict
    current: dict | None


@dataclass(frozen=True, slots=True, repr=False)
class DepositTotals:
    received: int
    refunded: int


@dataclass(frozen=True, slots=True, repr=False)
class DepositBalances:
    variance: int
    received: int
    refunded: int
    unsettled: int
    remaining: int | None


@dataclass(frozen=True, slots=True, repr=False)
class _LineCopy:
    line: dict
    old: dict


@dataclass(frozen=True, slots=True, repr=False)
class _Approval:
    account: dict
    command_context: FinanceCommandContext
    instant: datetime
    settlement_id: str


@dataclass(frozen=True, slots=True, repr=False)
class _SettlementLines:
    credits: list
    deductions: list


@dataclass(frozen=True, slots=True, repr=False)
class _TransferTerms:
    amount_minor: int
    from_lease_id: str
    to_lease_id: str
    transferred_on: str


class DepositLeaseWrite(TypedDict):
    action: str
    payload: dict[str, object]
    expected_revision: int
    idempotency_key: str
    instant: datetime


class DepositWrite(TypedDict):
    action: str
    target_id: str
    kind: str
    payload: object
    expected_revision: int
    idempotency_key: str
    instant: datetime
    scope_id: str
    effective: Callable


class DepositFilters(TypedDict, total=False):
    lease_id: str | None
    property_id: str | None
    space_id: str | None
    settlement_state: str | None
    deadline_state: str | None
    unresolved_balance: bool | None
    queue_stage: str | None
    due_within_days: int | None
    attention_horizon_days: int | None
    cursor: str | None
    page_size: int


class _RequiredReturnedDeposit(TypedDict):
    returned_on: str
    reason: str
    confirmed: bool
    expected_revision: int
    idempotency_key: str


class ReturnedDeposit(_RequiredReturnedDeposit, total=False):
    account_id: str | None


class _RequiredSettlementPatch(TypedDict):
    expected_revision: int
    idempotency_key: str
    fields: frozenset[str]


class SettlementPatch(_RequiredSettlementPatch, total=False):
    settlement_due_on: str | None
    legal_rule_reference: str | None
    review_notes: str | None
    deadline_override_confirmed: bool | None
    deadline_override_reason: str | None


class _RequiredDeductionEvidence(TypedDict):
    expected_revision: int
    idempotency_key: str


class DeductionEvidence(_RequiredDeductionEvidence, total=False):
    historical_confirmed: bool
    historical_reason: str | None
    duplicate_use_confirmed: bool
    apply_to_ledger: bool


class _RequiredSettlementApproval(TypedDict):
    expected_revision: int
    idempotency_key: str


class SettlementApproval(_RequiredSettlementApproval, total=False):
    zero_dollar_closure_confirmed: bool
    deficiency_acknowledged: bool
    approval_fingerprint: str | None


class _RequiredCarryover(TypedDict):
    from_lease_id: str
    amount_minor: int
    transferred_on: str
    confirmed: bool
    expected_revision: int
    idempotency_key: str


class Carryover(_RequiredCarryover, total=False):
    notes: str | None
    from_expected_revision: int | None


class TransferVoid(TypedDict):
    expected_revision: int
    from_expected_revision: int
    idempotency_key: str


class _RequiredSettlementNotice(TypedDict):
    expected_revision: int
    idempotency_key: str


class SettlementNotice(_RequiredSettlementNotice, total=False):
    forwarding_address: str | None
    notice_sent_on: str | None
    notice_delivery_method: str | None
    notice_reference: str | None


class _RequiredSettlementDispute(TypedDict):
    dispute_status: str
    expected_revision: int
    idempotency_key: str


class SettlementDispute(_RequiredSettlementDispute, total=False):
    dispute_recorded_on: str | None
    dispute_notes: str | None
    dispute_resolved_on: str | None


class _RequiredRefundDelivery(TypedDict):
    delivery_status: str
    expected_revision: int
    idempotency_key: str


class RefundDelivery(_RequiredRefundDelivery, total=False):
    updated_on: str | None
    notes: str | None
    account_id: str | None


def _queue_order(row):
    return (
        _QUEUE_ORDER[row["queueStage"]],
        row["settlementDueOn"] or "9999-12-31",
        row["createdAt"],
        row["id"],
    )


class PossibleDuplicateDepositReceiptError(FinanceConflictError):
    def __init__(self, candidates):
        super().__init__("A possible duplicate deposit receipt requires review.")
        self.candidates = candidates


class PossibleDuplicateDepositRefundError(FinanceConflictError):
    def __init__(self, candidates):
        super().__init__("A possible duplicate deposit refund requires review.")
        self.candidates = candidates


class DepositService:
    def __init__(self, unit_of_work: DepositUnitOfWork, *, now=lambda: datetime.now(UTC)):
        self.unit_of_work = unit_of_work
        self.now = now

    def source_preview(self, account_id: str, source_kind: str, source_id: str):
        """Review one explicit source without adding it or making a deduction decision."""
        account_id = identifier(account_id, "Deposit account ID")
        source_id = identifier(source_id, "Source ID")
        if source_kind not in {
            "inspection_comparison",
            "inspection_observation",
            "rent_expectation",
            "expense",
        }:
            raise FinanceError("Unsupported deduction source kind.")

        def read(tx):
            account = _required(tx.account(account_id), "Security-deposit account was not found.")
            source = _required(
                tx.source_context(source_kind, source_id), "Deduction source was not found."
            )
            if any(
                source.get(key) not in {None, account[field]}
                for key, field in (
                    ("leaseId", "lease_id"),
                    ("propertyId", "property_id"),
                    ("spaceId", "space_id"),
                )
            ):
                raise FinanceConflictError(
                    "Deduction source does not belong to this lease and space."
                )
            return {
                "sourceKind": source_kind,
                "sourceId": source_id,
                "sourceSummary": source["summary"],
                "active": source["active"],
                "outstandingAmount": money(source["outstandingAmountMinor"])
                if "outstandingAmountMinor" in source
                else None,
                "netExpenseAmount": money(_expense_evidence_amount(source))
                if source_kind == "expense"
                else None,
            }

        return self.unit_of_work.read(read)

    def create_account(
        self,
        lease_id: str,
        command: DepositAccountCreateCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        instant = self.now()
        effective = True
        account_id = str(uuid4())

        def operation(tx, command_context):
            nonlocal effective
            if tx.account_for_lease(lease_id):
                raise FinanceConflictError("This lease already has a security-deposit account.")
            context = tx.lease_context(lease_id, command.lease_term_id)
            if context is None:
                raise FinanceNotFoundError("Lease or lease term was not found.")
            if context["status"] in {"draft", "void"}:
                raise FinanceConflictError("A security deposit requires a signed lease.")
            stamp = _stamp(instant)
            item = {
                "id": account_id,
                "lease_id": lease_id,
                "lease_term_id": command.lease_term_id,
                "property_id": context["propertyId"],
                "space_id": context["spaceId"],
                "agreed_amount_minor": context["agreedSecurityDepositMinor"],
                "currency_code": "USD",
                "created_at": stamp,
                "updated_at": stamp,
            }
            tx.insert("account", item)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_account",
                    entity_id=item["id"],
                    action="created",
                    before=None,
                    after=_account_view(item),
                ),
                command_context.correlation_id,
            )
            return self._account_view(tx, item, instant=instant)

        return self._command_write(
            operation,
            action="create_account",
            target_id=lease_id,
            kind="account",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=account_id,
            effective=lambda: effective,
        )

    def _ensure_account_in_tx(
        self,
        tx,
        lease_id: str,
        lease_term_id: str | None,
        instant: datetime,
        idempotency_key: str,
    ) -> tuple[str, int]:
        context = (
            tx.lease_context(lease_id, lease_term_id)
            if lease_term_id is not None
            else tx.latest_lease_context(lease_id)
        )
        if context is None:
            raise FinanceNotFoundError("Lease or lease term was not found.")
        if context["status"] in {"draft", "void"}:
            raise FinanceConflictError("A security deposit requires a signed lease.")
        resolved_term_id = lease_term_id or context["leaseTermId"]
        account_id = str(uuid4())
        account_key = str(uuid5(NAMESPACE_URL, f"epm:deposit-account:{idempotency_key}"))
        stamp = _stamp(instant)

        def create_op(command_context):
            item = {
                "id": account_id,
                "lease_id": lease_id,
                "lease_term_id": resolved_term_id,
                "property_id": context["propertyId"],
                "space_id": context["spaceId"],
                "agreed_amount_minor": context["agreedSecurityDepositMinor"],
                "currency_code": "USD",
                "created_at": stamp,
                "updated_at": stamp,
            }
            tx.insert("account", item)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_account",
                    entity_id=item["id"],
                    action="created",
                    before=None,
                    after=_account_view(item),
                ),
                command_context.correlation_id,
            )
            return self._account_view(tx, item, instant=instant)

        apply_finance_command(
            tx.commands,
            FinanceCommandIdentity(
                FinanceScope("deposit_account", account_id),
                "create_account",
                lease_id,
                0,
                account_key,
                {"lease_term_id": resolved_term_id},
            ),
            lambda command_context: FinanceCommandOutcome(create_op(command_context), True),
            instant=instant,
        )
        return account_id, 1

    def _lease_command_write(
        self,
        lease_id: str,
        lease_term_id: str | None,
        operation_factory,
        **options: Unpack[DepositLeaseWrite],
    ):
        validate_keywords(DepositLeaseWrite, options)
        action = options["action"]
        payload = options["payload"]
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        instant = options["instant"]
        validate_command_concurrency(expected_revision, idempotency_key)

        def write(tx):
            prior = tx.commands.command_operation(idempotency_key)
            if prior is not None:
                account_id = prior["scope_id"]
                effective_revision = prior["expected_revision"]
            else:
                existing = tx.account_for_lease(lease_id)
                if existing is not None:
                    account_id = existing["id"]
                    effective_revision = expected_revision
                else:
                    if expected_revision != 0:
                        raise FinanceConflictError(
                            "The record changed before this request. Refresh and retry."
                        )
                    account_id, effective_revision = self._ensure_account_in_tx(
                        tx, lease_id, lease_term_id, instant, idempotency_key
                    )
            caller_identity = {
                "requested_lease_id": lease_id,
                "requested_lease_term_id": lease_term_id,
                "requested_revision": expected_revision,
            }
            if (
                prior is not None
                and "requested_lease_id" not in loads(prior["request_json"])["payload"]
            ):
                account = tx.account(account_id)
                implicit_key = str(uuid5(NAMESPACE_URL, f"epm:deposit-account:{idempotency_key}"))
                caller_revision = (
                    0 if tx.commands.command_operation(implicit_key) else effective_revision
                )
                if (
                    account is None
                    or account["lease_id"] != lease_id
                    or (lease_term_id is not None and lease_term_id != account["lease_term_id"])
                    or expected_revision != caller_revision
                ):
                    raise FinanceConflictError(
                        "The retained deposit command has a different lease, term or revision."
                    )
                caller_identity = {}
            identity = FinanceCommandIdentity(
                FinanceScope("deposit_account", account_id),
                action,
                account_id,
                effective_revision,
                idempotency_key,
                {
                    **payload,
                    **caller_identity,
                },
            )
            return apply_finance_command(
                tx.commands,
                identity,
                lambda context: FinanceCommandOutcome(
                    operation_factory(account_id)(tx, context), True
                ),
                instant=instant,
            )

        return self.unit_of_work.write(write)

    def _command_write(self, operation, **options: Unpack[DepositWrite]):
        validate_keywords(DepositWrite, options)
        action = options["action"]
        target_id = options["target_id"]
        kind = options["kind"]
        payload = options["payload"]
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        instant = options["instant"]
        scope_id = options["scope_id"]
        effective = options["effective"]
        validate_command_concurrency(expected_revision, idempotency_key)

        def write(tx):
            prior = tx.commands.command_operation(idempotency_key)
            account_id = prior["scope_id"] if prior is not None else scope_id
            if account_id is None:
                account_id = self._scope_id(tx, kind, target_id)
            request_payload = payload
            if (
                prior is not None
                and action in {"return_nsf_receipt", "update_refund_delivery"}
                and "account_id" in payload
                and "account_id" not in loads(prior["request_json"])["payload"]
            ):
                if payload["account_id"] not in (None, account_id):
                    raise FinanceNotFoundError("Deposit record was not found in this account.")
                request_payload = {
                    key: value for key, value in payload.items() if key != "account_id"
                }
            identity = FinanceCommandIdentity(
                FinanceScope("deposit_account", account_id),
                action,
                target_id,
                expected_revision,
                idempotency_key,
                request_payload,
            )
            return apply_finance_command(
                tx.commands,
                identity,
                lambda context: FinanceCommandOutcome(operation(tx, context), effective()),
                instant=instant,
            )

        return self.unit_of_work.write(write)

    @staticmethod
    def _scope_id(tx, kind, record_id):
        row = _required(getattr(tx, kind)(record_id), "Deposit record was not found.")
        if kind == "account":
            return row["id"]
        if kind == "deduction_source":
            row = _required(tx.deduction(row["deduction_id"]), "Deduction was not found.")
        if kind in {"deduction", "credit", "deduction_source"}:
            row = _required(tx.settlement(row["settlement_id"]), "Settlement was not found.")
        return row["account_id"]

    def revision(self, account_id):
        return self.unit_of_work.read(
            lambda tx: tx.commands.command_revision(
                FinanceScope("deposit_account", self._scope_id(tx, "account", account_id))
            )
        )

    def account_for_lease(self, lease_id: str):
        return self.unit_of_work.read(
            lambda tx: self._account_view(
                tx,
                _required(
                    tx.account_for_lease(lease_id), "Security-deposit account was not found."
                ),
            )
        )

    def account(self, account_id: str):
        return self.unit_of_work.read(
            lambda tx: self._account_view(
                tx, _required(tx.account(account_id), "Security-deposit account was not found.")
            )
        )

    def receipt_history(self, account_id: str):
        def operation(tx):
            _required(tx.account(account_id), "Security-deposit account was not found.")
            current = next(
                (row for row in tx.settlements(account_id) if row["status"] != "voided"), None
            )
            captured = tx.settlement_receipt_ids(current["id"]) if current else set()
            return [
                {
                    **_receipt_view(
                        {**item, "replaced_by_receipt_id": tx.receipt_replacement(item["id"])}
                    ),
                    "capturedBySettlementId": current["id"] if item["id"] in captured else None,
                }
                for item in tx.receipts(account_id)
            ]

        return self.unit_of_work.read(operation)

    def refund_history(self, account_id: str):
        def operation(tx):
            _required(tx.account(account_id), "Security-deposit account was not found.")
            return [
                _refund_view({**item, "replaced_by_refund_id": tx.refund_replacement(item["id"])})
                for item in tx.refunds(account_id)
            ]

        return self.unit_of_work.read(operation)

    def list_accounts(self, **options: Unpack[DepositFilters]):
        validate_keywords(DepositFilters, options)
        lease_id = options.get("lease_id", None)
        property_id = options.get("property_id", None)
        space_id = options.get("space_id", None)
        settlement_state = options.get("settlement_state", None)
        deadline_state = options.get("deadline_state", None)
        unresolved_balance = options.get("unresolved_balance", None)
        queue_stage = options.get("queue_stage", None)
        due_within_days = options.get("due_within_days", None)
        attention_horizon_days = options.get("attention_horizon_days", None)
        cursor = options.get("cursor", None)
        page_size = options.get("page_size", 100)
        if type(page_size) is not int or not 1 <= page_size <= 500:
            raise FinanceError("Page size must be from 1 through 500.")

        instant = self.now()
        filters = (
            lease_id,
            property_id,
            space_id,
            settlement_state,
            deadline_state,
            unresolved_balance,
            queue_stage,
            due_within_days,
            attention_horizon_days,
        )

        def operation(tx):
            fingerprint = sha256(dumps((filters, tx.queue_marker(instant))).encode()).hexdigest()
            after = None
            if cursor:
                version, _, key = cursor.partition("|")
                if version != fingerprint:
                    raise FinanceConflictError(
                        "The deposit queue changed. Restart with these filters.",
                        code="deposit_cursor_changed",
                    )
                try:
                    stage, due, stamp, record_id = key.split("|")
                    after = (_QUEUE_ORDER[stage], due, stamp, record_id)
                except (ValueError, KeyError) as error:
                    raise FinanceError("Cursor is invalid.") from error
            scope = {"lease_id": lease_id, "property_id": property_id, "space_id": space_id}
            draft_flags = (
                self._queue_draft_flags(tx, scope) if settlement_state in (None, "draft") else {}
            )
            ids, counts = tx.queue_page_ids(
                filters=scope,
                instant=instant,
                draft_flags=draft_flags,
                ranks=_QUEUE_ORDER,
                after=after,
                limit=page_size + 1,
                queue_stage=queue_stage,
                settlement_state=settlement_state,
                deadline_state=deadline_state,
                unresolved_balance=unresolved_balance,
                due_within_days=due_within_days,
                attention_horizon_days=attention_horizon_days,
            )
            page_ids = ids[:page_size]
            revisions = tx.commands.command_revisions(
                [FinanceScope("deposit_account", account_id) for account_id in page_ids]
            )
            incoming, outgoing = tx.transfer_totals(page_ids)
            views = {
                item["id"]: self._queue_account_view(
                    _QueueAccount(
                        item=item,
                        settlement=settlement,
                        replacement=replacement,
                        context=context,
                        instant=instant,
                        revision=revisions[FinanceScope("deposit_account", item["id"])],
                        draft_review_reason=draft_flags.get(item["id"]),
                    ),
                    transferred_in=incoming.get(item["id"], 0),
                    transferred_out=outgoing.get(item["id"], 0),
                )
                for item, settlement, replacement, context in tx.queue_accounts(
                    account_ids=page_ids
                )
            }
            page = [views[account_id] for account_id in page_ids]
            next_cursor = None
            if len(ids) > page_size:
                last = page[-1]
                next_cursor = "|".join((fingerprint, last["queueStage"], *_queue_order(last)[1:]))
            return {
                "items": page,
                "nextCursor": next_cursor,
                "queueCounts": {stage: counts.get(stage, 0) for stage in _QUEUE_ORDER},
            }

        return self.unit_of_work.read(operation)

    def _receipt_operation(
        self, account_id: str, command: DepositReceiptCommand, instant: datetime
    ):
        def operation(tx, command_context):
            existing = tx.receipt_by_key(command.idempotency_key)
            if existing:
                raise FinanceConflictError("Receipt key has no corresponding command result.")
            account = _required(tx.account(account_id), "Security-deposit account was not found.")
            context = tx.lease_context(account["lease_id"], account["lease_term_id"])
            if (
                date.fromisoformat(command.received_on)
                > instant.astimezone(ZoneInfo(context["timeZone"])).date()
            ):
                raise FinanceError("Received date cannot be in the future for the property.")
            historical = context["status"] in {"ended", "terminated", "void"}
            if historical != command.historical_entry_confirmed:
                raise FinanceConflictError(
                    "Historical receipt context requires explicit confirmation and reason."
                )
            payer = (
                self._party(
                    tx, command.received_from_party_id, "Payer", command.historical_party_confirmed
                )
                if command.received_from_party_id
                else None
            )
            receiver = (
                self._party(
                    tx,
                    command.received_by_party_id,
                    "Recipient",
                    command.historical_party_confirmed,
                )
                if command.received_by_party_id
                else None
            )
            active_total = sum(
                row["amount_minor"] for row in tx.receipts(account_id, active_only=True)
            )
            in_totals, _ = tx.transfer_totals([account_id])
            collected_total = active_total + in_totals.get(account_id, 0)
            has_overage = collected_total + command.amount_minor > account["agreed_amount_minor"]
            if has_overage and not command.overage_confirmed:
                raise FinanceConflictError("Deposit overage requires confirmation and reason.")
            if not has_overage and command.overage_confirmed:
                raise FinanceConflictError(
                    "Deposit overage confirmation is only allowed when receipts exceed the agreed deposit."
                )
            candidates = [
                r
                for r in tx.receipts(account_id, active_only=True)
                if r["received_on"] == command.received_on
                and r["amount_minor"] == command.amount_minor
                and r["received_from_party_id"] == command.received_from_party_id
            ][:10]
            if candidates and not command.duplicate_confirmed:
                raise PossibleDuplicateDepositReceiptError(
                    [_receipt_view(row) for row in candidates]
                )
            if command.replaces_receipt_id:
                replaced = _required(
                    tx.receipt(command.replaces_receipt_id), "Replacement receipt was not found."
                )
                if (
                    replaced["account_id"] != account_id
                    or replaced["voided_at"] is None
                    or tx.receipt_replacement_exists(replaced["id"])
                ):
                    raise FinanceConflictError(
                        "A replacement must target an unreplaced voided receipt in this account."
                    )
            item = {
                "id": str(uuid4()),
                "account_id": account_id,
                "idempotency_key": command.idempotency_key,
                "request_fingerprint": _aggregate_fingerprint(account_id, command.fingerprint()),
                "received_on": command.received_on,
                "amount_minor": command.amount_minor,
                "currency_code": "USD",
                "received_from_party_id": command.received_from_party_id,
                "received_from_name": payer["display_name"] if payer else None,
                "received_by_kind": command.received_by_kind,
                "received_by_party_id": command.received_by_party_id,
                "received_by_name": receiver["display_name"] if receiver else None,
                "reference": command.reference,
                "notes": command.notes,
                "replaces_receipt_id": command.replaces_receipt_id,
                "voided_at": None,
                "void_reason": None,
                "reversal_kind": None,
                "returned_on": None,
                "created_at": _stamp(instant),
            }
            audit = {
                **_receipt_view(item),
                "duplicateConfirmed": command.duplicate_confirmed,
                "historicalEntryConfirmed": command.historical_entry_confirmed,
                "historicalEntryReason": command.historical_entry_reason,
                "overageConfirmed": command.overage_confirmed,
                "overageReason": command.overage_reason,
                "historicalPartyConfirmed": command.historical_party_confirmed,
                "historicalPartyReason": command.historical_party_reason,
            }
            tx.insert("receipt", item)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_receipt",
                    entity_id=item["id"],
                    action="recorded",
                    before=None,
                    after=audit,
                ),
                command_context.correlation_id,
            )
            return _receipt_view(item)

        return operation

    def record_receipt(
        self, account_id: str, command: DepositReceiptCommand, *, expected_revision: int
    ):
        instant = self.now()
        return self._command_write(
            self._receipt_operation(account_id, command, instant),
            action="record_receipt",
            target_id=account_id,
            kind="account",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=command.idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: True,
        )

    def record_receipt_for_lease(
        self,
        lease_id: str,
        command: DepositReceiptCommand,
        *,
        lease_term_id: str | None = None,
        expected_revision: int,
    ):
        instant = self.now()
        return self._lease_command_write(
            lease_id,
            lease_term_id,
            lambda account_id: self._receipt_operation(account_id, command, instant),
            action="record_receipt",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=command.idempotency_key,
            instant=instant,
        )

    def void_receipt(
        self, receipt_id: str, command: VoidCommand, *, expected_revision: int, idempotency_key: str
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.receipt(receipt_id), "Security-deposit receipt was not found.")
            if old["voided_at"]:
                raise FinanceConflictError("Receipt is already voided.")
            if any(
                row["from_account_id"] == old["account_id"]
                for row in tx.transfers_for_account(old["account_id"])
            ):
                raise FinanceConflictError(
                    "Correct outgoing deposit transfers before reversing this receipt."
                )
            if any(
                old["id"] in tx.settlement_receipt_ids(row["id"]) and row["status"] != "voided"
                for row in tx.settlements(old["account_id"])
            ):
                raise FinanceConflictError(
                    "Void the settlement before voiding this captured receipt."
                )
            new = {
                **old,
                "voided_at": _stamp(instant),
                "void_reason": command.reason,
                "reversal_kind": "void",
                "returned_on": None,
            }
            tx.replace("receipt", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_receipt",
                    entity_id=receipt_id,
                    action="voided",
                    before=_receipt_view(old),
                    after=_receipt_view(new),
                ),
                command_context.correlation_id,
            )
            return _receipt_view(new)

        return self._command_write(
            operation,
            action="void_receipt",
            target_id=receipt_id,
            kind="receipt",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def return_nsf_receipt(self, receipt_id: str, **options: Unpack[ReturnedDeposit]):
        validate_keywords(ReturnedDeposit, options)
        returned_on = options["returned_on"]
        reason = options["reason"]
        confirmed = options["confirmed"]
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        account_id = options.get("account_id", None)
        from app.modules.finance.domain.expense_models import local_date

        if type(confirmed) is not bool or not confirmed:
            raise FinanceError("NSF return confirmation is required.")
        returned_on = local_date(returned_on, "Bank return date")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 1000:
            raise FinanceError("Return reason must be between 1 and 1000 characters.")
        cleaned_reason = reason.strip()
        instant = self.now()

        def operation(tx, command_context):
            old = _required(tx.receipt(receipt_id), "Security-deposit receipt was not found.")
            if account_id is not None and old["account_id"] != account_id:
                raise FinanceNotFoundError(
                    "Security-deposit receipt was not found in this account."
                )
            if old["voided_at"]:
                raise FinanceConflictError("Receipt is already voided or returned.")
            if any(
                row["from_account_id"] == old["account_id"]
                for row in tx.transfers_for_account(old["account_id"])
            ):
                raise FinanceConflictError(
                    "Correct outgoing deposit transfers before reversing this receipt."
                )
            if any(
                old["id"] in tx.settlement_receipt_ids(row["id"]) and row["status"] != "voided"
                for row in tx.settlements(old["account_id"])
            ):
                raise FinanceConflictError(
                    "Void the settlement before marking this captured receipt as returned."
                )
            account = _required(
                tx.account(old["account_id"]), "Security-deposit account was not found."
            )
            context = _required(
                tx.lease_context(account["lease_id"], account["lease_term_id"]),
                "Lease context was not found.",
            )
            today = instant.astimezone(ZoneInfo(context["timeZone"])).date()
            if date.fromisoformat(returned_on) > today:
                raise FinanceError("Bank return date cannot be in the future for the property.")
            if returned_on < old["received_on"]:
                raise FinanceError("Bank return date cannot be earlier than the received date.")
            new = {
                **old,
                "voided_at": _stamp(instant),
                "void_reason": cleaned_reason,
                "reversal_kind": "nsf_return",
                "returned_on": returned_on,
            }
            tx.replace("receipt", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_receipt",
                    entity_id=receipt_id,
                    action="returned_nsf",
                    before=_receipt_view(old),
                    after=_receipt_view(new),
                ),
                command_context.correlation_id,
            )
            return _receipt_view(new)

        return self._command_write(
            operation,
            action="return_nsf_receipt",
            target_id=receipt_id,
            kind="receipt",
            payload={
                **({"account_id": account_id} if account_id is not None else {}),
                "returned_on": returned_on,
                "reason": cleaned_reason,
                "confirmed": confirmed,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: True,
        )

    def _settlement_operation(
        self, account_id: str, command: SettlementCreateCommand, instant: datetime
    ):
        copy = {
            "deductions": command.copy_deduction_ids,
            "credits": command.copy_credit_ids,
            "sources": command.copy_source_ids,
            "files": command.copy_file_link_ids,
        }

        def operation(tx, command_context):
            account = _required(tx.account(account_id), "Security-deposit account was not found.")
            if any(row["status"] != "voided" for row in tx.settlements(account_id)):
                raise FinanceConflictError("Only one non-voided settlement is allowed.")
            if command.replaces_settlement_id is not None:
                replaced = _required(
                    tx.settlement(command.replaces_settlement_id),
                    "Replacement settlement was not found.",
                )
                if (
                    replaced["account_id"] != account_id
                    or replaced["status"] != "voided"
                    or tx.settlement_replacement_exists(replaced["id"])
                ):
                    raise FinanceConflictError(
                        "A replacement must target an unreplaced voided settlement in this account."
                    )
            context = tx.lease_context(account["lease_id"], account["lease_term_id"])
            early = context["status"] not in {"ended", "terminated", "void"} or (
                context["status"] != "void" and not context["actualMoveOutOn"]
            )
            if early != command.eligibility_override_confirmed:
                raise FinanceConflictError(
                    "This settlement timing requires explicit eligibility confirmation and reason."
                )
            if (
                context["actualMoveOutOn"]
                and command.settlement_due_on < context["actualMoveOutOn"]
                and not command.deadline_override_confirmed
            ):
                raise FinanceConflictError("An early deadline requires confirmation and reason.")
            stamp = _stamp(instant)
            item = {
                "id": str(uuid4()),
                "account_id": account_id,
                "status": "draft",
                "settlement_due_on": command.settlement_due_on,
                "legal_rule_reference": command.legal_rule_reference,
                "review_notes": command.review_notes,
                "eligibility_override_reason": command.eligibility_override_reason,
                "deadline_override_reason": command.deadline_override_reason,
                "receipt_total_minor": None,
                "credit_total_minor": None,
                "deduction_total_minor": None,
                "refund_due_minor": None,
                "tenant_owes_minor": None,
                "deficiency_acknowledged": 0,
                "forwarding_address": None,
                "notice_sent_on": None,
                "notice_delivery_method": None,
                "notice_reference": None,
                "dispute_status": "none",
                "dispute_recorded_on": None,
                "dispute_notes": None,
                "dispute_resolved_on": None,
                "replaces_settlement_id": command.replaces_settlement_id,
                "approved_at": None,
                "completed_at": None,
                "voided_at": None,
                "void_reason": None,
                "created_at": stamp,
                "updated_at": stamp,
            }
            tx.insert("settlement", item)
            if any(copy.values()):
                self._copy_settlement_lines(tx, account, item, copy, command_context.correlation_id)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=item["id"],
                    action="draft_created",
                    before=None,
                    after=_settlement_view(item),
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, item)

        return operation

    def create_settlement(
        self,
        account_id: str,
        command: SettlementCreateCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        instant = self.now()
        return self._command_write(
            self._settlement_operation(account_id, command, instant),
            action="create_settlement",
            target_id=account_id,
            kind="account",
            payload=command.request_payload(),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: True,
        )

    def create_settlement_for_lease(
        self,
        lease_id: str,
        command: SettlementCreateCommand,
        *,
        lease_term_id: str | None = None,
        expected_revision: int,
        idempotency_key: str,
    ):
        instant = self.now()
        return self._lease_command_write(
            lease_id,
            lease_term_id,
            lambda account_id: self._settlement_operation(account_id, command, instant),
            action="create_settlement",
            payload=command.request_payload(),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
        )

    def _copy_settlement_lines(self, tx, account, settlement, selection, correlation_id):
        """Copy selected draft material in the same write as replacement creation."""
        original_id = settlement["replaces_settlement_id"]
        new_id = settlement["id"]
        stamp = settlement["created_at"]
        remaining_sources = set(selection.get("sources", []))
        remaining_files = set(selection.get("files", []))
        for kind, originals in (
            ("deduction", tx.deductions(original_id)),
            ("credit", tx.credits(original_id)),
        ):
            requested = set(selection.get(f"{kind}s", []))
            if not requested <= {row["id"] for row in originals}:
                raise FinanceConflictError(
                    "The selected lines must belong to the original settlement."
                )
            for old in originals:
                if old["id"] not in requested:
                    continue
                line = {
                    **old,
                    "id": str(uuid4()),
                    "settlement_id": new_id,
                    "created_at": stamp,
                    "updated_at": stamp,
                }
                tx.insert(kind, line)
                self._audit(
                    tx,
                    _DepositChange(
                        entity_type=f"security_deposit_{kind}",
                        entity_id=line["id"],
                        action="created",
                        before=None,
                        after=_line_view(line),
                    ),
                    correlation_id,
                )
                if kind == "credit":
                    continue
                for original in tx.deduction_sources(old["id"]):
                    if original["id"] not in remaining_sources:
                        continue
                    current = tx.source_context(original["source_kind"], original["source_id"])
                    source = {
                        **original,
                        "id": str(uuid4()),
                        "deduction_id": line["id"],
                        "created_at": stamp,
                        "historical_confirmed": False,
                        "historical_reason": None,
                        "duplicate_use_confirmed": bool(original["duplicate_use_confirmed"]),
                        "apply_to_ledger": bool(original.get("apply_to_ledger", False)),
                        "application_status": "not_applicable",
                        "applied_rent_adjustment_id": None,
                        "applied_late_fee_receipt_id": None,
                    }
                    problem = _deduction_source_problem(
                        tx, account, line["id"], _SourceReview(source=source, current=current)
                    )
                    if problem:
                        raise FinanceConflictError(
                            f"Review the evidence for {old['description']} before copying it. {problem[1]}"
                        )
                    source["source_summary"] = _reviewed_source_summary(
                        source["source_kind"], current
                    )
                    source["outstanding_amount_minor"] = current.get("outstandingAmountMinor")
                    tx.insert_source(source)
                    self._audit(
                        tx,
                        _DepositChange(
                            entity_type="security_deposit_deduction_source",
                            entity_id=source["id"],
                            action="created",
                            before=None,
                            after=_source_view(source),
                        ),
                        correlation_id,
                    )
                    remaining_sources.remove(original["id"])
                _copy_deduction_files(
                    correlation_id, _LineCopy(line=line, old=old), remaining_files, stamp, tx
                )
        if remaining_sources or remaining_files:
            raise FinanceConflictError("The selected evidence must belong to a copied deduction.")

    def add_deduction(
        self,
        settlement_id: str,
        command: DeductionCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        return self._add_line(
            "deduction",
            settlement_id,
            command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )

    def add_credit(
        self,
        settlement_id: str,
        command: CreditCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        return self._add_line(
            "credit",
            settlement_id,
            command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )

    def update_deduction(
        self,
        deduction_id: str,
        command: DeductionCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        return self._replace_line(
            "deduction",
            deduction_id,
            command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )

    def update_credit(
        self,
        credit_id: str,
        command: CreditCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        return self._replace_line(
            "credit",
            credit_id,
            command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )

    def _replace_line(
        self, kind, record_id, command, *, expected_revision: int, idempotency_key: str
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(getattr(tx, kind)(record_id), f"{kind.title()} was not found.")
            self._draft(tx, old["settlement_id"])
            stamp = _stamp(instant)
            if kind == "deduction":
                new = {
                    **old,
                    "category": command.category,
                    "amount_minor": command.amount_minor,
                    "description": command.description,
                    "rationale": command.rationale,
                    "updated_at": stamp,
                }
            else:
                day_count = (
                    None
                    if command.starts_on is None
                    else (
                        date.fromisoformat(command.ends_on) - date.fromisoformat(command.starts_on)
                    ).days
                )
                new = {
                    **old,
                    "kind": command.kind,
                    "amount_minor": command.amount_minor,
                    "description": command.description,
                    "calculator_principal_minor": None
                    if command.calculator_principal is None
                    else amount_minor(command.calculator_principal),
                    "annual_rate_basis_points": command.annual_rate_basis_points,
                    "starts_on": command.starts_on,
                    "ends_on": command.ends_on,
                    "day_count": day_count,
                    "calculated_amount_minor": command.calculated_amount_minor,
                    "override_reason": command.override_reason,
                    "updated_at": stamp,
                }
            if all(new[key] == old[key] for key in new if key != "updated_at"):
                effective = False
                return _line_view(old)
            tx.replace(kind, new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type=f"security_deposit_{kind}",
                    entity_id=record_id,
                    action="updated",
                    before=_line_view(old),
                    after=_line_view(new),
                ),
                command_context.correlation_id,
            )
            return _line_view(new)

        return self._command_write(
            operation,
            action="update_" + kind,
            target_id=record_id,
            kind=kind,
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def delete_deduction(self, deduction_id: str, *, expected_revision: int, idempotency_key: str):
        return self._delete_line(
            "deduction",
            deduction_id,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )

    def delete_credit(self, credit_id: str, *, expected_revision: int, idempotency_key: str):
        return self._delete_line(
            "credit",
            credit_id,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
        )

    def _delete_line(self, kind, record_id, *, expected_revision: int, idempotency_key: str):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(getattr(tx, kind)(record_id), f"{kind.title()} was not found.")
            self._draft(tx, old["settlement_id"])
            if kind == "deduction":
                if any(
                    link["archived_at"] is None
                    for link in tx.evidence("security_deposit_deduction", record_id)
                ):
                    raise FinanceConflictError(
                        "Archive deduction evidence before deleting its deduction."
                    )
                for source in tx.deduction_sources(record_id):
                    tx.delete("source", source["id"])
                    self._audit(
                        tx,
                        _DepositChange(
                            entity_type="security_deposit_deduction_source",
                            entity_id=source["id"],
                            action="deleted",
                            before=_source_view(source),
                            after=None,
                        ),
                        command_context.correlation_id,
                    )
            tx.delete(kind, record_id)
            self._audit(
                tx,
                _DepositChange(
                    entity_type=f"security_deposit_{kind}",
                    entity_id=record_id,
                    action="deleted",
                    before=_line_view(old),
                    after=None,
                ),
                command_context.correlation_id,
            )
            return {"deleted": True, "id": record_id}

        return self._command_write(
            operation,
            action="delete_" + kind,
            target_id=record_id,
            kind=kind,
            payload={},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def patch_settlement(self, settlement_id: str, **options: Unpack[SettlementPatch]):
        validate_keywords(SettlementPatch, options)
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        fields = options["fields"]
        settlement_due_on = options.get("settlement_due_on", None)
        legal_rule_reference = options.get("legal_rule_reference", None)
        review_notes = options.get("review_notes", None)
        deadline_override_confirmed = options.get("deadline_override_confirmed", None)
        deadline_override_reason = options.get("deadline_override_reason", None)
        settlement_due_on = _validate_patch_fields(
            deadline_override_confirmed, fields, settlement_due_on
        )
        cleaned_rule, cleaned_notes, cleaned_deadline_reason = _settlement_text(
            deadline_override_reason, fields, legal_rule_reference, review_notes
        )
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = self._draft(tx, settlement_id)
            new = {
                **old,
                "settlement_due_on": settlement_due_on
                if "settlement_due_on" in fields
                else old["settlement_due_on"],
                "legal_rule_reference": cleaned_rule
                if "legal_rule_reference" in fields
                else old["legal_rule_reference"],
                "review_notes": cleaned_notes if "review_notes" in fields else old["review_notes"],
                "deadline_override_reason": cleaned_deadline_reason
                if "deadline_override_reason" in fields
                else old["deadline_override_reason"],
            }
            if "deadline_override_confirmed" in fields and deadline_override_confirmed is False:
                new["deadline_override_reason"] = None
            if (
                "deadline_override_confirmed" in fields
                and deadline_override_confirmed
                and not new["deadline_override_reason"]
            ):
                raise FinanceError("Deadline override reason is required when confirmed.")
            account = _required(
                tx.account(old["account_id"]), "Security-deposit account was not found."
            )
            context = _required(
                tx.lease_context(account["lease_id"], account["lease_term_id"]),
                "Lease context was not found.",
            )
            exceptional_deadline = bool(
                context["actualMoveOutOn"] and new["settlement_due_on"] < context["actualMoveOutOn"]
            )
            if (
                not exceptional_deadline
                and new["deadline_override_reason"] is not None
                and "deadline_override_reason" not in fields
                and "deadline_override_confirmed" not in fields
            ):
                new["deadline_override_reason"] = None
            if all(
                new[key] == old[key]
                for key in (
                    "settlement_due_on",
                    "legal_rule_reference",
                    "review_notes",
                    "deadline_override_reason",
                )
            ):
                effective = False
                return self._settlement_view(tx, old)
            establishes_override = exceptional_deadline and (
                new["settlement_due_on"] != old["settlement_due_on"]
                or new["deadline_override_reason"] != old["deadline_override_reason"]
            )
            if establishes_override and deadline_override_confirmed is not True:
                raise FinanceError("An exceptional deadline requires explicit confirmation.")
            if (
                "deadline_override_reason" in fields
                and new["deadline_override_reason"] is not None
                and deadline_override_confirmed is not True
            ):
                raise FinanceError("Deadline override confirmation is required.")
            self._validate_settlement_timing(tx, account, new)
            new["updated_at"] = _stamp(instant)
            tx.replace("settlement", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=settlement_id,
                    action="updated",
                    before=_settlement_view(old),
                    after=_settlement_view(new),
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, new)

        return self._command_write(
            operation,
            action="patch_settlement",
            target_id=settlement_id,
            kind="settlement",
            payload={
                "fields": sorted(fields),
                "settlement_due_on": settlement_due_on,
                "legal_rule_reference": legal_rule_reference,
                "review_notes": review_notes,
                "deadline_override_confirmed": deadline_override_confirmed,
                "deadline_override_reason": deadline_override_reason,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def _add_line(
        self, kind, settlement_id, command, *, expected_revision: int, idempotency_key: str
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            self._draft(tx, settlement_id)
            stamp = _stamp(instant)
            if kind == "deduction":
                item = {
                    "id": str(uuid4()),
                    "settlement_id": settlement_id,
                    "category": command.category,
                    "amount_minor": command.amount_minor,
                    "description": command.description,
                    "rationale": command.rationale,
                    "created_at": stamp,
                    "updated_at": stamp,
                }
            else:
                day_count = (
                    None
                    if command.starts_on is None
                    else (
                        date.fromisoformat(command.ends_on) - date.fromisoformat(command.starts_on)
                    ).days
                )
                item = {
                    "id": str(uuid4()),
                    "settlement_id": settlement_id,
                    "kind": command.kind,
                    "amount_minor": command.amount_minor,
                    "description": command.description,
                    "calculator_principal_minor": None
                    if command.calculator_principal is None
                    else amount_minor(command.calculator_principal),
                    "annual_rate_basis_points": command.annual_rate_basis_points,
                    "starts_on": command.starts_on,
                    "ends_on": command.ends_on,
                    "day_count": day_count,
                    "calculated_amount_minor": command.calculated_amount_minor,
                    "override_reason": command.override_reason,
                    "created_at": stamp,
                    "updated_at": stamp,
                }
            tx.insert(kind, item)
            entity = f"security_deposit_{kind}"
            self._audit(
                tx,
                _DepositChange(
                    entity_type=entity,
                    entity_id=item["id"],
                    action="created",
                    before=None,
                    after=_line_view(item),
                ),
                command_context.correlation_id,
            )
            return _line_view(item)

        return self._command_write(
            operation,
            action="add_" + kind,
            target_id=settlement_id,
            kind="settlement",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def add_deduction_source(
        self,
        deduction_id: str,
        source_kind: str,
        source_id: str,
        **options: Unpack[DeductionEvidence],
    ):
        validate_keywords(DeductionEvidence, options)
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        historical_confirmed = options.get("historical_confirmed", False)
        historical_reason = options.get("historical_reason", None)
        duplicate_use_confirmed = options.get("duplicate_use_confirmed", False)
        apply_to_ledger = options.get("apply_to_ledger", False)
        historical_reason = _validate_source_selection(
            apply_to_ledger,
            duplicate_use_confirmed,
            historical_confirmed,
            source_kind,
            historical_reason,
        )
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            deduction = _required(tx.deduction(deduction_id), "Deduction was not found.")
            settlement = self._draft(tx, deduction["settlement_id"])
            account = _required(
                tx.account(settlement["account_id"]), "Security-deposit account was not found."
            )
            source = tx.source_context(source_kind, source_id)
            if source is None:
                raise FinanceNotFoundError("Deduction source was not found.")
            if (
                source.get("leaseId") not in {None, account["lease_id"]}
                or source.get("propertyId") not in {None, account["property_id"]}
                or source.get("spaceId") not in {None, account["space_id"]}
            ):
                raise FinanceConflictError(
                    "Deduction source does not belong to this lease and space."
                )
            if not source["active"] and not historical_confirmed:
                raise FinanceConflictError(
                    "A historical deduction source requires explicit confirmation and reason."
                )
            if (
                source_kind == "expense"
                and tx.expense_source_used_elsewhere(source_id, deduction["id"])
                and not duplicate_use_confirmed
            ):
                raise FinanceConflictError("Duplicate expense use requires explicit confirmation.")
            if any(
                row["source_kind"] == source_kind and row["source_id"] == source_id
                for row in tx.deduction_sources(deduction_id)
            ):
                raise FinanceConflictError("This deduction source is already attached.")
            item = {
                "id": str(uuid4()),
                "deduction_id": deduction_id,
                "source_kind": source_kind,
                "source_id": source_id,
                "source_summary": _reviewed_source_summary(source_kind, source),
                "outstanding_amount_minor": source.get("outstandingAmountMinor"),
                "historical_confirmed": historical_confirmed,
                "historical_reason": historical_reason,
                "duplicate_use_confirmed": duplicate_use_confirmed,
                "apply_to_ledger": apply_to_ledger,
                "application_status": "not_applicable",
                "applied_rent_adjustment_id": None,
                "applied_late_fee_receipt_id": None,
                "created_at": _stamp(instant),
            }
            view = _source_view(item)
            tx.insert_source(item)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_deduction_source",
                    entity_id=item["id"],
                    action="created",
                    before=None,
                    after=view,
                ),
                command_context.correlation_id,
            )
            return view

        return self._command_write(
            operation,
            action="add_deduction_source",
            target_id=deduction_id,
            kind="deduction",
            payload={
                "source_kind": source_kind,
                "source_id": source_id,
                "historical_confirmed": historical_confirmed,
                "historical_reason": historical_reason,
                "duplicate_use_confirmed": duplicate_use_confirmed,
                **({"apply_to_ledger": True} if apply_to_ledger else {}),
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def delete_deduction_source(
        self, source_id: str, *, expected_revision: int, idempotency_key: str
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.deduction_source(source_id), "Deduction source was not found.")
            deduction = _required(tx.deduction(old["deduction_id"]), "Deduction was not found.")
            self._draft(tx, deduction["settlement_id"])
            tx.delete("source", source_id)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_deduction_source",
                    entity_id=source_id,
                    action="deleted",
                    before=_source_view(old),
                    after=None,
                ),
                command_context.correlation_id,
            )
            return {"deleted": True, "id": source_id}

        return self._command_write(
            operation,
            action="delete_deduction_source",
            target_id=source_id,
            kind="deduction_source",
            payload={},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def approve_settlement(
        self, settlement_id: str, confirmed: bool, **options: Unpack[SettlementApproval]
    ):
        validate_keywords(SettlementApproval, options)
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        zero_dollar_closure_confirmed = options.get("zero_dollar_closure_confirmed", False)
        deficiency_acknowledged = options.get("deficiency_acknowledged", False)
        approval_fingerprint = options.get("approval_fingerprint", None)
        if type(confirmed) is not bool or not confirmed:
            raise FinanceError("Approval confirmation is required.")
        if type(zero_dollar_closure_confirmed) is not bool:
            raise FinanceError("Zero-dollar closure confirmation must be boolean.")
        if type(deficiency_acknowledged) is not bool:
            raise FinanceError("Deficiency acknowledgment must be boolean.")

        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = self._draft(tx, settlement_id)
            if (
                approval_fingerprint is None
                or approval_fingerprint != self._settlement_view(tx, old)["approvalFingerprint"]
            ):
                raise FinanceConflictError(
                    "The settlement or its supporting facts changed. Review the latest proposal and confirm again.",
                    code="deposit_approval_changed",
                )
            receipts = tx.receipts(old["account_id"], active_only=True)
            deductions = tx.deductions(settlement_id)
            credits = tx.credits(settlement_id)
            account = _required(
                tx.account(old["account_id"]), "Security-deposit account was not found."
            )
            self._validate_settlement_timing(tx, account, old)
            receipt_total, captured_transfers = _approved_receipt_total(
                account, receipts, tx, zero_dollar_closure_confirmed
            )
            ledger_entries = self._apply_deductions(
                _Approval(
                    account=account,
                    command_context=command_context,
                    instant=instant,
                    settlement_id=settlement_id,
                ),
                deductions,
                tx,
            )
            self._record_settlement_ledger_change(
                tx,
                _LedgerChange(
                    lease_id=account["lease_id"],
                    settlement_id=settlement_id,
                    entries=ledger_entries,
                    phase="approval",
                ),
                command_context,
                instant,
            )
            credit_total, deduction_total, refund_due, tenant_owes = _settlement_balance(
                _SettlementLines(credits=credits, deductions=deductions),
                deficiency_acknowledged,
                old,
                receipt_total,
                tx,
            )
            new = {
                **old,
                "status": "approved",
                "receipt_total_minor": receipt_total,
                "credit_total_minor": credit_total,
                "deduction_total_minor": deduction_total,
                "refund_due_minor": refund_due,
                "tenant_owes_minor": tenant_owes,
                "deficiency_acknowledged": 1 if tenant_owes > 0 else 0,
                "approved_at": _stamp(instant),
                "updated_at": _stamp(instant),
            }
            tx.replace("settlement", new)
            for receipt in receipts:
                tx.capture_settlement_receipt(settlement_id, receipt["id"], _stamp(instant))
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=settlement_id,
                    action="approved",
                    before=_settlement_view(old),
                    after={
                        **_settlement_view(new),
                        "capturedTransferIds": sorted(row["id"] for row in captured_transfers),
                    },
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, new)

        return self._command_write(
            operation,
            action="approve_settlement",
            target_id=settlement_id,
            kind="settlement",
            payload={
                "confirmed": confirmed,
                "zero_dollar_closure_confirmed": zero_dollar_closure_confirmed,
                **({"deficiency_acknowledged": True} if deficiency_acknowledged else {}),
                **(
                    {"approval_fingerprint": approval_fingerprint}
                    if approval_fingerprint is not None
                    else {}
                ),
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def _apply_deductions(self, approval: _Approval, deductions, tx):
        ledger_entries = []
        for deduction in deductions:
            sources = _approval_sources(deduction, tx)
            for source in sources:
                current = tx.source_context(source["source_kind"], source["source_id"])
                problem = _deduction_source_problem(
                    tx,
                    approval.account,
                    deduction["id"],
                    _SourceReview(source=source, current=current),
                )
                if problem:
                    _, message = problem
                    raise FinanceConflictError(message)
                if source["source_kind"] in {"rent_expectation", "late_fee_assessment"}:
                    refreshed = {
                        **source,
                        "outstanding_amount_minor": current["outstandingAmountMinor"],
                    }
                    if source.get("apply_to_ledger") and current["outstandingAmountMinor"] > 0:
                        apply_amount = min(
                            deduction["amount_minor"], current["outstandingAmountMinor"]
                        )
                        context = _required(
                            tx.lease_context(
                                approval.account["lease_id"], approval.account["lease_term_id"]
                            ),
                            "Lease context was not found.",
                        )
                        approval_local_date = (
                            approval.instant.astimezone(ZoneInfo(context["timeZone"]))
                            .date()
                            .isoformat()
                        )
                        if source["source_kind"] == "rent_expectation":
                            adj_id = tx.apply_rent_deduction_credit(
                                lease_id=approval.account["lease_id"],
                                expectation_id=source["source_id"],
                                amount_minor=apply_amount,
                                effective_on=approval_local_date,
                                reason=f"Security deposit deduction: {deduction['description']}",
                                stamp=_stamp(approval.instant),
                            )
                            refreshed["application_status"] = "applied"
                            refreshed["applied_rent_adjustment_id"] = adj_id
                            ledger_entries.append(adj_id)
                        else:
                            lf_key = str(
                                uuid5(
                                    NAMESPACE_URL,
                                    f"epm:deposit-late-fee:{approval.settlement_id}:{source['id']}",
                                )
                            )
                            lf_receipt_id = tx.apply_late_fee_deduction_receipt(
                                lease_id=approval.account["lease_id"],
                                assessment_id=source["source_id"],
                                amount_minor=apply_amount,
                                received_on=approval_local_date,
                                idempotency_key=lf_key,
                                stamp=_stamp(approval.instant),
                            )
                            refreshed["application_status"] = "applied"
                            refreshed["applied_late_fee_receipt_id"] = lf_receipt_id
                            ledger_entries.append(lf_receipt_id)
                    if refreshed != source:
                        tx.replace_source(refreshed)
                        self._audit(
                            tx,
                            _DepositChange(
                                entity_type="security_deposit_deduction_source",
                                entity_id=source["id"],
                                action="snapshotted",
                                before=_source_view(source),
                                after=_source_view(refreshed),
                            ),
                            approval.command_context.correlation_id,
                        )
                elif source["source_kind"] == "expense":
                    refreshed = {
                        **source,
                        "source_summary": _reviewed_source_summary("expense", current),
                    }
                    if refreshed != source:
                        tx.replace_source(refreshed)
                        self._audit(
                            tx,
                            _DepositChange(
                                entity_type="security_deposit_deduction_source",
                                entity_id=source["id"],
                                action="snapshotted",
                                before=_source_view(source),
                                after=_source_view(refreshed),
                            ),
                            approval.command_context.correlation_id,
                        )
        return ledger_entries

    def record_refund(
        self, settlement_id: str, command: DepositRefundCommand, *, expected_revision: int
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old_key = tx.refund_by_key(command.idempotency_key)
            if old_key:
                raise FinanceConflictError("Refund key has no corresponding command result.")
            settlement = _required(tx.settlement(settlement_id), "Settlement was not found.")
            if settlement["status"] != "approved":
                raise FinanceConflictError("Refunds require an approved settlement.")
            account = _required(
                tx.account(settlement["account_id"]), "Security-deposit account was not found."
            )
            context = _required(
                tx.lease_context(account["lease_id"], account["lease_term_id"]),
                "Lease context was not found.",
            )
            party = self._party(
                tx,
                command.recipient_party_id,
                "Refund recipient",
                command.historical_party_confirmed,
            )
            if (
                date.fromisoformat(command.paid_on)
                > instant.astimezone(ZoneInfo(context["timeZone"])).date()
            ):
                raise FinanceError("Paid date cannot be in the future for the property.")
            allowed = command.recipient_party_id in tx.participants(account["lease_id"]) or any(
                row["received_from_party_id"] == command.recipient_party_id
                for row in tx.receipts(account["id"], active_only=False)
            )
            if not allowed and not command.recipient_override_confirmed:
                raise FinanceConflictError(
                    "An out-of-role refund recipient requires confirmation and reason."
                )
            total = sum(row["amount_minor"] for row in tx.refunds(account["id"], active_only=True))
            incoming, outgoing = tx.transfer_totals([account["id"]])
            current_funds = (
                sum(row["amount_minor"] for row in tx.receipts(account["id"], active_only=True))
                + incoming.get(account["id"], 0)
                - outgoing.get(account["id"], 0)
            )
            current_refund_limit = (
                current_funds
                + settlement["credit_total_minor"]
                - settlement["deduction_total_minor"]
            )
            if total + command.amount_minor > min(
                settlement["refund_due_minor"], current_refund_limit
            ):
                raise FinanceConflictError("Refunds cannot exceed the approved refund due.")
            candidates = [
                r
                for r in tx.refunds(account["id"], active_only=True)
                if r["paid_on"] == command.paid_on
                and r["amount_minor"] == command.amount_minor
                and r["recipient_party_id"] == command.recipient_party_id
            ][:10]
            if candidates and not command.duplicate_confirmed:
                raise PossibleDuplicateDepositRefundError([_refund_view(row) for row in candidates])
            if command.replaces_refund_id:
                replaced = _required(
                    tx.refund(command.replaces_refund_id), "Replacement refund was not found."
                )
                if (
                    replaced["account_id"] != account["id"]
                    or replaced["voided_at"] is None
                    or tx.refund_replacement_exists(replaced["id"])
                ):
                    raise FinanceConflictError(
                        "A replacement must target an unreplaced voided refund in this account."
                    )
            item = {
                "id": str(uuid4()),
                "account_id": account["id"],
                "authorized_by_settlement_id": settlement_id,
                "idempotency_key": command.idempotency_key,
                "request_fingerprint": _aggregate_fingerprint(settlement_id, command.fingerprint()),
                "recipient_party_id": command.recipient_party_id,
                "recipient_name": party["display_name"],
                "paid_on": command.paid_on,
                "amount_minor": command.amount_minor,
                "currency_code": "USD",
                "reference": command.reference,
                "notes": command.notes,
                "recipient_override_reason": command.recipient_override_reason,
                "replaces_refund_id": command.replaces_refund_id,
                "voided_at": None,
                "void_reason": None,
                "delivery_status": "issued",
                "delivery_status_updated_on": None,
                "delivery_status_notes": None,
                "created_at": _stamp(instant),
            }
            audit = {
                **_refund_view(item),
                "duplicateConfirmed": command.duplicate_confirmed,
                "historicalPartyConfirmed": command.historical_party_confirmed,
                "historicalPartyReason": command.historical_party_reason,
            }
            tx.insert("refund", item)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_refund",
                    entity_id=item["id"],
                    action="recorded",
                    before=None,
                    after=audit,
                ),
                command_context.correlation_id,
            )
            return _refund_view(item)

        return self._command_write(
            operation,
            action="record_refund",
            target_id=settlement_id,
            kind="settlement",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=command.idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def complete_settlement(
        self,
        settlement_id: str,
        zero_refund_confirmed: bool,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        if type(zero_refund_confirmed) is not bool:
            raise FinanceError("Settlement completion confirmation must be boolean.")
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.settlement(settlement_id), "Settlement was not found.")
            if old["status"] != "approved":
                raise FinanceConflictError("Only an approved settlement can be completed.")
            if len(tx.receipts(old["account_id"], active_only=True)) != len(
                tx.settlement_receipt_ids(settlement_id)
            ):
                raise FinanceConflictError("New receipts require a replacement settlement.")
            paid = sum(
                row["amount_minor"] for row in tx.refunds(old["account_id"], active_only=True)
            )
            if old["refund_due_minor"] == 0:
                if not zero_refund_confirmed:
                    raise FinanceConflictError("Zero-refund completion requires confirmation.")
            elif paid != old["refund_due_minor"]:
                raise FinanceConflictError("Active refunds must equal the approved refund due.")
            new = {
                **old,
                "status": "completed",
                "completed_at": _stamp(instant),
                "updated_at": _stamp(instant),
            }
            tx.replace("settlement", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=settlement_id,
                    action="completed",
                    before=_settlement_view(old),
                    after=_settlement_view(new),
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, new)

        return self._command_write(
            operation,
            action="complete_settlement",
            target_id=settlement_id,
            kind="settlement",
            payload={"zero_refund_confirmed": zero_refund_confirmed},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def void_refund(
        self, refund_id: str, command: VoidCommand, *, expected_revision: int, idempotency_key: str
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.refund(refund_id), "Refund was not found.")
            if old["voided_at"] is not None:
                raise FinanceConflictError("Refund is already voided.")
            authorization = _required(
                tx.settlement(old["authorized_by_settlement_id"]),
                "Refund authorization settlement was not found.",
            )
            if authorization["status"] == "completed" or any(
                row["status"] == "completed" for row in tx.settlements(old["account_id"])
            ):
                raise FinanceConflictError(
                    "Void the completed settlement that counted this refund before correcting the payment."
                )
            new = {**old, "voided_at": _stamp(instant), "void_reason": command.reason}
            tx.replace("refund", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_refund",
                    entity_id=refund_id,
                    action="voided",
                    before=_refund_view(old),
                    after=_refund_view(new),
                ),
                command_context.correlation_id,
            )
            return _refund_view(new)

        return self._command_write(
            operation,
            action="void_refund",
            target_id=refund_id,
            kind="refund",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    @staticmethod
    def _record_settlement_ledger_change(
        tx, ledger_change: _LedgerChange, deposit_context, instant
    ):
        if not ledger_change.entries:
            return
        scope = FinanceScope("rent_ledger", ledger_change.lease_id)
        apply_finance_command(
            tx.commands,
            FinanceCommandIdentity(
                scope,
                "deposit_settlement_ledger_change",
                ledger_change.settlement_id,
                tx.commands.command_revision(scope),
                str(uuid5(NAMESPACE_URL, f"epm:settlement-ledger:{deposit_context.operation_id}")),
                {
                    "depositOperationId": deposit_context.operation_id,
                    "depositCorrelationId": deposit_context.correlation_id,
                    "phase": ledger_change.phase,
                    "ledgerEntryIds": ledger_change.entries,
                },
            ),
            lambda _context: FinanceCommandOutcome(
                {
                    "settlementId": ledger_change.settlement_id,
                    "ledgerEntryIds": ledger_change.entries,
                    "phase": ledger_change.phase,
                },
                True,
            ),
            instant=instant,
        )

    def void_settlement(
        self,
        settlement_id: str,
        command: VoidCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.settlement(settlement_id), "Settlement was not found.")
            if old["status"] == "voided":
                raise FinanceConflictError("Settlement is already voided.")
            ledger_entries = []
            if old["approved_at"] is not None:
                stamp = _stamp(instant)
                reverse_reason = f"Security deposit settlement voided: {command.reason}"
                for deduction in tx.deductions(settlement_id):
                    for source in tx.deduction_sources(deduction["id"]):
                        if source.get("application_status") != "applied":
                            continue
                        if source.get("applied_rent_adjustment_id"):
                            ledger_entries.append(source["applied_rent_adjustment_id"])
                            tx.reverse_rent_deduction_credit(
                                source["applied_rent_adjustment_id"],
                                stamp=stamp,
                                reason=reverse_reason,
                            )
                        if source.get("applied_late_fee_receipt_id"):
                            ledger_entries.append(source["applied_late_fee_receipt_id"])
                            tx.reverse_late_fee_deduction_receipt(
                                source["applied_late_fee_receipt_id"],
                                stamp=stamp,
                                reason=reverse_reason,
                            )
                        reversed_source = {**source, "application_status": "reversed"}
                        tx.replace_source(reversed_source)
                        self._audit(
                            tx,
                            _DepositChange(
                                entity_type="security_deposit_deduction_source",
                                entity_id=source["id"],
                                action="reversed",
                                before=_source_view(source),
                                after=_source_view(reversed_source),
                            ),
                            command_context.correlation_id,
                        )
            if ledger_entries:
                account = _required(tx.account(old["account_id"]), "Deposit account was not found.")
                self._record_settlement_ledger_change(
                    tx,
                    _LedgerChange(
                        lease_id=account["lease_id"],
                        settlement_id=settlement_id,
                        entries=ledger_entries,
                        phase="reversal",
                    ),
                    command_context,
                    instant,
                )
            new = {
                **old,
                "status": "voided",
                "voided_at": _stamp(instant),
                "void_reason": command.reason,
                "updated_at": _stamp(instant),
            }
            tx.replace("settlement", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=settlement_id,
                    action="voided",
                    before=_settlement_view(old),
                    after=_settlement_view(new),
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, new)

        return self._command_write(
            operation,
            action="void_settlement",
            target_id=settlement_id,
            kind="settlement",
            payload=asdict(command),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def carry_over_deposit(self, to_lease_id: str, **options: Unpack[Carryover]):
        validate_keywords(Carryover, options)
        from_lease_id = options["from_lease_id"]
        amount_minor = options["amount_minor"]
        transferred_on = options["transferred_on"]
        notes = options.get("notes", None)
        confirmed = options["confirmed"]
        expected_revision = options["expected_revision"]
        from_expected_revision = options.get("from_expected_revision", None)
        idempotency_key = options["idempotency_key"]
        transferred_on, cleaned_notes = _validate_carryover(
            _TransferTerms(
                amount_minor=amount_minor,
                from_lease_id=from_lease_id,
                to_lease_id=to_lease_id,
                transferred_on=transferred_on,
            ),
            confirmed,
            notes,
        )
        instant = self.now()

        def factory(to_account_id):
            def operation(tx, command_context):
                from_account = tx.account_for_lease(from_lease_id)
                if from_account is None:
                    raise FinanceNotFoundError("Predecessor security deposit was not found.")
                if from_expected_revision is None:
                    raise FinanceError(
                        "Review the predecessor deposit balance before confirming carryover."
                    )
                if from_account["id"] == to_account_id:
                    raise FinanceConflictError("Cannot carry over a deposit to the same account.")
                to_account = _required(
                    tx.account(to_account_id), "Successor security deposit was not found."
                )
                _required(
                    tx.lease_context(to_account["lease_id"], to_account["lease_term_id"]),
                    "Lease context was not found.",
                )
                if any(
                    row["status"] in {"approved", "completed"}
                    for row in tx.settlements(from_account["id"])
                ):
                    raise FinanceConflictError(
                        "Correct the approved settlement before transferring its deposit funds."
                    )
                if not tx.allows_deposit_carryover(from_lease_id, to_lease_id):
                    raise FinanceConflictError(
                        "Carryover requires a signed renewal of the original lease with a continuing responsible tenant."
                    )
                if any(
                    row["status"] in {"approved", "completed"}
                    for row in tx.settlements(to_account_id)
                ):
                    raise FinanceConflictError(
                        "Correct the successor settlement before transferring funds to it."
                    )
                in_totals, out_totals = tx.transfer_totals([from_account["id"]])
                from_received = sum(
                    row["amount_minor"] for row in tx.receipts(from_account["id"], active_only=True)
                )
                from_refunded = sum(
                    row["amount_minor"] for row in tx.refunds(from_account["id"], active_only=True)
                )
                available = (
                    from_received
                    + in_totals.get(from_account["id"], 0)
                    - out_totals.get(from_account["id"], 0)
                    - from_refunded
                )
                if amount_minor > available:
                    raise FinanceConflictError(
                        "Carryover amount cannot exceed the predecessor lease's held deposit balance."
                    )
                item = {
                    "id": str(uuid4()),
                    "from_account_id": from_account["id"],
                    "to_account_id": to_account_id,
                    "from_lease_id": from_lease_id,
                    "to_lease_id": to_lease_id,
                    "idempotency_key": idempotency_key,
                    "amount_minor": amount_minor,
                    "currency_code": "USD",
                    "transferred_on": transferred_on,
                    "notes": cleaned_notes,
                    "voided_at": None,
                    "void_reason": None,
                    "created_at": _stamp(instant),
                }
                from_revision = self._advance_carryover_predecessor(
                    tx, item, from_expected_revision, command_context, instant
                )
                tx.insert("transfer", item)
                view = {**_transfer_view(item), "fromAccountRevision": from_revision}
                self._audit(
                    tx,
                    _DepositChange(
                        entity_type="security_deposit_transfer",
                        entity_id=item["id"],
                        action="created",
                        before=None,
                        after=view,
                    ),
                    command_context.correlation_id,
                )
                return view

            return operation

        return self._lease_command_write(
            to_lease_id,
            None,
            factory,
            action="carry_over_deposit",
            payload={
                "from_lease_id": from_lease_id,
                **(
                    {"from_expected_revision": from_expected_revision}
                    if from_expected_revision is not None
                    else {}
                ),
                "amount_minor": amount_minor,
                "transferred_on": transferred_on,
                "notes": cleaned_notes,
                "confirmed": confirmed,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
        )

    @staticmethod
    def _advance_carryover_predecessor(tx, transfer, expected_revision, context, instant):
        result = apply_finance_command(
            tx.commands,
            FinanceCommandIdentity(
                FinanceScope("deposit_account", transfer["from_account_id"]),
                "advance_carryover_predecessor",
                transfer["id"],
                expected_revision,
                str(uuid5(NAMESPACE_URL, f"epm:carryover-predecessor:{context.operation_id}")),
                {
                    "transferId": transfer["id"],
                    "destinationOperationId": context.operation_id,
                    "destinationAccountId": transfer["to_account_id"],
                },
            ),
            lambda _: FinanceCommandOutcome({"transferId": transfer["id"]}, True),
            instant=instant,
        )
        return result["depositAccountRevision"]

    def void_transfer(
        self, account_id, transfer_id, command: VoidCommand, **options: Unpack[TransferVoid]
    ):
        validate_keywords(TransferVoid, options)
        expected_revision = options["expected_revision"]
        from_expected_revision = options["from_expected_revision"]
        idempotency_key = options["idempotency_key"]
        if not command.confirmed:
            raise FinanceError("Confirm that the recorded carryover should be voided.")
        instant = self.now()

        def operation(tx, context):
            old = _required(tx.transfer(transfer_id), "Deposit carryover was not found.")
            if old["to_account_id"] != account_id:
                raise FinanceNotFoundError("Deposit carryover was not found in this account.")
            if old["voided_at"] is not None:
                raise FinanceConflictError("This deposit carryover is already voided.")
            if any(
                settlement["status"] in {"approved", "completed"}
                for linked_account in (old["from_account_id"], account_id)
                for settlement in tx.settlements(linked_account)
            ):
                raise FinanceConflictError(
                    "Correct approved settlements on both accounts before voiding carryover."
                )
            if tx.refunds(account_id, active_only=True) or any(
                row["from_account_id"] == account_id for row in tx.transfers_for_account(account_id)
            ):
                raise FinanceConflictError(
                    "Correct successor refunds and outgoing carryovers before voiding this carryover."
                )
            from_revision = self._advance_carryover_predecessor(
                tx, old, from_expected_revision, context, instant
            )
            new = {**old, "voided_at": _stamp(instant), "void_reason": command.reason}
            tx.replace("transfer", new)
            view = {**_transfer_view(new), "fromAccountRevision": from_revision}
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_transfer",
                    entity_id=transfer_id,
                    action="voided",
                    before=_transfer_view(old),
                    after=view,
                ),
                context.correlation_id,
            )
            return view

        return self._command_write(
            operation,
            action="void_deposit_transfer",
            target_id=transfer_id,
            kind="transfer",
            payload={
                **asdict(command),
                "account_id": account_id,
                "from_expected_revision": from_expected_revision,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=account_id,
            effective=lambda: True,
        )

    def sync_agreed_amount(
        self,
        account_id: str,
        *,
        expected_revision: int,
        idempotency_key: str,
    ):
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.account(account_id), "Security-deposit account was not found.")
            latest = _required(
                tx.latest_lease_context(old["lease_id"]), "Lease context was not found."
            )
            if (
                old["lease_term_id"] == latest["leaseTermId"]
                and old["agreed_amount_minor"] == latest["agreedSecurityDepositMinor"]
            ):
                effective = False
                return self._account_view(tx, old, instant=instant)
            new = {
                **old,
                "lease_term_id": latest["leaseTermId"],
                "agreed_amount_minor": latest["agreedSecurityDepositMinor"],
                "updated_at": _stamp(instant),
            }
            tx.replace("account", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_account",
                    entity_id=account_id,
                    action="agreed_amount_synced",
                    before=_account_view(old),
                    after=_account_view(new),
                ),
                command_context.correlation_id,
            )
            return self._account_view(tx, new, instant=instant)

        return self._command_write(
            operation,
            action="sync_agreed_amount",
            target_id=account_id,
            kind="account",
            payload={},
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def record_settlement_notice(self, settlement_id: str, **options: Unpack[SettlementNotice]):
        validate_keywords(SettlementNotice, options)
        forwarding_address = options.get("forwarding_address", None)
        notice_sent_on = options.get("notice_sent_on", None)
        notice_delivery_method = options.get("notice_delivery_method", None)
        notice_reference = options.get("notice_reference", None)
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        from app.modules.finance.domain.expense_models import local_date

        cleaned_address = (
            forwarding_address.strip()
            if isinstance(forwarding_address, str) and forwarding_address.strip()
            else None
        )
        if cleaned_address and len(cleaned_address) > 500:
            raise FinanceError("Forwarding address must be at most 500 characters.")
        cleaned_sent = local_date(notice_sent_on, "Notice sent date") if notice_sent_on else None
        if notice_delivery_method is not None and notice_delivery_method not in {
            "mail",
            "certified_mail",
            "email",
            "hand_delivered",
            "portal",
            "other",
        }:
            raise FinanceError("Notice delivery method is invalid.")
        cleaned_ref = (
            notice_reference.strip()
            if isinstance(notice_reference, str) and notice_reference.strip()
            else None
        )
        if cleaned_ref and len(cleaned_ref) > 200:
            raise FinanceError("Notice reference must be at most 200 characters.")
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.settlement(settlement_id), "Settlement was not found.")
            if old["status"] not in {"approved", "completed"}:
                raise FinanceConflictError(
                    "Notice delivery details can only be recorded on an approved or completed settlement."
                )
            new = {
                **old,
                "forwarding_address": cleaned_address,
                "notice_sent_on": cleaned_sent,
                "notice_delivery_method": notice_delivery_method,
                "notice_reference": cleaned_ref,
                "updated_at": _stamp(instant),
            }
            if all(
                new[k] == old.get(k)
                for k in (
                    "forwarding_address",
                    "notice_sent_on",
                    "notice_delivery_method",
                    "notice_reference",
                )
            ):
                effective = False
                return self._settlement_view(tx, old)
            tx.replace("settlement", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=settlement_id,
                    action="notice_recorded",
                    before=_settlement_view(old),
                    after=_settlement_view(new),
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, new)

        return self._command_write(
            operation,
            action="record_settlement_notice",
            target_id=settlement_id,
            kind="settlement",
            payload={
                "forwarding_address": cleaned_address,
                "notice_sent_on": cleaned_sent,
                "notice_delivery_method": notice_delivery_method,
                "notice_reference": cleaned_ref,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def record_settlement_dispute(self, settlement_id: str, **options: Unpack[SettlementDispute]):
        validate_keywords(SettlementDispute, options)
        dispute_status = options["dispute_status"]
        dispute_recorded_on = options.get("dispute_recorded_on", None)
        dispute_notes = options.get("dispute_notes", None)
        dispute_resolved_on = options.get("dispute_resolved_on", None)
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        from app.modules.finance.domain.expense_models import local_date

        if dispute_status not in {"none", "open", "resolved"}:
            raise FinanceError("Dispute status is invalid.")
        cleaned_recorded = (
            local_date(dispute_recorded_on, "Dispute recorded date")
            if dispute_recorded_on
            else None
        )
        cleaned_resolved = (
            local_date(dispute_resolved_on, "Dispute resolved date")
            if dispute_resolved_on
            else None
        )
        cleaned_notes = (
            dispute_notes.strip()
            if isinstance(dispute_notes, str) and dispute_notes.strip()
            else None
        )
        if cleaned_notes and len(cleaned_notes) > 2000:
            raise FinanceError("Dispute notes must be at most 2000 characters.")
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.settlement(settlement_id), "Settlement was not found.")
            if old["status"] not in {"approved", "completed"}:
                raise FinanceConflictError(
                    "Disputes can only be tracked on an approved or completed settlement."
                )
            new = {
                **old,
                "dispute_status": dispute_status,
                "dispute_recorded_on": cleaned_recorded if dispute_status != "none" else None,
                "dispute_notes": cleaned_notes if dispute_status != "none" else None,
                "dispute_resolved_on": cleaned_resolved if dispute_status == "resolved" else None,
                "updated_at": _stamp(instant),
            }
            if all(
                new[k] == old.get(k)
                for k in (
                    "dispute_status",
                    "dispute_recorded_on",
                    "dispute_notes",
                    "dispute_resolved_on",
                )
            ):
                effective = False
                return self._settlement_view(tx, old)
            tx.replace("settlement", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_settlement",
                    entity_id=settlement_id,
                    action="dispute_updated",
                    before=_settlement_view(old),
                    after=_settlement_view(new),
                ),
                command_context.correlation_id,
            )
            return self._settlement_view(tx, new)

        return self._command_write(
            operation,
            action="record_settlement_dispute",
            target_id=settlement_id,
            kind="settlement",
            payload={
                "dispute_status": dispute_status,
                "dispute_recorded_on": cleaned_recorded,
                "dispute_notes": cleaned_notes,
                "dispute_resolved_on": cleaned_resolved,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def update_refund_delivery(self, refund_id: str, **options: Unpack[RefundDelivery]):
        validate_keywords(RefundDelivery, options)
        delivery_status = options["delivery_status"]
        updated_on = options.get("updated_on", None)
        notes = options.get("notes", None)
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        account_id = options.get("account_id", None)
        from app.modules.finance.domain.expense_models import local_date

        if delivery_status not in {"issued", "cleared", "returned_unclaimed", "escheated"}:
            raise FinanceError("Refund delivery status is invalid.")
        cleaned_date = local_date(updated_on, "Delivery status date") if updated_on else None
        cleaned_notes = notes.strip() if isinstance(notes, str) and notes.strip() else None
        if cleaned_notes and len(cleaned_notes) > 1000:
            raise FinanceError("Delivery status notes must be at most 1000 characters.")
        instant = self.now()
        effective = True

        def operation(tx, command_context):
            nonlocal effective
            old = _required(tx.refund(refund_id), "Security-deposit refund was not found.")
            if account_id is not None and old["account_id"] != account_id:
                raise FinanceNotFoundError("Security-deposit refund was not found in this account.")
            if old["voided_at"]:
                raise FinanceConflictError("Cannot update delivery status on a voided refund.")
            new = {
                **old,
                "delivery_status": delivery_status,
                "delivery_status_updated_on": cleaned_date,
                "delivery_status_notes": cleaned_notes,
            }
            if all(
                new[k] == old.get(k)
                for k in ("delivery_status", "delivery_status_updated_on", "delivery_status_notes")
            ):
                effective = False
                return _refund_view(old)
            tx.replace("refund", new)
            self._audit(
                tx,
                _DepositChange(
                    entity_type="security_deposit_refund",
                    entity_id=refund_id,
                    action="delivery_updated",
                    before=_refund_view(old),
                    after=_refund_view(new),
                ),
                command_context.correlation_id,
            )
            return _refund_view(new)

        return self._command_write(
            operation,
            action="update_refund_delivery",
            target_id=refund_id,
            kind="refund",
            payload={
                **({"account_id": account_id} if account_id is not None else {}),
                "delivery_status": delivery_status,
                "updated_on": cleaned_date,
                "notes": cleaned_notes,
            },
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            scope_id=None,
            effective=lambda: effective,
        )

    def transfers(self, account_id: str):
        def read(tx):
            _required(tx.account(account_id), "Security-deposit account was not found.")
            return [
                _transfer_view(row)
                for row in tx.transfers_for_account(account_id, active_only=False)
            ]

        return self.unit_of_work.read(read)

    def settlement(self, settlement_id: str):
        return self.unit_of_work.read(
            lambda tx: self._settlement_view(
                tx, _required(tx.settlement(settlement_id), "Settlement was not found.")
            )
        )

    def _party(self, tx, party_id, label, historical_confirmed=False):
        item = _required(tx.party(party_id), f"{label} party was not found.")
        if item["archived_at"] is not None and not historical_confirmed:
            raise FinanceConflictError(
                f"Archived {label.lower()} selection requires explicit historical confirmation and reason."
            )
        return item

    def _draft(self, tx, settlement_id):
        item = _required(tx.settlement(settlement_id), "Settlement was not found.")
        if item["status"] != "draft":
            raise FinanceConflictError("Only a draft settlement can be edited.")
        return item

    def _validate_settlement_timing(self, tx, account, settlement):
        context = _required(
            tx.lease_context(account["lease_id"], account["lease_term_id"]),
            "Lease context was not found.",
        )
        if problem := _settlement_timing_problem(context, settlement):
            raise FinanceConflictError(problem)

    def _account_view(self, tx, item, *, instant=None, revision=None):
        view = _account_view(item)
        receipts = tx.receipts(item["id"], active_only=True)
        refunds = tx.refunds(item["id"], active_only=True)
        settlements = tx.settlements(item["id"])
        settlement = next((row for row in settlements if row["status"] != "voided"), None)
        replacement_source = None
        if settlement is None:
            predecessors = {row["replaces_settlement_id"] for row in settlements}
            replacement_source = max(
                (row for row in settlements if row["id"] not in predecessors),
                key=lambda row: (row["voided_at"], row["id"]),
                default=None,
            )
        context = _required(
            tx.lease_context(item["lease_id"], item["lease_term_id"]),
            "Lease context was not found.",
        )
        today = (instant or self.now()).astimezone(ZoneInfo(context["timeZone"])).date().isoformat()
        view["depositAccountRevision"] = (
            tx.commands.command_revision(FinanceScope("deposit_account", item["id"]))
            if revision is None
            else revision
        )
        deadline_state = None
        if settlement is not None:
            deadline_state = (
                "complete"
                if settlement["status"] == "completed"
                else "overdue"
                if settlement["settlement_due_on"] < today
                else "due_today"
                if settlement["settlement_due_on"] == today
                else "due"
            )
        received = sum(row["amount_minor"] for row in receipts)
        refunded = sum(row["amount_minor"] for row in refunds)
        in_totals, out_totals = tx.transfer_totals([item["id"]])
        transferred_in = in_totals.get(item["id"], 0)
        transferred_out = out_totals.get(item["id"], 0)
        variance = received + transferred_in - item["agreed_amount_minor"]
        captured = tx.settlement_receipt_ids(settlement["id"]) if settlement else set()
        unsettled = sum(row["amount_minor"] for row in receipts if row["id"] not in captured)
        remaining = (
            settlement["refund_due_minor"] - refunded
            if settlement and settlement["refund_due_minor"] is not None
            else None
        )
        move_out = context["actualMoveOutOn"]
        window = context["depositReturnWindowDays"]
        ordinal = (
            date.fromisoformat(move_out).toordinal() + window
            if move_out and window is not None
            else None
        )
        view.update(
            activeReceivedAmount=money(received),
            activeRefundedAmount=money(refunded),
            transferredInAmount=money(transferred_in),
            transferredOutAmount=money(transferred_out),
            varianceAmount=signed_money(variance),
            settlementId=settlement["id"] if settlement else None,
            settlementStatus=settlement["status"] if settlement else None,
            replacementSourceSettlementId=replacement_source["id"] if replacement_source else None,
            deadlineState=deadline_state,
            actualMoveOutOn=context["actualMoveOutOn"],
            depositReturnWindowDays=window,
            depositInterestRateBasisPoints=context["depositInterestRateBasisPoints"],
            depositRuleReference=context["depositRuleReference"],
            suggestedSettlementDueOn=date.fromordinal(ordinal).isoformat()
            if ordinal and ordinal <= date.max.toordinal()
            else None,
            leaseStatus=context["status"],
            unresolvedBalance=(
                bool(received + transferred_in - transferred_out > 0 or refunds)
                if settlement is None
                else settlement["status"] != "completed" or unsettled > 0 or remaining != 0
            ),
        )
        view["settlementHistory"] = [
            {
                "id": row["id"],
                "status": row["status"],
                "updatedAt": row["updated_at"],
                "reason": row["void_reason"],
                "createdAt": row["created_at"],
                "approvedAt": row["approved_at"],
                "completedAt": row["completed_at"],
                "voidedAt": row["voided_at"],
            }
            for row in sorted(
                settlements, key=lambda row: (row["updated_at"], row["id"]), reverse=True
            )
        ]
        return view

    def _queue_draft_flags(self, tx, scope):
        # The counts need current evidence readiness even for drafts off the
        # page. Build only the classification flags and bound each review batch.
        flags = {}
        after_id = None
        batch_size = 100
        while True:
            drafts = tx.queue_accounts(
                drafts_only=True, after_id=after_id, review_limit=batch_size, **scope
            )
            if not drafts:
                return flags
            evidence = tx.queue_draft_evidence([settlement["id"] for _, settlement, _, _ in drafts])
            incoming, outgoing = tx.transfer_totals([account["id"] for account, *_ in drafts])
            for account, settlement, _, context in drafts:
                account_id = account["id"]
                held = max(
                    0,
                    account["received"] + incoming.get(account_id, 0) - outgoing.get(account_id, 0),
                )
                blockers = self._queue_draft_blockers(
                    tx,
                    _DraftReview(item=account, settlement=settlement, context=context),
                    evidence,
                    held,
                )
                if reason := draft_queue_review_reason(blockers):
                    flags[account_id] = reason
            if len(drafts) < batch_size:
                return flags
            after_id = drafts[-1][0]["id"]

    def _queue_draft_blockers(self, tx, draft_review: _DraftReview, draft_data, held):
        _required(draft_review.context, "Lease context was not found.")
        deductions, _ = self.deduction_reviews(
            tx, account=draft_review.item, settlement=draft_review.settlement, batch=draft_data
        )
        return draft_approval_blockers(
            draft_review.context,
            draft_review.settlement,
            deductions,
            draft_data["credits"].get(draft_review.settlement["id"], []),
            DepositTotals(received=held, refunded=draft_review.item["refunded"]),
        )

    def _queue_account_view(
        self, queue_account: _QueueAccount, *, transferred_in: int = 0, transferred_out: int = 0
    ):
        _required(queue_account.context, "Lease context was not found.")
        today = (
            queue_account.instant.astimezone(ZoneInfo(queue_account.context["timeZone"]))
            .date()
            .isoformat()
        )
        received, refunded, unsettled = (
            queue_account.item["received"],
            queue_account.item["refunded"],
            queue_account.item["unsettled"],
        )
        collected = received + transferred_in
        held = max(0, collected - transferred_out)
        variance = collected - queue_account.item["agreed_amount_minor"]
        status = queue_account.settlement["status"] if queue_account.settlement else None
        approved_refund = (
            queue_account.settlement["refund_due_minor"] if queue_account.settlement else None
        )
        remaining = approved_refund - refunded if approved_refund is not None else None
        stage, reason, amount = deposit_queue_step(
            queue_account.context,
            queue_account.settlement,
            queue_account.replacement,
            DepositBalances(
                variance=variance,
                received=held,
                refunded=refunded,
                unsettled=unsettled,
                remaining=remaining,
            ),
            queue_account.draft_review_reason,
        )
        deadline = queue_account.settlement or queue_account.replacement
        due_on = deadline["settlement_due_on"] if deadline else None
        deadline_state = (
            (
                "complete"
                if status == "completed"
                else "overdue"
                if due_on < today
                else "due_today"
                if due_on == today
                else "due"
            )
            if deadline
            else None
        )
        return {
            **_account_view(queue_account.item),
            "depositAccountRevision": queue_account.revision,
            "activeReceivedAmount": money(received),
            "activeRefundedAmount": money(refunded),
            "transferredInAmount": money(transferred_in),
            "transferredOutAmount": money(transferred_out),
            "varianceAmount": signed_money(variance),
            "settlementId": queue_account.settlement["id"] if queue_account.settlement else None,
            "settlementStatus": status,
            "replacementSourceSettlementId": queue_account.replacement["id"]
            if queue_account.replacement
            else None,
            "deadlineState": deadline_state,
            "actualMoveOutOn": queue_account.context["actualMoveOutOn"],
            "leaseStatus": queue_account.context["status"],
            "unresolvedBalance": bool(held > 0 or refunded)
            if queue_account.settlement is None
            else status != "completed" or unsettled > 0 or remaining != 0,
            "propertyName": queue_account.context["propertyName"],
            "rentalName": queue_account.context["rentalName"],
            "leaseStartsOn": queue_account.context["leaseStartsOn"],
            "leaseEndsOn": queue_account.context["leaseEndsOn"],
            "settlementDueOn": due_on,
            "propertyLocalDate": today,
            "queueStage": stage,
            "queueReason": reason,
            "queueAmount": money(amount) if amount is not None else None,
        }

    @staticmethod
    def deduction_reviews(tx, *, account, settlement, batch=None, source_facts=None):
        item = settlement
        source_warnings = []
        rows = (
            tx.deductions(item["id"]) if batch is None else batch["deductions"].get(item["id"], [])
        )
        deductions = [
            {
                **_line_view(row),
                "sources": [
                    _source_view(source)
                    for source in (
                        tx.deduction_sources(row["id"])
                        if batch is None
                        else batch["sources"].get(row["id"], [])
                    )
                ],
                "evidence": [
                    _evidence_view(link)
                    for link in (
                        tx.evidence("security_deposit_deduction", row["id"])
                        if batch is None
                        else batch["files"].get(row["id"], [])
                    )
                ],
            }
            for row in rows
        ]
        for deduction in deductions:
            issues = []
            sources = deduction["sources"]
            files = [link for link in deduction["evidence"] if not link["archivedAt"]]
            draft = item["status"] == "draft"
            for source in sources:
                key = (source["sourceKind"], source["sourceId"])
                current = tx.source_context(*key) if batch is None else batch["contexts"].get(key)
                if source_facts is not None:
                    source_facts[source["id"]] = current
                source["sourceHref"] = _deduction_source_href(source, current)
                if current is None:
                    source_warnings.append(f"missing_source:{source['id']}")
                elif not current["active"]:
                    source_warnings.append(f"historical_source:{source['id']}")
                if draft:
                    _refresh_source_amount(current, source)
                    problem = _deduction_source_problem(
                        tx,
                        account,
                        deduction["id"],
                        _SourceReview(
                            source={
                                "source_kind": source["sourceKind"],
                                "source_id": source["sourceId"],
                                "historical_confirmed": source["historicalConfirmed"],
                                "duplicate_use_confirmed": source["duplicateUseConfirmed"],
                            },
                            current=current,
                        ),
                        None if batch is None else batch["expense_reuses"],
                    )
                    if problem:
                        code, message = problem
                        issues.append(
                            {
                                "code": code,
                                "label": source["sourceSummary"],
                                "message": message,
                                "blocking": True,
                            }
                        )
            _review_deduction_files(deduction, draft, files, issues, sources)
        return deductions, source_warnings

    def _settlement_view(self, tx, item):
        view = _settlement_view(item)
        view["replacedBySettlementId"] = tx.settlement_replacement(item["id"])
        account = _required(
            tx.account(item["account_id"]), "Security-deposit account was not found."
        )
        draft = item["status"] == "draft"
        source_facts = {} if draft else None
        view["deductions"], source_warnings = self.deduction_reviews(
            tx, account=account, settlement=item, source_facts=source_facts
        )
        credits = tx.credits(item["id"])
        view["credits"] = [_line_view(x) for x in credits]
        view["refunds"] = [
            _refund_view({**x, "replaced_by_refund_id": tx.refund_replacement(x["id"])})
            for x in tx.refunds(item["account_id"], active_only=False)
        ]
        view["evidence"] = [
            _evidence_view(link) for link in tx.evidence("security_deposit_settlement", item["id"])
        ]
        view["sourceWarnings"] = source_warnings
        view["inspectionWarnings"] = tx.inspection_warnings(account["lease_id"])
        captured = tx.settlement_receipt_ids(item["id"])
        all_receipts = tx.receipts(item["account_id"])
        receipts = [row for row in all_receipts if not row["voided_at"]]
        unsettled = sum(row["amount_minor"] for row in receipts if row["id"] not in captured)
        context = _required(
            tx.lease_context(account["lease_id"], account["lease_term_id"]),
            "Lease context was not found.",
        )
        received = sum(row["amount_minor"] for row in receipts)
        in_totals, out_totals = tx.transfer_totals([item["account_id"]])
        held = (
            received + in_totals.get(item["account_id"], 0) - out_totals.get(item["account_id"], 0)
        )
        refunded = sum(
            int(row["amount"].replace(".", "")) for row in view["refunds"] if not row["voidedAt"]
        )

        def receipt_summary(row):
            return {
                "id": row["id"],
                "receivedOn": row["received_on"],
                "amount": money(row["amount_minor"]),
                "payer": row["received_from_name"],
            }

        view.update(
            unsettledReceiptAmount=money(unsettled),
            leaseId=account["lease_id"],
            leasePartyIds=sorted(set(tx.participants(account["lease_id"]))),
            propertyName=context["propertyName"],
            rentalName=context["rentalName"],
            actualMoveOutOn=context["actualMoveOutOn"],
            leaseStartsOn=context["leaseStartsOn"],
            leaseEndsOn=context["leaseEndsOn"],
            propertyTimeZone=context["timeZone"],
            proposedReceiptTotal=money(held) if draft else None,
            approvalBlockers=draft_approval_blockers(
                context,
                item,
                view["deductions"],
                credits,
                DepositTotals(received=held, refunded=refunded),
            )
            if draft
            else [],
            includedReceipts=[
                receipt_summary(row)
                for row in (receipts if draft else all_receipts)
                if draft or row["id"] in captured
            ],
            receiptsOutsideApproval=[
                receipt_summary(row)
                for row in receipts
                if item["approved_at"] and row["id"] not in captured
            ],
        )
        view["approvalFingerprint"] = (
            sha256(
                dumps(
                    {
                        "proposal": view,
                        "leaseStatus": context["status"],
                        "sourceFacts": source_facts,
                    },
                    sort_keys=True,
                    default=str,
                ).encode()
            ).hexdigest()
            if draft
            else None
        )
        view["accountActivityAsOf"] = _stamp(self.now())
        view["refundVoidBlockedBySettlementId"] = next(
            (row["id"] for row in tx.settlements(account["id"]) if row["status"] == "completed"),
            None,
        )
        return view

    def _audit(self, tx, deposit_change: _DepositChange, correlation):
        tx.record_change(
            entity_type=deposit_change.entity_type,
            entity_id=deposit_change.entity_id,
            action=deposit_change.action,
            before=deposit_change.before,
            after=deposit_change.after,
            reason=None,
            correlation_id=correlation,
        )


def _expense_evidence_amount(source):
    return max(0, source["amountMinor"] - source["refundedMinor"]) if source["active"] else 0


def _reviewed_source_summary(kind, source):
    if kind == "expense":
        whole, cents = divmod(_expense_evidence_amount(source), 100)
        return f"{source['summary']} · reviewed net amount USD {whole:,}.{cents:02d}"
    return source["summary"]


def _deduction_source_problem(
    tx, account, deduction_id, source_review: _SourceReview, expense_reuses=None
):
    if source_review.current is None:
        return "source_unavailable", "The linked source is unavailable."
    if any(
        source_review.current.get(key) not in {None, account[field]}
        for key, field in (
            ("leaseId", "lease_id"),
            ("propertyId", "property_id"),
            ("spaceId", "space_id"),
        )
    ):
        return "source_ineligible", "This source no longer belongs to this deposit account."
    if not source_review.current["active"] and not source_review.source["historical_confirmed"]:
        return "source_ineligible", "This source is now historical. Review it again or replace it."
    if (
        source_review.source["source_kind"] == "expense"
        and not source_review.source["duplicate_use_confirmed"]
        and (
            tx.expense_source_used_elsewhere(source_review.source["source_id"], deduction_id)
            if expense_reuses is None
            else (source_review.source["source_id"], deduction_id) in expense_reuses
        )
    ):
        return "source_ineligible", "This expense is used on another deduction. Review its reuse."
    return None


def _required(item, message):
    if item is None:
        raise FinanceNotFoundError(message)
    return item


def _stamp(value):
    return value.astimezone(UTC).isoformat()


def _aggregate_fingerprint(owner_id, fingerprint):
    return sha256(f"{owner_id}:{fingerprint}".encode()).hexdigest()


def _camel(values):
    return {
        key.split("_")[0] + "".join(part.title() for part in key.split("_")[1:]): value
        for key, value in values.items()
        if key not in {"request_fingerprint"}
    }


def _deduction_source_href(source, current):
    if current is None:
        return None
    kind = source["sourceKind"]
    if kind == "expense":
        return f"/money?record=expense&id={source['sourceId']}"
    if kind == "rent_expectation":
        return f"/money?record=expectation&id={source['sourceId']}"
    if kind == "late_fee_assessment":
        return f"/money?tab=rent&leaseId={current['leaseId']}"
    if kind == "inspection_observation":
        return f"/inspections/{current['reportId']}"
    return f"/leases/{current['leaseId']}#condition-reports"


def _settlement_timing_problem(context, settlement):
    early = context["status"] not in {"ended", "terminated", "void"} or (
        context["status"] != "void" and not context["actualMoveOutOn"]
    )
    if early and settlement["eligibility_override_reason"] is None:
        return "This settlement timing requires explicit eligibility confirmation and reason."
    if (
        context["actualMoveOutOn"]
        and settlement["settlement_due_on"] < context["actualMoveOutOn"]
        and settlement["deadline_override_reason"] is None
    ):
        return "An early deadline requires confirmation and reason."
    return None


def draft_approval_blockers(
    context, settlement, deductions, credits, deposit_totals: DepositTotals
):
    blockers = [
        {
            "description": line["description"],
            "deductionId": line["id"],
            "message": "Review supporting evidence for this deduction.",
        }
        for line in deductions
        if any(issue["blocking"] for issue in line["evidenceIssues"])
    ]
    timing = _settlement_timing_problem(context, settlement)
    credit_total = sum(line["amount_minor"] for line in credits)
    deduction_total = sum(int(line["amount"].replace(".", "")) for line in deductions)
    proposed = deposit_totals.received + credit_total - deduction_total
    if timing:
        blockers.append(
            {"description": "Settlement timing", "deductionId": None, "message": timing}
        )
    if deposit_totals.refunded > max(0, proposed):
        blockers.append(
            {
                "description": "Proposed refund",
                "deductionId": None,
                "message": "The proposed refund is less than the refunds already recorded.",
            }
        )
    if max(deposit_totals.received, credit_total, deduction_total, abs(proposed)) > 9_999_999_999:
        blockers.append(
            {
                "description": "Settlement totals",
                "deductionId": None,
                "message": "The settlement totals exceed the supported amount.",
            }
        )
    return blockers


def draft_queue_review_reason(blockers):
    if any(issue["deductionId"] for issue in blockers):
        return "review_evidence"
    if blockers:
        return "review_draft"
    return None


def deposit_queue_step(
    context, settlement, replacement, deposit_balances: DepositBalances, draft_review_reason
):
    if settlement:
        return _settlement_step(draft_review_reason, settlement, deposit_balances)
    if replacement:
        return "needs_review", "replace_settlement", deposit_balances.refunded
    eligible = context["status"] == "void" or (
        context["status"] in {"ended", "terminated"} and context["actualMoveOutOn"]
    )
    if eligible:
        return "ready_for_settlement", "prepare_settlement", deposit_balances.received
    if deposit_balances.variance > 0:
        return "needs_review", "received_overage", deposit_balances.variance
    if context["status"] == "executed" and deposit_balances.variance < 0:
        return "to_collect", "record_payment", -deposit_balances.variance
    return "holding", "view_account", deposit_balances.received


def _account_view(item):
    return {
        "id": item["id"],
        "leaseId": item["lease_id"],
        "leaseTermId": item["lease_term_id"],
        "propertyId": item["property_id"],
        "spaceId": item["space_id"],
        "agreedAmount": money(item["agreed_amount_minor"]),
        "currencyCode": item["currency_code"],
        "createdAt": item["created_at"],
        "updatedAt": item["updated_at"],
    }


def _receipt_view(item):
    return {
        "id": item["id"],
        "accountId": item["account_id"],
        "idempotencyKey": item["idempotency_key"],
        "receivedOn": item["received_on"],
        "amount": money(item["amount_minor"]),
        "currencyCode": item["currency_code"],
        "receivedFromPartyId": item["received_from_party_id"],
        "receivedFromName": item["received_from_name"],
        "receivedByKind": item["received_by_kind"],
        "receivedByPartyId": item["received_by_party_id"],
        "receivedByName": item["received_by_name"],
        "reference": item["reference"],
        "notes": item["notes"],
        "replacesReceiptId": item["replaces_receipt_id"],
        "replacedByReceiptId": item.get("replaced_by_receipt_id"),
        "voidedAt": item["voided_at"],
        "voidReason": item["void_reason"],
        "reversalKind": item.get("reversal_kind"),
        "returnedOn": item.get("returned_on"),
        "createdAt": item["created_at"],
        "lifecycleStatus": "voided" if item["voided_at"] else "active",
    }


def _settlement_view(item):
    return {
        "id": item["id"],
        "accountId": item["account_id"],
        "status": item["status"],
        "settlementDueOn": item["settlement_due_on"],
        "legalRuleReference": item["legal_rule_reference"],
        "reviewNotes": item["review_notes"],
        "eligibilityOverrideReason": item["eligibility_override_reason"],
        "deadlineOverrideReason": item["deadline_override_reason"],
        "receiptTotal": money(item["receipt_total_minor"]),
        "creditTotal": money(item["credit_total_minor"]),
        "deductionTotal": money(item["deduction_total_minor"]),
        "refundDue": money(item["refund_due_minor"]),
        "tenantOwes": money(item.get("tenant_owes_minor")),
        "deficiencyAcknowledged": bool(item.get("deficiency_acknowledged", 0)),
        "forwardingAddress": item.get("forwarding_address"),
        "noticeSentOn": item.get("notice_sent_on"),
        "noticeDeliveryMethod": item.get("notice_delivery_method"),
        "noticeReference": item.get("notice_reference"),
        "disputeStatus": item.get("dispute_status") or "none",
        "disputeRecordedOn": item.get("dispute_recorded_on"),
        "disputeNotes": item.get("dispute_notes"),
        "disputeResolvedOn": item.get("dispute_resolved_on"),
        "replacesSettlementId": item["replaces_settlement_id"],
        "approvedAt": item["approved_at"],
        "completedAt": item["completed_at"],
        "voidedAt": item["voided_at"],
        "voidReason": item["void_reason"],
        "createdAt": item["created_at"],
        "updatedAt": item["updated_at"],
    }


def _refund_view(item):
    return {
        "id": item["id"],
        "accountId": item["account_id"],
        "authorizedBySettlementId": item["authorized_by_settlement_id"],
        "idempotencyKey": item["idempotency_key"],
        "recipientPartyId": item["recipient_party_id"],
        "recipientName": item["recipient_name"],
        "paidOn": item["paid_on"],
        "amount": money(item["amount_minor"]),
        "currencyCode": item["currency_code"],
        "reference": item["reference"],
        "notes": item["notes"],
        "recipientOverrideReason": item["recipient_override_reason"],
        "replacesRefundId": item["replaces_refund_id"],
        "replacedByRefundId": item.get("replaced_by_refund_id"),
        "voidedAt": item["voided_at"],
        "voidReason": item["void_reason"],
        "deliveryStatus": item.get("delivery_status") or "issued",
        "deliveryStatusUpdatedOn": item.get("delivery_status_updated_on"),
        "deliveryStatusNotes": item.get("delivery_status_notes"),
        "createdAt": item["created_at"],
        "lifecycleStatus": "voided" if item["voided_at"] else "active",
    }


def _transfer_view(item):
    return {
        "id": item["id"],
        "fromAccountId": item["from_account_id"],
        "toAccountId": item["to_account_id"],
        "fromLeaseId": item["from_lease_id"],
        "toLeaseId": item["to_lease_id"],
        "idempotencyKey": item["idempotency_key"],
        "amount": money(item["amount_minor"]),
        "currencyCode": item["currency_code"],
        "transferredOn": item["transferred_on"],
        "notes": item["notes"],
        "voidedAt": item["voided_at"],
        "voidReason": item["void_reason"],
        "createdAt": item["created_at"],
    }


def _line_view(item):
    view = {
        key.split("_")[0] + "".join(part.title() for part in key.split("_")[1:]): value
        for key, value in item.items()
        if key not in {"amount_minor", "calculator_principal_minor", "calculated_amount_minor"}
    }
    view["amount"] = money(item["amount_minor"])
    if "calculator_principal_minor" in item:
        view["calculatorPrincipal"] = money(item["calculator_principal_minor"])
        view["calculatedAmount"] = money(item["calculated_amount_minor"])
    return view


def _source_view(item):
    view = _camel(item)
    view["outstandingAmount"] = money(item["outstanding_amount_minor"])
    view.pop("outstandingAmountMinor", None)
    return view


def _evidence_view(item):
    return {
        "linkId": item["id"],
        "fileId": item["file_id"],
        "purpose": item["purpose"],
        "createdAt": item["created_at"],
        "archivedAt": item["archived_at"],
        "archiveReason": item["archive_reason"],
        "originalName": item["original_name"],
        "mediaType": item["media_type"],
        "sizeBytes": item["size_bytes"],
        "contentSha256": item["content_sha256"],
        "storageState": item["storage_state"],
        "available": item["storage_state"] == "available",
        "verifiedAt": item["verified_at"],
    }


def _copy_deduction_files(correlation_id, line_copy: _LineCopy, remaining_files, stamp, tx):
    for link in tx.evidence("security_deposit_deduction", line_copy.old["id"]):
        if link["id"] not in remaining_files:
            continue
        if link["archived_at"] or link["storage_state"] != "available":
            raise FinanceConflictError(
                f"The selected file for {line_copy.old['description']} is unavailable. Review the evidence and try again."
            )
        tx.copy_deduction_file(
            link,
            link_id=str(uuid4()),
            deduction_id=line_copy.line["id"],
            stamp=stamp,
            correlation_id=correlation_id,
        )
        remaining_files.remove(link["id"])


def _validate_patch_fields(deadline_override_confirmed, fields, settlement_due_on):
    allowed = {
        "settlement_due_on",
        "legal_rule_reference",
        "review_notes",
        "deadline_override_confirmed",
        "deadline_override_reason",
    }
    if not fields or not fields <= allowed:
        raise FinanceError("At least one valid settlement field is required.")
    if deadline_override_confirmed is not None and type(deadline_override_confirmed) is not bool:
        raise FinanceError("Deadline override confirmation must be boolean.")
    if "settlement_due_on" in fields:
        from app.modules.finance.domain.expense_models import local_date

        settlement_due_on = local_date(settlement_due_on, "Settlement due date")
    return settlement_due_on


def _settlement_text(deadline_override_reason, fields, legal_rule_reference, review_notes):
    def _clean_text(value: str | None, field_label: str, max_length: int) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise FinanceError(f"{field_label} must be text.")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > max_length:
            raise FinanceError(f"{field_label} must be at most {max_length} characters.")
        return cleaned

    cleaned_rule = (
        _clean_text(legal_rule_reference, "Legal rule reference", 500)
        if "legal_rule_reference" in fields
        else None
    )
    cleaned_notes = (
        _clean_text(review_notes, "Review notes", 4000) if "review_notes" in fields else None
    )
    cleaned_deadline_reason = (
        _clean_text(deadline_override_reason, "Deadline override reason", 1000)
        if "deadline_override_reason" in fields
        else None
    )
    return cleaned_rule, cleaned_notes, cleaned_deadline_reason


def _validate_source_selection(
    apply_to_ledger, duplicate_use_confirmed, historical_confirmed, source_kind, historical_reason
):
    if source_kind not in {
        "inspection_comparison",
        "inspection_observation",
        "rent_expectation",
        "expense",
        "late_fee_assessment",
    }:
        raise FinanceError("Deduction source kind is invalid.")
    if (
        type(historical_confirmed) is not bool
        or type(duplicate_use_confirmed) is not bool
        or type(apply_to_ledger) is not bool
    ):
        raise FinanceError("Source confirmations must be boolean.")
    if apply_to_ledger and source_kind not in {"rent_expectation", "late_fee_assessment"}:
        raise FinanceError(
            "Only rent expectations and late-fee assessments can be applied to the ledger."
        )
    if (historical_reason is not None) != historical_confirmed:
        raise FinanceError("Historical source confirmation and reason must be supplied together.")
    if historical_reason is not None:
        historical_reason = historical_reason.strip()
        if not 1 <= len(historical_reason) <= 1000:
            raise FinanceError("Historical source reason must be between 1 and 1000 characters.")
    return historical_reason


def _approved_receipt_total(account, receipts, tx, zero_dollar_closure_confirmed):
    captured_transfers = tx.transfers_for_account(account["id"])
    transferred_net = sum(
        row["amount_minor"] if row["to_account_id"] == account["id"] else -row["amount_minor"]
        for row in captured_transfers
    )
    receipt_total = sum(row["amount_minor"] for row in receipts) + transferred_net
    if receipt_total <= 0 and not zero_dollar_closure_confirmed:
        raise FinanceConflictError("Zero-dollar closure requires explicit confirmation.")
    return receipt_total, captured_transfers


def _approval_sources(deduction, tx):
    sources = tx.deduction_sources(deduction["id"])
    if not sources and not tx.deduction_has_file_evidence(deduction["id"]):
        raise FinanceConflictError("Every deduction requires at least one source before approval.")
    if sum(bool(source.get("apply_to_ledger")) for source in sources) > 1:
        raise FinanceConflictError("Only one source per deduction can apply to the ledger.")
    return sources


def _settlement_balance(
    settlement_lines: _SettlementLines, deficiency_acknowledged, old, receipt_total, tx
):
    credit_total = sum(row["amount_minor"] for row in settlement_lines.credits)
    deduction_total = sum(row["amount_minor"] for row in settlement_lines.deductions)
    net_balance = receipt_total + credit_total - deduction_total
    if net_balance < 0:
        if not deficiency_acknowledged:
            raise FinanceConflictError(
                "Deductions exceed held receipts and credits. Acknowledge the tenant deficiency balance to approve."
            )
        refund_due = 0
        tenant_owes = -net_balance
    else:
        refund_due = net_balance
        tenant_owes = 0
    if any(
        total > 9_999_999_999
        for total in (receipt_total, credit_total, deduction_total, refund_due, tenant_owes)
    ):
        raise FinanceConflictError("Settlement totals cannot exceed 9,999,999,999 cents.")
    active_refunds = sum(
        row["amount_minor"] for row in tx.refunds(old["account_id"], active_only=True)
    )
    if active_refunds > refund_due:
        raise FinanceConflictError("Refund due cannot be less than active refunds.")
    return credit_total, deduction_total, refund_due, tenant_owes


def _validate_carryover(transfer_terms: _TransferTerms, confirmed, notes):
    from app.modules.finance.domain.expense_models import local_date

    if type(confirmed) is not bool or not confirmed:
        raise FinanceError("Deposit carryover confirmation is required.")
    if transfer_terms.from_lease_id == transfer_terms.to_lease_id:
        raise FinanceConflictError("Cannot carry over a deposit to the same lease.")
    if (
        type(transfer_terms.amount_minor) is not int
        or not 1 <= transfer_terms.amount_minor <= 9_999_999_999
    ):
        raise FinanceError("Carryover amount must be greater than zero.")
    transferred_on = local_date(transfer_terms.transferred_on, "Transfer date")
    cleaned_notes = notes.strip() if isinstance(notes, str) and notes.strip() else None
    if cleaned_notes and len(cleaned_notes) > 1000:
        raise FinanceError("Transfer notes must be at most 1000 characters.")
    return transferred_on, cleaned_notes


def _refresh_source_amount(current, source):
    if current is not None:
        if source["sourceKind"] == "rent_expectation":
            source["reviewedAmount"] = source["outstandingAmount"]
            source["outstandingAmount"] = money(current["outstandingAmountMinor"])
            source["currentAmount"] = source["outstandingAmount"] if current["active"] else "0.00"
        elif source["sourceKind"] == "expense":
            source["currentAmount"] = money(_expense_evidence_amount(current))


def _review_deduction_files(deduction, draft, files, issues, sources):
    if draft:
        if not sources and not files:
            issues.append(
                {
                    "code": "missing",
                    "label": None,
                    "message": "Add supporting evidence before approval.",
                    "blocking": True,
                }
            )
        has_available_file = any(link["available"] for link in files)
        for link in files:
            if not link["available"]:
                issues.append(
                    {
                        "code": "file_unavailable",
                        "label": link["originalName"],
                        "message": "The attached file is unavailable.",
                        "blocking": not sources and not has_available_file,
                    }
                )
    deduction["evidenceIssues"] = issues


def _settlement_step(draft_review_reason, settlement, balances: DepositBalances):
    received, refunded = balances.received, balances.refunded
    remaining, unsettled = balances.remaining, balances.unsettled
    status = settlement["status"]
    if status == "draft":
        if draft_review_reason:
            return "needs_review", draft_review_reason, received
        return "ready_for_settlement", "continue_settlement", received
    if unsettled:
        return "needs_review", "additional_receipts", unsettled
    if remaining < 0:
        return "needs_review", "excess_refunds", -remaining
    if status == "completed":
        if settlement.get("dispute_status") == "open":
            return "needs_review", "open_dispute", refunded
        if remaining:
            return "needs_review", "completed_balance", remaining
        return "completed", "view_completed", refunded
    if settlement.get("dispute_status") == "open":
        return "needs_review", "open_dispute", remaining or refunded
    if remaining:
        return "refund_due", "record_refund", remaining
    return "ready_to_complete", "complete_settlement", refunded
