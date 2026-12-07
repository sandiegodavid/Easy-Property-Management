"""SQL counterpart to the current Finance rent balance projection."""

from sqlalchemy import case, func, select

from app.modules.finance.infrastructure.sqlalchemy_models import RentExpectationAdjustmentModel


def adjusted_rent(expectation, local_day):
    adjustment = RentExpectationAdjustmentModel.__table__
    net_adjustment = (
        select(
            func.coalesce(
                func.sum(
                    case(
                        (adjustment.c.adjustment_kind == "charge", adjustment.c.amount_minor),
                        else_=-adjustment.c.amount_minor,
                    )
                ),
                0,
            )
        )
        .where(
            adjustment.c.expectation_id == expectation.c.id,
            adjustment.c.voided_at.is_(None),
            adjustment.c.effective_on <= local_day,
        )
        .correlate_except(adjustment)
        .scalar_subquery()
    )
    return expectation.c.expected_amount_minor + net_adjustment
