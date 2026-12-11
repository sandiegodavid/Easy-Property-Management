"""Finance-owned transaction facts used by FILE-001 evidence policies."""

from __future__ import annotations

from sqlalchemy import select, text

from app.modules.finance.infrastructure.sqlalchemy_models import (
    ExpenseModel,
    SecurityDepositDeductionModel,
    SecurityDepositReceiptModel,
    SecurityDepositRefundModel,
    SecurityDepositSettlementModel,
)


class SQLiteExpenseFileLinkFacts:
    def active_replacement_predecessor(self, connection, expense_id):
        return connection.scalar(
            select(ExpenseModel.replaces_expense_id).where(
                ExpenseModel.id == expense_id, ExpenseModel.voided_at.is_(None)
            )
        )

    def expense_exists(self, connection, entity_id: str) -> bool:
        return (
            connection.execute(
                select(ExpenseModel.id).where(ExpenseModel.id == entity_id).limit(1)
            ).first()
            is not None
        )


class SQLiteDepositFileLinkFacts:
    _models = {
        "security_deposit_receipt": SecurityDepositReceiptModel,
        "security_deposit_deduction": SecurityDepositDeductionModel,
        "security_deposit_refund": SecurityDepositRefundModel,
        "security_deposit_settlement": SecurityDepositSettlementModel,
    }

    def exists(self, connection, entity_type: str, entity_id: str) -> bool:
        model = self._models.get(entity_type)
        return (
            model is not None
            and connection.execute(select(model.id).where(model.id == entity_id).limit(1)).first()
            is not None
        )

    def deduction_deleted_after_archive(self, connection, deduction_id, archived_at):
        return bool(
            connection.scalar(
                text(
                    "SELECT 1 FROM audit_events WHERE entity_type='security_deposit_deduction' "
                    "AND entity_id=:id AND action='deleted' AND before_snapshot IS NOT NULL "
                    "AND julianday(occurred_at) >= julianday(:archived) LIMIT 1"
                ),
                {"id": deduction_id, "archived": archived_at},
            )
        )

    def deduction_settlement_status(self, connection, deduction_id: str) -> str | None:
        return connection.scalar(
            select(SecurityDepositSettlementModel.status)
            .join(
                SecurityDepositDeductionModel,
                SecurityDepositDeductionModel.settlement_id == SecurityDepositSettlementModel.id,
            )
            .where(SecurityDepositDeductionModel.id == deduction_id)
            .limit(1)
        )
