"""Positive late-fee balances on Home's caller-owned SQLite snapshot."""

from dataclasses import replace
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import case, exists, literal, select

from app.modules.finance.infrastructure.attention_reader import SQLiteRentAttentionReader
from app.modules.finance.infrastructure.late_fee_balances import with_late_fee_balance
from app.modules.finance.infrastructure.sqlalchemy_models import LateFeeAssessmentModel
from app.modules.leases.application.location_ports import LeaseLocationRelation
from app.platform.attention_reads import AttentionDate, AttentionFact, AttentionKey, AttentionPage
from app.platform.attention_reads import AttentionReasonFact
from app.platform.sql_attention_reads import attention_rows

SOURCE = "late_fee_assessment"
REASON = "unpaid_late_fee"


class SQLiteLateFeeAttentionReader:
    def __init__(self, leases: LeaseLocationRelation, rent: SQLiteRentAttentionReader):
        self.leases = leases
        self.rent = rent

    def attention(self, connection, window):
        if window.source_kind not in (None, SOURCE) or window.collection != "needs_action":
            raise ValueError("Late-fee attention requires the Needs action collection.")
        assessment = LateFeeAssessmentModel.__table__
        location = self.leases.locations()
        statement = (
            select(
                assessment.c.id,
                assessment.c.lease_id,
                assessment.c.as_of_date,
                assessment.c.assessed_at.label("sort_at"),
                location.c.property_id,
                location.c.space_id,
                location.c.time_zone,
                location.c.property_state,
                literal("needs_action").label("collection"),
                literal(3).label("sort_priority"),
                literal("review").label("priority_band"),
                literal(None).label("next_transition"),
                literal(True).label(REASON),
            )
            .select_from(
                assessment.outerjoin(location, location.c.lease_id == assessment.c.lease_id)
            )
            .where(assessment.c.voided_at.is_(None))
        )
        statement, waived, paid, remaining = with_late_fee_balance(statement)
        statement = statement.add_columns(
            waived.label("waived"),
            paid.label("paid"),
            remaining.label("remaining"),
            case((waived + paid > 0, "partially_paid"), else_="unpaid").label("status"),
        ).where(remaining > 0)
        rent = self.rent.facts(connection, replace(window, source_kind="rent_expectation"))
        grouped = select(rent.c.id).where(
            rent.c.id == assessment.c.rent_expectation_id,
            rent.c.lease_id == assessment.c.lease_id,
            rent.c.reason == "overdue",
            rent.c.outstanding_minor > 0,
        )
        statement = statement.where(~exists(grouped))
        if window.property_id:
            statement = statement.where(location.c.property_id == str(window.property_id))

        counts, rows = attention_rows(
            connection, statement.subquery("late_fee_attention"), window, SOURCE, (REASON,)
        )
        total = counts["total"]
        page = AttentionPage(
            total,
            tuple(_fact(row) for row in rows),
            priority_counts=(("review", total),) if total else (),
            reason_counts=((REASON, total),) if total else (),
        )
        page.validate_window(window)
        return page


def _fact(row):
    if not row["property_id"] or not row["space_id"] or not row["time_zone"]:
        raise ValueError("Late-fee attention requires a retained lease location.")
    assessed_at = datetime.fromisoformat(row["sort_at"])
    record_id = UUID(row["id"])
    assessed = AttentionDate(row["time_zone"], on=date.fromisoformat(row["as_of_date"]))
    return AttentionFact(
        AttentionKey(3, assessed_at, SOURCE, row["id"]),
        f"{row['waived']}:{row['paid']}:{row['remaining']}",
        row["status"],
        "Unpaid late fee",
        (AttentionReasonFact(REASON, "review", SOURCE, record_id, assessed),),
        property_id=UUID(row["property_id"]),
        space_id=UUID(row["space_id"]),
        lease_id=UUID(row["lease_id"]),
        time_zone=row["time_zone"],
        property_archived=row["property_state"] == "archived",
        recorded_at=assessed_at,
        outstanding_minor=row["remaining"],
        currency="USD",
    )
