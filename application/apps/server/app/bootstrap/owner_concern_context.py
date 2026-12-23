"""Composition-side neutral source facts for OWNER-004."""

from datetime import UTC, datetime
from typing import Any, Mapping
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, column, func, or_, select, table, union_all

from app.modules.communications.domain.models import CommunicationLink
from app.modules.communications.infrastructure.sqlalchemy_models import (
    CommunicationLinkModel,
    CommunicationModel,
    CommunicationParticipantModel,
)
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.finance.infrastructure.sqlalchemy_models import RentExpectationModel
from app.modules.leases.infrastructure.sqlalchemy_models import LeaseModel, LeaseParticipantModel
from app.modules.maintenance.infrastructure.sqlalchemy_models import MaintenanceIssueModel
from app.modules.owner_management.infrastructure.sqlalchemy_models import (
    OwnerConcernFollowUpOperationModel,
    OwnerConcernModel,
)
from app.modules.parties.infrastructure.sqlalchemy_models import PartyModel
from app.modules.portfolio.infrastructure.sqlalchemy_models import (
    PropertyModel,
    PropertyOwnershipModel,
    SpaceAvailabilityModel,
    SpaceModel,
    SpaceOccupancyPeriodModel,
)
from app.modules.tasks.application.service import TaskCreateCommand
from app.modules.tasks.infrastructure.sqlalchemy_models import TaskModel
from app.modules.tenants.infrastructure.sqlalchemy_models import TenantProfileModel

from app.platform.attention_reads import AttentionWindow

OWNER_CONCERN_TASK_SUMMARY_LIMIT = 20


class SQLiteOwnerConcernContext:
    def __init__(self, task_operations, attention_reader=None):
        self.task_operations = task_operations
        self.attention_reader = attention_reader

    def context(self, connection: Any, values: Mapping[str, Any]):
        prop, owner = self._property_and_owner(connection, values)
        if not prop:
            raise KeyError("Selected property was not found.")
        if not owner:
            raise KeyError("Selected owner party was not found.")
        if prop["status"] != "active":
            raise ValueError("Concerns require an active property.")
        if not values["raised_on"]:
            return {"time_zone": prop["time_zone"]}
        self._validate_owner(connection, values, owner)
        space = self._space(connection, values)
        lease = self._lease(connection, values, space)
        tenant = self._tenant(connection, values)
        occupancy, availability = self._vacancy(connection, values)
        return self._context_values(
            {
                "prop": prop,
                "owner": owner,
                "space": space,
                "lease": lease,
                "tenant": tenant,
                "occupancy": occupancy,
                "availability": availability,
            }
        )

    @staticmethod
    def _property_and_owner(connection: Any, values: Mapping[str, Any]):
        prop = (
            connection.execute(
                select(PropertyModel.__table__).where(PropertyModel.id == values["property_id"])
            )
            .mappings()
            .first()
        )
        owner = (
            connection.execute(
                select(PartyModel.__table__).where(PartyModel.id == values["owner_party_id"])
            )
            .mappings()
            .first()
        )
        return prop, owner

    @staticmethod
    def _validate_owner(connection: Any, values: Mapping[str, Any], owner) -> None:
        raised_on = values["raised_on"]
        owned = connection.execute(
            select(PropertyOwnershipModel.id).where(
                PropertyOwnershipModel.property_id == values["property_id"],
                PropertyOwnershipModel.party_id == values["owner_party_id"],
                PropertyOwnershipModel.owner_kind == "client_owner",
                PropertyOwnershipModel.starts_on <= raised_on,
                (
                    PropertyOwnershipModel.ends_on.is_(None)
                    | (PropertyOwnershipModel.ends_on > raised_on)
                ),
            )
        ).first()
        if not owned:
            raise ValueError("Selected party was not a client owner on the raised local date.")
        if owner["archived_at"] is not None and not values["historical"]:
            raise ValueError("Current concerns require an active owner party.")

    @staticmethod
    def _space(connection: Any, values: Mapping[str, Any]):
        space_id = values["space_id"]
        space = None
        if space_id:
            space = (
                connection.execute(select(SpaceModel.__table__).where(SpaceModel.id == space_id))
                .mappings()
                .first()
            )
            if not space:
                raise KeyError("Selected space was not found.")
            if space["property_id"] != values["property_id"]:
                raise ValueError("Selected space does not belong to the property.")
            if space["status"] != "active":
                raise ValueError("Concerns require an active space.")
        return space

    @staticmethod
    def _lease(connection: Any, values: Mapping[str, Any], space):
        lease_id = values["lease_id"]
        space_id = values["space_id"]
        lease = None
        if lease_id:
            lease = (
                connection.execute(select(LeaseModel.__table__).where(LeaseModel.id == lease_id))
                .mappings()
                .first()
            )
            if not lease:
                raise KeyError("Selected lease was not found.")
            if lease["status"] not in {"executed", "ended", "terminated"}:
                raise ValueError("Choose an executed or previously ended lease.")
            if not space or lease["space_id"] != space_id:
                raise ValueError("Selected lease does not match the property and space.")
        return lease

    @staticmethod
    def _tenant(connection: Any, values: Mapping[str, Any]):
        tenant_party_id = values["tenant_party_id"]
        lease_id = values["lease_id"]
        raised_on = values["raised_on"]
        tenant = None
        if tenant_party_id:
            tenant = (
                connection.execute(
                    select(PartyModel.__table__).where(PartyModel.id == tenant_party_id)
                )
                .mappings()
                .first()
            )
            participant = connection.execute(
                select(LeaseParticipantModel.id).where(
                    LeaseParticipantModel.lease_id == lease_id,
                    LeaseParticipantModel.tenant_party_id == tenant_party_id,
                    LeaseParticipantModel.starts_on <= raised_on,
                    (
                        LeaseParticipantModel.ends_on.is_(None)
                        | (LeaseParticipantModel.ends_on > raised_on)
                    ),
                )
            ).first()
            if not tenant:
                raise KeyError("Selected tenant was not found.")
            if not participant:
                raise ValueError(
                    "Selected tenant was not an effective lease participant "
                    "on the raised local date."
                )
        return tenant

    @staticmethod
    def _vacancy(connection: Any, values: Mapping[str, Any]):
        space_id = values["space_id"]
        raised_on = values["raised_on"]
        occupancy = availability = None
        if space_id and values["concern_type"] == "vacancy":
            occupancy = connection.execute(
                select(SpaceOccupancyPeriodModel.occupancy_status).where(
                    SpaceOccupancyPeriodModel.space_id == space_id,
                    SpaceOccupancyPeriodModel.record_state == "valid",
                    SpaceOccupancyPeriodModel.starts_on <= raised_on,
                    (
                        SpaceOccupancyPeriodModel.ends_on.is_(None)
                        | (SpaceOccupancyPeriodModel.ends_on > raised_on)
                    ),
                )
            ).scalar_one_or_none()
            availability = (
                connection.execute(
                    select(SpaceAvailabilityModel.__table__).where(
                        SpaceAvailabilityModel.space_id == space_id
                    )
                )
                .mappings()
                .first()
            )
        return occupancy, availability

    @staticmethod
    def _context_values(values: Mapping[str, Any]):
        prop = values["prop"]
        owner = values["owner"]
        space = values["space"]
        lease = values["lease"]
        tenant = values["tenant"]
        availability = values["availability"]
        return {
            "time_zone": prop["time_zone"],
            "owner_display_name": owner["display_name"],
            "property_display_name": prop["display_name"],
            "space_display_name": None if not space else space["display_name"],
            "lease_display": None if not lease else f"Lease {lease['contract_starts_on']}",
            "tenant_display_name": None if not tenant else tenant["display_name"],
            "occupancy_status": values["occupancy"],
            "availability_status": None
            if not availability
            else availability["availability_status"],
            "available_on": None if not availability else availability["available_on"],
        }

    def active_property(self, connection: Any, property_id: str) -> None:
        status = connection.execute(
            select(PropertyModel.status).where(PropertyModel.id == property_id)
        ).scalar_one_or_none()
        if status is None:
            raise KeyError("Selected property was not found.")
        if status != "active":
            raise ValueError("Reopening requires an active property.")

    def originating_communication(self, connection, communication_id, owner_party_id, property_id):
        row = connection.execute(
            select(CommunicationModel.id).where(
                CommunicationModel.id == communication_id,
                CommunicationModel.status == "recorded",
                CommunicationModel.direction == "inbound",
            )
        ).first()
        reporter = connection.execute(
            select(CommunicationParticipantModel.id).where(
                CommunicationParticipantModel.communication_id == communication_id,
                CommunicationParticipantModel.party_id == owner_party_id,
                CommunicationParticipantModel.role.in_(("sender", "reporter")),
            )
        ).first()
        return bool(
            row
            and reporter
            and property_id in self._linked_property_ids(connection, communication_id)
        )

    def conversation_origins(self, connection, communication_id, as_of):
        properties = self._communication_properties(communication_id)
        rows = connection.execute(
            select(
                PropertyModel.id.label("propertyId"),
                PropertyModel.display_name.label("propertyName"),
                PropertyModel.time_zone,
                PartyModel.id.label("ownerId"),
                PartyModel.display_name.label("ownerName"),
                PropertyOwnershipModel.starts_on,
                PropertyOwnershipModel.ends_on,
            )
            .select_from(PropertyModel)
            .join(PropertyOwnershipModel, PropertyOwnershipModel.property_id == PropertyModel.id)
            .join(PartyModel, PartyModel.id == PropertyOwnershipModel.party_id)
            .join(
                CommunicationParticipantModel,
                CommunicationParticipantModel.party_id == PartyModel.id,
            )
            .join(
                CommunicationModel,
                CommunicationModel.id == CommunicationParticipantModel.communication_id,
            )
            .where(
                CommunicationModel.id == communication_id,
                CommunicationModel.status == "recorded",
                CommunicationModel.direction == "inbound",
                CommunicationParticipantModel.role.in_(("sender", "reporter")),
                PropertyModel.id.in_(select(properties.c.property_id)),
                PropertyModel.status == "active",
                PropertyOwnershipModel.owner_kind == "client_owner",
                PartyModel.archived_at.is_(None),
            )
            .order_by(
                PropertyModel.display_name, PartyModel.display_name, PropertyModel.id, PartyModel.id
            )
        ).mappings()
        choices = {}
        for row in rows:
            today = as_of.astimezone(ZoneInfo(row["time_zone"])).date().isoformat()
            if row["starts_on"] <= today and (row["ends_on"] is None or row["ends_on"] > today):
                choices[row["propertyId"], row["ownerId"]] = {
                    name: row[name]
                    for name in ("propertyId", "propertyName", "ownerId", "ownerName")
                }
        return list(choices.values())

    def _linked_property_ids(self, connection, communication_id):
        properties = self._communication_properties(communication_id)
        return set(connection.execute(select(properties.c.property_id).distinct()).scalars())

    @staticmethod
    def _communication_properties(communication_id=None):
        links = CommunicationLinkModel.__table__
        if communication_id is not None:
            links = select(links).where(links.c.communication_id == communication_id).subquery()
        return union_all(
            select(links.c.communication_id, links.c.entity_id.label("property_id")).where(
                links.c.entity_type == "property"
            ),
            select(links.c.communication_id, SpaceModel.property_id.label("property_id")).join(
                links, (links.c.entity_type == "space") & (links.c.entity_id == SpaceModel.id)
            ),
            select(links.c.communication_id, SpaceModel.property_id.label("property_id"))
            .select_from(LeaseModel)
            .join(SpaceModel, SpaceModel.id == LeaseModel.space_id)
            .join(links, (links.c.entity_type == "lease") & (links.c.entity_id == LeaseModel.id)),
            select(links.c.communication_id, SpaceModel.property_id.label("property_id"))
            .select_from(RentExpectationModel)
            .join(LeaseModel, LeaseModel.id == RentExpectationModel.lease_id)
            .join(SpaceModel, SpaceModel.id == LeaseModel.space_id)
            .join(
                links,
                (links.c.entity_type == "rent_expectation")
                & (links.c.entity_id == RentExpectationModel.id),
            ),
            select(links.c.communication_id, MaintenanceIssueModel.property_id).join(
                links,
                (links.c.entity_type == "maintenance_issue")
                & (links.c.entity_id == MaintenanceIssueModel.id),
            ),
            select(links.c.communication_id, OwnerConcernModel.property_id).join(
                links,
                (links.c.entity_type == "owner_concern")
                & (links.c.entity_id == OwnerConcernModel.id),
            ),
        ).subquery()

    def files(self, connection, concern_id, *, history=False, offset=0):
        reader = SQLiteFileLinkReader()
        items = (
            reader.recent_archived_links(connection, "owner_concern", concern_id, 20, offset=offset)
            if history
            else reader.active_links_for_entities(connection, "owner_concern", [concern_id]).get(
                concern_id, []
            )
        )
        return [
            {
                "id": item.id,
                "fileId": item.file_id,
                "originalName": item.original_name,
                "storageState": item.storage_state,
                "integrityCheckState": item.integrity_check_state,
                "createdAt": item.created_at,
                "archivedAt": item.archived_at,
                "archiveReason": item.archive_reason,
            }
            for item in items
        ]

    @staticmethod
    def _concern_links(concern_id):
        return select(CommunicationLinkModel.communication_id).where(
            CommunicationLinkModel.entity_type == "owner_concern",
            CommunicationLinkModel.entity_id == concern_id,
        )

    def conversation_choices(self, connection, scope, query, after, limit):
        property_id, concern_id, owner_id = scope
        properties = self._communication_properties()
        eligible = select(properties.c.communication_id).where(
            properties.c.property_id == property_id
        )
        candidate = select(
            CommunicationModel.id,
            CommunicationModel.subject,
            CommunicationModel.channel,
            CommunicationModel.occurred_at_utc.label("occurredAtUtc"),
        ).where(
            CommunicationModel.status == "recorded",
            CommunicationModel.id.in_(eligible),
        )
        if concern_id:
            candidate = candidate.where(
                CommunicationModel.id.not_in(self._concern_links(concern_id))
            )
        if owner_id:
            candidate = candidate.where(
                CommunicationModel.direction == "inbound",
                CommunicationModel.id.in_(
                    select(CommunicationParticipantModel.communication_id).where(
                        CommunicationParticipantModel.party_id == owner_id,
                        CommunicationParticipantModel.role.in_(("sender", "reporter")),
                    )
                ),
            )
        if after:
            stamp, item_id = after
            candidate = candidate.where(
                or_(
                    CommunicationModel.occurred_at_utc < stamp,
                    and_(
                        CommunicationModel.occurred_at_utc == stamp, CommunicationModel.id < item_id
                    ),
                )
            )
        if query:
            candidate = candidate.where(
                CommunicationModel.subject.icontains(query, autoescape=True)
            )
        candidate = candidate.order_by(
            CommunicationModel.occurred_at_utc.desc(), CommunicationModel.id.desc()
        ).limit(limit)
        return [dict(row) for row in connection.execute(candidate).mappings()]

    def link_conversation(self, connection, concern, communication_id, record_change):
        if connection.execute(
            self._concern_links(concern.id).where(
                CommunicationLinkModel.communication_id == communication_id
            )
        ).first():
            return
        conversation = connection.execute(
            select(
                CommunicationModel.status,
                CommunicationModel.subject,
                CommunicationModel.occurred_timezone,
            ).where(CommunicationModel.id == communication_id)
        ).first()
        if conversation is None:
            raise KeyError(communication_id)
        if conversation.status != "recorded":
            raise ValueError("Choose a current recorded conversation.")
        if concern.property_id not in self._linked_property_ids(connection, communication_id):
            raise ValueError("Choose a conversation already connected to this property.")

        link = CommunicationLink(
            str(uuid4()),
            communication_id,
            "owner_concern",
            concern.id,
            conversation.occurred_timezone,
        )
        connection.execute(CommunicationLinkModel.__table__.insert().values(**link.__dict__))
        correlation_id = str(uuid4())
        record_change(
            entity_type="communication_link",
            entity_id=link.id,
            action="created",
            before=None,
            after=link.to_dict(),
            reason="owner_concern_conversation_linked",
            correlation_id=correlation_id,
        )
        record_change(
            entity_type="owner_concern",
            entity_id=concern.id,
            action="conversation_linked",
            before=None,
            after={
                "communicationId": communication_id,
                "communicationSubject": conversation.subject,
            },
            reason="owner_concern_conversation_linked",
            correlation_id=correlation_id,
        )

    @staticmethod
    def _added_link_ids():
        audit = table("audit_events", column("entity_type"), column("entity_id"), column("reason"))
        return select(audit.c.entity_id).where(
            audit.c.entity_type == "communication_link",
            audit.c.reason == "owner_concern_conversation_linked",
        )

    def unlink_conversation(self, connection, concern, communication_id, unlink, record_change):
        link_id, reason = unlink
        if concern.originating_communication_id == communication_id:
            raise ValueError(
                "This is the original conversation. Correct the concern to change its source."
            )
        links = CommunicationLinkModel.__table__
        row = (
            connection.execute(
                select(links).where(
                    links.c.communication_id == communication_id,
                    links.c.entity_type == "owner_concern",
                    links.c.entity_id == concern.id,
                )
            )
            .mappings()
            .first()
        )
        if row is None or row["id"] != link_id:
            return
        if not connection.execute(
            select(links.c.id).where(
                links.c.id == row["id"], links.c.id.in_(self._added_link_ids())
            )
        ).first():
            raise ValueError(
                "This link was recorded with the conversation. Use Correct record in Conversations."
            )
        link = CommunicationLink(**dict(row))
        subject = connection.execute(
            select(CommunicationModel.subject).where(CommunicationModel.id == communication_id)
        ).scalar_one()
        connection.execute(links.delete().where(links.c.id == link.id))
        correlation_id = str(uuid4())
        record_change(
            entity_type="communication_link",
            entity_id=link.id,
            action="unlinked",
            before=link.to_dict(),
            after=None,
            reason=reason,
            correlation_id=correlation_id,
        )
        record_change(
            entity_type="owner_concern",
            entity_id=concern.id,
            action="conversation_unlinked",
            before=None,
            after={
                "communicationId": communication_id,
                "communicationSubject": subject,
                "unlinkReason": reason,
            },
            reason="owner_concern_conversation_unlinked",
            correlation_id=correlation_id,
        )

    def apply_concern_filters(self, connection, query, filters, concern_model):
        queue = filters.get("queue")
        if queue == "active":
            query = query.where(concern_model.status.in_(("open", "in_progress")))
        elif queue == "closed":
            query = query.where(concern_model.status.in_(("resolved", "dismissed")))
        elif queue in ("needs_action", "waiting"):
            property_id = filters.get("property_id")
            facts = self.attention_reader.facts(
                connection,
                AttentionWindow(
                    filters["queue_as_of"],
                    queue,
                    property_id=UUID(property_id) if property_id else None,
                    source_kind="owner_concern",
                ),
            )
            query = query.where(
                concern_model.id.in_(select(facts.c.id).where(facts.c.collection == queue))
            )
        if filters.get("linked_communication") is not None:
            linked = (
                select(CommunicationLinkModel.id)
                .join(CommunicationModel)
                .where(
                    CommunicationModel.status != "discarded",
                    CommunicationLinkModel.entity_type == "owner_concern",
                    CommunicationLinkModel.entity_id == concern_model.id,
                )
                .exists()
            )
            query = query.where(linked if filters["linked_communication"] else ~linked)
        if filters.get("active_task") is not None:
            active = (
                select(TaskModel.id)
                .where(
                    TaskModel.related_entity_type == "owner_concern",
                    TaskModel.related_entity_id == concern_model.id,
                    TaskModel.status.in_(("open", "in_progress")),
                    TaskModel.deleted_at_utc.is_(None),
                )
                .exists()
            )
            query = query.where(active if filters["active_task"] else ~active)
        return query

    def create_task(self, connection, values, correlation_id, record_change):
        task_values = {
            "title": values["title"],
            "notes": values.get("notes"),
            "priority": values.get("priority", "normal"),
            "dueAtUtc": values.get("due_at_utc"),
            "dueTimezone": values.get("due_timezone"),
            "isAllDay": values.get("is_all_day", False),
            "relatedEntityType": values["related_entity_type"],
            "relatedEntityId": values["related_entity_id"],
            "relatedLabel": values["related_label"],
        }
        return self.task_operations.create_task(
            connection,
            TaskCreateCommand.from_mapping(task_values),
            correlation_id=correlation_id,
            record_change=record_change,
        )

    def attention_previews(self, connection, concern_ids, as_of):
        if not concern_ids or self.attention_reader is None:
            return {}
        ids = self.attention_reader.governing_task_ids(
            connection,
            AttentionWindow(as_of, "needs_action", source_kind="owner_concern"),
            concern_ids,
        )
        return {
            key: tasks[0]
            for key, tasks in self.task_views(
                connection, ids, limit=1, task_ids=tuple(ids.values())
            ).items()
            if tasks
        }

    def task_views(
        self, connection, concern_ids, *, limit=OWNER_CONCERN_TASK_SUMMARY_LIMIT, task_ids=None
    ):
        # Detail exposes a bounded recent summary; TASK-001 owns full history.
        task_rank = (
            func.row_number()
            .over(
                partition_by=TaskModel.related_entity_id,
                order_by=(
                    TaskModel.status.in_(("open", "in_progress")).desc(),
                    func.coalesce(TaskModel.follow_up_at_utc, TaskModel.due_at_utc)
                    .asc()
                    .nulls_last(),
                    TaskModel.updated_at_utc.desc(),
                    TaskModel.id.desc(),
                ),
            )
            .label("task_rank")
        )
        ranked = (
            select(
                TaskModel.related_entity_id,
                TaskModel.id,
                TaskModel.status,
                TaskModel.title,
                TaskModel.due_at_utc,
                TaskModel.due_timezone,
                TaskModel.priority,
                TaskModel.follow_up_at_utc,
                TaskModel.follow_up_timezone,
                TaskModel.waiting_for_label,
                select(OwnerConcernFollowUpOperationModel.id)
                .where(OwnerConcernFollowUpOperationModel.task_id == TaskModel.id)
                .exists()
                .label("concern_follow_up"),
                task_rank,
            )
            .where(
                TaskModel.related_entity_type == "owner_concern",
                TaskModel.related_entity_id.in_(concern_ids),
                TaskModel.deleted_at_utc.is_(None),
                *([TaskModel.id.in_(task_ids)] if task_ids is not None else []),
            )
            .subquery()
        )
        rows = connection.execute(
            select(ranked)
            .where(ranked.c.task_rank <= limit)
            .order_by(ranked.c.related_entity_id, ranked.c.task_rank)
        ).mappings()
        result = {item: [] for item in concern_ids}
        for row in rows:
            result[row["related_entity_id"]].append(
                {
                    "id": row["id"],
                    "status": row["status"],
                    "title": row["title"],
                    "dueAtUtc": row["due_at_utc"],
                    "dueTimezone": row["due_timezone"],
                    "priority": row["priority"],
                    "followUpAtUtc": row["follow_up_at_utc"],
                    "followUpTimezone": row["follow_up_timezone"],
                    "waitingForLabel": row["waiting_for_label"],
                    "concernFollowUp": row["concern_follow_up"],
                }
            )
        return result

    def active_task_versions(self, connection, concern_id):
        rows = connection.execute(
            select(TaskModel.id, TaskModel.revision)
            .where(
                TaskModel.related_entity_type == "owner_concern",
                TaskModel.related_entity_id == concern_id,
                TaskModel.status.in_(("open", "in_progress")),
                TaskModel.deleted_at_utc.is_(None),
            )
            .order_by(TaskModel.id)
        )
        return [tuple(row) for row in rows]

    def active_task_counts(self, connection, concern_ids):
        rows = connection.execute(
            select(TaskModel.related_entity_id, func.count())
            .where(
                TaskModel.related_entity_type == "owner_concern",
                TaskModel.related_entity_id.in_(concern_ids),
                TaskModel.status.in_(("open", "in_progress")),
                TaskModel.deleted_at_utc.is_(None),
            )
            .group_by(TaskModel.related_entity_id)
        ).all()
        return {row[0]: row[1] for row in rows}

    def communication_counts(self, connection, concern_ids):
        rows = connection.execute(
            select(CommunicationLinkModel.entity_id, func.count())
            .join(CommunicationModel)
            .where(
                CommunicationLinkModel.entity_type == "owner_concern",
                CommunicationModel.status != "discarded",
                CommunicationLinkModel.entity_id.in_(concern_ids),
            )
            .group_by(CommunicationLinkModel.entity_id)
        ).all()
        return {row[0]: row[1] for row in rows}

    def linked_conversations(self, connection, concern, *, live=True, offset=0):
        rows = connection.execute(
            select(
                CommunicationModel.id,
                CommunicationModel.subject,
                CommunicationModel.occurred_at_utc,
                CommunicationModel.status,
                CommunicationModel.channel,
                CommunicationLinkModel.id.in_(self._added_link_ids()).label("added_later"),
                CommunicationLinkModel.id.label("link_id"),
            )
            .join(CommunicationLinkModel)
            .where(
                CommunicationLinkModel.entity_type == "owner_concern",
                CommunicationModel.status != "discarded",
                CommunicationLinkModel.entity_id == concern.id,
            )
            .order_by(CommunicationModel.occurred_at_utc.desc(), CommunicationModel.id.desc())
            .limit(20)
            .offset(offset)
        ).mappings()
        return [
            {
                "id": row["id"],
                "subject": row["subject"],
                "occurredAtUtc": row["occurred_at_utc"],
                "status": row["status"],
                **(
                    {
                        "channel": row["channel"],
                        "linkId": row["link_id"],
                        "canUnlink": row["added_later"]
                        and row["id"] != concern.originating_communication_id,
                    }
                    if live
                    else {}
                ),
            }
            for row in rows
        ]

    def detail_projection(self, connection, concern, *, live=False):
        predecessor = None
        successor = None
        if concern.replaces_concern_id:
            predecessor = (
                connection.execute(
                    select(
                        OwnerConcernModel.id, OwnerConcernModel.status, OwnerConcernModel.summary
                    ).where(OwnerConcernModel.id == concern.replaces_concern_id)
                )
                .mappings()
                .first()
            )
        successor = (
            connection.execute(
                select(
                    OwnerConcernModel.id, OwnerConcernModel.status, OwnerConcernModel.summary
                ).where(OwnerConcernModel.replaces_concern_id == concern.id)
            )
            .mappings()
            .first()
        )
        source = None
        if concern.originating_communication_id:
            source = (
                connection.execute(
                    select(
                        CommunicationModel.id,
                        CommunicationModel.status,
                        CommunicationModel.superseded_by_communication_id,
                    ).where(CommunicationModel.id == concern.originating_communication_id)
                )
                .mappings()
                .first()
            )
        property_row = (
            connection.execute(
                select(PropertyModel.__table__).where(PropertyModel.id == concern.property_id)
            )
            .mappings()
            .first()
        )
        owner_row = (
            connection.execute(
                select(PartyModel.__table__).where(PartyModel.id == concern.owner_party_id)
            )
            .mappings()
            .first()
        )
        space_row = (
            None
            if concern.space_id is None
            else connection.execute(
                select(SpaceModel.__table__).where(SpaceModel.id == concern.space_id)
            )
            .mappings()
            .first()
        )
        lease_row = (
            None
            if concern.lease_id is None
            else connection.execute(
                select(LeaseModel.__table__).where(LeaseModel.id == concern.lease_id)
            )
            .mappings()
            .first()
        )
        tenant_row = (
            None
            if concern.tenant_party_id is None
            else connection.execute(
                select(PartyModel.__table__).where(PartyModel.id == concern.tenant_party_id)
            )
            .mappings()
            .first()
        )
        tenant_profile = (
            None
            if concern.tenant_party_id is None
            else connection.execute(
                select(TenantProfileModel.__table__).where(
                    TenantProfileModel.party_id == concern.tenant_party_id
                )
            )
            .mappings()
            .first()
        )
        today = (
            datetime.now(UTC).astimezone(ZoneInfo(property_row["time_zone"])).date().isoformat()
            if property_row
            else None
        )
        participation = None
        if concern.lease_id and concern.tenant_party_id and today:
            participation = (
                connection.execute(
                    select(LeaseParticipantModel.id).where(
                        LeaseParticipantModel.lease_id == concern.lease_id,
                        LeaseParticipantModel.tenant_party_id == concern.tenant_party_id,
                        LeaseParticipantModel.starts_on <= today,
                        (
                            LeaseParticipantModel.ends_on.is_(None)
                            | (LeaseParticipantModel.ends_on > today)
                        ),
                    )
                ).first()
                is not None
            )
        occupancy = None
        availability = None
        if concern.space_id and today:
            occupancy = connection.execute(
                select(SpaceOccupancyPeriodModel.occupancy_status).where(
                    SpaceOccupancyPeriodModel.space_id == concern.space_id,
                    SpaceOccupancyPeriodModel.record_state == "valid",
                    SpaceOccupancyPeriodModel.starts_on <= today,
                    (
                        SpaceOccupancyPeriodModel.ends_on.is_(None)
                        | (SpaceOccupancyPeriodModel.ends_on > today)
                    ),
                )
            ).scalar_one_or_none()
            availability = (
                connection.execute(
                    select(SpaceAvailabilityModel.__table__).where(
                        SpaceAvailabilityModel.space_id == concern.space_id
                    )
                )
                .mappings()
                .first()
            )
        return {
            "predecessor": None
            if predecessor is None
            else {
                "id": predecessor["id"],
                "status": predecessor["status"],
                "summary": predecessor["summary"],
            },
            "successor": None
            if successor is None
            else {
                "id": successor["id"],
                "status": successor["status"],
                "summary": successor["summary"],
            },
            "originatingCommunicationState": None
            if source is None
            else {
                "id": source["id"],
                "status": source["status"],
                "supersededByCommunicationId": source["superseded_by_communication_id"],
            },
            "currentSourceState": {
                "propertyStatus": None if property_row is None else property_row["status"],
                "propertyDisplayName": None
                if property_row is None
                else property_row["display_name"],
                **(
                    {
                        "ownerRelationshipCurrent": connection.execute(
                            select(PropertyOwnershipModel.id)
                            .where(
                                PropertyOwnershipModel.property_id == concern.property_id,
                                PropertyOwnershipModel.party_id == concern.owner_party_id,
                                PropertyOwnershipModel.owner_kind == "client_owner",
                                PropertyOwnershipModel.starts_on <= today,
                                or_(
                                    PropertyOwnershipModel.ends_on.is_(None),
                                    PropertyOwnershipModel.ends_on > today,
                                ),
                            )
                            .limit(1)
                        ).first()
                        is not None
                    }
                    if live and property_row is not None
                    else {}
                ),
                "ownerArchived": owner_row is not None and owner_row["archived_at"] is not None,
                "ownerDisplayName": None if owner_row is None else owner_row["display_name"],
                "spaceStatus": None if space_row is None else space_row["status"],
                "spaceDisplayName": None if space_row is None else space_row["display_name"],
                "leaseStatus": None if lease_row is None else lease_row["status"],
                "leaseActualMoveOutOn": None
                if lease_row is None
                else lease_row["actual_move_out_on"],
                "tenantArchived": tenant_row is not None and tenant_row["archived_at"] is not None,
                "tenantDisplayName": None if tenant_row is None else tenant_row["display_name"],
                "tenantProfileActive": tenant_profile is not None
                and tenant_profile["archived_at"] is None,
                "tenantParticipationActive": participation,
                "occupancyStatus": occupancy,
                "availabilityStatus": None
                if availability is None
                else availability["availability_status"],
                "availableOn": None if availability is None else availability["available_on"],
            },
            "recentCommunications": self.linked_conversations(connection, concern, live=live),
        }
