"""Shared command envelope, canonicalization, identity, and receipt-schema primitives."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy import CheckConstraint, Table, UniqueConstraint, inspect, text


class CommandIdentityError(ValueError):
    """Raised when command identities, canonical payloads, or concurrency fields are invalid."""


def canonical_json(value: object, *, ensure_ascii: bool = True) -> str:
    """Serialize a JSON value deterministically with sorted keys and compact separators."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=ensure_ascii,
        allow_nan=False,
    )


def fingerprint(value: str) -> str:
    """Return the lowercase SHA-256 hex digest of a canonical UTF-8 string."""
    return sha256(value.encode("utf-8")).hexdigest()


def canonical_uuid(value: object) -> str:
    """Validate that value is a lowercase canonical UUID string."""
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError
    except (ValueError, TypeError, AttributeError) as error:
        raise CommandIdentityError("Command identities must be canonical UUIDs.") from error
    return value


def bounded_nonblank_key(
    value: object,
    *,
    max_length: int = 200,
    require_trimmed: bool = True,
) -> str:
    """Validate a bounded nonblank string idempotency key (used by leases and portfolio)."""
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > max_length
        or (require_trimmed and value != value.strip())
    ):
        raise CommandIdentityError(
            f"Idempotency key must be a nonblank string of at most {max_length} characters."
        )
    return value


def canonical_utc(value: object, *, strict_isoformat: bool = True) -> datetime:
    """Validate an aware UTC ISO-8601 timestamp string."""
    if not isinstance(value, str):
        raise CommandIdentityError("Noncanonical UTC timestamp.")
    try:
        instant = datetime.fromisoformat(value)
    except (ValueError, TypeError) as error:
        raise CommandIdentityError("Noncanonical UTC timestamp.") from error
    if instant.tzinfo is None or instant.utcoffset() != UTC.utcoffset(instant):
        raise CommandIdentityError("Noncanonical UTC timestamp.")
    if strict_isoformat and instant.isoformat() != value:
        raise CommandIdentityError("Noncanonical UTC timestamp.")
    return instant


def validate_command_concurrency(
    expected_revision: int,
    idempotency_key: str,
    *,
    key_validator: Callable[[object], str] = canonical_uuid,
) -> None:
    """Validate expected revision (non-negative int, not bool) and idempotency key."""
    if type(expected_revision) is not int or expected_revision < 0:
        raise CommandIdentityError("Expected revision must be a non-negative integer.")
    key_validator(idempotency_key)


def receipt_payload(
    row: Mapping,
    canonical: Callable[[object], str],
    fingerprint_fn: Callable[[object], str],
) -> tuple[dict, dict]:
    """Read the canonical envelope shared by Party-backed profile commands."""
    request, result = json.loads(row["request_json"]), json.loads(row["result_json"])
    if (
        set(request) != {"action", "partyId", "expectedRevision", "payload"}
        or canonical(request) != row["request_json"]
        or fingerprint_fn(request) != row["request_fingerprint"]
        or canonical(result) != row["result_json"]
    ):
        raise ValueError("Receipt payload differs.")
    return request, result


def profile_timestamps(state: Mapping, recorded_at: datetime) -> None:
    if (
        canonical_utc(state["createdAt"]) > canonical_utc(state["updatedAt"])
        or canonical_utc(state["updatedAt"]) > recorded_at
    ):
        raise ValueError("Profile timestamps differ.")
    if state["archivedAt"] is not None:
        canonical_utc(state["archivedAt"])


def _sql(value) -> str:
    return "".join(str(value).lower().split())


def validate_receipt_schema(
    connection,
    table: Table,
    triggers: Mapping,
    *,
    inspector=None,
) -> None:
    inspector = inspector if inspector is not None else inspect(connection)
    _columns(inspector, table)
    _constraints(inspector, table)
    _relations(inspector, table)
    actual = dict(
        connection.execute(
            text(
                "SELECT name, sql FROM sqlite_master WHERE type='trigger' "
                "AND name NOT LIKE 'epm_closed_%' AND tbl_name=:table"
            ),
            {"table": table.name},
        ).all()
    )
    if {name: _sql(sql) for name, sql in actual.items()} != {
        name: _sql(sql) for name, sql in triggers.items()
    }:
        raise ValueError("Receipt immutability differs.")


def _columns(inspector, table: Table) -> None:
    columns = inspector.get_columns(table.name)
    if {c["name"] for c in columns} != set(table.c.keys()) or any(
        str(c["type"]) != str(table.c[c["name"]].type)
        or (not c["primary_key"] and c["nullable"] != table.c[c["name"]].nullable)
        for c in columns
    ):
        raise ValueError("Receipt columns differ.")
    if inspector.get_pk_constraint(table.name)["constrained_columns"] != ["id"]:
        raise ValueError("Receipt primary key differs.")


def _constraints(inspector, table: Table) -> None:
    if {_sql(c["sqltext"]) for c in inspector.get_check_constraints(table.name)} != {
        _sql(c.sqltext) for c in table.constraints if isinstance(c, CheckConstraint)
    }:
        raise ValueError("Receipt checks differ.")
    if {tuple(c["column_names"]) for c in inspector.get_unique_constraints(table.name)} != {
        tuple(col.name for col in c.columns)
        for c in table.constraints
        if isinstance(c, UniqueConstraint)
    }:
        raise ValueError("Receipt uniqueness differs.")


def _relations(inspector, table: Table) -> None:
    if {
        (i["name"], tuple(i["column_names"]), bool(i["unique"]))
        for i in inspector.get_indexes(table.name)
    } != {(i.name, tuple(c.name for c in i.columns), bool(i.unique)) for i in table.indexes}:
        raise ValueError("Receipt indexes differ.")
    if {
        (tuple(f["constrained_columns"]), f["referred_table"], tuple(f["referred_columns"]))
        for f in inspector.get_foreign_keys(table.name)
    } != {
        ((fk.parent.name,), fk.column.table.name, (fk.column.name,)) for fk in table.foreign_keys
    }:
        raise ValueError("Receipt references differ.")
