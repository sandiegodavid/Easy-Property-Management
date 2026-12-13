"""SQLite adapter and composition-side context implementation for COM-001."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.communications.application.ports import CommunicationContextOperations
from app.modules.communications.domain.models import (
    Communication,
    CommunicationLink,
    CommunicationOperation,
    CommunicationParticipant,
)
from app.modules.communications.infrastructure.sqlalchemy_models import (
    CommunicationLinkModel,
    CommunicationModel,
    CommunicationOperationModel,
    CommunicationParticipantModel,
)
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

Result = TypeVar("Result")
LIST_SCAN_CHUNK = 200
MAX_LIST_CANDIDATES = 1_000


class SQLiteCommunicationUnitOfWork:
    def __init__(
        self, database, recorder: AuditRecorder, context: CommunicationContextOperations
    ) -> None:
        self.engine = create_sqlite_engine(database)
        self.recorder = recorder
        self.context = context

    def write(self, operation: Callable[[Any], Result]) -> Result:
        with immediate_transaction(self.engine) as connection:
            return operation(_Transaction(connection, self.recorder, self.context))

    def read(self, operation: Callable[[Any], Result]) -> Result:
        with self.engine.connect() as connection:
            return operation(_Transaction(connection, self.recorder, self.context))


class _Transaction:
    def __init__(
        self, connection: Any, recorder: AuditRecorder, context: CommunicationContextOperations
    ) -> None:
        self.connection = connection
        self.recorder = recorder
        self.context = context

    def communication(self, item_id):
        row = (
            self.connection.execute(
                select(CommunicationModel).where(CommunicationModel.id == item_id)
            )
            .mappings()
            .first()
        )
        return Communication(**dict(row)) if row else None

    def participants(self, communication_id):
        rows = self.connection.execute(
            select(CommunicationParticipantModel)
            .where(CommunicationParticipantModel.communication_id == communication_id)
            .order_by(
                CommunicationParticipantModel.role,
                func.lower(CommunicationParticipantModel.party_display_name_snapshot),
                CommunicationParticipantModel.id,
            )
        ).mappings()
        return [CommunicationParticipant(**dict(row)) for row in rows]

    def links(self, communication_id):
        rows = self.connection.execute(
            select(CommunicationLinkModel)
            .where(CommunicationLinkModel.communication_id == communication_id)
            .order_by(
                CommunicationLinkModel.entity_type,
                CommunicationLinkModel.entity_id,
                CommunicationLinkModel.id,
            )
        ).mappings()
        return [CommunicationLink(**dict(row)) for row in rows]

    def insert_communication(self, item):
        self.connection.execute(CommunicationModel.__table__.insert().values(**item.__dict__))

    def replace_communication(self, item):
        self.connection.execute(
            CommunicationModel.__table__.update()
            .where(CommunicationModel.id == item.id)
            .values(**item.__dict__)
        )

    def insert_participant(self, item):
        self.connection.execute(
            CommunicationParticipantModel.__table__.insert().values(**item.__dict__)
        )

    def insert_link(self, item):
        self.connection.execute(CommunicationLinkModel.__table__.insert().values(**item.__dict__))

    def replace_link(self, item):
        self.connection.execute(
            CommunicationLinkModel.__table__.update()
            .where(CommunicationLinkModel.id == item.id)
            .values(**item.__dict__)
        )

    def delete_participants(self, communication_id):
        self.connection.execute(
            CommunicationParticipantModel.__table__.delete().where(
                CommunicationParticipantModel.communication_id == communication_id
            )
        )

    def delete_links(self, communication_id):
        self.connection.execute(
            CommunicationLinkModel.__table__.delete().where(
                CommunicationLinkModel.communication_id == communication_id
            )
        )

    def operation(self, key):
        row = (
            self.connection.execute(
                select(CommunicationOperationModel).where(
                    CommunicationOperationModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )
        return CommunicationOperation(**dict(row)) if row else None

    def insert_operation(self, item):
        self.connection.execute(
            CommunicationOperationModel.__table__.insert().values(**item.__dict__)
        )

    def operation_by_id(self, operation_id):
        row = (
            self.connection.execute(
                select(CommunicationOperationModel).where(
                    CommunicationOperationModel.id == operation_id
                )
            )
            .mappings()
            .first()
        )
        return CommunicationOperation(**dict(row)) if row else None

    def participant_snapshots(self, items):
        return self.context.participant_snapshots(
            self.connection, [(item.party_id, item.party_contact_method_id) for item in items]
        )

    def link_zones(self, items):
        return self.context.link_zones(
            self.connection, [(item.entity_type, item.entity_id) for item in items]
        )

    def inherited_tasks(self, item_id, offset, limit):
        return self.context.inherited_tasks(self.connection, item_id, offset, limit)

    def create_follow_up(self, **kwargs):
        return self.context.create_follow_up(self.connection, **kwargs)

    def task_views(self, communication_id):
        return self.context.task_views(self.connection, communication_id)

    def link_contexts(self, links):
        return self.context.link_contexts(self.connection, links)

    def list_card_details(self, items):
        ids = {item["id"] for item in items}
        if not ids:
            return
        participants = {item_id: [] for item_id in ids}
        rows = self.connection.execute(
            select(
                CommunicationParticipantModel.communication_id,
                CommunicationParticipantModel.party_display_name_snapshot,
            )
            .where(CommunicationParticipantModel.communication_id.in_(ids))
            .order_by(CommunicationParticipantModel.party_display_name_snapshot)
        )
        for item_id, name in rows:
            if {"partyDisplayName": name} not in participants[item_id]:
                participants[item_id].append({"partyDisplayName": name})
        counts = self.context.task_counts(self.connection, ids)
        for item in items:
            item["participants"] = participants[item["id"]]
            item["followUpCount"] = counts.get(item["id"], 0)

    def list_views(self, query):
        base_query = _communication_list_base_query(query)
        # Local-date conversion needs IANA-zone rules that SQLite does not provide.
        # Scan ordered database chunks and return a cursor for the last scanned
        # record whenever a selective filter has not yet filled the page.
        output: list[dict[str, object]] = []
        scan_cursor = query.cursor
        scanned = 0
        while True:
            chunk_query = _apply_communication_cursor(base_query, scan_cursor)
            rows = list(self.connection.execute(chunk_query.limit(LIST_SCAN_CHUNK)).mappings())
            if not rows:
                return output, None
            scanned += len(rows)
            matching_ids = (
                self.context.matching_communication_ids_for_task_status(
                    self.connection,
                    {row["id"] for row in rows},
                    query.task_status,
                )
                if query.task_status
                else None
            )
            scan_cursor, filled = _collect_matching_communications(
                rows, output, query, matching_ids
            )
            if filled:
                return output, scan_cursor
            if scanned >= MAX_LIST_CANDIDATES:
                return output, scan_cursor
            if len(rows) < LIST_SCAN_CHUNK:
                return output, None

    def record_change(self, **kwargs):
        self.recorder.record_change(self.connection.connection.driver_connection, **kwargs)


def _communication_list_base_query(filters):
    query = select(
        CommunicationModel.id,
        CommunicationModel.subject,
        CommunicationModel.direction,
        CommunicationModel.channel,
        CommunicationModel.status,
        CommunicationModel.occurred_at_utc,
        CommunicationModel.occurred_timezone,
    ).order_by(CommunicationModel.occurred_at_utc.desc(), CommunicationModel.id.desc())
    if filters.status:
        query = query.where(CommunicationModel.status == filters.status)
    if filters.direction:
        query = query.where(CommunicationModel.direction == filters.direction)
    if filters.channel:
        query = query.where(CommunicationModel.channel == filters.channel)
    if filters.party_id:
        query = query.where(
            CommunicationModel.id.in_(
                select(CommunicationParticipantModel.communication_id).where(
                    CommunicationParticipantModel.party_id == filters.party_id
                )
            )
        )
    if filters.entity_type and filters.entity_id:
        query = query.where(
            CommunicationModel.id.in_(
                select(CommunicationLinkModel.communication_id).where(
                    CommunicationLinkModel.entity_type == filters.entity_type,
                    CommunicationLinkModel.entity_id == filters.entity_id,
                )
            )
        )
    return _apply_communication_cursor(query, filters.cursor)


def _apply_communication_cursor(query, cursor):
    if not cursor:
        return query
    occurred, item_id = cursor
    return query.where(
        (CommunicationModel.occurred_at_utc < occurred)
        | ((CommunicationModel.occurred_at_utc == occurred) & (CommunicationModel.id < item_id))
    )


def _collect_matching_communications(rows, output, filters, matching_ids):
    scan_cursor = None
    for row in rows:
        scan_cursor = (row["occurred_at_utc"], row["id"])
        if matching_ids is not None and row["id"] not in matching_ids:
            continue
        local_date = (
            datetime.fromisoformat(row["occurred_at_utc"].replace("Z", "+00:00"))
            .astimezone(ZoneInfo(row["occurred_timezone"]))
            .date()
            .isoformat()
        )
        if filters.occurred_on_or_after and local_date < filters.occurred_on_or_after:
            continue
        if filters.occurred_on_or_before and local_date > filters.occurred_on_or_before:
            continue
        output.append(
            {
                "id": row["id"],
                "subject": row["subject"],
                "direction": row["direction"],
                "channel": row["channel"],
                "status": row["status"],
                "occurredAtUtc": row["occurred_at_utc"],
                "occurredTimezone": row["occurred_timezone"],
            }
        )
        if len(output) >= filters.limit:
            return scan_cursor, True
    return scan_cursor, False
