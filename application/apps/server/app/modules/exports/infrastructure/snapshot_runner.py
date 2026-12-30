"""Query-only deferred SQLite snapshot port with deadline, WAL & query-budget enforcement."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import random
import re
import sqlite3
import time

from sqlalchemy import event
from sqlalchemy.exc import DBAPIError, OperationalError

from app.modules.exports.application.worker_ports import (
    DEFAULT_MAX_WAL_BYTES,
    MAX_PRE_PIN_RETRIES,
    DeadlineBudget,
    ExportCapacityExhaustedError,
    ExportDeadlineExceededError,
    ExportExecutionError,
    ExportPrePinTransientError,
    SnapshotOpenRequest,
    SnapshotReadHandle,
)
from app.platform.sqlite_engine import create_sqlite_engine, sqlite_deadline

_ALLOWED_SQL_KEYWORDS: frozenset[str] = frozenset({"SELECT", "WITH", "VALUES", "EXPLAIN"})
_ALLOWED_INNER_SQL_KEYWORDS: frozenset[str] = frozenset({"SELECT", "WITH", "VALUES"})
_LEADING_WORD_RE = re.compile(r"^[A-Z]+")
_EXPLAIN_PREFIX_RE = re.compile(r"^EXPLAIN(?:\s+QUERY\s+PLAN)?(?:\s+|$)")


@dataclass(frozen=True)
class SQLiteSnapshotConfig:
    database_path: Path
    max_wal_bytes: int = DEFAULT_MAX_WAL_BYTES
    pre_pin_retry_base_s: float = 0.05
    pre_pin_retry_jitter_s: float = 0.05
    progress_io_interval_s: float = 0.25
    sleep_fn: Callable[[float], None] = time.sleep
    monotonic_clock: Callable[[], float] = time.monotonic
    utc_now_fn: Callable[[], datetime] = lambda: datetime.now(UTC)
    wal_size_probe: Callable[[Path], int] | None = None
    headroom_check: Callable[[], None] | None = None


def _default_wal_size_bytes(db_path: Path) -> int:
    wal_path = Path(f"{db_path}-wal")
    try:
        return wal_path.stat().st_size
    except FileNotFoundError:
        return 0


def _is_busy_or_locked_error(error: BaseException) -> bool:
    text = str(error).lower()
    return "locked" in text or "busy" in text


def _strip_leading_sql_comments(statement: str) -> str:
    text = statement.lstrip()
    while text:
        if text.startswith("--"):
            newline = text.find("\n")
            text = "" if newline == -1 else text[newline + 1 :].lstrip()
        elif text.startswith("/*"):
            end = text.find("*/", 2)
            if end == -1:
                return text
            text = text[end + 2 :].lstrip()
        else:
            break
    return text


def _assert_read_only_statement(statement: str) -> None:
    stripped = _strip_leading_sql_comments(statement).upper()
    match = _LEADING_WORD_RE.match(stripped)
    keyword = match.group(0) if match is not None else ""
    if keyword not in _ALLOWED_SQL_KEYWORDS:
        raise ExportExecutionError(
            "snapshot_write_forbidden",
            "Business snapshot readers may only execute read-only SELECT/WITH/VALUES queries.",
        )
    if keyword == "EXPLAIN":
        rest = _EXPLAIN_PREFIX_RE.sub("", stripped, count=1)
        inner_stripped = _strip_leading_sql_comments(rest)
        inner_match = _LEADING_WORD_RE.match(inner_stripped)
        inner_kw = inner_match.group(0) if inner_match is not None else ""
        if inner_kw not in _ALLOWED_INNER_SQL_KEYWORDS:
            raise ExportExecutionError(
                "snapshot_write_forbidden",
                "EXPLAIN inside business snapshot may only inspect read-only queries.",
            )


def _format_utc_instant(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class SQLiteSnapshotPort:
    """Opens one query-only deferred SQLite transaction bound to workspace & deadlines."""

    def __init__(self, config: SQLiteSnapshotConfig) -> None:
        self._config = config
        self._wal_probe = config.wal_size_probe or _default_wal_size_bytes

    def _check_wal_and_headroom(self) -> None:
        if self._config.headroom_check is not None:
            self._config.headroom_check()
        wal_bytes = self._wal_probe(self._config.database_path)
        if wal_bytes > self._config.max_wal_bytes:
            raise ExportCapacityExhaustedError(
                "wal_growth_limit_exceeded",
                "Workspace WAL size exceeded safe export threshold.",
            )

    def _pin_connection(
        self,
        connection,
        *,
        workspace_id: str,
        check_guard: Callable[[], None],
    ) -> str:
        check_guard()
        if connection.exec_driver_sql("PRAGMA query_only").scalar_one() != 1:
            raise ExportExecutionError("snapshot_not_query_only", "Snapshot must be query-only.")
        dbs = connection.exec_driver_sql("PRAGMA database_list").all()
        if any(row[1] not in {"main", "temp"} for row in dbs):
            raise ExportExecutionError("snapshot_attached_db", "Attached databases are forbidden.")
        # First read pins SQLite's deferred transaction snapshot and binds workspace_id.
        actual_ws_id = connection.exec_driver_sql(
            "SELECT workspace_id FROM main.workspace_metadata WHERE singleton = 1"
        ).scalar_one_or_none()
        if actual_ws_id != workspace_id:
            raise ExportExecutionError(
                "snapshot_workspace_mismatch",
                "Business snapshot workspace_id does not match requested workspace.",
            )
        return _format_utc_instant(self._config.utc_now_fn())

    def _sleep_pre_pin_retry(self, attempt: int, budget: DeadlineBudget) -> None:
        delay = self._config.pre_pin_retry_base_s * (attempt + 1) + random.uniform(
            0.0, self._config.pre_pin_retry_jitter_s
        )
        remaining = budget.remaining_total_s()
        if remaining <= 0.0:
            budget.check_total()
        self._config.sleep_fn(min(delay, remaining))

    def _make_snapshot_guards(
        self,
        budget: DeadlineBudget,
        *,
        check_cancel: Callable[[], None],
        check_progress: Callable[[], None] | None,
    ) -> tuple[Callable[[], None], Callable[[], None], list[BaseException | None]]:
        last_io_mono = [self._config.monotonic_clock()]
        captured_exc: list[BaseException | None] = [None]

        def _guard_boundary() -> None:
            check_cancel()
            budget.check_read()
            self._check_wal_and_headroom()
            last_io_mono[0] = self._config.monotonic_clock()

        def _sqlite_check() -> None:
            try:
                budget.check_read()
                if check_progress is not None:
                    check_progress()
                now_mono = self._config.monotonic_clock()
                if now_mono - last_io_mono[0] >= self._config.progress_io_interval_s:
                    last_io_mono[0] = now_mono
                    if check_progress is None:
                        check_cancel()
                    self._check_wal_and_headroom()
            except Exception as exc:
                captured_exc[0] = exc
                raise TimeoutError(str(exc)) from exc

        return _guard_boundary, _sqlite_check, captured_exc

    @contextmanager
    def open_pinned_snapshot(
        self,
        request: SnapshotOpenRequest,
    ) -> Iterator[SnapshotReadHandle]:
        """Pin one read-only deferred snapshot with <= 2 pre-pin busy retries inside deadline."""
        guard_boundary, sqlite_check, captured_exc = self._make_snapshot_guards(
            request.budget,
            check_cancel=request.check_cancel,
            check_progress=request.check_progress,
        )
        engine = create_sqlite_engine(self._config.database_path, read_only=True)
        pinned = False
        retries = 0
        try:
            while True:
                captured_exc[0] = None
                guard_boundary()
                try:
                    with engine.connect() as conn:
                        request.budget.begin_pinned_read()
                        with sqlite_deadline(conn, sqlite_check):
                            with conn.begin():
                                as_of_utc = self._pin_connection(
                                    conn,
                                    workspace_id=request.workspace_id,
                                    check_guard=guard_boundary,
                                )
                                pinned = True

                                def _count_and_guard(_c, _cur, stmt, _p, _ctx, _many) -> None:
                                    _assert_read_only_statement(stmt)
                                    guard_boundary()
                                    request.query_budget.record_query()

                                event.listen(engine, "before_cursor_execute", _count_and_guard)
                                try:
                                    yield SnapshotReadHandle(
                                        connection=conn,
                                        workspace_id=request.workspace_id,
                                        workspace_generation=request.workspace_generation,
                                        as_of_utc=as_of_utc,
                                        query_budget=request.query_budget,
                                        pin_retries_used=retries,
                                    )
                                finally:
                                    event.remove(engine, "before_cursor_execute", _count_and_guard)
                                return
                except TimeoutError as exc:
                    if captured_exc[0] is not None:
                        err = captured_exc[0]
                        captured_exc[0] = None
                        raise err from exc
                    guard_boundary()
                    raise ExportDeadlineExceededError(
                        "snapshot_read_deadline_exceeded",
                        "Pinned SQLite snapshot exceeded its deadline.",
                    ) from exc
                except (DBAPIError, OperationalError, sqlite3.OperationalError) as exc:
                    if (
                        not pinned
                        and _is_busy_or_locked_error(exc)
                        and retries < MAX_PRE_PIN_RETRIES
                    ):
                        retries += 1
                        self._sleep_pre_pin_retry(retries - 1, request.budget)
                        continue
                    if not pinned and _is_busy_or_locked_error(exc):
                        raise ExportPrePinTransientError(
                            "snapshot_busy",
                            "Workspace database remained busy while opening snapshot.",
                        ) from exc
                    raise ExportExecutionError(
                        "snapshot_read_failed",
                        "Business snapshot read failed or was lost.",
                    ) from exc
        finally:
            engine.dispose()
