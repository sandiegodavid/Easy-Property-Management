"""Transaction-aware Finance activity reader for lease void guards."""

from __future__ import annotations

from typing import Any

from sqlalchemy import exists, select

from app.modules.finance.infrastructure.sqlalchemy_models import (
    SecurityDepositTransferModel,
    PrepaidCheckModel,
    RentExpectationModel,
    RentReceiptModel,
    SecurityDepositAccountModel,
    SecurityDepositReceiptModel,
    SecurityDepositSettlementModel,
)


def _active_transfers(lease_id):
    transfer = SecurityDepositTransferModel
    return select(transfer.id).where(
        transfer.voided_at.is_(None),
        (transfer.from_lease_id == lease_id) | (transfer.to_lease_id == lease_id),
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
        return (
            deposit_row is not None
            or connection.execute(_active_transfers(lease_id).limit(1)).first() is not None
        )

    def move_out_financial_dependencies(self, connection: Any, lease_id: str) -> list[str]:
        account = SecurityDepositAccountModel
        receipt = SecurityDepositReceiptModel
        settlement = SecurityDepositSettlementModel
        checks = {
            "deposit_transfers": _active_transfers(lease_id),
            "rent_charges": select(RentExpectationModel.id).where(
                RentExpectationModel.lease_id == lease_id,
                RentExpectationModel.voided_at.is_(None),
            ),
            "rent_receipts": select(RentReceiptModel.id).where(
                RentReceiptModel.lease_id == lease_id, RentReceiptModel.voided_at.is_(None)
            ),
            "scheduled_checks": select(PrepaidCheckModel.id).where(
                PrepaidCheckModel.lease_id == lease_id, PrepaidCheckModel.status == "scheduled"
            ),
            "deposit_receipts": select(receipt.id)
            .join(account, receipt.account_id == account.id)
            .where(account.lease_id == lease_id, receipt.voided_at.is_(None)),
            "deposit_settlements": select(settlement.id)
            .join(account, settlement.account_id == account.id)
            .where(account.lease_id == lease_id, settlement.status != "voided"),
        }
        row = (
            connection.execute(
                select(*(exists(query).label(code) for code, query in checks.items()))
            )
            .mappings()
            .one()
        )
        return [code for code, present in row.items() if present]
