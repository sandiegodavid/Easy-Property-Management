from collections.abc import Callable
from typing import Any, TypeVar

from sqlalchemy import case, select

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.read_marker import SQLiteAuditReadMarker
from app.modules.owner_management.domain.models import Concern
from app.modules.owner_management.infrastructure.sqlalchemy_models import (
    OwnerConcernFollowUpOperationModel,
    OwnerConcernModel,
    OwnerConcernCommandOperationModel,
)
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

Result = TypeVar("Result")


def concern_exists(connection, concern_id: str) -> bool:
    return (
        connection.execute(
            select(OwnerConcernModel.id).where(OwnerConcernModel.id == concern_id)
        ).scalar_one_or_none()
        is not None
    )


class SQLiteOwnerConcernUnitOfWork:
    def __init__(self, database, recorder: AuditRecorder, context) -> None:
        self.engine = create_sqlite_engine(database)
        self.recorder = recorder
        self.context = context

    def write(self, operation: Callable[[Any], Result]) -> Result:
        with immediate_transaction(self.engine) as connection:
            return operation(_Tx(connection, self))

    def read(self, operation: Callable[[Any], Result]) -> Result:
        with self.engine.connect() as connection:
            return operation(_Tx(connection, self))


class _Tx:
    def __init__(self, connection, owner):
        self.connection, self.owner = connection, owner

    def read_marker(self):
        return SQLiteAuditReadMarker().marker(self.connection)

    def concern(self, concern_id):
        row = (
            self.connection.execute(
                select(OwnerConcernModel.__table__).where(OwnerConcernModel.id == concern_id)
            )
            .mappings()
            .first()
        )
        return Concern(**dict(row)) if row else None

    def command_operation(self, operation_id):
        return self._command_operation(OwnerConcernCommandOperationModel.id == operation_id)

    def command_operation_by_key(self, key):
        return self._command_operation(OwnerConcernCommandOperationModel.idempotency_key == key)

    def _command_operation(self, predicate):
        row = (
            self.connection.execute(
                select(OwnerConcernCommandOperationModel.__table__).where(predicate)
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    def insert_command_operation(self, values):
        self.connection.execute(
            OwnerConcernCommandOperationModel.__table__.insert().values(**values)
        )

    def insert_concern(self, item):
        self.connection.execute(OwnerConcernModel.__table__.insert().values(**item.__dict__))

    def replace_concern(self, item):
        self.connection.execute(
            OwnerConcernModel.__table__.update()
            .where(OwnerConcernModel.id == item.id)
            .values(**item.__dict__)
        )

    def insert_follow_up_operation(self, values):
        self.connection.execute(
            OwnerConcernFollowUpOperationModel.__table__.insert().values(**values)
        )

    def duplicate_candidates(self, **filters):
        if filters.get("replaces_concern_id"):
            return self.concern_page(replaces_concern_id=filters["replaces_concern_id"], limit=1)
        query = (
            self._duplicates(filters)
            .order_by(OwnerConcernModel.raised_at_utc.desc(), OwnerConcernModel.id)
            .limit(20)
        )
        return [Concern(**dict(item)) for item in self.connection.execute(query).mappings()]

    def duplicate_versions(self, **filters):
        query = (
            self._duplicates(filters)
            .with_only_columns(OwnerConcernModel.id, OwnerConcernModel.revision)
            .order_by(OwnerConcernModel.id)
        )
        return [tuple(row) for row in self.connection.execute(query)]

    @staticmethod
    def _duplicates(filters):
        query = select(OwnerConcernModel).where(
            OwnerConcernModel.owner_party_id == filters["owner_party_id"],
            OwnerConcernModel.property_id == filters["property_id"],
            OwnerConcernModel.concern_type == filters["concern_type"],
            OwnerConcernModel.status.in_(("open", "in_progress")),
        )
        for column, key in (
            (OwnerConcernModel.space_id, "space_id"),
            (OwnerConcernModel.lease_id, "lease_id"),
            (OwnerConcernModel.tenant_party_id, "tenant_party_id"),
        ):
            if filters.get(key) is not None:
                query = query.where(column == filters[key])
        return query

    def concern_page(self, *, limit=101, cursor=None, **filters):
        query = select(OwnerConcernModel)
        for column, key in (
            (OwnerConcernModel.owner_party_id, "owner_party_id"),
            (OwnerConcernModel.property_id, "property_id"),
            (OwnerConcernModel.space_id, "space_id"),
            (OwnerConcernModel.lease_id, "lease_id"),
            (OwnerConcernModel.tenant_party_id, "tenant_party_id"),
            (OwnerConcernModel.concern_type, "concern_type"),
            (OwnerConcernModel.priority, "priority"),
            (OwnerConcernModel.status, "status"),
            (OwnerConcernModel.replaces_concern_id, "replaces_concern_id"),
        ):
            if filters.get(key) is not None:
                query = query.where(column == filters[key])
        if filters.get("q"):
            query = query.where(OwnerConcernModel.summary.icontains(filters["q"], autoescape=True))
        query = self.owner.context.apply_concern_filters(
            self.connection, query, filters, OwnerConcernModel
        )
        order = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
        # SQLite CASE keeps priority ordering deterministic while raised time remains descending.
        rank = case(order, value=OwnerConcernModel.priority)
        if cursor:
            cursor_rank, cursor_raised, cursor_id = cursor
            query = query.where(
                (rank > cursor_rank)
                | (
                    (rank == cursor_rank)
                    & (
                        (OwnerConcernModel.raised_at_utc < cursor_raised)
                        | (
                            (OwnerConcernModel.raised_at_utc == cursor_raised)
                            & (OwnerConcernModel.id < cursor_id)
                        )
                    )
                )
            )
        query = query.order_by(
            rank, OwnerConcernModel.raised_at_utc.desc(), OwnerConcernModel.id.desc()
        ).limit(limit)
        return [Concern(**dict(item)) for item in self.connection.execute(query).mappings()]

    def context(self, **values):
        return self.owner.context.context(self.connection, values)

    def files(self, concern_id, *, history=False, offset=0):
        return self.owner.context.files(self.connection, concern_id, history=history, offset=offset)

    def linked_conversations(self, concern, offset):
        return self.owner.context.linked_conversations(self.connection, concern, offset=offset)

    def conversation_origins(self, communication_id, as_of):
        return self.owner.context.conversation_origins(self.connection, communication_id, as_of)

    def conversation_choices(self, scope, query, after, limit):
        return self.owner.context.conversation_choices(self.connection, scope, query, after, limit)

    def unlink_conversation(self, concern, communication_id, unlink):
        self.owner.context.unlink_conversation(
            self.connection, concern, communication_id, unlink, self.record_change
        )

    def link_conversation(self, concern, communication_id):
        return self.owner.context.link_conversation(
            self.connection, concern, communication_id, self.record_change
        )

    def active_property(self, property_id):
        return self.owner.context.active_property(self.connection, property_id)

    def originating_communication(self, *args):
        return self.owner.context.originating_communication(self.connection, *args)

    def create_task(self, values, *, correlation_id):
        return self.owner.context.create_task(
            self.connection, values, correlation_id, self.record_change
        )

    def task_views(self, concern_ids, **options):
        return self.owner.context.task_views(self.connection, concern_ids, **options)

    def attention_previews(self, concern_ids, as_of):
        return self.owner.context.attention_previews(self.connection, concern_ids, as_of)

    def active_task_versions(self, concern_id):
        return self.owner.context.active_task_versions(self.connection, concern_id)

    def active_task_counts(self, concern_ids):
        return self.owner.context.active_task_counts(self.connection, concern_ids)

    def communication_counts(self, concern_ids):
        return self.owner.context.communication_counts(self.connection, concern_ids)

    def detail_projection(self, concern, *, live=False):
        return self.owner.context.detail_projection(self.connection, concern, live=live)

    def record_change(self, **change):
        self.owner.recorder.record_change(self.connection.connection.driver_connection, **change)


class SQLiteOwnerConcernPropertyArchiveGuard:
    def conflict(self, connection, property_id: str) -> str | None:
        row = connection.execute(
            select(OwnerConcernModel.id)
            .where(
                OwnerConcernModel.property_id == property_id,
                OwnerConcernModel.status.in_(("open", "in_progress")),
            )
            .limit(1)
        ).first()
        return "Unresolved owner concerns prevent property archival." if row else None
