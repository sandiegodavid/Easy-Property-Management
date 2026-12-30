"""Shared pure-Python batching and UTC/local-day helpers for module-owned export readers."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.exports.application.ports import DatasetBatch, SnapshotContext
from app.modules.exports.domain.formatting import ExportSerializationError

DEFAULT_ID_CHUNK_SIZE = 400


def assert_modules_readable(
    context: SnapshotContext,
    required_modules: Sequence[str],
) -> None:
    """Fail closed before opening SQL against any Tier 2 read-blocked source module."""
    blocked = [mod for mod in required_modules if mod in context.read_blocked_modules]
    if blocked:
        raise ExportSerializationError(
            "source_module_read_blocked",
            f"Required source module(s) are read-blocked: {', '.join(sorted(blocked))}.",
        )


def parse_as_of_utc(as_of_utc: str) -> datetime:
    """Parse an explicit timezone-aware ISO-8601 instant into UTC; reject naive timestamps."""
    normalized = as_of_utc[:-1] + "+00:00" if as_of_utc.endswith("Z") else as_of_utc
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("as_of_utc must be timezone-aware.")
    return parsed.astimezone(UTC)


def min_possible_local_day(as_of_dt: datetime) -> str:
    """Conservative SQL lower bound sound across all IANA zones (UTC-12..UTC+14)."""
    return (as_of_dt - timedelta(days=1)).date().isoformat()


def local_day_iso(as_of_dt: datetime, time_zone: str) -> str:
    """Resolve the snapshot UTC instant to an ISO YYYY-MM-DD calendar day in the recorded zone."""
    return as_of_dt.astimezone(ZoneInfo(time_zone)).date().isoformat()


def estimate_row_bytes(row: Mapping[str, object]) -> int:
    total = 32
    for value in row.values():
        if isinstance(value, str):
            total += len(value.encode("utf-8"))
        elif value is not None:
            total += 16
    return total


def yield_byte_bounded_batches(
    rows: Sequence[Mapping[str, object]],
    *,
    max_batch_bytes: int,
    ref_extractor: Callable[
        [Sequence[Mapping[str, object]]], Mapping[str, frozenset[tuple[str, ...]]]
    ],
    warning_extractor: Callable[[Sequence[Mapping[str, object]]], tuple[str, ...]] | None = None,
) -> Iterator[DatasetBatch]:
    """Split projected rows into DatasetBatch chunks bounded by max_batch_bytes."""
    if not rows:
        return
    buf: list[Mapping[str, object]] = []
    used = 0
    for row in rows:
        size = estimate_row_bytes(row)
        if buf and used + size > max_batch_bytes:
            yield DatasetBatch(
                rows=tuple(buf),
                referenced_keys_by_dataset=ref_extractor(buf),
                warnings=warning_extractor(buf) if warning_extractor is not None else (),
            )
            buf = []
            used = 0
        buf.append(row)
        used += size
    if buf:
        yield DatasetBatch(
            rows=tuple(buf),
            referenced_keys_by_dataset=ref_extractor(buf),
            warnings=warning_extractor(buf) if warning_extractor is not None else (),
        )


def chunked_ids(ids: Sequence[str], size: int = DEFAULT_ID_CHUNK_SIZE) -> Iterator[list[str]]:
    for idx in range(0, len(ids), size):
        yield list(ids[idx : idx + size])
