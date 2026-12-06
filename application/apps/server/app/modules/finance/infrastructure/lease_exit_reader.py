"""Bounded finance facts for a lease exit, on the calling transaction."""

from sqlalchemy import and_, case, func, or_, select

from app.modules.finance.infrastructure.sqlalchemy_models import (
    PrepaidCheckModel,
    RentExpectationModel,
    RentCoverageExtensionModel,
    SecurityDepositAccountModel,
    SecurityDepositSettlementModel,
)

PREVIEW_LIMIT = 20


def read_lease_exit(connection, lease_id, term_boundaries):
    periods = RentExpectationModel.__table__
    in_scope = (periods.c.lease_id == lease_id, periods.c.lease_term_id.in_(term_boundaries))
    active = periods.c.voided_at.is_(None)
    responsibility = case(term_boundaries, value=periods.c.lease_term_id)
    beyond_end = and_(active, periods.c.period_ends_on > responsibility)
    ordered = (periods.c.period_starts_on, periods.c.id)
    ext = RentCoverageExtensionModel.__table__
    coverage_periods = (
        select(
            periods.c.id,
            periods.c.lease_term_id,
            periods.c.period_starts_on,
            periods.c.period_ends_on,
            active.label("active"),
            beyond_end.label("beyond_end"),
        )
        .where(*in_scope)
        .union_all(
            select(
                ext.c.id,
                periods.c.lease_term_id,
                ext.c.period_starts_on,
                ext.c.period_ends_on,
                active.label("active"),
                case((active, False), else_=False).label("beyond_end"),
            )
            .join(periods, ext.c.expectation_id == periods.c.id)
            .where(*in_scope)
        )
        .subquery()
    )
    coverage_order = (coverage_periods.c.period_starts_on, coverage_periods.c.id)
    coverage_term = coverage_periods.c.lease_term_id
    # The previous maximum end also handles overlapping base and supplemental periods.
    spans = select(
        coverage_term.label("term_id"),
        coverage_periods.c.period_starts_on.label("starts_on"),
        coverage_periods.c.period_ends_on.label("ends_on"),
        coverage_periods.c.active,
        coverage_periods.c.beyond_end,
        func.min(coverage_periods.c.period_starts_on)
        .over(partition_by=coverage_term)
        .label("tracked_from"),
        func.max(case((coverage_periods.c.active, coverage_periods.c.period_ends_on)))
        .over(partition_by=coverage_term, order_by=coverage_order, rows=(None, -1))
        .label("previous_end"),
    ).subquery()
    first_gap = func.min(
        case(
            (
                and_(
                    spans.c.active,
                    spans.c.starts_on
                    > func.coalesce(
                        func.date(spans.c.previous_end, "+1 day"), spans.c.tracked_from
                    ),
                ),
                spans.c.starts_on,
            )
        )
    ).over(partition_by=spans.c.term_id)
    coverage = select(spans, first_gap.label("first_gap")).subquery()
    facts = connection.execute(
        select(
            coverage.c.term_id,
            func.min(coverage.c.tracked_from).label("tracked_from"),
            func.max(
                case(
                    (
                        and_(
                            coverage.c.active,
                            or_(
                                coverage.c.first_gap.is_(None),
                                coverage.c.starts_on < coverage.c.first_gap,
                            ),
                        ),
                        coverage.c.ends_on,
                    )
                )
            ).label("covered_through"),
            func.sum(case((coverage.c.beyond_end, 1), else_=0)).label("charges_beyond_end"),
        ).group_by(coverage.c.term_id)
    ).mappings()
    term_facts = {row["term_id"]: dict(row) for row in facts}
    affected_ids = list(
        connection.execute(
            select(periods.c.id)
            .where(*in_scope, beyond_end)
            .order_by(*ordered)
            .limit(PREVIEW_LIMIT)
        ).scalars()
    )

    checks = PrepaidCheckModel.__table__
    scheduled = (checks.c.lease_id == lease_id, checks.c.status == "scheduled")
    check_count = connection.execute(
        select(func.count()).select_from(checks).where(*scheduled)
    ).scalar_one()
    check_ids = list(
        connection.execute(
            select(checks.c.id)
            .where(*scheduled)
            .order_by(checks.c.check_dated_on, checks.c.id)
            .limit(PREVIEW_LIMIT)
        ).scalars()
    )

    account, settlement = (
        SecurityDepositAccountModel.__table__,
        SecurityDepositSettlementModel.__table__,
    )
    deposit = (
        connection.execute(
            select(
                account.c.id.label("accountId"),
                settlement.c.id.label("settlementId"),
                settlement.c.status.label("settlementStatus"),
            )
            .select_from(
                account.outerjoin(
                    settlement,
                    and_(settlement.c.account_id == account.c.id, settlement.c.status != "voided"),
                )
            )
            .where(account.c.lease_id == lease_id)
            .order_by(settlement.c.created_at.desc(), settlement.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )

    return {
        "term_facts": term_facts,
        "affectedPeriodIds": affected_ids,
        "scheduledChecks": check_count,
        "scheduledCheckIds": check_ids,
        "deposit": dict(deposit) if deposit is not None else None,
    }
