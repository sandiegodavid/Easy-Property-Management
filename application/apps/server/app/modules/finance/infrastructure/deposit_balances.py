"""Shared active carryover expressions for deposit read projections."""

from sqlalchemy import func, select

from app.modules.finance.infrastructure.sqlalchemy_models import SecurityDepositTransferModel


def active_transfer_totals(account):
    transfer = SecurityDepositTransferModel.__table__
    return tuple(
        select(func.coalesce(func.sum(transfer.c.amount_minor), 0))
        .where(transfer.c[direction] == account.c.id, transfer.c.voided_at.is_(None))
        .correlate(account)
        .scalar_subquery()
        for direction in ("to_account_id", "from_account_id")
    )
