"""Owner report provenance for Finance receipt detail reads."""

from sqlalchemy import select

from app.modules.owner_accounting.infrastructure.sqlalchemy_models import OwnerRentReportModel


def report_ids_for_verified_receipt(connection, receipt_id: str) -> list[str]:
    return list(
        connection.scalars(
            select(OwnerRentReportModel.id)
            .where(OwnerRentReportModel.verified_receipt_id == receipt_id)
            .order_by(OwnerRentReportModel.id)
        )
    )
