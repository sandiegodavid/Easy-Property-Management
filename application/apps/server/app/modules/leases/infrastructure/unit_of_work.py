"""SQLite transaction adapter for LEASE-001."""

from __future__ import annotations

from collections.abc import Callable, Collection
from datetime import UTC, datetime
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, or_, select, tuple_
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.modules.audit.application.recorder import AuditRecorder
from dataclasses import replace

from app.modules.inspections.application.ports import InspectionContextReader
from app.modules.leases.application.ports import (
    LeaseConflictError,
    LeaseFinanceActivityReader,
    LeaseTransaction,
    PortfolioLeaseOperations,
    TenantProfileAvailability,
)
from app.modules.leases.domain.models import (
    Lease,
    LeaseOperatingNote,
    LeaseParticipant,
    LeaseRenewalOption,
    LeaseTerm,
    LeaseTermRecurringCharge,
    LeaseTerminationCase,
    LeaseTerminationProposal,
)
from app.modules.leases.infrastructure.review_dates import lease_review_date
from app.modules.leases.infrastructure.sqlalchemy_models import (
    LeaseCommandOperationModel,
    LeaseModel,
    LeaseOperatingNoteModel,
    LeaseParticipantModel,
    LeaseRenewalOptionModel,
    LeaseTerminationCaseModel,
    LeaseTerminationProposalModel,
    LeaseTermModel,
    LeaseTermRecurringChargeModel,
)
from app.modules.portfolio.application.ports import PortfolioConflictError
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

Result = TypeVar("Result")


class SQLiteLeaseUnitOfWork:
    def command_operation(self, *, operation_id=None, idempotency_key=None):
        column, value = (
            (LeaseCommandOperationModel.id, operation_id)
            if operation_id is not None
            else (LeaseCommandOperationModel.idempotency_key, idempotency_key)
        )
        with self.engine.connect() as connection:
            return (
                connection.execute(
                    LeaseCommandOperationModel.__table__.select().where(column == value)
                )
                .mappings()
                .first()
            )

    def __init__(
        self,
        database,
        recorder: AuditRecorder,
        tenant_profiles: TenantProfileAvailability,
        portfolio_operations: PortfolioLeaseOperations,
        inspection_context_reader: InspectionContextReader,
        finance_activity_reader: LeaseFinanceActivityReader | None = None,
        *,
        file_link_reader=None,
    ) -> None:
        self.engine = create_sqlite_engine(database)
        self.recorder = recorder
        self.tenant_profiles = tenant_profiles
        self.portfolio_operations = portfolio_operations
        self.inspection_context_reader = inspection_context_reader
        self.finance_activity_reader = finance_activity_reader
        self._file_link_reader = file_link_reader

    def _transaction(self, connection):
        return _Transaction(
            connection,
            self.recorder,
            self.tenant_profiles,
            self.portfolio_operations,
            self.inspection_context_reader,
            self.finance_activity_reader,
            file_link_reader=self._file_link_reader,
        )

    def read(self, operation: Callable[[LeaseTransaction], Result]) -> Result:
        with self.engine.begin() as connection:
            return operation(self._transaction(connection))

    def write(self, operation: Callable[[LeaseTransaction], Result]) -> Result:
        try:
            with immediate_transaction(self.engine) as connection:
                return operation(self._transaction(connection))
        except OperationalError as error:
            if "locked" in str(error).casefold():
                raise LeaseConflictError(
                    "The lease changed concurrently; reload it and try again."
                ) from error
            raise
        except PortfolioConflictError as error:
            raise LeaseConflictError(str(error), current_status=error.current_status) from error

    def lease_view(self, lease_id: str):
        with Session(self.engine) as session:
            lease = session.get(LeaseModel, lease_id)
            if lease is None:
                return None
            return _view_record(session, lease, file_link_reader=self._file_link_reader)

    def lease_directory_page(
        self,
        *,
        status,
        property_id,
        resolve_cursor,
        limit,
        tenant_party_id=None,
        space_id=None,
        review_due_through=None,
    ):
        model = LeaseModel
        review_on, review_label = lease_review_date(
            model.__table__, self.portfolio_operations.occupancy_period_relation()
        )
        filters = []
        if review_due_through is not None:
            filters.extend((model.status == "executed", review_on <= review_due_through))
        if status is not None:
            filters.append(model.status == status)
        if property_id is not None:
            filters.append(
                model.space_id.in_(self.portfolio_operations.space_ids_for_property(property_id))
            )
        if tenant_party_id is not None:
            filters.append(
                model.id.in_(
                    select(LeaseParticipantModel.lease_id).where(
                        LeaseParticipantModel.tenant_party_id == tenant_party_id
                    )
                )
            )
        if space_id is not None:
            filters.append(model.space_id == space_id)
        with self.engine.begin() as connection:
            marker = connection.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(model.lease_revision), 0),
                    func.max(model.updated_at),
                ).select_from(model)
            ).one()
            cursor = resolve_cursor(str(tuple(marker)))
            total = connection.execute(
                select(func.count()).select_from(model).where(*filters)
            ).scalar_one()
            participant = LeaseParticipantModel
            primary_party = (
                select(participant.tenant_party_id)
                .where(
                    participant.lease_id == model.id,
                    participant.participant_role.in_(
                        ("primary_tenant", "business_signatory", "co_tenant")
                    ),
                    participant.starts_on <= model.occupancy_starts_on,
                    or_(
                        participant.ends_on.is_(None),
                        participant.ends_on > model.occupancy_starts_on,
                    ),
                )
                .order_by(
                    case(
                        (
                            participant.participant_role.in_(
                                ("primary_tenant", "business_signatory")
                            ),
                            0,
                        ),
                        else_=1,
                    ),
                    participant.starts_on,
                    participant.id,
                )
                .limit(1)
                .scalar_subquery()
            )
            query = select(
                model.id,
                model.space_id,
                model.lease_kind,
                model.status,
                model.contract_starts_on,
                model.contract_ends_on,
                model.lease_revision,
                model.occupancy_starts_on,
                primary_party.label("primary_party_id"),
                review_on.label("review_on"),
                review_label.label("review_label"),
            ).where(*filters)
            if cursor is not None:
                query = query.where(tuple_(model.contract_starts_on, model.id) > cursor)
            rows = (
                connection.execute(
                    query.order_by(model.contract_starts_on, model.id).limit(limit + 1)
                )
                .mappings()
                .all()
            )
            labels = self.portfolio_operations.rental_labels(
                connection, {row["space_id"] for row in rows[:limit]}
            )
            return [
                dict(row)
                | (
                    {
                        "property_id": labels[row["space_id"]].property_id,
                        "property_name": labels[row["space_id"]].property_name,
                        "rental_name": labels[row["space_id"]].rental_name,
                        "time_zone": labels[row["space_id"]].time_zone,
                    }
                    if row["space_id"] in labels
                    else {}
                )
                for row in rows
            ], total

    def lease_views(
        self,
        *,
        status=None,
        property_id=None,
        space_id=None,
        tenant_party_id=None,
        contract_start_from=None,
        contract_start_to=None,
        renewal_due_on_or_before=None,
    ):
        with Session(self.engine) as session:
            query = select(LeaseModel)
            if status is not None:
                query = query.where(LeaseModel.status == status)
            if property_id is not None:
                query = query.where(
                    LeaseModel.space_id.in_(
                        self.portfolio_operations.space_ids_for_property(property_id)
                    )
                )
            if space_id is not None:
                query = query.where(LeaseModel.space_id == space_id)
            if tenant_party_id is not None:
                query = query.where(
                    LeaseModel.id.in_(
                        select(LeaseParticipantModel.lease_id).where(
                            LeaseParticipantModel.tenant_party_id == tenant_party_id
                        )
                    )
                )
            if contract_start_from is not None:
                query = query.where(LeaseModel.contract_starts_on >= contract_start_from)
            if contract_start_to is not None:
                query = query.where(LeaseModel.contract_starts_on <= contract_start_to)
            if renewal_due_on_or_before is not None:
                query = query.where(
                    LeaseModel.id.in_(
                        select(LeaseRenewalOptionModel.lease_id).where(
                            LeaseRenewalOptionModel.status == "open",
                            or_(
                                LeaseRenewalOptionModel.notice_due_on <= renewal_due_on_or_before,
                                LeaseRenewalOptionModel.response_due_on <= renewal_due_on_or_before,
                            ),
                        )
                    )
                )
            leases = (
                session.execute(query.order_by(LeaseModel.contract_starts_on, LeaseModel.id))
                .scalars()
                .all()
            )
            return [
                _view_record(session, lease, file_link_reader=self._file_link_reader)
                for lease in leases
            ]

    def termination_case_view(self, case_id):
        with Session(self.engine) as session:
            item = session.get(LeaseTerminationCaseModel, case_id)
            return (
                None
                if item is None
                else _termination_record(session, item, file_link_reader=self._file_link_reader)
            )

    def termination_case_views(self, lease_id):
        with Session(self.engine) as session:
            items = session.execute(
                select(LeaseTerminationCaseModel)
                .where(LeaseTerminationCaseModel.lease_id == lease_id)
                .order_by(LeaseTerminationCaseModel.created_at, LeaseTerminationCaseModel.id)
            ).scalars()
            return [
                _termination_record(session, item, file_link_reader=self._file_link_reader)
                for item in items
            ]

    def file_link_target_exists(self, connection, entity_type: str, entity_id: str) -> bool:
        model = {
            "lease": LeaseModel,
            "lease_termination_case": LeaseTerminationCaseModel,
        }.get(entity_type)
        if model is None:
            return False
        return (
            connection.execute(select(model.id).where(model.id == entity_id).limit(1)).first()
            is not None
        )

    def space_time_zones(self, space_ids: Collection[str]) -> dict[str, str]:
        if not space_ids:
            return {}
        with self.engine.connect() as connection:
            return self.portfolio_operations.space_time_zones(connection, space_ids)


class _Transaction:
    def command_operation(self, idempotency_key):
        return (
            self.connection.execute(
                LeaseCommandOperationModel.__table__.select().where(
                    LeaseCommandOperationModel.idempotency_key == idempotency_key
                )
            )
            .mappings()
            .first()
        )

    def insert_command_operation(self, receipt):
        self.connection.execute(LeaseCommandOperationModel.__table__.insert().values(**receipt))

    def termination_case_snapshot(self, case_id):
        item = self.termination_case(case_id)
        if item is None:
            raise KeyError(case_id)
        return _termination_snapshot(self.connection, item, file_link_reader=self._file_link_reader)

    def __init__(
        self,
        connection: Any,
        recorder: AuditRecorder,
        tenant_profiles: TenantProfileAvailability,
        portfolio_operations: PortfolioLeaseOperations,
        inspection_context_reader,
        finance_activity_reader: LeaseFinanceActivityReader | None = None,
        *,
        file_link_reader=None,
    ) -> None:
        self.connection = connection
        self.recorder = recorder
        self.tenant_profiles = tenant_profiles
        self.portfolio_operations = portfolio_operations
        self.inspection_context_reader = inspection_context_reader
        self.finance_activity_reader = finance_activity_reader
        self._file_link_reader = file_link_reader

    def lease(self, lease_id):
        return _mapped(self.connection, LeaseModel, lease_id, Lease)

    def lease_origin(self, lease_id):
        operations = LeaseCommandOperationModel
        return self.connection.execute(
            select(
                func.json_extract(operations.request_json, "$.payload.predecessor_lease_id"),
                func.json_extract(operations.request_json, "$.payload.renewal_option_id"),
            ).where(operations.lease_id == lease_id, operations.action == "create")
        ).one_or_none() or (None, None)

    def early_move_out_on(self, lease_id):
        operations = LeaseCommandOperationModel
        return self.connection.execute(
            select(func.json_extract(operations.response_json, "$.earlyMoveOutOn"))
            .where(
                operations.lease_id == lease_id,
                or_(
                    operations.action == "early_move_out",
                    and_(
                        operations.action == "correct_move_out",
                        func.json_extract(operations.response_json, "$.status") == "executed",
                    ),
                ),
            )
            .order_by(operations.result_revision.desc())
            .limit(1)
        ).scalar_one_or_none()

    def existing_recorded_at(self, lease_id):
        operations = LeaseCommandOperationModel
        return self.connection.execute(
            select(operations.created_at).where(
                operations.lease_id == lease_id,
                operations.action == "execute",
                or_(
                    func.json_extract(operations.response_json, "$.recordedAfterMoveIn") == 1,
                    func.json_extract(operations.request_json, "$.payload.recordExisting") == 1,
                ),
            )
        ).scalar_one_or_none()

    def lease_successor(self, lease):
        return next(iter(self.lease_successors(lease, include_void=False)), None)

    def lease_successors(self, lease, *, include_void=True):
        operations = LeaseCommandOperationModel
        query = (
            select(LeaseModel.__table__)
            .join(operations, operations.lease_id == LeaseModel.id)
            .where(
                LeaseModel.space_id == lease.space_id,
                operations.action == "create",
                func.json_extract(operations.request_json, "$.payload.predecessor_lease_id")
                == lease.id,
            )
            .order_by(LeaseModel.created_at.desc(), LeaseModel.id.desc())
        )
        if not include_void:
            query = query.where(LeaseModel.status != "void").limit(1)
        return [Lease(**row) for row in self.connection.execute(query).mappings()]

    def space(self, space_id):
        return self.portfolio_operations.space(self.connection, space_id)

    def property(self, property_id):
        return self.portfolio_operations.property(self.connection, property_id)

    def tenant_profile_active(self, party_id):
        return self.tenant_profiles.is_active(self.connection, party_id)

    def tenants_without_official_id(self, party_ids):
        return self.tenant_profiles.without_official_id(self.connection, party_ids)

    def terms(self, lease_id):
        return _attach_recurring_charges(
            self.connection,
            _mapped_many(
                self.connection,
                LeaseTermModel,
                LeaseTerm,
                LeaseTermModel.lease_id == lease_id,
                LeaseTermModel.effective_on,
            ),
        )

    def participants(self, lease_id):
        return _mapped_many(
            self.connection,
            LeaseParticipantModel,
            LeaseParticipant,
            LeaseParticipantModel.lease_id == lease_id,
            LeaseParticipantModel.created_at,
        )

    def renewal_decision_notes(self, lease_id):
        operations = LeaseCommandOperationModel
        rows = self.connection.execute(
            select(
                func.json_extract(operations.request_json, "$.payload.optionId"),
                func.json_extract(operations.request_json, "$.payload.notes"),
            )
            .where(operations.lease_id == lease_id, operations.action == "decide_renewal_option")
            .order_by(operations.expected_revision)
        )
        return {option_id: notes for option_id, notes in rows}

    def renewal_options(self, lease_id):
        return _mapped_many(
            self.connection,
            LeaseRenewalOptionModel,
            LeaseRenewalOption,
            LeaseRenewalOptionModel.lease_id == lease_id,
            LeaseRenewalOptionModel.created_at,
        )

    def termination_cases(self, lease_id):
        return _mapped_many(
            self.connection,
            LeaseTerminationCaseModel,
            LeaseTerminationCase,
            LeaseTerminationCaseModel.lease_id == lease_id,
            LeaseTerminationCaseModel.created_at,
        )

    def termination_case(self, case_id):
        return _mapped(self.connection, LeaseTerminationCaseModel, case_id, LeaseTerminationCase)

    def termination_proposals(self, case_id):
        return _mapped_many(
            self.connection,
            LeaseTerminationProposalModel,
            LeaseTerminationProposal,
            LeaseTerminationProposalModel.termination_case_id == case_id,
            LeaseTerminationProposalModel.proposal_version,
        )

    def occupancy_periods(self, space_id):
        return self.portfolio_operations.occupancy_periods(self.connection, space_id)

    def finalized_inspection_report_kinds(self, lease_id):
        return self.inspection_context_reader.finalized_report_kinds(self.connection, lease_id)

    def has_active_financial_activity(self, lease_id):
        if self.finance_activity_reader is None:
            return False
        return self.finance_activity_reader.has_active_financial_activity(self.connection, lease_id)

    def move_out_financial_dependencies(self, lease_id):
        if self.finance_activity_reader is None:
            return []
        return self.finance_activity_reader.move_out_financial_dependencies(
            self.connection, lease_id
        )

    def has_rent_expectations(self, lease_id):
        if self.finance_activity_reader is None:
            return False
        return self.finance_activity_reader.has_rent_expectations(self.connection, lease_id)

    def operating_note(self, note_id):
        return _mapped(self.connection, LeaseOperatingNoteModel, note_id, LeaseOperatingNote)

    def operating_notes(self, lease_id, *, before, limit):
        model = LeaseOperatingNoteModel
        later = model.__table__.alias("correction")
        superseded = select(later.c.id).where(later.c.supersedes_id == model.id).exists()
        query = select(model.__table__, superseded.label("superseded")).where(
            model.lease_id == lease_id
        )
        if before is not None:
            query = query.where(tuple_(model.recorded_at, model.id) < before)
        rows = self.connection.execute(
            query.order_by(model.recorded_at.desc(), model.id.desc()).limit(limit)
        ).mappings()
        return [
            {
                **LeaseOperatingNote(
                    **{key: value for key, value in row.items() if key != "superseded"}
                ).to_dict(),
                "superseded": bool(row["superseded"]),
            }
            for row in rows
        ]

    def operating_note_superseded(self, note_id):
        return (
            self.connection.execute(
                select(LeaseOperatingNoteModel.id).where(
                    LeaseOperatingNoteModel.supersedes_id == note_id
                )
            ).first()
            is not None
        )

    def insert_operating_note(self, note):
        self.connection.execute(LeaseOperatingNoteModel.__table__.insert().values(**note.__dict__))

    def insert_lease(self, item):
        self.connection.execute(LeaseModel.__table__.insert().values(**item.__dict__))

    def replace_lease(self, item):
        self.connection.execute(
            LeaseModel.__table__.update().where(LeaseModel.id == item.id).values(**item.__dict__)
        )

    def insert_term(self, item):
        values = {k: v for k, v in item.__dict__.items() if k != "recurring_charges"}
        self.connection.execute(LeaseTermModel.__table__.insert().values(**values))
        for charge in item.recurring_charges:
            self.connection.execute(
                LeaseTermRecurringChargeModel.__table__.insert().values(
                    **{**charge.__dict__, "prorate": int(bool(charge.prorate))}
                )
            )

    def replace_term(self, item):
        values = {k: v for k, v in item.__dict__.items() if k != "recurring_charges"}
        self.connection.execute(
            LeaseTermModel.__table__.update().where(LeaseTermModel.id == item.id).values(**values)
        )
        self.connection.execute(
            LeaseTermRecurringChargeModel.__table__.delete().where(
                LeaseTermRecurringChargeModel.lease_term_id == item.id
            )
        )
        for charge in item.recurring_charges:
            self.connection.execute(
                LeaseTermRecurringChargeModel.__table__.insert().values(
                    **{**charge.__dict__, "prorate": int(bool(charge.prorate))}
                )
            )

    def delete_terms(self, lease_id):
        term_ids = [
            row[0]
            for row in self.connection.execute(
                select(LeaseTermModel.id).where(LeaseTermModel.lease_id == lease_id)
            )
        ]
        if term_ids:
            self.connection.execute(
                LeaseTermRecurringChargeModel.__table__.delete().where(
                    LeaseTermRecurringChargeModel.lease_term_id.in_(term_ids)
                )
            )
        self.connection.execute(
            LeaseTermModel.__table__.delete().where(LeaseTermModel.lease_id == lease_id)
        )

    def insert_participant(self, item):
        self.connection.execute(LeaseParticipantModel.__table__.insert().values(**item.__dict__))

    def replace_participant(self, item):
        self.connection.execute(
            LeaseParticipantModel.__table__.update()
            .where(LeaseParticipantModel.id == item.id)
            .values(**item.__dict__)
        )

    def delete_participant(self, participant_id):
        self.connection.execute(
            LeaseParticipantModel.__table__.delete().where(
                LeaseParticipantModel.id == participant_id
            )
        )

    def insert_renewal_option(self, item):
        self.connection.execute(LeaseRenewalOptionModel.__table__.insert().values(**item.__dict__))

    def replace_renewal_option(self, item):
        self.connection.execute(
            LeaseRenewalOptionModel.__table__.update()
            .where(LeaseRenewalOptionModel.id == item.id)
            .values(**item.__dict__)
        )

    def insert_termination_case(self, item):
        self.connection.execute(
            LeaseTerminationCaseModel.__table__.insert().values(**item.__dict__)
        )

    def replace_termination_case(self, item):
        self.connection.execute(
            LeaseTerminationCaseModel.__table__.update()
            .where(LeaseTerminationCaseModel.id == item.id)
            .values(**item.__dict__)
        )

    def insert_termination_proposal(self, item):
        self.connection.execute(
            LeaseTerminationProposalModel.__table__.insert().values(**item.__dict__)
        )

    def replace_termination_proposal(self, item):
        self.connection.execute(
            LeaseTerminationProposalModel.__table__.update()
            .where(LeaseTerminationProposalModel.id == item.id)
            .values(**item.__dict__)
        )

    def apply_source_timeline(self, changes):
        return self.portfolio_operations.apply_source_timeline(self.connection, changes)

    def lease_snapshot(self, lease_id):
        lease = self.lease(lease_id)
        if lease is None:
            raise KeyError(lease_id)
        return _lease_snapshot(self.connection, lease, file_link_reader=self._file_link_reader)

    def store_source_timeline_consumer_result(self, operation_id, result):
        self.portfolio_operations.store_source_timeline_consumer_result(
            self.connection,
            operation_id,
            result,
        )

    def record_change(self, **change):
        self.recorder.record_change(self.connection.connection.driver_connection, **change)


class SQLiteLeaseRentalArchiveGuard:
    def signed_leases(self, connection, space_ids: list[str]) -> dict[str, list[str]]:
        rows = connection.execute(
            select(LeaseModel.space_id, LeaseModel.id)
            .where(LeaseModel.space_id.in_(space_ids), LeaseModel.status == "executed")
            .order_by(LeaseModel.contract_starts_on, LeaseModel.id)
        )
        result: dict[str, list[str]] = {}
        for space_id, lease_id in rows:
            result.setdefault(space_id, []).append(lease_id)
        return result


class SQLiteLeaseParticipationGuard:
    def __init__(self, space_time_zones=None) -> None:
        self._space_time_zones = space_time_zones

    def has_open_participation(self, connection, party_id, today=None):
        if today is not None:
            query = (
                select(LeaseParticipantModel.id)
                .join(LeaseModel, LeaseModel.id == LeaseParticipantModel.lease_id)
                .where(
                    LeaseParticipantModel.tenant_party_id == party_id,
                    LeaseModel.status == "executed",
                    (
                        LeaseParticipantModel.ends_on.is_(None)
                        | (LeaseParticipantModel.ends_on > today)
                    ),
                )
                .limit(1)
            )
            return connection.execute(query).first() is not None
        rows = connection.execute(
            select(LeaseParticipantModel.ends_on, LeaseModel.space_id)
            .join(LeaseModel, LeaseModel.id == LeaseParticipantModel.lease_id)
            .where(
                LeaseParticipantModel.tenant_party_id == party_id,
                LeaseModel.status == "executed",
            )
        ).all()
        if not rows:
            return False
        if any(ends_on is None for ends_on, _ in rows):
            return True
        zones = (
            self._space_time_zones(connection, {space_id for _, space_id in rows})
            if self._space_time_zones is not None
            else {}
        )
        return any(
            ends_on
            > datetime.now(ZoneInfo(zones[space_id]) if space_id in zones else UTC)
            .date()
            .isoformat()
            for ends_on, space_id in rows
        )


def _mapped(connection, model, record_id, domain):
    row = (
        connection.execute(model.__table__.select().where(model.id == record_id)).mappings().first()
    )
    return domain(**dict(row)) if row else None


def _mapped_many(connection, model, domain, condition, ordering):
    rows = (
        connection.execute(model.__table__.select().where(condition).order_by(ordering))
        .mappings()
        .all()
    )
    return [domain(**dict(row)) for row in rows]


def _view_record(session: Session, row: LeaseModel, *, file_link_reader=None):
    lease = Lease(**{name: getattr(row, name) for name in Lease.__dataclass_fields__})
    return _lease_snapshot(session.connection(), lease, file_link_reader=file_link_reader)


def _attach_recurring_charges(connection, terms: list[LeaseTerm]) -> list[LeaseTerm]:
    if not terms:
        return terms
    term_ids = [term.id for term in terms]
    grouped: dict[str, list[LeaseTermRecurringCharge]] = {tid: [] for tid in term_ids}
    rows = connection.execute(
        LeaseTermRecurringChargeModel.__table__.select()
        .where(LeaseTermRecurringChargeModel.lease_term_id.in_(term_ids))
        .order_by(
            LeaseTermRecurringChargeModel.lease_term_id,
            LeaseTermRecurringChargeModel.sort_order,
            LeaseTermRecurringChargeModel.id,
        )
    ).mappings()
    for row in rows:
        data = dict(row)
        data["prorate"] = bool(data["prorate"])
        grouped[data["lease_term_id"]].append(LeaseTermRecurringCharge(**data))
    return [replace(term, recurring_charges=tuple(grouped.get(term.id, ()))) for term in terms]


def _lease_snapshot(connection, lease: Lease, *, file_link_reader=None):
    terms = _attach_recurring_charges(
        connection,
        _mapped_many(
            connection,
            LeaseTermModel,
            LeaseTerm,
            LeaseTermModel.lease_id == lease.id,
            LeaseTermModel.effective_on,
        ),
    )
    participants = _mapped_many(
        connection,
        LeaseParticipantModel,
        LeaseParticipant,
        LeaseParticipantModel.lease_id == lease.id,
        LeaseParticipantModel.created_at,
    )
    renewals = _mapped_many(
        connection,
        LeaseRenewalOptionModel,
        LeaseRenewalOption,
        LeaseRenewalOptionModel.lease_id == lease.id,
        LeaseRenewalOptionModel.created_at,
    )
    files = (
        file_link_reader.active_entity_files_summary(connection, "lease", lease.id)
        if file_link_reader is not None
        else []
    )
    return lease, terms, participants, renewals, files


def _termination_record(session: Session, row: LeaseTerminationCaseModel, *, file_link_reader=None):
    case = LeaseTerminationCase(
        **{name: getattr(row, name) for name in LeaseTerminationCase.__dataclass_fields__}
    )
    parent = session.get(LeaseModel, case.lease_id)
    return (
        *_termination_snapshot(session.connection(), case, file_link_reader=file_link_reader),
        parent.lease_revision,
    )


def _termination_snapshot(connection, case: LeaseTerminationCase, *, file_link_reader=None):
    proposals = _mapped_many(
        connection,
        LeaseTerminationProposalModel,
        LeaseTerminationProposal,
        LeaseTerminationProposalModel.termination_case_id == case.id,
        LeaseTerminationProposalModel.proposal_version,
    )
    files = (
        file_link_reader.active_entity_files_summary(connection, "lease_termination_case", case.id)
        if file_link_reader is not None
        else []
    )
    return case, proposals, files
