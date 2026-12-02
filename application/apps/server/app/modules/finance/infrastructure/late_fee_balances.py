"""Shared settlement projection for bounded late-fee queue and Home reads."""

from sqlalchemy import func, select

from app.modules.finance.infrastructure.sqlalchemy_models import (
    LateFeeAssessmentModel,
    LateFeeReceiptAllocationModel,
    LateFeeReceiptModel,
    LateFeeWaiverModel,
)


def with_late_fee_balance(statement):
    assessment_id = LateFeeAssessmentModel.id
    waivers = (
        select(
            LateFeeWaiverModel.assessment_id,
            func.sum(LateFeeWaiverModel.waived_amount_minor).label("amount"),
        )
        .group_by(LateFeeWaiverModel.assessment_id)
        .subquery()
    )
    payments = (
        select(
            LateFeeReceiptAllocationModel.assessment_id,
            func.sum(LateFeeReceiptAllocationModel.amount_minor).label("amount"),
        )
        .join(
            LateFeeReceiptModel, LateFeeReceiptModel.id == LateFeeReceiptAllocationModel.receipt_id
        )
        .where(LateFeeReceiptModel.voided_at.is_(None))
        .group_by(LateFeeReceiptAllocationModel.assessment_id)
        .subquery()
    )
    waived, paid = func.coalesce(waivers.c.amount, 0), func.coalesce(payments.c.amount, 0)
    remaining = LateFeeAssessmentModel.assessed_amount_minor - waived - paid
    statement = statement.outerjoin(waivers, waivers.c.assessment_id == assessment_id).outerjoin(
        payments, payments.c.assessment_id == assessment_id
    )
    return statement, waived, paid, remaining
