"""Continuation tokens for lists with a date, record ID, and selectable order."""

from datetime import date
from uuid import UUID


def encode_date_cursor(kind: str, newest_first: bool, on: str, record_id: str) -> str:
    order = "newest" if newest_first else "default"
    return f"{kind}|{order}|{on}|{record_id}"


def decode_date_cursor(cursor: str, kind: str, newest_first: bool) -> tuple[str, str]:
    try:
        resource, order, on, record_id = cursor.split("|", 3)
        if resource != kind or order != ("newest" if newest_first else "default"):
            raise ValueError()
        return date.fromisoformat(on).isoformat(), str(UUID(record_id))
    except (AttributeError, ValueError) as error:
        raise ValueError(
            "The cursor is invalid for this list order. Start at the first page."
        ) from error
