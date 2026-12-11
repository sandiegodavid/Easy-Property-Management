"""SQLite lease context facts for caller-owned transactions."""

from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import and_, func, or_, select, tuple_

from app.modules.leases.infrastructure.sqlalchemy_models import (
    LeaseModel,
    LeaseCommandOperationModel,
    LeaseRenewalOptionModel,
    LeaseParticipantModel,
    LeaseTerminationCaseModel,
    LeaseTerminationProposalModel,
    LeaseTermModel,
    LeaseTermRecurringChargeModel,
)


def _recurring_charges_by_term(connection: Any, term_ids: Collection[str]) -> dict[str, list[dict]]:
    ids = set(term_ids)
    if not ids:
        return {}
    grouped: dict[str, list[dict]] = {tid: [] for tid in ids}
    rows = connection.execute(
        LeaseTermRecurringChargeModel.__table__.select()
        .where(LeaseTermRecurringChargeModel.lease_term_id.in_(ids))
        .order_by(
            LeaseTermRecurringChargeModel.lease_term_id,
            LeaseTermRecurringChargeModel.sort_order,
            LeaseTermRecurringChargeModel.id,
        )
    ).mappings()
    for row in rows:
        grouped[row["lease_term_id"]].append(dict(row))
    return grouped


class SQLiteLeaseContextReader:
    def __init__(self, portfolio_context_reader: Any = None) -> None:
        self._portfolio_context_reader = portfolio_context_reader

    def lease_row(self, connection: Any, lease_id: str) -> Mapping[str, object] | None:
        return (
            connection.execute(LeaseModel.__table__.select().where(LeaseModel.id == lease_id))
            .mappings()
            .first()
        )

    def lease_status(self, connection: Any, lease_id: str) -> Mapping[str, object] | None:
        return (
            connection.execute(
                select(LeaseModel.id.label("scope_id"), LeaseModel.status).where(
                    LeaseModel.id == lease_id
                )
            )
            .mappings()
            .first()
        )

    def lease_participants(self, connection: Any, lease_id: str) -> list[dict[str, object]]:
        return [
            dict(row)
            for row in connection.execute(
                LeaseParticipantModel.__table__.select().where(
                    LeaseParticipantModel.lease_id == lease_id
                )
            ).mappings()
        ]

    def has_accepted_termination_case(self, connection: Any, lease_id: str) -> bool:
        return (
            connection.execute(
                select(LeaseTerminationCaseModel.id)
                .where(
                    LeaseTerminationCaseModel.lease_id == lease_id,
                    LeaseTerminationCaseModel.status == "accepted",
                )
                .limit(1)
            ).first()
            is not None
        )

    def allows_deposit_carryover(self, connection, prior_id: str, successor_id: str) -> bool:
        operations = LeaseCommandOperationModel
        participant = LeaseParticipantModel
        roles = ("primary_tenant", "co_tenant", "business_signatory")
        start = (
            select(LeaseModel.occupancy_starts_on)
            .where(LeaseModel.id == successor_id)
            .scalar_subquery()
        )
        boundary = (
            select(func.coalesce(LeaseModel.actual_move_out_on, start))
            .where(LeaseModel.id == prior_id)
            .scalar_subquery()
        )
        continuing = select(participant.tenant_party_id).where(
            participant.lease_id == prior_id,
            participant.participant_role.in_(roles),
            participant.starts_on < boundary,
            or_(participant.ends_on.is_(None), participant.ends_on >= boundary),
        )
        if not connection.scalar(
            select(participant.id)
            .where(
                participant.lease_id == successor_id,
                participant.participant_role.in_(roles),
                participant.tenant_party_id.in_(continuing),
                participant.starts_on <= start,
                or_(participant.ends_on.is_(None), participant.ends_on > start),
            )
            .limit(1)
        ):
            return False
        return bool(
            connection.scalar(
                select(LeaseModel.id)
                .join(operations, operations.lease_id == LeaseModel.id)
                .join(
                    LeaseRenewalOptionModel,
                    LeaseRenewalOptionModel.id
                    == func.json_extract(operations.request_json, "$.payload.renewal_option_id"),
                )
                .where(
                    LeaseModel.id == successor_id,
                    LeaseModel.status.in_(("executed", "ended", "terminated")),
                    operations.action == "create",
                    LeaseRenewalOptionModel.lease_id == prior_id,
                    func.json_extract(operations.request_json, "$.payload.predecessor_lease_id")
                    == prior_id,
                )
            )
        )

    def lease_space_ids(self, connection: Any, lease_ids: Collection[str]) -> dict[str, str]:
        ids = set(lease_ids)
        if not ids:
            return {}
        return {
            row[0]: row[1]
            for row in connection.execute(
                select(LeaseModel.id, LeaseModel.space_id).where(LeaseModel.id.in_(ids))
            )
        }

    def lease_space_id(self, connection: Any, lease_id: str) -> str | None:
        return connection.execute(
            select(LeaseModel.space_id).where(LeaseModel.id == lease_id)
        ).scalar_one_or_none()

    def schedule_term_ids(self, connection: Any, lease_id: str) -> list[str]:
        return list(
            connection.scalars(
                select(LeaseTermModel.id)
                .where(LeaseTermModel.lease_id == lease_id)
                .order_by(LeaseTermModel.effective_on, LeaseTermModel.id)
            )
        )

    def term_context(
        self, connection: Any, lease_id: str, term_id: str
    ) -> Mapping[str, object] | None:
        lease = (
            connection.execute(LeaseModel.__table__.select().where(LeaseModel.id == lease_id))
            .mappings()
            .first()
        )
        term = (
            connection.execute(
                LeaseTermModel.__table__.select().where(
                    LeaseTermModel.id == term_id,
                    LeaseTermModel.lease_id == lease_id,
                )
            )
            .mappings()
            .first()
        )
        if lease is None or term is None:
            return None
        return {"lease": lease, "term": term}

    def latest_term_context(self, connection: Any, lease_id: str) -> Mapping[str, object] | None:
        lease = (
            connection.execute(LeaseModel.__table__.select().where(LeaseModel.id == lease_id))
            .mappings()
            .first()
        )
        if lease is None:
            return None
        term = (
            connection.execute(
                LeaseTermModel.__table__.select()
                .where(LeaseTermModel.lease_id == lease_id)
                .order_by(LeaseTermModel.effective_on.desc(), LeaseTermModel.id.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )
        if term is None:
            return None
        return {"lease": lease, "term": term}

    def term_recurring_charges(self, connection: Any, term_id: str) -> list[dict[str, object]]:
        return _recurring_charges_by_term(connection, [term_id]).get(term_id, [])

    def term_contexts(
        self, connection: Any, pairs: Collection[tuple[str, str]]
    ) -> Mapping[tuple[str, str], Mapping[str, object]]:
        pairs = set(pairs)
        if not pairs:
            return {}
        lease_ids = {lease_id for lease_id, _ in pairs}
        term_predicates = [
            (LeaseTermModel.lease_id == lease_id) & (LeaseTermModel.id == term_id)
            for lease_id, term_id in pairs
        ]
        leases = {
            row["id"]: row
            for row in connection.execute(
                LeaseModel.__table__.select().where(LeaseModel.id.in_(lease_ids))
            ).mappings()
        }
        terms = {
            (row["lease_id"], row["id"]): row
            for row in connection.execute(
                LeaseTermModel.__table__.select().where(or_(*term_predicates))
            ).mappings()
        }
        responsibilities = {}
        statement = (
            select(
                LeaseTerminationCaseModel.lease_id,
                _termination_rent_boundary().label("rent_responsibility_ends_on"),
                LeaseTerminationProposalModel.created_at,
            )
            .join(LeaseTerminationCaseModel)
            .join(LeaseModel, LeaseModel.id == LeaseTerminationCaseModel.lease_id)
            .where(
                LeaseTerminationCaseModel.lease_id.in_(lease_ids),
                _effective_termination_agreement(),
            )
            .order_by(
                LeaseTerminationCaseModel.lease_id, LeaseTerminationProposalModel.created_at.desc()
            )
        )
        for row in connection.execute(statement).mappings():
            responsibilities.setdefault(row["lease_id"], row["rent_responsibility_ends_on"])
        return {
            pair: {
                "lease": lease,
                "term": term,
                "rent_responsibility_ends_on": responsibilities.get(pair[0]),
            }
            for pair in pairs
            if (lease := leases.get(pair[0])) is not None and (term := terms.get(pair)) is not None
        }

    def participant_active(self, connection: Any, lease_id: str, party_id: str, on: str) -> bool:
        return (
            connection.execute(
                select(LeaseParticipantModel.id)
                .where(
                    LeaseParticipantModel.lease_id == lease_id,
                    LeaseParticipantModel.tenant_party_id == party_id,
                    LeaseParticipantModel.starts_on <= on,
                    or_(
                        LeaseParticipantModel.ends_on.is_(None), LeaseParticipantModel.ends_on > on
                    ),
                )
                .limit(1)
            ).first()
            is not None
        )

    def participant_periods(
        self, connection: Any, pairs: Collection[tuple[str, str]]
    ) -> dict[tuple[str, str], list[tuple[str, str | None]]]:
        periods: dict[tuple[str, str], list[tuple[str, str | None]]] = {}
        if pairs:
            rows = connection.execute(
                select(
                    LeaseParticipantModel.lease_id,
                    LeaseParticipantModel.tenant_party_id,
                    LeaseParticipantModel.starts_on,
                    LeaseParticipantModel.ends_on,
                ).where(
                    tuple_(
                        LeaseParticipantModel.lease_id, LeaseParticipantModel.tenant_party_id
                    ).in_(pairs)
                )
            )
            for lease_id, party_id, starts_on, ends_on in rows:
                periods.setdefault((lease_id, party_id), []).append((starts_on, ends_on))
        return periods

    def rent_responsibility_ends_on(self, connection: Any, lease_id: str) -> str | None:
        return self._rent_responsibility_ends_on(connection, lease_id)

    def participant_ids(self, connection: Any, lease_id: str) -> set[str]:
        return set(
            connection.execute(
                select(LeaseParticipantModel.tenant_party_id).where(
                    LeaseParticipantModel.lease_id == lease_id
                )
            ).scalars()
        )

    def participant_active_for_property(
        self, connection: Any, party_id: str, property_id: str, space_id: str | None, on: str
    ) -> bool:
        if space_id is not None:
            target_spaces = [space_id]
        else:
            if self._portfolio_context_reader is None:
                raise RuntimeError("Portfolio context reader is not configured.")
            target_spaces = self._portfolio_context_reader.space_ids_for_property(
                connection, property_id
            )
            if not target_spaces:
                return False
        query = (
            select(LeaseParticipantModel.id)
            .join(
                LeaseModel,
                LeaseModel.id == LeaseParticipantModel.lease_id,
            )
            .where(
                LeaseParticipantModel.tenant_party_id == party_id,
                LeaseModel.space_id.in_(target_spaces),
                LeaseModel.status.in_(("executed", "ended", "terminated")),
                LeaseModel.occupancy_starts_on <= on,
                or_(LeaseModel.actual_move_out_on.is_(None), LeaseModel.actual_move_out_on > on),
                LeaseParticipantModel.starts_on <= on,
                or_(LeaseParticipantModel.ends_on.is_(None), LeaseParticipantModel.ends_on > on),
            )
        )
        return connection.execute(query.limit(1)).first() is not None

    @staticmethod
    def _rent_responsibility_ends_on(connection: Any, lease_id: str) -> str | None:
        return connection.execute(
            select(_termination_rent_boundary())
            .join(LeaseTerminationCaseModel)
            .join(LeaseModel, LeaseModel.id == LeaseTerminationCaseModel.lease_id)
            .where(
                LeaseTerminationCaseModel.lease_id == lease_id,
                _effective_termination_agreement(),
            )
            .order_by(
                LeaseTerminationProposalModel.created_at.desc(),
                LeaseTerminationProposalModel.id.desc(),
            )
            .limit(1)
        ).scalar_one_or_none()


def _termination_rent_boundary():
    return func.coalesce(
        LeaseTerminationProposalModel.rent_responsibility_ends_on,
        LeaseTerminationProposalModel.proposed_termination_on,
    )


def _effective_termination_agreement():
    case = LeaseTerminationCaseModel
    return and_(
        LeaseTerminationProposalModel.status == "accepted",
        or_(
            and_(LeaseModel.status == "executed", case.status == "accepted"),
            and_(LeaseModel.status == "terminated", case.status == "completed"),
        ),
    )
