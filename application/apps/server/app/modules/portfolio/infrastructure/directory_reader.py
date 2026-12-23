"""Bounded property selection and recognition previews on a caller snapshot.

External identities/participants are composed solely through source-owned
relations. No foreign persistence model, session, or full-history hydration.
"""

from collections import defaultdict
from hashlib import sha256
import json
from datetime import UTC, datetime
from typing import Any, TypedDict, Unpack
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, exists, func, literal, or_, select

from app.modules.leases.application.participant_relations import LeaseParticipantRelations
from app.modules.parties.application.identity_relations import PartyIdentityRelations
from app.modules.portfolio.application.directory_ports import (
    OWNER_RECOGNITION_PREVIEW_LIMIT,
    RECOGNITION_PREVIEW_LIMIT,
)
from app.modules.portfolio.application.service import PortfolioError
from app.modules.portfolio.domain.models import ownership_share_percent
from app.modules.portfolio.infrastructure.sqlalchemy_models import (
    PropertyModel,
    PropertyOwnershipModel,
    SpaceAvailabilityModel,
    SpaceModel,
    SpaceOccupancyPeriodModel,
)
from app.platform.keyword_inputs import validate_keywords


class SQLitePortfolioDirectoryReader:
    def __init__(self, parties: PartyIdentityRelations, leases: LeaseParticipantRelations):
        self.parties, self.leases = parties, leases

    @staticmethod
    def calendar_signature(connection, as_of):
        zones = connection.execute(select(PropertyModel.time_zone).distinct()).scalars()
        return "|".join(
            sorted(
                f"{zone}:{as_of.astimezone(ZoneInfo(zone)).date().isoformat()}" for zone in zones
            )
        )

    def properties(self, connection, query, *, as_of, after):
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise PortfolioError("Property directory requires an aware captured instant.")
        captured = as_of.astimezone(UTC).isoformat()
        connection.connection.driver_connection.create_function(
            "portfolio_local_day", 2, _local_day, deterministic=True
        )
        p, o, s = PropertyModel.__table__, PropertyOwnershipModel.__table__, SpaceModel.__table__
        identities = self.parties.identities()
        local_day = func.portfolio_local_day(p.c.time_zone, captured)
        ownership = and_(
            o.c.property_id == p.c.id,
            o.c.starts_on <= local_day,
            or_(o.c.ends_on.is_(None), o.c.ends_on > local_day),
        )
        local = exists(select(1).where(ownership, o.c.owner_kind == "local_operator"))
        client = exists(select(1).where(ownership, o.c.owner_kind == "client_owner"))
        context = case(
            (and_(local, client), "mixed"),
            (client, "managed_for_owner"),
            (local, "self_owned"),
            else_="unknown",
        )
        space_facts = self._space_facts(captured)
        sf = space_facts.c
        attention = exists(select(1).where(sf.property_id == p.c.id, sf.needs_attention == 1))
        predicates = []
        _add_property_filters(query, predicates, p, context)
        rental_filters = {
            field: value
            for field, value in (
                ("occupancy", query.occupancy),
                ("availability", query.availability),
            )
            if value
        }
        if rental_filters:
            matching_rental = select(1).where(
                sf.property_id == p.c.id,
                *(sf[field] == value for field, value in rental_filters.items()),
            )
            predicates.append(exists(matching_rental))
        if query.needs_attention is not None:
            predicates.append(attention if query.needs_attention else ~attention)
        if query.text:
            participant = self.leases.participants()
            lp = participant.c
            owner_match = exists(
                select(1)
                .select_from(o.join(identities, o.c.party_id == identities.c.party_id))
                .where(ownership, _matches(identities.c.display_name, query.text))
            )
            tenant_match = exists(
                select(1)
                .select_from(
                    s.join(participant, s.c.id == lp.space_id).join(
                        identities, lp.party_id == identities.c.party_id
                    )
                )
                .where(
                    s.c.property_id == p.c.id,
                    s.c.status == "active",
                    lp.lease_status.in_(("executed", "ended", "terminated")),
                    lp.occupancy_starts_on <= local_day,
                    or_(lp.actual_move_out_on.is_(None), lp.actual_move_out_on > local_day),
                    lp.starts_on <= local_day,
                    or_(lp.ends_on.is_(None), lp.ends_on > local_day),
                    lp.participant_role != "guarantor",
                    _matches(identities.c.display_name, query.text),
                )
            )
            address = (
                p.c.address_line_1
                + literal(" ")
                + func.coalesce(p.c.address_line_2, "")
                + literal(" ")
                + p.c.city
                + literal(" ")
                + func.coalesce(p.c.region, "")
                + literal(" ")
                + func.coalesce(p.c.postal_code, "")
            )
            predicates.append(
                or_(
                    _matches(p.c.display_name, query.text),
                    _matches(address, query.text),
                    owner_match,
                    tenant_match,
                )
            )
        total = connection.execute(
            select(func.count()).select_from(p).where(*predicates)
        ).scalar_one()
        sort_key = func.unicode_casefold(p.c.display_name)
        if after:
            predicates.append(
                or_(sort_key > after[0], and_(sort_key == after[0], p.c.id > after[1]))
            )
        rows = [
            dict(row)
            for row in connection.execute(
                select(
                    p.c.id,
                    p.c.display_name,
                    p.c.address_line_1,
                    p.c.address_line_2,
                    p.c.city,
                    p.c.region,
                    p.c.postal_code,
                    p.c.country_code,
                    p.c.time_zone,
                    p.c.status,
                    p.c.property_type,
                    p.c.inventory_layout,
                    sort_key.label("sort_key"),
                    context.label("ownership_context"),
                    attention.label("needs_attention"),
                    local_day.label("effective_local_date"),
                )
                .where(*predicates)
                .order_by(sort_key, p.c.id)
                .limit(query.limit + 1)
            ).mappings()
        ]
        ids = [row["id"] for row in rows[: query.limit]]
        owners = self._owners(connection, ids, identities, captured)
        preview = self._space_facts(captured, ids)
        if rental_filters:
            preview = (
                select(preview)
                .where(*(preview.c[field] == value for field, value in rental_filters.items()))
                .subquery()
            )
        spaces = _previews(connection, preview, ids, "display_name")
        for row in rows[: query.limit]:
            row["owners"], row["owner_count"] = owners.get(row["id"], ([], 0))
            row["spaces"], row["space_count"] = spaces.get(row["id"], ([], 0))
        return total, rows

    @staticmethod
    def _space_facts(captured, property_ids=None):
        s, p = SpaceModel.__table__, PropertyModel.__table__
        period, a = SpaceOccupancyPeriodModel.__table__, SpaceAvailabilityModel.__table__
        local_day = func.portfolio_local_day(p.c.time_zone, captured)
        selected = literal(True) if property_ids is None else s.c.property_id.in_(property_ids)
        current = (
            select(
                period.c.space_id,
                period.c.occupancy_status,
                func.count().over(partition_by=period.c.space_id).label("current_count"),
                func.row_number()
                .over(partition_by=period.c.space_id, order_by=period.c.starts_on.desc())
                .label("position"),
            )
            .select_from(
                period.join(s, period.c.space_id == s.c.id).join(p, s.c.property_id == p.c.id)
            )
            .where(
                selected,
                period.c.record_state == "valid",
                period.c.starts_on <= local_day,
                or_(period.c.ends_on.is_(None), period.c.ends_on > local_day),
            )
            .subquery()
        )
        occupancy = case(
            (current.c.current_count == 1, current.c.occupancy_status), else_="unknown"
        )
        availability = case(
            (
                and_(a.c.availability_status == "available_on", a.c.available_on <= local_day),
                "available_now",
            ),
            else_=func.coalesce(a.c.availability_status, "unknown"),
        )
        return (
            select(
                s.c.id,
                s.c.property_id,
                s.c.display_name,
                s.c.status_revision.label("revision"),
                occupancy.label("occupancy"),
                availability.label("availability"),
                case((availability == "available_on", a.c.available_on)).label("available_on"),
                or_(
                    occupancy == "unknown", availability == "unknown", current.c.current_count > 1
                ).label("needs_attention"),
            )
            .select_from(
                s.join(p, s.c.property_id == p.c.id)
                .outerjoin(current, and_(current.c.space_id == s.c.id, current.c.position == 1))
                .outerjoin(a, a.c.space_id == s.c.id)
            )
            .where(s.c.status == "active", selected)
            .subquery("current_space_facts")
        )

    @staticmethod
    def _owners(connection, ids, identities, captured):
        if not ids:
            return {}
        o, p = PropertyOwnershipModel.__table__, PropertyModel.__table__
        local_day = func.portfolio_local_day(p.c.time_zone, captured)
        facts = (
            select(
                o.c.property_id,
                o.c.party_id,
                o.c.owner_kind,
                o.c.share_basis_points,
                case(
                    (o.c.owner_kind == "local_operator", "You"),
                    else_=identities.c.display_name,
                ).label("display_name"),
            )
            .select_from(
                o.join(p, o.c.property_id == p.c.id).outerjoin(
                    identities, o.c.party_id == identities.c.party_id
                )
            )
            .where(
                o.c.property_id.in_(ids),
                o.c.starts_on <= local_day,
                or_(o.c.ends_on.is_(None), o.c.ends_on > local_day),
            )
            .distinct()
            .subquery()
        )
        previews = _previews(
            connection,
            facts,
            ids,
            "display_name",
            limit=OWNER_RECOGNITION_PREVIEW_LIMIT,
            order_by=(
                facts.c.share_basis_points.desc().nullslast(),
                case((facts.c.owner_kind == "local_operator", 0), else_=1),
                func.unicode_casefold(facts.c.display_name),
                facts.c.party_id,
            ),
        )
        for owners, _ in previews.values():
            for owner in owners:
                owner["share_percent"] = ownership_share_percent(owner.pop("share_basis_points"))
        return previews


def _previews(connection, facts, ids, label, **inputs: Unpack[PreviewOptions]):
    validate_keywords(PreviewOptions, inputs)
    limit = inputs.get("limit", RECOGNITION_PREVIEW_LIMIT)
    order_by = inputs.get("order_by", None)
    if not ids:
        return {}
    identity = facts.c.id if "id" in facts.c else facts.c.party_id
    ordering = (
        order_by if order_by is not None else (func.unicode_casefold(facts.c[label]), identity)
    )
    ranked = (
        select(
            *facts.c,
            func.count().over(partition_by=facts.c.property_id).label("total"),
            func.row_number()
            .over(
                partition_by=facts.c.property_id,
                order_by=ordering,
            )
            .label("position"),
        )
        .where(facts.c.property_id.in_(ids))
        .subquery()
    )
    items, totals = defaultdict(list), {}
    for row in connection.execute(
        select(ranked)
        .where(ranked.c.position <= limit)
        .order_by(ranked.c.property_id, ranked.c.position)
    ).mappings():
        totals[row["property_id"]] = row["total"]
        items[row["property_id"]].append(
            {
                key: value
                for key, value in row.items()
                if key not in {"property_id", "total", "position"}
            }
        )
    return {key: (value, totals[key]) for key, value in items.items()}


def active_unit_count(connection) -> int:
    """Count rentals on the caller's snapshot, independent of directory filters."""
    return connection.execute(
        select(func.count())
        .select_from(SpaceModel)
        .join(PropertyModel, PropertyModel.id == SpaceModel.property_id)
        .where(SpaceModel.status == "active", PropertyModel.status == "active")
    ).scalar_one()


def _inventory_snapshot(connection):
    # Stream only fields affecting breakdown membership, ordering or labels.
    p, s = PropertyModel, SpaceModel
    rows = (
        select(p.id, p.display_name, p.status, s.id, s.display_name, s.status)
        .outerjoin(s, s.property_id == p.id)
        .order_by(p.id, s.id)
    )
    digest = sha256()
    total = 0
    for row in connection.execute(rows):
        digest.update(json.dumps(tuple(row)).encode())
        total += row[3] is not None
    return total, digest.hexdigest()


def unit_breakdown(connection, offset, revision=None):
    """Read workspace totals and a page of complete properties on one snapshot."""
    p, s = PropertyModel, SpaceModel
    active = active_unit_count(connection)
    total, current = _inventory_snapshot(connection)
    restarted = (offset > 0 or revision is not None) and revision != current
    if restarted:
        offset = 0
    page_size = 25
    rows = connection.execute(
        select(p.id, p.display_name, p.status)
        .order_by(p.display_name, p.id)
        .offset(offset)
        .limit(page_size + 1)
    ).all()
    spaces = defaultdict(list)
    items = [
        dict(
            id=row.id,
            name=row.display_name,
            archived=row.status == "archived",
            spaces=spaces[row.id],
        )
        for row in rows[:page_size]
    ]
    if items:
        for row in connection.execute(
            select(s.property_id, s.display_name, s.status)
            .where(s.property_id.in_(list(spaces)))
            .order_by(s.display_name, s.id)
        ):
            spaces[row.property_id].append(
                dict(name=row.display_name, archived=row.status == "archived")
            )
    return dict(
        active=active,
        excluded=total - active,
        revision=current,
        restarted=restarted,
        properties=items,
        nextOffset=offset + page_size if len(rows) > page_size else None,
    )


def portfolio_status_counts(connection, as_of, property_id=None):
    """Aggregate active inventory in one snapshot without hydrating source rows."""
    captured = as_of.astimezone(UTC).isoformat()
    connection.connection.driver_connection.create_function(
        "portfolio_local_day", 2, _local_day, deterministic=True
    )
    p, a = PropertyModel.__table__, SpaceAvailabilityModel.__table__
    facts = SQLitePortfolioDirectoryReader._space_facts(
        captured, [property_id] if property_id else None
    )
    sf = facts.c

    def count(predicate, name):
        return func.coalesce(func.sum(case((predicate, 1), else_=0)), 0).label(name)

    row = (
        connection.execute(
            select(
                func.count(func.distinct(p.c.id)).label("active_property_count"),
                func.count(sf.id).label("active_space_count"),
                count(sf.occupancy == "occupied", "occupied_count"),
                count(sf.occupancy == "vacant", "vacant_count"),
                count(sf.occupancy == "unknown", "unknown_occupancy_count"),
                count(sf.availability == "available_now", "available_now_count"),
                count(sf.availability == "available_on", "available_later_count"),
                count(sf.availability == "not_available", "not_available_count"),
                count(sf.availability == "unknown", "unknown_availability_count"),
                func.min(case((sf.availability == "available_on", a.c.available_on))).label(
                    "nearest_available_on"
                ),
                count(sf.needs_attention, "needs_attention_space_count"),
                func.count(func.distinct(case((sf.needs_attention, p.c.id)))).label(
                    "needs_attention_property_count"
                ),
            )
            .select_from(
                p.outerjoin(facts, sf.property_id == p.c.id).outerjoin(a, a.c.space_id == sf.id)
            )
            .where(p.c.status == "active", p.c.id == property_id if property_id else literal(True))
        )
        .mappings()
        .one()
    )
    return dict(row)


def _local_day(zone, instant):
    return datetime.fromisoformat(instant).astimezone(ZoneInfo(zone)).date().isoformat()


def _matches(column, query):
    # Literal substring matching: '%' and '_' do not become SQL wildcards.
    return func.instr(func.unicode_casefold(column), query) > 0


def _add_property_filters(query, predicates, p, context):
    if query.property_id is not None:
        predicates.append(p.c.id == query.property_id)
    if query.status != "all":
        predicates.append(p.c.status == query.status)
    if query.ownership_context:
        predicates.append(context == query.ownership_context)


class PreviewOptions(TypedDict, total=False):
    limit: int
    order_by: Any
