"""Transaction-aware Finance activity reader for lease void guards."""

from __future__ import annotations

from typing import Any

from sqlalchemy import exists, or_, select

from app.modules.finance.infrastructure.sqlalchemy_models import (
    PrepaidCheckModel,
    RentExpectationModel,
    RentReceiptModel,
    SecurityDepositAccountModel,
    SecurityDepositReceiptModel,
    SecurityDepositSettlementModel,
)


class SQLiteLeaseFinanceActivityReader:
    """Reports whether a lease has active (non-voided) rent or deposit activity."""

    def has_rent_expectations(self, connection: Any, lease_id: str) -> bool:
        row = connection.execute(
            select(RentExpectationModel.id)
            .where(
                RentExpectationModel.lease_id == lease_id,
                RentExpectationModel.voided_at.is_(None),
            )
            .limit(1)
        ).first()
        return row is not None

    def has_active_financial_activity(self, connection: Any, lease_id: str) -> bool:
        rent_row = connection.execute(
            select(RentReceiptModel.id)
            .where(
                RentReceiptModel.lease_id == lease_id,
                RentReceiptModel.voided_at.is_(None),
            )
            .limit(1)
        ).first()
        if rent_row is not None:
            return True
        deposit_row = connection.execute(
            select(SecurityDepositReceiptModel.id)
            .join(
                SecurityDepositAccountModel,
                SecurityDepositReceiptModel.account_id == SecurityDepositAccountModel.id,
            )
            .where(
                SecurityDepositAccountModel.lease_id == lease_id,
                SecurityDepositReceiptModel.voided_at.is_(None),
            )
            .limit(1)
        ).first()
        return deposit_row is not None

    def has_move_out_financial_dependencies(self, connection: Any, lease_id: str) -> bool:
        return bool(
            connection.execute(
                select(
                    or_(
                        exists(
                            select(PrepaidCheckModel.id).where(
                                PrepaidCheckModel.lease_id == lease_id,
                                PrepaidCheckModel.status == "scheduled",
                            )
                        ),
                        exists(
                            select(SecurityDepositSettlementModel.id)
                            .join(
                                SecurityDepositAccountModel,
                                SecurityDepositSettlementModel.account_id
                                == SecurityDepositAccountModel.id,
                            )
                            .where(
                                SecurityDepositAccountModel.lease_id == lease_id,
                                SecurityDepositSettlementModel.status != "voided",
                            )
                        ),
                    )
                )
            ).scalar_one()
        )
