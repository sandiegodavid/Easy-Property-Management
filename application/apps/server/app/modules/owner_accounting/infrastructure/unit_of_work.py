from __future__ import annotations

from collections.abc import Callable
from dataclasses import InitVar, dataclass
from typing import TypedDict, TypeVar, Unpack

from sqlalchemy import and_, func, or_, select

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.owner_accounting.domain.models import OwnerRentReport, OwnerReportError
from app.modules.owner_accounting.infrastructure.sqlalchemy_models import (
    OwnerRentReportModel,
    OwnerRentReportOperationModel,
)
from app.platform.keyword_inputs import validate_keywords
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

Result = TypeVar("Result")


class ReportFilters(TypedDict, total=False):
    owner_party_id: str | None
    property_id: str | None
    space_id: str | None
    lease_id: str | None
    received_from: object
    received_to: object
    status: str | None
    has_evidence: bool | None
    receipt_lifecycle: object
    newest_first: bool
    cursor: object
    limit: int


@dataclass(eq=False, repr=False)
class SQLiteOwnerRentReportUnitOfWork:
    database: InitVar[object]
    recorder: AuditRecorder
    leases: object
    portfolio: object
    parties: object
    files: object
    receipt_operations: object

    def __post_init__(self, database):
        self.engine = create_sqlite_engine(database)

    def write(self, operation: Callable[["_Tx"], Result]) -> Result:
        with immediate_transaction(self.engine) as connection:
            return operation(_Tx(connection, self))

    def read(self, operation: Callable[["_Tx"], Result]) -> Result:
        with self.engine.connect() as connection:
            return operation(_Tx(connection, self))


class _Tx:
    def __init__(self, connection, owner):
        self.connection, self.owner = connection, owner
        self.finance = owner.receipt_operations.transaction(connection)

    def report(self, report_id):
        row = (
            self.connection.execute(
                select(OwnerRentReportModel.__table__).where(OwnerRentReportModel.id == report_id)
            )
            .mappings()
            .first()
        )
        return None if row is None else OwnerRentReport(**dict(row))

    def report_by_operation_key(self, key):
        row = (
            self.connection.execute(
                select(OwnerRentReportOperationModel.__table__).where(
                    OwnerRentReportOperationModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def insert_report(self, item):
        self.connection.execute(OwnerRentReportModel.__table__.insert().values(**item.__dict__))

    def replace_report(self, item):
        self.connection.execute(
            OwnerRentReportModel.__table__.update()
            .where(OwnerRentReportModel.id == item.id)
            .values(**item.__dict__)
        )

    def insert_operation(self, item):
        self.connection.execute(OwnerRentReportOperationModel.__table__.insert().values(**item))

    def replacement_exists(self, report_id):
        return (
            self.connection.execute(
                select(OwnerRentReportModel.id).where(
                    OwnerRentReportModel.replaces_report_id == report_id
                )
            ).first()
            is not None
        )

    def replacement_for_report(self, report_id):
        row = (
            self.connection.execute(
                select(OwnerRentReportModel.__table__).where(
                    OwnerRentReportModel.replaces_report_id == report_id
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else OwnerRentReport(**dict(row))

    def report_for_receipt(self, receipt_id):
        row = (
            self.connection.execute(
                select(OwnerRentReportModel.__table__).where(
                    OwnerRentReportModel.verified_receipt_id == receipt_id
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else OwnerRentReport(**dict(row))

    def report_page(self, **options: Unpack[ReportFilters]):
        validate_keywords(ReportFilters, options)
        owner_party_id = options.get("owner_party_id", None)
        property_id = options.get("property_id", None)
        space_id = options.get("space_id", None)
        lease_id = options.get("lease_id", None)
        received_from = options.get("received_from", None)
        received_to = options.get("received_to", None)
        status = options.get("status", None)
        has_evidence = options.get("has_evidence", None)
        receipt_lifecycle = options.get("receipt_lifecycle", None)
        newest_first = options.get("newest_first", False)
        cursor = options.get("cursor", None)
        limit = options.get("limit", 101)
        query = select(OwnerRentReportModel.__table__)
        for model, value in (
            (OwnerRentReportModel.owner_party_id, owner_party_id),
            (OwnerRentReportModel.property_id, property_id),
            (OwnerRentReportModel.space_id, space_id),
            (OwnerRentReportModel.lease_id, lease_id),
            (OwnerRentReportModel.status, status),
        ):
            if value is not None:
                query = query.where(model == value)
        if received_from:
            query = query.where(OwnerRentReportModel.received_on >= received_from)
        if received_to:
            query = query.where(OwnerRentReportModel.received_on <= received_to)
        if has_evidence is not None:
            linked = self.owner.files.active_link_predicate(
                "owner_rent_report", OwnerRentReportModel.id
            )
            query = query.where(linked if has_evidence else ~linked)
        if receipt_lifecycle is not None:
            query = query.where(
                self.owner.receipt_operations.receipt_lifecycle_predicate(
                    receipt_lifecycle,
                    OwnerRentReportModel.verified_receipt_id,
                )
            )
        received_on = OwnerRentReportModel.received_on
        report_id = OwnerRentReportModel.id
        name = func.unicode_casefold(OwnerRentReportModel.owner_display_name_snapshot)
        order = (received_on.desc(), name, report_id) if newest_first else (received_on, report_id)
        if cursor:
            same_date_after = report_id > cursor[1]
            if newest_first:
                cursor_name = self.connection.execute(
                    select(name).where(report_id == cursor[1], received_on == cursor[0])
                ).scalar_one_or_none()
                if cursor_name is None:
                    raise OwnerReportError(
                        "The cursor record no longer matches. Start at the first page."
                    )
                same_date_after = or_(
                    name > cursor_name, and_(name == cursor_name, same_date_after)
                )
            query = query.where(
                or_(
                    received_on < cursor[0] if newest_first else received_on > cursor[0],
                    and_(received_on == cursor[0], same_date_after),
                )
            )
        return [
            OwnerRentReport(**dict(row))
            for row in self.connection.execute(query.order_by(*order).limit(limit)).mappings()
        ]

    def record_change(self, **change):
        self.owner.recorder.record_change(self.connection.connection.driver_connection, **change)

    def lease_report_status(self, lease_id):
        lease = self.owner.leases.lease_status(self.connection, lease_id)
        return lease["status"] if lease else None

    def lease_context(self, lease_id):
        space_id = self.owner.leases.lease_space_id(self.connection, lease_id)
        return (
            None
            if space_id is None
            else self.owner.portfolio.context_for_space(self.connection, space_id)
        )

    def owner_party(self, party_id):
        return self.owner.parties.party(self.connection, party_id)

    def owner_parties(self, party_ids):
        return self.owner.parties.party_map(self.connection, party_ids)

    def owner_eligible(self, property_id, party_id, on):
        return self.owner.portfolio.party_owned_property_on(
            self.connection, property_id, party_id, on
        )

    def has_evidence(self, report_id):
        return self.owner.files.has_active_available_link(
            self.connection, "owner_rent_report", report_id
        )

    def available_evidence_links(self, report_id):
        return self.owner.files.active_available_links(
            self.connection, "owner_rent_report", report_id
        )

    def evidence_count(self, report_id):
        return self.owner.files.active_link_count(self.connection, "owner_rent_report", report_id)

    def evidence_counts(self, report_ids):
        return self.owner.files.active_link_counts_for_entities(
            self.connection, "owner_rent_report", report_ids
        )

    def evidence_links(self, report_id):
        return self.owner.files.links_for_entities(
            self.connection, "owner_rent_report", [report_id]
        )[report_id]

    def receipt(self, receipt_id):
        return self.finance.receipt(receipt_id)

    def receipts(self, receipt_ids):
        return self.owner.receipt_operations.receipt_contexts(self.connection, receipt_ids)

    def receipt_allocations(self, receipt_id):
        return self.finance.receipt_allocations(receipt_id)

    def receipt_projections(self, receipt_ids):
        return self.finance.receipt_projection(receipt_ids)

    def record_receipt(self, command, **kwargs):
        return self.owner.receipt_operations.record_receipt(self.connection, command, **kwargs)

    def require_ledger_revision(self, lease_id, expected_revision):
        from app.modules.finance.domain.models import FinanceConflictError

        current = self.ledger_revision(lease_id)
        if current != expected_revision:
            raise FinanceConflictError(
                "Rent ledger revision is stale.",
                code="finance_revision_conflict",
                details={
                    "scopeKind": "rent_ledger",
                    "scopeId": lease_id,
                    "currentRevision": current,
                },
            )

    def ledger_revision(self, lease_id):
        from app.modules.finance.application.commands import FinanceScope

        return self.owner.receipt_operations.command_transaction(self.connection).command_revision(
            FinanceScope("rent_ledger", lease_id)
        )

    def replacement_receipt(self, receipt_id):
        return self.owner.receipt_operations.replacement_receipt(self.connection, receipt_id)
