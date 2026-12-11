"""Composition-only COM-001 context adapters over owning module persistence."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, literal

from app.modules.communications.domain.models import Communication
from app.modules.communications.application.service import FollowUpInput
from app.modules.communications.infrastructure.sqlalchemy_models import CommunicationModel
from app.modules.finance.infrastructure.sqlalchemy_models import (
    ExpenseModel,
    PrepaidCheckModel,
    RentExpectationModel,
    RentReceiptModel,
    SecurityDepositAccountModel,
)
from app.modules.intake.application.ports import IntakeSourceReader, MAX_INTAKE_SOURCE_BATCH
from app.modules.leases.infrastructure.sqlalchemy_models import LeaseModel, LeaseRenewalOptionModel
from app.modules.maintenance.infrastructure.sqlalchemy_models import MaintenanceIssueModel
from app.modules.owner_management.infrastructure.sqlalchemy_models import OwnerConcernModel
from app.modules.parties.infrastructure.sqlalchemy_models import PartyContactMethodModel, PartyModel
from app.modules.portfolio.infrastructure.sqlalchemy_models import PropertyModel, SpaceModel
from app.modules.tasks.application.ports import TaskTransactionOperations
from app.modules.tasks.application.service import TaskCreateCommand, new_task
from app.modules.tasks.infrastructure.sqlalchemy_models import TaskModel


class SQLiteCommunicationContextOperations:
    def __init__(
        self,
        task_operations: TaskTransactionOperations,
        intake_sources: IntakeSourceReader,
    ) -> None:
        self.task_operations = task_operations
        self.intake_sources = intake_sources

    def participant_snapshots(self, connection, participants):
        if not participants:
            return {}
        ids = {party for party, _ in participants}
        names = dict(
            connection.execute(
                select(PartyModel.id, PartyModel.display_name).where(
                    PartyModel.id.in_(ids), PartyModel.archived_at.is_(None)
                )
            ).all()
        )
        if len(names) != len(ids):
            raise ValueError("Participant party must be active.")
        m = PartyContactMethodModel
        contacts = {contact for _, contact in participants if contact}
        methods = (
            {
                (party, key): value
                for party, key, value in connection.execute(
                    select(m.party_id, m.id, m.display_value).where(
                        m.id.in_(contacts), m.status == "active"
                    )
                )
            }
            if contacts
            else {}
        )
        result = {}
        for key in participants:
            party, contact = key
            if contact and key not in methods:
                raise ValueError(
                    "Participant contact method must be active and belong to the party."
                )
            result[key] = (names[party], methods.get(key))
        return result

    def validate_retained_participant(
        self, connection: Any, party_id: str, contact_method_id: str | None
    ) -> None:
        """Validate durable ownership without rewriting historical archived participants."""
        party = connection.execute(
            select(PartyModel.id).where(PartyModel.id == party_id)
        ).scalar_one_or_none()
        if party is None:
            raise KeyError("Communication participant party was not found.")
        if contact_method_id is None:
            return
        method_party = connection.execute(
            select(PartyContactMethodModel.party_id).where(
                PartyContactMethodModel.id == contact_method_id,
            )
        ).scalar_one_or_none()
        if method_party != party_id:
            raise ValueError(
                "Communication participant contact method does not belong to its party."
            )

    def link_zones(self, connection, keys):

        groups = {}
        for kind, key in keys:
            groups.setdefault(kind, set()).add(key)
        result = {}
        for kind, ids in groups.items():
            if kind == "intake_source":
                sources = self.intake_sources.source_projections(connection, ids)
                for key in ids:
                    source = sources.get(key)
                    if (
                        not source
                        or source["technicalStatus"] != "ready"
                        or source["supersededBySourceId"] is not None
                    ):
                        raise KeyError("Linked intake source was not found or is not ready.")
                    result[kind, key] = None
                continue
            stmt = self._target_statement(kind, ids)
            rows = connection.execute(stmt).all()
            if len(rows) != len(ids):
                raise KeyError(f"Linked {kind.replace('_', ' ')} was not found.")
            result.update({(kind, key): zone for key, zone in rows})
        return result

    @staticmethod
    def _target_statement(kind, ids):
        model = {
            "property": PropertyModel,
            "space": SpaceModel,
            "lease": LeaseModel,
            "rent_expectation": RentExpectationModel,
            "expense": ExpenseModel,
            "renewal_option": LeaseRenewalOptionModel,
            "maintenance_issue": MaintenanceIssueModel,
            "owner_concern": OwnerConcernModel,
            "communication": CommunicationModel,
            "party": PartyModel,
            "task": TaskModel,
            "rent_receipt": RentReceiptModel,
            "prepaid_check": PrepaidCheckModel,
            "deposit_account": SecurityDepositAccountModel,
        }.get(kind)
        if model is None:
            raise ValueError("Communication link type is unsupported.")
        if kind in {
            "property",
            "space",
            "lease",
            "rent_expectation",
            "renewal_option",
            "expense",
        }:
            stmt = select(model.id, PropertyModel.time_zone).select_from(PropertyModel)
            if kind == "expense":
                stmt = stmt.join(model, model.property_id == PropertyModel.id)
            elif kind != "property":
                stmt = stmt.join(SpaceModel, SpaceModel.property_id == PropertyModel.id)
                if kind != "space":
                    stmt = stmt.join(LeaseModel, LeaseModel.space_id == SpaceModel.id)
                    if kind != "lease":
                        stmt = stmt.join(model, model.lease_id == LeaseModel.id)
        else:
            zone = {
                "maintenance_issue": MaintenanceIssueModel.reported_timezone,
                "owner_concern": OwnerConcernModel.property_timezone_snapshot,
            }.get(kind, literal(None))
            stmt = select(model.id, zone)
            if kind == "communication":
                stmt = stmt.where(model.status == "recorded")
            if kind == "task":
                stmt = stmt.where(model.deleted_at_utc.is_(None))
        return stmt.where(model.id.in_(ids))

    def validate_retained_link(
        self, connection: Any, entity_type: str, entity_id: str
    ) -> str | None:
        """Historical links retain their original target instead of following
        mutable source lifecycle state (notably intake supersession)."""
        if entity_type == "task":
            return _existing_link(connection, TaskModel.id, entity_id, "task")
        if entity_type == "intake_source":
            if self.intake_sources.source_state(connection, entity_id) is None:
                raise KeyError("Linked intake source was not found.")
            return None
        key = (entity_type, entity_id)
        return self.link_zones(connection, [key])[key]

    def link_contexts(self, connection, links):
        contexts = {}
        renewals = {link.entity_id for link in links if link.entity_type == "renewal_option"}
        if renewals:
            option = LeaseRenewalOptionModel
            for key, lease in connection.execute(
                select(option.id, option.lease_id).where(option.id.in_(renewals))
            ):
                contexts["renewal_option", key] = {"leaseId": lease}
        ids = [link.entity_id for link in links if link.entity_type == "intake_source"]
        for index in range(0, len(ids), MAX_INTAKE_SOURCE_BATCH):
            batch = ids[index : index + MAX_INTAKE_SOURCE_BATCH]
            sources = self.intake_sources.source_projections(connection, batch)
            for key in batch:
                source = sources.get(key)
                contexts["intake_source", key] = (
                    {"targetExists": False}
                    if not source
                    else {
                        "targetExists": True,
                        "sourceKind": source["sourceKind"],
                        "occurredAtUtc": source["occurredAtUtc"],
                        "technicalStatus": source["technicalStatus"],
                        "currentRevision": source["revision"],
                        "supersededBySourceId": source["supersededBySourceId"],
                        "isCurrent": source["technicalStatus"] == "ready"
                        and source["supersededBySourceId"] is None,
                    }
                )
        return contexts

    def create_follow_up(
        self,
        connection: Any,
        *,
        communication: Communication,
        follow_up: FollowUpInput,
    ) -> dict[str, object]:
        task = new_task(
            TaskCreateCommand(
                title=follow_up.title,
                notes=follow_up.notes,
                status="open",
                priority="normal",
                due_at_utc=follow_up.due_at_utc,
                due_timezone=follow_up.due_timezone,
                is_all_day=False,
                related_entity_type="communication",
                related_entity_id=communication.id,
                related_label=communication.subject,
            )
        )
        self.task_operations.insert_task(connection, task)
        return task.to_dict()

    @staticmethod
    def _lineage_tasks(ids):
        # Only a current recording inherits work. Preserve the original task owner.
        c = CommunicationModel.__table__.c
        chain = (
            select(
                c.id.label("root"),
                c.id.label("origin"),
                c.supersedes_communication_id.label("prior"),
            )
            .where(c.id.in_(ids), c.status == "recorded")
            .cte(recursive=True)
        )
        chain = chain.union(
            select(chain.c.root, c.id, c.supersedes_communication_id)
            .join_from(chain, CommunicationModel, c.id == chain.c.prior)
            .where(c.superseded_by_communication_id == chain.c.origin)
        )
        direct = select(c.id.label("root"), c.id.label("origin")).where(c.id.in_(ids))
        pairs = direct.union_all(
            select(chain.c.root, chain.c.origin).where(chain.c.root != chain.c.origin)
        ).subquery()
        t = TaskModel.__table__.c
        return (
            select(
                pairs.c.root,
                pairs.c.origin,
                t.id,
                t.status,
                t.title,
                t.due_at_utc,
                t.due_timezone,
                t.created_at_utc,
            )
            .join_from(pairs, TaskModel, t.related_entity_id == pairs.c.origin)
            .where(
                t.related_entity_type == "communication",
                t.deleted_at_utc.is_(None),
                (pairs.c.root == pairs.c.origin) | t.status.in_(("open", "in_progress")),
            )
            .subquery()
        )

    def inherited_tasks(self, connection, item_id, offset, limit):
        t = self._lineage_tasks({item_id}).c
        return [
            dict(row)
            for row in connection.execute(
                select(
                    t.id,
                    t.status,
                    t.title,
                    t.due_at_utc.label("dueAtUtc"),
                    t.due_timezone.label("dueTimezone"),
                    t.origin.label("originConversationId"),
                    CommunicationModel.subject.label("originSubject"),
                )
                .join(CommunicationModel, CommunicationModel.id == t.origin)
                .where(t.root != t.origin)
                .order_by(t.created_at_utc.desc(), t.id)
                .offset(offset)
                .limit(limit)
            ).mappings()
        ]

    def task_counts(self, connection, communication_ids):
        t = self._lineage_tasks(communication_ids).c
        return dict(connection.execute(select(t.root, func.count()).group_by(t.root)).all())

    def task_views(self, connection: Any, communication_id: str) -> list[dict[str, object]]:
        rows = connection.execute(
            TaskModel.__table__.select()
            .where(
                TaskModel.related_entity_type == "communication",
                TaskModel.related_entity_id == communication_id,
                TaskModel.deleted_at_utc.is_(None),
            )
            .order_by(TaskModel.created_at_utc)
        ).mappings()
        return [
            {
                "id": row["id"],
                "status": row["status"],
                "title": row["title"],
                "dueAtUtc": row["due_at_utc"],
                "dueTimezone": row["due_timezone"],
            }
            for row in rows
        ]

    def matching_communication_ids_for_task_status(
        self,
        connection: Any,
        communication_ids: set[str],
        status: str,
    ) -> set[str]:
        if not communication_ids:
            return set()
        t = self._lineage_tasks(communication_ids).c
        return set(connection.scalars(select(t.root).where(t.status == status).distinct()))

    def validate_follow_up_task(self, connection: Any, communication_id: str, task_id: str) -> None:
        row = connection.execute(
            select(TaskModel.related_entity_type, TaskModel.related_entity_id).where(
                TaskModel.id == task_id,
            )
        ).first()
        if row != ("communication", communication_id):
            raise ValueError("Communication follow-up task reference is invalid.")

    def validate_communication_task_references(
        self, connection: Any, communication_ids: set[str]
    ) -> None:
        rows = connection.execute(
            select(TaskModel.related_entity_id).where(
                TaskModel.related_entity_type == "communication",
            )
        ).scalars()
        if any(item_id not in communication_ids for item_id in rows):
            raise ValueError("Communication follow-up task points to a missing communication.")


def _existing_link(
    connection: Any, entity_id_column: Any, entity_id: str, label: str, predicate=None
) -> None:
    query = select(entity_id_column).where(entity_id_column == entity_id)
    if predicate is not None:
        query = query.where(predicate)
    if connection.execute(query).scalar_one_or_none() is None:
        raise KeyError(f"Linked {label} was not found.")
