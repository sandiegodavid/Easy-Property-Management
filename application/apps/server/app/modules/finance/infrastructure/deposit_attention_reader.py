"""Deposit work on the caller-owned Home read snapshot."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from app.modules.finance.application.deposit_service import (
    DepositBalances,
    DepositService,
    DepositTotals,
    deposit_queue_step,
    draft_approval_blockers,
    draft_queue_review_reason,
)
from app.modules.finance.infrastructure.command_models import FinanceCommandRevisionModel
from app.modules.finance.infrastructure.deposit_balances import active_transfer_totals
from app.modules.finance.infrastructure.deposit_unit_of_work import _Transaction
from app.modules.finance.infrastructure.sqlalchemy_models import (
    SecurityDepositAccountModel,
    SecurityDepositReceiptModel,
    SecurityDepositRefundModel,
    SecurityDepositSettlementModel,
    SecurityDepositSettlementReceiptModel,
)
from app.platform.attention_reads import (
    AttentionDate,
    AttentionFact,
    AttentionKey,
    AttentionPage,
    AttentionReasonFact,
)
from sqlalchemy import and_, func, select

SOURCE = "deposit_account"
REASON = "deposit_work"
TITLES = {
    "review_evidence": "Review deposit deduction evidence",
    "review_draft": "Review deposit settlement draft",
    "continue_settlement": "Continue deposit settlement",
    "additional_receipts": "Review new deposit receipts",
    "excess_refunds": "Review excess deposit refunds",
    "completed_balance": "Review completed settlement balance",
    "replace_settlement": "Prepare replacement deposit settlement",
    "prepare_settlement": "Prepare deposit settlement",
    "received_overage": "Review deposit overage",
    "record_refund": "Record deposit refund",
    "complete_settlement": "Complete deposit settlement",
    "open_dispute": "Review disputed deposit settlement",
}


@dataclass(frozen=True, slots=True, repr=False)
class _QueueReason:
    stage: str
    reason: str
    amount: object


@dataclass(frozen=True, slots=True, repr=False)
class _Deadline:
    due: object
    today: object
    zone: str


class SQLiteDepositAttentionReader:
    def __init__(self, locations, leases, portfolio, inspections, files):
        self.locations = locations
        self.leases = leases
        self.portfolio = portfolio
        self.inspections = inspections
        self.files = files

    def attention(self, connection, window):
        if window.source_kind not in (None, SOURCE) or window.collection not in (
            "needs_action",
            "upcoming",
        ):
            raise ValueError("Deposit attention requires a deposit work collection.")
        # Only draft evidence review needs the source-owned per-record readers.
        tx = _Transaction(
            connection, None, self.leases, self.portfolio, None, self.inspections, self.files
        )
        facts, transitions = [], []
        rows = connection.execute(_queue_query(self.locations.locations(), window)).mappings().all()
        draft_data = tx.queue_draft_evidence(
            [row["settlement_id"] for row in rows if row["settlement_status"] == "draft"]
        )
        for row in rows:
            settlement = (
                {field: row[f"settlement_{field}"] for field in SETTLEMENT_FIELDS}
                if row["settlement_id"]
                else None
            )
            replacement_id = row["replacement_id"]
            zone = row["time_zone"]
            today = window.as_of.astimezone(ZoneInfo(zone)).date()
            context = {"status": row["lease_status"], "actualMoveOutOn": row["actual_move_out_on"]}
            received, refunded = row["held"], row["refunded"]
            draft = settlement is not None and settlement["status"] == "draft"
            blockers = []
            if draft:
                deductions, _ = DepositService.deduction_reviews(
                    tx, account=row, settlement=settlement, batch=draft_data
                )
                blockers = draft_approval_blockers(
                    context,
                    settlement,
                    deductions,
                    draft_data["credits"].get(settlement["id"], []),
                    DepositTotals(received=received, refunded=refunded),
                )
            approved = settlement["refund_due_minor"] if settlement else None
            stage, reason, amount = deposit_queue_step(
                context,
                settlement,
                replacement_id,
                DepositBalances(
                    variance=row["collected"] - row["agreed_amount_minor"],
                    received=received,
                    refunded=refunded,
                    unsettled=row["unsettled"],
                    remaining=approved - refunded if approved is not None else None,
                ),
                draft_queue_review_reason(blockers),
            )
            if reason not in TITLES:
                continue
            deadline = settlement["settlement_due_on"] if settlement else row["replacement_due"]
            due = (
                date.fromisoformat(deadline)
                if deadline and row["settlement_status"] != "completed"
                else None
            )
            deadline_only = reason == "continue_settlement"
            _track_deadline(
                deadline_only, _Deadline(due=due, today=today, zone=zone), transitions, window
            )
            upcoming = deadline_only and due is not None and due > today
            if window.collection == "upcoming":
                if not upcoming or due - today > timedelta(days=window.horizon_days):
                    continue
                priority, band = 0, "future"
            elif upcoming:
                continue
            elif due is not None and due < today:
                priority, band = 1, "overdue"
            elif due == today:
                priority, band = 2, "today"
            else:
                priority, band = 3, "review"
            facts.append(
                _fact(
                    row,
                    _QueueReason(stage=stage, reason=reason, amount=amount),
                    due,
                    priority,
                    band,
                )
            )
        counts = Counter(fact.reasons[0].priority for fact in facts)
        page = AttentionPage(
            matching_total=len(facts),
            candidates=tuple(
                sorted(
                    (fact for fact in facts if window.after is None or fact.key > window.after),
                    key=lambda fact: fact.key,
                )[: window.limit + 1]
            ),
            next_transition_at=min(transitions, default=None),
            priority_counts=tuple(counts.items()),
            reason_counts=((REASON, len(facts)),) if facts else (),
        )
        page.validate_window(window)
        return page


def _midnight(day, zone):
    return datetime.combine(day, time.min, tzinfo=ZoneInfo(zone)).astimezone(UTC)


def _fact(row, queue_reason: _QueueReason, due, priority, band):
    zone = row["time_zone"]
    deadline = AttentionDate(zone, on=due) if due else None
    at = datetime.fromisoformat(row["updated_at"])
    target = row["settlement_id"] or row["replacement_id"]
    show_amount = (
        queue_reason.amount is not None
        and queue_reason.amount > 0
        and queue_reason.reason
        in {
            "record_refund",
            "additional_receipts",
            "excess_refunds",
            "received_overage",
            "completed_balance",
        }
    )
    return AttentionFact(
        AttentionKey(
            priority, _midnight(due, zone) if priority < 3 and due else at, SOURCE, row["id"]
        ),
        str(row["revision"]),
        row["settlement_status"] or queue_reason.stage,
        TITLES[queue_reason.reason],
        (AttentionReasonFact(REASON, band, SOURCE, UUID(row["id"]), deadline),),
        property_id=UUID(row["property_id"]),
        space_id=UUID(row["space_id"]),
        property_archived=row["property_state"] == "archived",
        source_deadline=deadline,
        recorded_at=at,
        outstanding_minor=queue_reason.amount if show_amount else None,
        currency="USD" if show_amount else None,
        settlement_id=UUID(target) if target else None,
    )


SETTLEMENT_FIELDS = (
    "id",
    "status",
    "settlement_due_on",
    "refund_due_minor",
    "dispute_status",
    "eligibility_override_reason",
    "deadline_override_reason",
)


def _queue_query(location, window):
    account = SecurityDepositAccountModel.__table__
    receipt = SecurityDepositReceiptModel.__table__
    refund = SecurityDepositRefundModel.__table__
    capture = SecurityDepositSettlementReceiptModel.__table__
    active = SecurityDepositSettlementModel.__table__.alias("active_settlement")
    prior = SecurityDepositSettlementModel.__table__.alias("prior_settlement")
    successor = SecurityDepositSettlementModel.__table__.alias("successor_settlement")
    revision = FinanceCommandRevisionModel.__table__
    replacement_id = (
        select(prior.c.id)
        .where(
            prior.c.account_id == account.c.id,
            prior.c.status == "voided",
            ~select(successor.c.id)
            .where(successor.c.replaces_settlement_id == prior.c.id)
            .exists(),
        )
        .order_by(prior.c.voided_at.desc(), prior.c.id.desc())
        .limit(1)
        .correlate(account)
        .scalar_subquery()
    )
    receipts = select(func.coalesce(func.sum(receipt.c.amount_minor), 0)).where(
        receipt.c.account_id == account.c.id, receipt.c.voided_at.is_(None)
    )
    inbound, outbound = active_transfer_totals(account)
    collected = receipts.scalar_subquery() + inbound
    unsettled = receipts.where(
        ~select(capture.c.receipt_id)
        .where(capture.c.settlement_id == active.c.id, capture.c.receipt_id == receipt.c.id)
        .correlate(active, receipt)
        .exists()
    )
    refunded = select(func.coalesce(func.sum(refund.c.amount_minor), 0)).where(
        refund.c.account_id == account.c.id, refund.c.voided_at.is_(None)
    )
    replacement = SecurityDepositSettlementModel.__table__.alias("replacement_source")
    statement = select(
        account,
        location.c.lease_status,
        location.c.actual_move_out_on,
        location.c.time_zone,
        location.c.property_state,
        *(active.c[field].label(f"settlement_{field}") for field in SETTLEMENT_FIELDS),
        replacement.c.id.label("replacement_id"),
        replacement.c.settlement_due_on.label("replacement_due"),
        collected.label("collected"),
        func.max(0, collected - outbound).label("held"),
        refunded.scalar_subquery().label("refunded"),
        unsettled.scalar_subquery().label("unsettled"),
        func.coalesce(revision.c.revision, 0).label("revision"),
    ).select_from(
        account.join(location, location.c.lease_id == account.c.lease_id)
        .outerjoin(active, and_(active.c.account_id == account.c.id, active.c.status != "voided"))
        .outerjoin(replacement, and_(active.c.id.is_(None), replacement.c.id == replacement_id))
        .outerjoin(
            revision, and_(revision.c.scope_kind == SOURCE, revision.c.scope_id == account.c.id)
        )
    )
    if window.property_id:
        statement = statement.where(account.c.property_id == str(window.property_id))
    if window.collection == "upcoming":
        statement = statement.where(active.c.status == "draft")
    return statement


def _track_deadline(deadline_only, deadline: _Deadline, transitions, window):
    if deadline.due is not None:
        # Even with no writes, a property's midnight can change queue membership.
        boundaries = [deadline.due]
        if deadline.due < date.max:
            boundaries.append(deadline.due + timedelta(days=1))
        if deadline_only and window.collection == "upcoming":
            boundaries.append(
                date.fromordinal(max(1, deadline.due.toordinal() - window.horizon_days))
            )
        transitions.extend(
            _midnight(day, deadline.zone) for day in boundaries if day > deadline.today
        )
