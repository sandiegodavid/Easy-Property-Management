"""SQLite adapter for immutable audit events."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict, Unpack

from app.modules.audit.domain.models import AuditEvent
from app.platform.keyword_inputs import validate_keywords


class HistoryFilters(TypedDict, total=False):
    occurred_after: datetime | None
    occurred_before: datetime | None
    limit: int
    offset: int


class SQLiteAuditRepository:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def append(self, connection: Any, event: AuditEvent) -> None:
        connection.execute(_INSERT, _values(event))

    def append_many(self, connection: Any, events: list[AuditEvent]) -> None:
        connection.executemany(_INSERT, [_values(event) for event in events])

    def member_profiles(self, member_ids: Collection[str]) -> dict[str, tuple[str, str]]:
        """Batch-resolve non-secret display names and status labels in 1 indexed query."""
        unique = tuple(dict.fromkeys(mid for mid in member_ids if mid))
        if not unique:
            return {}
        placeholders = ",".join("?" for _ in unique)
        uri = f"{self.database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT member_id, display_name, status_label "
                f"FROM workspace_member_profiles WHERE member_id IN ({placeholders})",
                unique,
            ).fetchall()
        return {row["member_id"]: (row["display_name"], row["status_label"]) for row in rows}

    def latest_event_id(self, entity_type: str, entity_id: str) -> str | None:
        uri = f"{self.database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            row = connection.execute(
                "SELECT id FROM audit_events WHERE entity_type=? AND entity_id=? "
                "ORDER BY rowid DESC LIMIT 1",
                (entity_type, entity_id),
            ).fetchone()
        return row[0] if row else None

    def history(
        self,
        entity_type: str | None = None,
        entity_id: str | None = None,
        *,
        correlation_id: str | None = None,
        action: str | None = None,
        actor_kind: str | None = None,
        **options: Unpack[HistoryFilters],
    ) -> list[AuditEvent]:
        validate_keywords(HistoryFilters, options)
        occurred_after = options.get("occurred_after", None)
        occurred_before = options.get("occurred_before", None)
        limit = options.get("limit", 100)
        offset = options.get("offset", 0)
        limit = min(max(limit, 1), 500)
        offset = max(offset, 0)
        clauses: list[str] = []
        params: list[object] = []
        for column, value in (
            ("entity_type", entity_type),
            ("entity_id", entity_id),
            ("correlation_id", correlation_id),
            ("action", action),
            ("actor_kind", actor_kind),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        if occurred_after:
            clauses.append("occurred_at >= ?")
            params.append(_utc_timestamp(occurred_after))
        if occurred_before:
            clauses.append("occurred_at <= ?")
            params.append(_utc_timestamp(occurred_before))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        uri = f"{self.database_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT {_COLUMNS} FROM audit_events{where} ORDER BY occurred_at, id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [_event_from_row(row) for row in rows]


_COLUMNS = "id, occurred_at, entity_type, entity_id, action, before_snapshot, after_snapshot, changed_fields, reason, actor_kind, actor_reference, correlation_id, schema_version"
_INSERT = f"INSERT INTO audit_events ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"


def _values(event: AuditEvent) -> tuple[object, ...]:
    return (
        event.id,
        event.occurred_at.isoformat(),
        event.entity_type,
        event.entity_id,
        event.action,
        _json(event.before_snapshot),
        _json(event.after_snapshot),
        _json(list(event.changed_fields)),
        event.reason,
        event.actor_kind,
        event.actor_reference,
        event.correlation_id,
        event.schema_version,
    )


def _json(value: object) -> str | None:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if value is not None
        else None
    )


def _event_from_row(row: sqlite3.Row) -> AuditEvent:
    return AuditEvent(
        row["id"],
        datetime.fromisoformat(row["occurred_at"]),
        row["entity_type"],
        row["entity_id"],
        row["action"],
        json.loads(row["before_snapshot"]) if row["before_snapshot"] else None,
        json.loads(row["after_snapshot"]) if row["after_snapshot"] else None,
        tuple(json.loads(row["changed_fields"])),
        row["reason"],
        row["actor_kind"],
        row["actor_reference"],
        row["correlation_id"],
        row["schema_version"],
    )


def _utc_timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Audit date filters must include a timezone offset.")
    return value.astimezone(UTC).isoformat()
