"""Module-owned DATA-004 CSV export projection readers for Portfolio datasets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime

from sqlalchemy import bindparam, text

from app.modules.exports.application.ports import (
    DatasetBatch,
    DatasetReaderPort,
    DatasetReadScope,
    SnapshotContext,
)
from app.modules.exports.application.reader_helpers import (
    DEFAULT_ID_CHUNK_SIZE as _ID_CHUNK_SIZE,
    assert_modules_readable,
    chunked_ids as _chunked_ids,
    local_day_iso as _local_day_iso,
    min_possible_local_day as _min_possible_local_day,
    parse_as_of_utc as _parse_as_of_utc,
    yield_byte_bounded_batches as _yield_byte_bounded_batches,
)
from app.modules.exports.domain.formatting import (
    derive_last_included_on,
    format_basis_points_percent,
)


def _effective_occupancy(
    periods: Sequence[Mapping[str, object]],
    effective_on: str,
) -> str | None:
    matches = [
        str(item["occupancy_status"])
        for item in periods
        if str(item["starts_on"]) <= effective_on
        and (item["ends_on"] is None or str(item["ends_on"]) > effective_on)
    ]
    if not matches:
        return None
    if len(matches) > 1:
        return "unknown"
    return matches[0]


def _effective_availability(
    record: Mapping[str, object] | None,
    effective_on: str,
) -> str | None:
    if record is None:
        return None
    status = str(record["availability_status"])
    available_on = record["available_on"]
    if status == "available_on" and available_on is not None and str(available_on) <= effective_on:
        return "available_now"
    return status


class PropertiesExportReader:
    """Streams portfolio/properties in stable property_id order from the pinned snapshot."""

    @property
    def owning_module(self) -> str:
        return "portfolio"

    @staticmethod
    def _project_full(row: Mapping[str, object], as_of_dt: datetime) -> dict[str, object]:
        tz = str(row["time_zone"])
        return {
            "property_id": str(row["id"]),
            "display_name": str(row["display_name"]),
            "property_type": str(row["property_type"]),
            "inventory_layout": str(row["inventory_layout"]),
            "address_line_1": row["address_line_1"],
            "address_line_2": row["address_line_2"],
            "city": row["city"],
            "region": row["region"],
            "postal_code": row["postal_code"],
            "country_code": row["country_code"],
            "time_zone": tz,
            "local_date_at_export": _local_day_iso(as_of_dt, tz),
            "status": str(row["status"]),
            "archived_at_utc": row["archived_at"],
            "notes": row["notes"],
        }

    @staticmethod
    def _project_required_parent(row: Mapping[str, object]) -> dict[str, object]:
        return {
            "property_id": str(row["id"]),
            "display_name": str(row["display_name"]),
            "property_type": str(row["property_type"]),
            "inventory_layout": None,
            "address_line_1": None,
            "address_line_2": None,
            "city": None,
            "region": None,
            "postal_code": None,
            "country_code": None,
            "time_zone": None,
            "local_date_at_export": None,
            "status": str(row["status"]),
            "archived_at_utc": row["archived_at"],
            "notes": None,
        }

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        as_of_dt = _parse_as_of_utc(context.as_of_utc)
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            ids = sorted(key[0] for key in (scope.required_keys or ()))
            stmt = text(
                "SELECT id, display_name, property_type, status, archived_at "
                "FROM properties WHERE id IN :ids ORDER BY id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in _chunked_ids(ids, min(_ID_CHUNK_SIZE, batch_limit)):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = [self._project_required_parent(r) for r in rows]
                yield from _yield_byte_bounded_batches(
                    projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
                )
            return

        select_cols = (
            "id, display_name, property_type, inventory_layout, address_line_1, address_line_2, "
            "city, region, postal_code, country_code, time_zone, status, archived_at, notes"
        )
        last_id: str | None = None
        while True:
            if last_id is None:
                stmt = text(f"SELECT {select_cols} FROM properties ORDER BY id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"SELECT {select_cols} FROM properties WHERE id > :last_id "
                    "ORDER BY id ASC LIMIT :lim"
                )
                params = {"last_id": last_id, "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            last_id = str(rows[-1]["id"])
            projected = [self._project_full(r, as_of_dt) for r in rows]
            yield from _yield_byte_bounded_batches(
                projected, max_batch_bytes=context.max_batch_bytes, ref_extractor=lambda _r: {}
            )


class SpacesExportReader:
    """Streams portfolio/spaces in (property_id, space_id) order with export-day status."""

    @property
    def owning_module(self) -> str:
        return "portfolio"

    @staticmethod
    def _load_status_maps(
        connection,
        space_ids: Sequence[str],
        *,
        min_day: str,
        max_day: str,
    ) -> tuple[dict[str, list[Mapping[str, object]]], dict[str, Mapping[str, object]]]:
        if not space_ids:
            return {}, {}
        occ_stmt = text(
            "SELECT space_id, occupancy_status, starts_on, ends_on "
            "FROM space_occupancy_periods "
            "WHERE space_id IN :ids AND record_state = 'valid' "
            "AND starts_on <= :max_day AND (ends_on IS NULL OR ends_on > :min_day)"
        ).bindparams(bindparam("ids", expanding=True))
        avail_stmt = text(
            "SELECT space_id, availability_status, available_on "
            "FROM space_availability WHERE space_id IN :ids"
        ).bindparams(bindparam("ids", expanding=True))

        occ_by_space: dict[str, list[Mapping[str, object]]] = {}
        avail_by_space: dict[str, Mapping[str, object]] = {}
        for chunk in _chunked_ids(space_ids, _ID_CHUNK_SIZE):
            occ_params = {"ids": chunk, "min_day": min_day, "max_day": max_day}
            for row in connection.execute(occ_stmt, occ_params).mappings().all():
                occ_by_space.setdefault(str(row["space_id"]), []).append(row)
            for row in connection.execute(avail_stmt, {"ids": chunk}).mappings().all():
                avail_by_space[str(row["space_id"])] = row
        return occ_by_space, avail_by_space

    @staticmethod
    def _project_required_parent_batch(
        rows: Sequence[Mapping[str, object]],
    ) -> list[dict[str, object]]:
        return [
            {
                "space_id": str(row["id"]),
                "property_id": str(row["property_id"]),
                "property_name": row["property_name"],
                "display_name": str(row["display_name"]),
                "space_kind": str(row["space_kind"]),
                "suite_or_floor": None,
                "status": str(row["status"]),
                "archived_at_utc": row["archived_at"],
                "occupancy_at_export": None,
                "availability_at_export": None,
                "notes": None,
            }
            for row in rows
        ]

    @staticmethod
    def _project_full_batch(
        connection,
        rows: Sequence[Mapping[str, object]],
        as_of_dt: datetime,
    ) -> list[dict[str, object]]:
        if not rows:
            return []
        effective_by_space = {
            str(r["id"]): _local_day_iso(as_of_dt, str(r["property_time_zone"])) for r in rows
        }
        min_day = min(effective_by_space.values())
        max_day = max(effective_by_space.values())
        occ_map, avail_map = SpacesExportReader._load_status_maps(
            connection, list(effective_by_space.keys()), min_day=min_day, max_day=max_day
        )
        projected: list[dict[str, object]] = []
        for row in rows:
            sid = str(row["id"])
            effective_on = effective_by_space[sid]
            projected.append(
                {
                    "space_id": sid,
                    "property_id": str(row["property_id"]),
                    "property_name": row["property_name"],
                    "display_name": str(row["display_name"]),
                    "space_kind": str(row["space_kind"]),
                    "suite_or_floor": row["suite_or_floor"],
                    "status": str(row["status"]),
                    "archived_at_utc": row["archived_at"],
                    "occupancy_at_export": _effective_occupancy(occ_map.get(sid, ()), effective_on),
                    "availability_at_export": _effective_availability(
                        avail_map.get(sid), effective_on
                    ),
                    "notes": row["notes"],
                }
            )
        return projected

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {
            "portfolio/properties": frozenset((str(item["property_id"]),) for item in batch),
        }

    def _ordered_required_space_ids(
        self,
        connection,
        required_keys: frozenset[tuple[str, ...]],
        *,
        chunk_size: int,
    ) -> list[str]:
        raw_ids = sorted(key[0] for key in required_keys)
        if len(raw_ids) <= chunk_size:
            return raw_ids
        pairs: list[tuple[str, str]] = []
        stmt = text("SELECT property_id, id FROM spaces WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        )
        for chunk in _chunked_ids(raw_ids):
            for row in connection.execute(stmt, {"ids": chunk}).all():
                pairs.append((str(row[0]), str(row[1])))
        pairs.sort()
        return [sid for _, sid in pairs]

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        as_of_dt = _parse_as_of_utc(context.as_of_utc)
        batch_limit = max(1, context.max_batch_rows)
        if scope.is_required_only:
            chunk_size = min(_ID_CHUNK_SIZE, batch_limit)
            ordered_ids = self._ordered_required_space_ids(
                connection, scope.required_keys or frozenset(), chunk_size=chunk_size
            )
            stmt = text(
                "SELECT s.id, s.property_id, p.display_name AS property_name, "
                "s.display_name, s.space_kind, s.status, s.archived_at "
                "FROM spaces s JOIN properties p ON p.id = s.property_id "
                "WHERE s.id IN :ids ORDER BY s.property_id ASC, s.id ASC"
            ).bindparams(bindparam("ids", expanding=True))
            for chunk in _chunked_ids(ordered_ids, chunk_size):
                rows = connection.execute(stmt, {"ids": chunk}).mappings().all()
                projected = self._project_required_parent_batch(rows)
                yield from _yield_byte_bounded_batches(
                    projected,
                    max_batch_bytes=context.max_batch_bytes,
                    ref_extractor=self._extract_refs,
                )
            return

        base_sql = (
            "SELECT s.id, s.property_id, p.display_name AS property_name, "
            "p.time_zone AS property_time_zone, s.display_name, s.space_kind, "
            "s.suite_or_floor, s.status, s.archived_at, s.notes "
            "FROM spaces s JOIN properties p ON p.id = s.property_id"
        )
        cursor: tuple[str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(f"{base_sql} ORDER BY s.property_id ASC, s.id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE (s.property_id, s.id) > (:pid, :sid) "
                    "ORDER BY s.property_id ASC, s.id ASC LIMIT :lim"
                )
                params = {"pid": cursor[0], "sid": cursor[1], "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["property_id"]), str(rows[-1]["id"]))
            projected = self._project_full_batch(connection, rows, as_of_dt)
            yield from _yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class PropertyOwnershipsExportReader:
    """Streams current and scheduled property ownerships evaluated on each property's local day."""

    @property
    def owning_module(self) -> str:
        return "portfolio"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        refs: dict[str, frozenset[tuple[str, ...]]] = {
            "portfolio/properties": frozenset((str(item["property_id"]),) for item in batch),
        }
        party_keys = frozenset(
            (str(item["party_id"]),) for item in batch if item["party_id"] is not None
        )
        if party_keys:
            refs["people/parties"] = party_keys
        return refs

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        as_of_dt = _parse_as_of_utc(context.as_of_utc)
        min_local_day = _min_possible_local_day(as_of_dt)
        batch_limit = max(1, context.max_batch_rows)
        parties_blocked = "parties" in context.read_blocked_modules
        join_parties = "" if parties_blocked else " LEFT JOIN parties pa ON pa.id = o.party_id"
        owner_name_col = (
            "NULL AS owner_name" if parties_blocked else "pa.display_name AS owner_name"
        )
        base_sql = (
            f"SELECT o.id, o.property_id, p.display_name AS property_name, "
            f"p.time_zone AS property_time_zone, o.owner_kind, o.party_id, {owner_name_col}, "
            "o.share_basis_points, o.starts_on, o.ends_on "
            "FROM property_ownerships o "
            f"JOIN properties p ON p.id = o.property_id{join_parties} "
            "WHERE (o.ends_on IS NULL OR (o.ends_on > o.starts_on AND o.ends_on > :min_local_day))"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY o.property_id ASC, o.starts_on ASC, o.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"min_local_day": min_local_day, "lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (o.property_id, o.starts_on, o.id) > (:pid, :st, :oid) "
                    "ORDER BY o.property_id ASC, o.starts_on ASC, o.id ASC LIMIT :lim"
                )
                params = {
                    "min_local_day": min_local_day,
                    "pid": cursor[0],
                    "st": cursor[1],
                    "oid": cursor[2],
                    "lim": batch_limit,
                }
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["property_id"]), str(rows[-1]["starts_on"]), str(rows[-1]["id"]))
            projected: list[dict[str, object]] = []
            for row in rows:
                effective_on = _local_day_iso(as_of_dt, str(row["property_time_zone"]))
                starts_on = str(row["starts_on"])
                ends_on = str(row["ends_on"]) if row["ends_on"] is not None else None
                if ends_on is not None and ends_on <= effective_on:
                    continue
                state = "current" if starts_on <= effective_on else "scheduled"
                bps = row["share_basis_points"]
                owner_kind = str(row["owner_kind"])
                party_id = None if owner_kind == "local_operator" else row["party_id"]
                owner_name = None if party_id is None else row["owner_name"]
                projected.append(
                    {
                        "ownership_id": str(row["id"]),
                        "property_id": str(row["property_id"]),
                        "property_name": row["property_name"],
                        "owner_kind": owner_kind,
                        "party_id": party_id,
                        "owner_name": owner_name,
                        "share_percent": (
                            None if bps is None else format_basis_points_percent(int(bps))
                        ),
                        "starts_on": starts_on,
                        "ends_on_exclusive": ends_on,
                        "last_included_on": derive_last_included_on(ends_on),
                        "state_at_export": state,
                    }
                )
            yield from _yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class SpaceOccupancyExportReader:
    """Streams current and scheduled valid space occupancy intervals on property local day."""

    @property
    def owning_module(self) -> str:
        return "portfolio"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"portfolio/spaces": frozenset((str(item["space_id"]),) for item in batch)}

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        as_of_dt = _parse_as_of_utc(context.as_of_utc)
        min_local_day = _min_possible_local_day(as_of_dt)
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT o.id, o.space_id, s.display_name AS space_name, "
            "p.time_zone AS property_time_zone, o.occupancy_status, o.starts_on, o.ends_on, "
            "o.source_kind, o.source_id, o.note "
            "FROM space_occupancy_periods o "
            "JOIN spaces s ON s.id = o.space_id "
            "JOIN properties p ON p.id = s.property_id "
            "WHERE o.record_state = 'valid' "
            "AND (o.ends_on IS NULL OR o.ends_on > :min_local_day)"
        )
        cursor: tuple[str, str, str] | None = None
        while True:
            if cursor is None:
                stmt = text(
                    f"{base_sql} ORDER BY o.space_id ASC, o.starts_on ASC, o.id ASC LIMIT :lim"
                )
                params: dict[str, object] = {"min_local_day": min_local_day, "lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} AND (o.space_id, o.starts_on, o.id) > (:sid, :st, :oid) "
                    "ORDER BY o.space_id ASC, o.starts_on ASC, o.id ASC LIMIT :lim"
                )
                params = {
                    "min_local_day": min_local_day,
                    "sid": cursor[0],
                    "st": cursor[1],
                    "oid": cursor[2],
                    "lim": batch_limit,
                }
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            cursor = (str(rows[-1]["space_id"]), str(rows[-1]["starts_on"]), str(rows[-1]["id"]))
            projected: list[dict[str, object]] = []
            for row in rows:
                effective_on = _local_day_iso(as_of_dt, str(row["property_time_zone"]))
                starts_on = str(row["starts_on"])
                ends_on = str(row["ends_on"]) if row["ends_on"] is not None else None
                if ends_on is not None and ends_on <= effective_on:
                    continue
                state = "current" if starts_on <= effective_on else "scheduled"
                projected.append(
                    {
                        "occupancy_id": str(row["id"]),
                        "space_id": str(row["space_id"]),
                        "space_name": row["space_name"],
                        "occupancy_status": str(row["occupancy_status"]),
                        "starts_on": starts_on,
                        "ends_on_exclusive": ends_on,
                        "last_included_on": derive_last_included_on(ends_on),
                        "state_at_export": state,
                        "source_kind": row["source_kind"],
                        "source_id": row["source_id"],
                        "note": row["note"],
                    }
                )
            yield from _yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class SpaceAvailabilityExportReader:
    """Streams portfolio/space_availability in stable space_id order."""

    @property
    def owning_module(self) -> str:
        return "portfolio"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"portfolio/spaces": frozenset((str(item["space_id"]),) for item in batch)}

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        batch_limit = max(1, context.max_batch_rows)
        base_sql = (
            "SELECT a.space_id, s.display_name AS space_name, a.availability_status, "
            "a.available_on, a.source_kind, a.source_id, a.note "
            "FROM space_availability a JOIN spaces s ON s.id = a.space_id"
        )
        last_sid: str | None = None
        while True:
            if last_sid is None:
                stmt = text(f"{base_sql} ORDER BY a.space_id ASC LIMIT :lim")
                params: dict[str, object] = {"lim": batch_limit}
            else:
                stmt = text(
                    f"{base_sql} WHERE a.space_id > :sid ORDER BY a.space_id ASC LIMIT :lim"
                )
                params = {"sid": last_sid, "lim": batch_limit}
            rows = connection.execute(stmt, params).mappings().all()
            if not rows:
                break
            last_sid = str(rows[-1]["space_id"])
            projected = [
                {
                    "space_id": str(row["space_id"]),
                    "space_name": row["space_name"],
                    "availability_status": str(row["availability_status"]),
                    "available_on": row["available_on"],
                    "source_kind": row["source_kind"],
                    "source_id": row["source_id"],
                    "note": row["note"],
                }
                for row in rows
            ]
            yield from _yield_byte_bounded_batches(
                projected,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


class OwnersExportReader:
    """Streams distinct client owners derived from current or scheduled property ownerships."""

    @property
    def owning_module(self) -> str:
        return "portfolio"

    @staticmethod
    def _extract_refs(
        batch: Sequence[Mapping[str, object]],
    ) -> dict[str, frozenset[tuple[str, ...]]]:
        return {"people/parties": frozenset((str(item["party_id"]),) for item in batch)}

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        assert_modules_readable(context, ("portfolio", "parties"))
        as_of_dt = _parse_as_of_utc(context.as_of_utc)
        min_local_day = _min_possible_local_day(as_of_dt)
        batch_limit = max(1, context.max_batch_rows)
        cand_base = (
            "SELECT DISTINCT o.party_id FROM property_ownerships o "
            "WHERE o.owner_kind = 'client_owner' AND o.party_id IS NOT NULL "
            "AND (o.ends_on IS NULL OR (o.ends_on > o.starts_on AND o.ends_on > :min_local_day))"
        )
        detail_stmt = text(
            "SELECT o.party_id, o.ends_on, p.time_zone AS property_time_zone, "
            "pa.display_name, pa.archived_at "
            "FROM property_ownerships o "
            "JOIN properties p ON p.id = o.property_id "
            "JOIN parties pa ON pa.id = o.party_id "
            "WHERE o.owner_kind = 'client_owner' AND o.party_id IN :pids "
            "AND (o.ends_on IS NULL OR (o.ends_on > o.starts_on AND o.ends_on > :min_local_day))"
        ).bindparams(bindparam("pids", expanding=True))

        last_pid: str | None = None
        while True:
            if last_pid is None:
                cand_stmt = text(f"{cand_base} ORDER BY o.party_id ASC LIMIT :lim")
                params: dict[str, object] = {"min_local_day": min_local_day, "lim": batch_limit}
            else:
                cand_stmt = text(
                    f"{cand_base} AND o.party_id > :pid ORDER BY o.party_id ASC LIMIT :lim"
                )
                params = {
                    "min_local_day": min_local_day,
                    "pid": last_pid,
                    "lim": batch_limit,
                }
            cand_ids = [str(r[0]) for r in connection.execute(cand_stmt, params).all()]
            if not cand_ids:
                break
            last_pid = cand_ids[-1]
            qualified: dict[str, dict[str, object]] = {}
            for chunk in _chunked_ids(cand_ids, _ID_CHUNK_SIZE):
                rows = (
                    connection.execute(detail_stmt, {"pids": chunk, "min_local_day": min_local_day})
                    .mappings()
                    .all()
                )
                for row in rows:
                    pid = str(row["party_id"])
                    if pid in qualified:
                        continue
                    effective_on = _local_day_iso(as_of_dt, str(row["property_time_zone"]))
                    ends_on = str(row["ends_on"]) if row["ends_on"] is not None else None
                    if ends_on is not None and ends_on <= effective_on:
                        continue
                    qualified[pid] = {
                        "party_id": pid,
                        "display_name": str(row["display_name"]),
                        "status": "archived" if row["archived_at"] is not None else "active",
                        "archived_at_utc": row["archived_at"],
                    }
            ordered = [qualified[pid] for pid in cand_ids if pid in qualified]
            yield from _yield_byte_bounded_batches(
                ordered,
                max_batch_bytes=context.max_batch_bytes,
                ref_extractor=self._extract_refs,
            )


def build_portfolio_export_readers() -> dict[str, DatasetReaderPort]:
    """Return all Portfolio-owned Milestone A export dataset readers."""
    return {
        "portfolio/properties": PropertiesExportReader(),
        "portfolio/spaces": SpacesExportReader(),
        "portfolio/property_ownerships": PropertyOwnershipsExportReader(),
        "portfolio/space_occupancy": SpaceOccupancyExportReader(),
        "portfolio/space_availability": SpaceAvailabilityExportReader(),
        "people/owners": OwnersExportReader(),
    }
