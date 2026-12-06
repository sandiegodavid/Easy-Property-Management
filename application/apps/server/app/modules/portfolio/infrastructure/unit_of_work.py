"""SQLite transaction adapter for PORT-001."""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from json import dumps, loads
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.parties.application.ports import PartyTransactionOperations
from app.modules.parties.domain.models import PartyContactMethod
from app.modules.portfolio.application.ports import (
    PartyRoleActivityGuard,
    PortfolioConflictError,
    PortfolioTransaction,
    PropertyArchiveGuard,
    RentalArchiveGuard,
    RentalLabel,
)
from app.modules.portfolio.application.source_timeline import (
    PortfolioSourceTimelineService,
    SourceTimelineChangeSet,
)
from app.modules.portfolio.domain.models import (
    Party,
    Property,
    PropertyOwnership,
    Space,
    SpaceAvailability,
    SpaceOccupancyPeriod,
)
from app.modules.portfolio.infrastructure.attention_reader import SQLitePortfolioAttentionReader
from app.modules.portfolio.infrastructure.sqlalchemy_models import (
    PropertyModel,
    PortfolioInventoryOperationModel,
    PropertyOwnershipModel,
    SpaceAvailabilityModel,
    SpaceModel,
    SpaceOccupancyPeriodModel,
    SpaceStatusOperationModel,
)
from app.modules.portfolio.infrastructure.directory_reader import portfolio_status_counts
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

Result = TypeVar("Result")


def _zone_today(time_zone: str | None) -> str:
    return datetime.now(ZoneInfo(time_zone) if time_zone else UTC).date().isoformat()


class SQLitePortfolioPartyRoleActivityGuard:
    """Keeps current and scheduled client-owner identities available."""

    def conflict(self, connection, party_id: str) -> str | None:
        rows = connection.execute(
            select(PropertyOwnershipModel.ends_on, PropertyModel.time_zone)
            .join(PropertyModel, PropertyModel.id == PropertyOwnershipModel.property_id)
            .where(PropertyOwnershipModel.party_id == party_id)
        ).all()
        has_open = any(
            ends_on is None or ends_on > _zone_today(time_zone) for ends_on, time_zone in rows
        )
        return (
            "A current or scheduled property ownership prevents party archival."
            if has_open
            else None
        )


class SQLitePortfolioRoleSummaryReader:
    def __init__(self, database) -> None:
        self.engine = create_sqlite_engine(database)

    def active_roles(self, party_id):
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(PropertyOwnershipModel.ends_on, PropertyModel.time_zone)
                .join(PropertyModel, PropertyModel.id == PropertyOwnershipModel.property_id)
                .where(
                    PropertyOwnershipModel.party_id == party_id,
                    or_(
                        PropertyOwnershipModel.ends_on.is_(None),
                        PropertyOwnershipModel.ends_on > PropertyOwnershipModel.starts_on,
                    ),
                )
            ).all()
        has_open = any(
            ends_on is None or ends_on > _zone_today(time_zone) for ends_on, time_zone in rows
        )
        return {"client_owner"} if has_open else set()


_OWNERSHIP_ORDER = (
    PropertyOwnershipModel.share_basis_points.desc().nullslast(),
    case((PropertyOwnershipModel.owner_kind == "local_operator", 0), else_=1),
    PropertyOwnershipModel.starts_on,
    PropertyOwnershipModel.party_id,
    PropertyOwnershipModel.id,
)
_SPACE_ORDER = (
    func.lower(SpaceModel.display_name),
    SpaceModel.created_at,
    SpaceModel.id,
)
_OCCUPANCY_ORDER = (
    SpaceOccupancyPeriodModel.starts_on,
    SpaceOccupancyPeriodModel.created_at,
    SpaceOccupancyPeriodModel.id,
)


class SQLitePortfolioUnitOfWork:
    def __init__(
        self,
        database,
        recorder: AuditRecorder,
        party_role_guards: tuple[PartyRoleActivityGuard, ...] = (),
        property_archive_guards: tuple[PropertyArchiveGuard, ...] = (),
        party_operations: PartyTransactionOperations | None = None,
        *,
        rental_archive_guard: RentalArchiveGuard | None = None,
    ) -> None:
        self.engine = create_sqlite_engine(database)
        self.recorder = recorder
        self.party_role_guards = party_role_guards
        self.property_archive_guards = property_archive_guards
        self.rental_archive_guard = rental_archive_guard
        self.party_operations = party_operations

    def write(self, operation: Callable[[PortfolioTransaction], Result]) -> Result:
        try:
            with immediate_transaction(self.engine) as connection:
                return operation(
                    _SQLitePortfolioTransaction(
                        connection,
                        self.recorder,
                        self.party_role_guards,
                        self.property_archive_guards,
                        self.party_operations,
                        rental_archive_guard=self.rental_archive_guard,
                    )
                )
        except OperationalError as error:
            if "locked" in str(error).casefold():
                raise PortfolioConflictError(
                    "The portfolio changed concurrently; reload it and try again."
                ) from error
            raise

    def read(self, operation: Callable[[PortfolioTransaction], Result]) -> Result:
        # Keep a source page's rows, status facts, and total in one SQLite snapshot.
        with self.engine.connect() as connection:
            with connection.begin():
                return operation(
                    _SQLitePortfolioTransaction(
                        connection,
                        self.recorder,
                        self.party_role_guards,
                        self.property_archive_guards,
                        self.party_operations,
                        rental_archive_guard=self.rental_archive_guard,
                    )
                )

    def get_property(self, property_id: str) -> Property | None:
        with Session(self.engine) as session:
            row = session.get(PropertyModel, property_id)
            return _property(row) if row else None

    def get_space(self, space_id: str) -> Space | None:
        with Session(self.engine) as session:
            row = session.get(SpaceModel, space_id)
            return _space(row) if row else None

    def ownerships(self, property_id: str) -> list[PropertyOwnership]:
        with Session(self.engine) as session:
            query = (
                select(PropertyOwnershipModel)
                .where(PropertyOwnershipModel.property_id == property_id)
                .order_by(*_OWNERSHIP_ORDER)
            )
            return [_ownership(row) for row in session.execute(query).scalars()]

    def spaces(self, property_id: str, *, active_only: bool = False) -> list[Space]:
        with Session(self.engine) as session:
            query = (
                select(SpaceModel)
                .where(SpaceModel.property_id == property_id)
                .order_by(*_SPACE_ORDER)
            )
            if active_only:
                query = query.where(SpaceModel.status == "active")
            return [_space(row) for row in session.execute(query).scalars()]

    def parties(self, *, active_only: bool = False) -> list[Party]:
        if self.party_operations is None:
            raise RuntimeError("PartyTransactionOperations is required to list parties.")
        with self.engine.connect() as connection:
            return self.party_operations.list_parties(connection, include_archived=not active_only)

    def parties_for_ownerships(self, ownerships: list[PropertyOwnership]) -> dict[str, Party]:
        party_ids = {item.party_id for item in ownerships if item.party_id is not None}
        if not party_ids:
            return {}
        if self.party_operations is None:
            raise RuntimeError("PartyTransactionOperations is required to load parties.")
        with self.engine.connect() as connection:
            return self.party_operations.parties_by_ids(connection, party_ids)

    def property_views(
        self, *, status: str | None = None
    ) -> list[tuple[Property, list[PropertyOwnership], dict[str, Party], list[Space]]]:
        with Session(self.engine) as session:
            query = select(PropertyModel).order_by(
                func.lower(PropertyModel.display_name), PropertyModel.id
            )
            if status is not None:
                query = query.where(PropertyModel.status == status)
            properties = [_property(row) for row in session.execute(query).scalars()]
            property_ids = [item.id for item in properties]
            if not property_ids:
                return []
            ownerships = [
                _ownership(row)
                for row in session.execute(
                    select(PropertyOwnershipModel)
                    .where(PropertyOwnershipModel.property_id.in_(property_ids))
                    .order_by(*_OWNERSHIP_ORDER)
                ).scalars()
            ]
            spaces = [
                _space(row)
                for row in session.execute(
                    select(SpaceModel)
                    .where(SpaceModel.property_id.in_(property_ids))
                    .order_by(*_SPACE_ORDER)
                ).scalars()
            ]
            party_ids = {item.party_id for item in ownerships if item.party_id is not None}
            parties = (
                {}
                if not party_ids
                else self.party_operations.parties_by_ids(session.connection(), party_ids)
            )
            by_property: dict[str, list[PropertyOwnership]] = defaultdict(list)
            for ownership in ownerships:
                by_property[ownership.property_id].append(ownership)
            spaces_by_property: dict[str, list[Space]] = defaultdict(list)
            for space in spaces:
                spaces_by_property[space.property_id].append(space)
            return [
                (item, by_property[item.id], parties, spaces_by_property[item.id])
                for item in properties
            ]

    def space_statuses(
        self, space_ids: list[str]
    ) -> tuple[dict[str, list[SpaceOccupancyPeriod]], dict[str, SpaceAvailability]]:
        if not space_ids:
            return {}, {}
        with Session(self.engine) as session:
            periods = [
                _period(row)
                for row in session.execute(
                    select(SpaceOccupancyPeriodModel)
                    .where(SpaceOccupancyPeriodModel.space_id.in_(space_ids))
                    .order_by(*_OCCUPANCY_ORDER)
                ).scalars()
            ]
            availability = [
                _availability(row)
                for row in session.execute(
                    select(SpaceAvailabilityModel).where(
                        SpaceAvailabilityModel.space_id.in_(space_ids)
                    )
                ).scalars()
            ]
        by_space: dict[str, list[SpaceOccupancyPeriod]] = defaultdict(list)
        for period in periods:
            by_space[period.space_id].append(period)
        return by_space, {item.space_id: item for item in availability}


class SQLitePortfolioLeaseOperations:
    """Portfolio-owned operations exposed to lease transactions at composition."""

    def __init__(self, database) -> None:
        self.engine = create_sqlite_engine(database)
        self.source_timeline = PortfolioSourceTimelineService()

    def space(self, connection, space_id):
        row = (
            connection.execute(SpaceModel.__table__.select().where(SpaceModel.id == space_id))
            .mappings()
            .first()
        )
        return Space(**dict(row)) if row else None

    def rental_labels(self, connection, space_ids):
        if not space_ids:
            return {}
        rows = connection.execute(
            select(
                SpaceModel.id,
                SpaceModel.display_name.label("rental_name"),
                PropertyModel.id.label("property_id"),
                PropertyModel.display_name.label("property_name"),
                PropertyModel.time_zone,
            )
            .join(PropertyModel, SpaceModel.property_id == PropertyModel.id)
            .where(SpaceModel.id.in_(space_ids))
        ).mappings()
        return {
            row["id"]: RentalLabel(
                row["property_id"], row["property_name"], row["rental_name"], row["time_zone"]
            )
            for row in rows
        }

    def space_time_zones(self, connection, space_ids):
        if not space_ids:
            return {}
        rows = connection.execute(
            select(SpaceModel.id, PropertyModel.time_zone)
            .join(PropertyModel, SpaceModel.property_id == PropertyModel.id)
            .where(SpaceModel.id.in_(space_ids))
        ).all()
        return {space_id: time_zone for space_id, time_zone in rows if time_zone}

    def property(self, connection, property_id):
        row = (
            connection.execute(
                PropertyModel.__table__.select().where(PropertyModel.id == property_id)
            )
            .mappings()
            .first()
        )
        return Property(**dict(row)) if row else None

    def occupancy_period_relation(self):
        return SQLitePortfolioAttentionReader().occupancy_periods()

    def occupancy_periods(self, connection, space_id):
        rows = (
            connection.execute(
                SpaceOccupancyPeriodModel.__table__.select()
                .where(SpaceOccupancyPeriodModel.space_id == space_id)
                .order_by(*_OCCUPANCY_ORDER)
            )
            .mappings()
            .all()
        )
        return [SpaceOccupancyPeriod(**dict(row)) for row in rows]

    def availability(self, connection, space_id):
        row = (
            connection.execute(
                SpaceAvailabilityModel.__table__.select().where(
                    SpaceAvailabilityModel.space_id == space_id
                )
            )
            .mappings()
            .first()
        )
        return SpaceAvailability(**dict(row)) if row else None

    def insert_occupancy_period(self, connection, item):
        connection.execute(SpaceOccupancyPeriodModel.__table__.insert().values(**item.__dict__))

    def replace_occupancy_period(self, connection, item):
        connection.execute(
            SpaceOccupancyPeriodModel.__table__.update()
            .where(SpaceOccupancyPeriodModel.id == item.id)
            .values(**item.__dict__)
        )

    def replace_space(self, connection, space):
        connection.execute(
            SpaceModel.__table__.update().where(SpaceModel.id == space.id).values(**space.__dict__)
        )

    def status_operation(self, connection, idempotency_key):
        return (
            connection.execute(
                SpaceStatusOperationModel.__table__.select().where(
                    SpaceStatusOperationModel.idempotency_key == idempotency_key
                )
            )
            .mappings()
            .first()
        )

    def source_timeline_operation(self, connection, idempotency_key):
        return self.status_operation(connection, idempotency_key)

    def insert_status_operation(self, connection, operation):
        connection.execute(SpaceStatusOperationModel.__table__.insert().values(**operation))

    def apply_source_timeline(self, connection, changes: SourceTimelineChangeSet):
        return self.source_timeline.apply(self, connection, changes)

    def store_source_timeline_consumer_result(self, connection, operation_id, consumer_result):
        row = (
            connection.execute(
                SpaceStatusOperationModel.__table__.select().where(
                    SpaceStatusOperationModel.id == operation_id
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise KeyError(operation_id)
        snapshot = dict(loads(str(row["result_snapshot"])))
        if "consumerResult" not in snapshot:
            snapshot["consumerResult"] = consumer_result
            connection.execute(
                SpaceStatusOperationModel.__table__.update()
                .where(SpaceStatusOperationModel.id == operation_id)
                .values(result_snapshot=dumps(snapshot, sort_keys=True))
            )

    def space_ids_for_property(self, property_id):
        with Session(self.engine) as session:
            return list(
                session.execute(
                    select(SpaceModel.id).where(SpaceModel.property_id == property_id)
                ).scalars()
            )


class _SQLitePortfolioTransaction:
    def __init__(
        self,
        connection: Any,
        recorder: AuditRecorder,
        role_guards: tuple[PartyRoleActivityGuard, ...],
        property_archive_guards: tuple[PropertyArchiveGuard, ...] = (),
        party_operations: PartyTransactionOperations | None = None,
        *,
        rental_archive_guard: RentalArchiveGuard | None = None,
    ) -> None:
        self.connection = connection
        self.recorder = recorder
        self.role_guards = role_guards
        self.property_archive_guards = property_archive_guards
        self.rental_archive_guard = rental_archive_guard
        self.party_operations = party_operations

    def get_property(self, property_id: str) -> Property | None:
        row = (
            self.connection.execute(
                PropertyModel.__table__.select().where(PropertyModel.id == property_id)
            )
            .mappings()
            .first()
        )
        return Property(**dict(row)) if row else None

    def get_party(self, party_id: str) -> Party | None:
        if self.party_operations is None:
            raise RuntimeError("PartyTransactionOperations is required to load parties.")
        return self.party_operations.party(self.connection, party_id)

    def get_space(self, space_id: str) -> Space | None:
        row = (
            self.connection.execute(SpaceModel.__table__.select().where(SpaceModel.id == space_id))
            .mappings()
            .first()
        )
        return Space(**dict(row)) if row else None

    def spaces(self, property_id: str, *, active_only: bool = False) -> list[Space]:
        query = SpaceModel.__table__.select().where(SpaceModel.property_id == property_id)
        if active_only:
            query = query.where(SpaceModel.status == "active")
        rows = self.connection.execute(query).mappings().all()
        return [Space(**dict(row)) for row in rows]

    def occupancy_periods(self, space_id: str) -> list[SpaceOccupancyPeriod]:
        rows = (
            self.connection.execute(
                SpaceOccupancyPeriodModel.__table__.select()
                .where(SpaceOccupancyPeriodModel.space_id == space_id)
                .order_by(*_OCCUPANCY_ORDER)
            )
            .mappings()
            .all()
        )
        return [SpaceOccupancyPeriod(**dict(row)) for row in rows]

    def availability(self, space_id: str) -> SpaceAvailability | None:
        row = (
            self.connection.execute(
                SpaceAvailabilityModel.__table__.select().where(
                    SpaceAvailabilityModel.space_id == space_id
                )
            )
            .mappings()
            .first()
        )
        return SpaceAvailability(**dict(row)) if row else None

    def status_operation(self, idempotency_key: str) -> dict[str, object] | None:
        row = (
            self.connection.execute(
                SpaceStatusOperationModel.__table__.select().where(
                    SpaceStatusOperationModel.idempotency_key == idempotency_key,
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def insert_status_operation(self, operation: dict[str, object]) -> None:
        self.connection.execute(SpaceStatusOperationModel.__table__.insert().values(**operation))

    def status_operation_by_id(self, operation_id: str) -> dict[str, object] | None:
        row = (
            self.connection.execute(
                SpaceStatusOperationModel.__table__.select().where(
                    SpaceStatusOperationModel.id == operation_id
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def property_views(
        self, *, status: str | None = None
    ) -> list[tuple[Property, list[PropertyOwnership], dict[str, Party], list[Space]]]:
        query = select(PropertyModel).order_by(PropertyModel.display_name, PropertyModel.id)
        if status is not None:
            query = query.where(PropertyModel.status == status)
        properties = [Property(**dict(row)) for row in self.connection.execute(query).mappings()]
        return self._hydrate_property_views(properties)

    def _hydrate_property_views(
        self, properties: list[Property]
    ) -> list[tuple[Property, list[PropertyOwnership], dict[str, Party], list[Space]]]:
        property_ids = [item.id for item in properties]
        if not property_ids:
            return []
        ownerships = [
            PropertyOwnership(**dict(row))
            for row in self.connection.execute(
                select(PropertyOwnershipModel)
                .where(PropertyOwnershipModel.property_id.in_(property_ids))
                .order_by(*_OWNERSHIP_ORDER)
            ).mappings()
        ]
        spaces = [
            Space(**dict(row))
            for row in self.connection.execute(
                select(SpaceModel)
                .where(SpaceModel.property_id.in_(property_ids))
                .order_by(*_SPACE_ORDER)
            ).mappings()
        ]
        party_ids = {item.party_id for item in ownerships if item.party_id is not None}
        parties = (
            {}
            if not party_ids
            else self.party_operations.parties_by_ids(self.connection, party_ids)
        )
        ownership_by_property: dict[str, list[PropertyOwnership]] = defaultdict(list)
        for item in ownerships:
            ownership_by_property[item.property_id].append(item)
        spaces_by_property: dict[str, list[Space]] = defaultdict(list)
        for item in spaces:
            spaces_by_property[item.property_id].append(item)
        return [
            (item, ownership_by_property[item.id], parties, spaces_by_property[item.id])
            for item in properties
        ]

    def property_page_ids(
        self,
        *,
        status: str | None,
        ownership_context: str | None,
        occupancy: str | None,
        availability: str | None,
        needs_attention: bool | None,
        local_days: dict[str, str],
        cursor: tuple[str, str] | None,
        limit: int,
    ) -> tuple[list[str], int]:
        display_key = PropertyModel.display_name
        default_day = next(iter(local_days.values()))
        local_day = case(local_days, value=PropertyModel.time_zone, else_=default_day)
        predicate = [] if status is None else [PropertyModel.status == status]
        active_spaces = SpaceModel.status == "active"
        ownership_active = and_(
            PropertyOwnershipModel.property_id == PropertyModel.id,
            PropertyOwnershipModel.starts_on <= local_day,
            or_(
                PropertyOwnershipModel.ends_on.is_(None), PropertyOwnershipModel.ends_on > local_day
            ),
        )
        local_owner = exists(
            select(1).where(ownership_active, PropertyOwnershipModel.owner_kind == "local_operator")
        )
        client_owner = exists(
            select(1).where(ownership_active, PropertyOwnershipModel.owner_kind == "client_owner")
        )
        if ownership_context == "self_owned":
            predicate.extend((local_owner, ~client_owner))
        elif ownership_context == "managed_for_owner":
            predicate.extend((client_owner, ~local_owner))
        elif ownership_context == "mixed":
            predicate.extend((local_owner, client_owner))
        current_period = and_(
            SpaceOccupancyPeriodModel.space_id == SpaceModel.id,
            SpaceOccupancyPeriodModel.record_state == "valid",
            SpaceOccupancyPeriodModel.starts_on <= local_day,
            or_(
                SpaceOccupancyPeriodModel.ends_on.is_(None),
                SpaceOccupancyPeriodModel.ends_on > local_day,
            ),
        )
        if occupancy is not None:
            predicate.extend(
                (
                    PropertyModel.status == "active",
                    exists(
                        select(1)
                        .select_from(SpaceModel)
                        .join(SpaceOccupancyPeriodModel, current_period)
                        .where(
                            SpaceModel.property_id == PropertyModel.id,
                            active_spaces,
                            SpaceOccupancyPeriodModel.occupancy_status == occupancy,
                        )
                    ),
                )
            )
        effective_availability = SpaceAvailabilityModel.availability_status
        if availability is not None:
            if availability == "available_now":
                availability_match = or_(
                    effective_availability == "available_now",
                    and_(
                        effective_availability == "available_on",
                        SpaceAvailabilityModel.available_on <= local_day,
                    ),
                )
            elif availability == "available_on":
                availability_match = and_(
                    effective_availability == "available_on",
                    SpaceAvailabilityModel.available_on > local_day,
                )
            else:
                availability_match = effective_availability == availability
            predicate.extend(
                (
                    PropertyModel.status == "active",
                    exists(
                        select(1)
                        .select_from(SpaceModel)
                        .join(
                            SpaceAvailabilityModel, SpaceAvailabilityModel.space_id == SpaceModel.id
                        )
                        .where(
                            SpaceModel.property_id == PropertyModel.id,
                            active_spaces,
                            availability_match,
                        )
                    ),
                )
            )
        if needs_attention is not None:
            unknown = exists(
                select(1)
                .select_from(SpaceModel)
                .outerjoin(SpaceOccupancyPeriodModel, current_period)
                .outerjoin(SpaceAvailabilityModel, SpaceAvailabilityModel.space_id == SpaceModel.id)
                .where(
                    SpaceModel.property_id == PropertyModel.id,
                    active_spaces,
                    or_(
                        SpaceOccupancyPeriodModel.occupancy_status == "unknown",
                        SpaceAvailabilityModel.availability_status == "unknown",
                    ),
                )
            )
            predicate.append(unknown if needs_attention else ~unknown)
        count_predicate = tuple(predicate)
        if cursor is not None:
            predicate.append(
                or_(
                    display_key > cursor[0],
                    (display_key == cursor[0]) & (PropertyModel.id > cursor[1]),
                )
            )
        ids = list(
            self.connection.execute(
                select(PropertyModel.id)
                .where(*predicate)
                .order_by(display_key, PropertyModel.id)
                .limit(limit)
            ).scalars()
        )
        total = int(
            self.connection.execute(
                select(func.count()).select_from(PropertyModel).where(*count_predicate)
            ).scalar_one()
        )
        return ids, total

    def property_time_zones(self) -> set[str]:
        return set(self.connection.execute(select(PropertyModel.time_zone).distinct()).scalars())

    def status_summary(self, as_of, property_id=None):
        return portfolio_status_counts(self.connection, as_of, property_id)

    def property_views_for_ids(
        self, property_ids: list[str]
    ) -> list[tuple[Property, list[PropertyOwnership], dict[str, Party], list[Space]]]:
        if not property_ids:
            return []
        order = {property_id: index for index, property_id in enumerate(property_ids)}
        properties = [
            Property(**dict(row))
            for row in self.connection.execute(
                select(PropertyModel).where(PropertyModel.id.in_(property_ids))
            ).mappings()
        ]
        return self._hydrate_property_views(sorted(properties, key=lambda item: order[item.id]))

    def space_statuses(
        self, space_ids: list[str]
    ) -> tuple[dict[str, list[SpaceOccupancyPeriod]], dict[str, SpaceAvailability]]:
        if not space_ids:
            return {}, {}
        periods = [
            SpaceOccupancyPeriod(**dict(row))
            for row in self.connection.execute(
                select(SpaceOccupancyPeriodModel)
                .where(SpaceOccupancyPeriodModel.space_id.in_(space_ids))
                .order_by(*_OCCUPANCY_ORDER)
            ).mappings()
        ]
        availability = [
            SpaceAvailability(**dict(row))
            for row in self.connection.execute(
                select(SpaceAvailabilityModel).where(SpaceAvailabilityModel.space_id.in_(space_ids))
            ).mappings()
        ]
        by_space: dict[str, list[SpaceOccupancyPeriod]] = defaultdict(list)
        for item in periods:
            by_space[item.space_id].append(item)
        return by_space, {item.space_id: item for item in availability}

    def all_ownerships(self, property_id: str) -> list[PropertyOwnership]:
        rows = (
            self.connection.execute(
                PropertyOwnershipModel.__table__.select().where(
                    PropertyOwnershipModel.property_id == property_id,
                )
            )
            .mappings()
            .all()
        )
        return [PropertyOwnership(**dict(row)) for row in rows]

    def ownerships_at(self, property_id: str, when: str) -> list[PropertyOwnership]:
        rows = (
            self.connection.execute(
                PropertyOwnershipModel.__table__.select().where(
                    PropertyOwnershipModel.property_id == property_id,
                    PropertyOwnershipModel.starts_on <= when,
                    (
                        PropertyOwnershipModel.ends_on.is_(None)
                        | (PropertyOwnershipModel.ends_on > when)
                    ),
                )
            )
            .mappings()
            .all()
        )
        return [PropertyOwnership(**dict(row)) for row in rows]

    def future_ownerships(self, property_id: str, after: str) -> list[PropertyOwnership]:
        rows = (
            self.connection.execute(
                PropertyOwnershipModel.__table__.select().where(
                    PropertyOwnershipModel.property_id == property_id,
                    PropertyOwnershipModel.starts_on > after,
                    PropertyOwnershipModel.ends_on.is_(None),
                )
            )
            .mappings()
            .all()
        )
        return [PropertyOwnership(**dict(row)) for row in rows]

    def open_ownerships_for_party(
        self, party_id: str, today: str | None = None
    ) -> list[PropertyOwnership]:
        if today is not None:
            rows = (
                self.connection.execute(
                    PropertyOwnershipModel.__table__.select().where(
                        PropertyOwnershipModel.party_id == party_id,
                        (
                            PropertyOwnershipModel.ends_on.is_(None)
                            | (
                                (PropertyOwnershipModel.ends_on > today)
                                & (
                                    PropertyOwnershipModel.ends_on
                                    > PropertyOwnershipModel.starts_on
                                )
                            )
                        ),
                    )
                )
                .mappings()
                .all()
            )
            return [PropertyOwnership(**dict(row)) for row in rows]
        rows = (
            self.connection.execute(
                select(
                    PropertyOwnershipModel.__table__,
                    PropertyModel.time_zone.label("_property_time_zone"),
                )
                .join(PropertyModel, PropertyModel.id == PropertyOwnershipModel.property_id)
                .where(PropertyOwnershipModel.party_id == party_id)
            )
            .mappings()
            .all()
        )
        result = []
        for row in rows:
            data = dict(row)
            tz = data.pop("_property_time_zone")
            if data["ends_on"] is None or data["ends_on"] > max(data["starts_on"], _zone_today(tz)):
                result.append(PropertyOwnership(**data))
        return result

    def party_role_conflicts(self, party_id: str) -> list[str]:
        return [
            message
            for guard in self.role_guards
            if (message := guard.conflict(self.connection, party_id))
        ]

    def property_archive_conflicts(self, property_id: str) -> list[str]:
        return [
            message
            for guard in self.property_archive_guards
            if (message := guard.conflict(self.connection, property_id))
        ]

    def insert_party(self, party: Party) -> None:
        if self.party_operations is None:
            raise RuntimeError("PartyTransactionOperations is required to create parties.")
        self.party_operations.insert_party(self.connection, party)

    def insert_party_contacts(self, contacts: list[PartyContactMethod]) -> None:
        if contacts and self.party_operations is None:
            raise RuntimeError("Shared party operations are required for owner contacts.")
        for contact in contacts:
            self.party_operations.insert_method(self.connection, contact)

    def replace_party(self, party: Party) -> None:
        if self.party_operations is None:
            raise RuntimeError("PartyTransactionOperations is required to update parties.")
        self.party_operations.replace_party(self.connection, party)

    def signed_leases(self, space_ids: list[str]) -> dict[str, list[str]]:
        if self.rental_archive_guard is None or not space_ids:
            return {}
        return self.rental_archive_guard.signed_leases(self.connection, space_ids)

    def properties_at_address(self, property: Property) -> list[Property]:
        table = PropertyModel.__table__
        rows = self.connection.execute(
            select(table).where(table.c.country_code == property.country_code).order_by(table.c.id)
        ).mappings()
        key = _property_address_key(property)
        return [item for row in rows if _property_address_key(item := Property(**row)) == key]

    def insert_property(self, property: Property) -> None:
        self.connection.execute(PropertyModel.__table__.insert().values(**property.__dict__))

    def inventory_operation(self, *, operation_id=None, idempotency_key=None):
        table = PortfolioInventoryOperationModel.__table__
        predicate = (
            table.c.id == operation_id
            if operation_id is not None
            else table.c.idempotency_key == idempotency_key
        )
        row = self.connection.execute(select(table).where(predicate)).mappings().first()
        return dict(row) if row else None

    def insert_inventory_operation(self, operation):
        self.connection.execute(
            PortfolioInventoryOperationModel.__table__.insert().values(**operation)
        )

    def replace_property(self, property: Property) -> None:
        self.connection.execute(
            PropertyModel.__table__.update()
            .where(PropertyModel.id == property.id)
            .values(**property.__dict__)
        )

    def insert_ownership(self, ownership: PropertyOwnership) -> None:
        self.connection.execute(
            PropertyOwnershipModel.__table__.insert().values(**ownership.__dict__)
        )

    def end_ownership(self, ownership: PropertyOwnership) -> None:
        self.connection.execute(
            PropertyOwnershipModel.__table__.update()
            .where(PropertyOwnershipModel.id == ownership.id)
            .values(ends_on=ownership.ends_on, ended_at=ownership.ended_at)
        )

    def insert_space(self, space: Space) -> None:
        self.connection.execute(SpaceModel.__table__.insert().values(**space.__dict__))

    def replace_space(self, space: Space) -> None:
        self.connection.execute(
            SpaceModel.__table__.update().where(SpaceModel.id == space.id).values(**space.__dict__)
        )

    def insert_occupancy_period(self, period: SpaceOccupancyPeriod) -> None:
        self.connection.execute(
            SpaceOccupancyPeriodModel.__table__.insert().values(**period.__dict__)
        )

    def replace_occupancy_period(self, period: SpaceOccupancyPeriod) -> None:
        self.connection.execute(
            SpaceOccupancyPeriodModel.__table__.update()
            .where(SpaceOccupancyPeriodModel.id == period.id)
            .values(**period.__dict__)
        )

    def insert_availability(self, availability: SpaceAvailability) -> None:
        self.connection.execute(
            SpaceAvailabilityModel.__table__.insert().values(**availability.__dict__)
        )

    def replace_availability(self, availability: SpaceAvailability) -> None:
        self.connection.execute(
            SpaceAvailabilityModel.__table__.update()
            .where(SpaceAvailabilityModel.space_id == availability.space_id)
            .values(**availability.__dict__)
        )

    def record_change(
        self,
        *,
        entity_type: str,
        entity_id: str,
        action: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        reason: str,
        correlation_id: str,
    ) -> None:
        self.recorder.record_change(
            self.connection.connection.driver_connection,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            before=before,
            after=after,
            reason=reason,
            correlation_id=correlation_id,
        )


def _property(row: PropertyModel) -> Property:
    return Property(**{name: getattr(row, name) for name in Property.__dataclass_fields__})


def _ownership(row: PropertyOwnershipModel) -> PropertyOwnership:
    return PropertyOwnership(
        **{name: getattr(row, name) for name in PropertyOwnership.__dataclass_fields__}
    )


def _space(row: SpaceModel) -> Space:
    return Space(**{name: getattr(row, name) for name in Space.__dataclass_fields__})


def _period(row: SpaceOccupancyPeriodModel) -> SpaceOccupancyPeriod:
    return SpaceOccupancyPeriod(
        **{name: getattr(row, name) for name in SpaceOccupancyPeriod.__dataclass_fields__}
    )


def _availability(row: SpaceAvailabilityModel) -> SpaceAvailability:
    return SpaceAvailability(
        **{name: getattr(row, name) for name in SpaceAvailability.__dataclass_fields__}
    )


def _property_address_key(property: Property) -> tuple[str, ...]:
    return tuple(
        " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())
        for value in (
            property.address_line_1,
            property.address_line_2,
            property.city,
            property.region,
            property.postal_code,
            property.country_code,
        )
    )
