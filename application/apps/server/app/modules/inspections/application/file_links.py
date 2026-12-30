"""INSP-001 ownership policy for FILE-001 observation evidence."""

from __future__ import annotations

from sqlalchemy import select

from app.modules.files.application.errors import FileError
from app.modules.files.application.ports import FileLink
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.inspections.infrastructure.sqlalchemy_models import (
    ConditionAreaModel,
    ConditionObservationModel,
    ConditionReportModel,
)


class ConditionObservationFileLinkValidator:
    """Only the inspection workflow may add or archive draft observation evidence."""

    entity_types = frozenset({"condition_observation"})
    allows_generic_upload = False
    requires_archive_handler = True
    _purposes = frozenset({"condition_photo", "supporting_document"})

    def allowed_purposes(self, entity_type: str) -> frozenset[str]:
        return self._purposes

    def validate_create(self, connection, link: FileLink) -> None:
        self._validate_draft(connection, link)

    def validate_archive(self, connection, link: FileLink) -> None:
        self._validate_draft(connection, link)

    def validate_retained(self, connection, link: FileLink) -> None:
        if link.purpose not in self._purposes:
            raise FileError("Unsupported condition-observation evidence purpose.")
        exists = connection.execute(
            select(ConditionObservationModel.id).where(
                ConditionObservationModel.id == link.entity_id
            )
        ).first()
        if exists is None:
            raise FileError("The linked condition observation does not exist.")

    def _validate_draft(self, connection, link: FileLink) -> None:
        if link.purpose not in self._purposes:
            raise FileError("Unsupported condition-observation evidence purpose.")
        report = connection.execute(
            select(ConditionReportModel.status, ConditionReportModel.lease_id)
            .join(
                ConditionAreaModel,
                ConditionAreaModel.condition_report_id == ConditionReportModel.id,
            )
            .join(
                ConditionObservationModel,
                ConditionObservationModel.condition_area_id == ConditionAreaModel.id,
            )
            .where(ConditionObservationModel.id == link.entity_id)
        ).one_or_none()
        if report is None:
            raise FileError("The linked condition observation does not exist.")
        lease = SQLiteLeaseContextReader().lease_status(connection, report.lease_id)
        if report.status != "draft" or lease is None or lease["status"] == "void":
            raise FileError(
                "Inspection evidence can be changed only on a draft for a lease that has not been voided.",
                "file_lifecycle_conflict",
            )
