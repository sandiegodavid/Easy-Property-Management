"""Daily-rollup transfer metrics, fair-use alert evaluation & config-driven rate limits.

Implements Decision 6.3 and Decision 9 of STORAGE-001:
- Durable UTC daily rollups in host-local SQLite (`transfer-metrics.sqlite`, WAL mode)
  keyed by `(utc_date, operator_id, transfer_leg)`.
- Four distinct legs:
    1. `gce_out_worker_upload_bytes` (billable GCE outbound)
    2. `gce_out_tunnel_download_bytes` (billable GCE outbound)
    3. `gce_out_backup_upload_bytes` (billable GCE outbound)
    4. `r2_inbound_read_bytes` (non-billable internal R2 read)
- Trailing 30-UTC-day rolling outbound sum (`today` + prior `29` UTC days).
- Heartbeat staleness detection (`telemetry_stale` if > 1 hour).
- Reloadable `/etc/epm/blob-proxy-policy.json` loader and per-operator rate limiter.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.modules.host_agent.infrastructure.blob_contracts import (
    TRANSFER_LEGS,
    BlobProxyDenied,
    BlobProxyPolicy,
    BlobRateLimited,
    validate_canonical_uuid,
)

MAX_POLICY_BYTES = 256 * 1024

_METRICS_SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_transfer_rollups (
    utc_date TEXT NOT NULL,
    operator_id TEXT NOT NULL,
    transfer_leg TEXT NOT NULL,
    bytes INTEGER NOT NULL DEFAULT 0,
    ops INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (utc_date, operator_id, transfer_leg)
);

CREATE INDEX IF NOT EXISTS idx_daily_rollups_operator_date
    ON daily_transfer_rollups (operator_id, utc_date);

CREATE TABLE IF NOT EXISTS emitter_heartbeats (
    emitter_id TEXT PRIMARY KEY,
    last_heartbeat_ms INTEGER NOT NULL
);
"""


@dataclass(frozen=True)
class FairUseAlerts:
    """Evaluated per-operator internal ops fair-use alerts."""

    storage_alert: str | None  # None | "soft_100gb" | "high_500gb"
    egress_30d_alert: str | None  # None | "soft_250gib" | "high_1000gib"
    rolling_30d_outbound_bytes: int
    dedup_bytes: int


def utc_date_str(now: datetime | None = None) -> str:
    """Return canonical YYYY-MM-DD UTC date string."""
    dt = datetime.now(UTC) if now is None else now.astimezone(UTC)
    return dt.date().isoformat()


class TransferMetricsStore:
    """Host-local WAL SQLite store for 4-leg UTC daily transfer rollups."""

    def __init__(self, db_path: Path):
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_METRICS_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def record_transfer(
        self,
        *,
        operator_id: str,
        transfer_leg: str,
        byte_count: int,
        ops: int = 1,
        utc_day: str | None = None,
    ) -> None:
        """Atomically increment the UTC daily rollup bucket for (utc_date, operator_id, leg)."""
        op = validate_canonical_uuid(operator_id, label="operator_id")
        if transfer_leg not in TRANSFER_LEGS:
            raise BlobProxyDenied(f"Unknown transfer_leg: {transfer_leg}")
        if byte_count < 0 or ops < 0:
            raise BlobProxyDenied("Transfer metrics counts must be non-negative.")
        day = utc_date_str() if utc_day is None else _validate_iso_date(utc_day)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO daily_transfer_rollups "
                    "(utc_date, operator_id, transfer_leg, bytes, ops) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(utc_date, operator_id, transfer_leg) DO UPDATE SET "
                    "bytes = bytes + excluded.bytes, ops = ops + excluded.ops",
                    (day, op, transfer_leg, int(byte_count), int(ops)),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def record_heartbeat(self, emitter_id: str, *, now_ms: int | None = None) -> None:
        """Persist an emitter's latest heartbeat timestamp."""
        if not isinstance(emitter_id, str) or not emitter_id.strip():
            raise BlobProxyDenied("emitter_id must be a non-empty string.")
        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO emitter_heartbeats (emitter_id, last_heartbeat_ms) "
                    "VALUES (?, ?) "
                    "ON CONFLICT(emitter_id) DO UPDATE SET "
                    "last_heartbeat_ms = excluded.last_heartbeat_ms",
                    (emitter_id.strip(), ts),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def stale_emitters(
        self, *, now_ms: int | None = None, max_age_seconds: int = 3600
    ) -> list[str]:
        """Return emitter IDs whose heartbeat is older than max_age_seconds (default 1 hour)."""
        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
        cutoff_ms = ts - max(1, int(max_age_seconds)) * 1000
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT emitter_id FROM emitter_heartbeats "
                "WHERE last_heartbeat_ms < ? ORDER BY emitter_id",
                (cutoff_ms,),
            ).fetchall()
        return [str(row["emitter_id"]) for row in rows]

    def rolling_30d_outbound_bytes(
        self, operator_id: str, *, as_of_utc_date: str | None = None
    ) -> int:
        """Sum billable evidence outbound legs over today + prior 29 UTC calendar days."""
        op = validate_canonical_uuid(operator_id, label="operator_id")
        end_day = date.fromisoformat(
            utc_date_str() if as_of_utc_date is None else _validate_iso_date(as_of_utc_date)
        )
        start_day = end_day - timedelta(days=29)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(bytes), 0) AS total FROM daily_transfer_rollups "
                "WHERE operator_id = ? AND utc_date BETWEEN ? AND ? "
                "AND transfer_leg IN ('gce_out_worker_upload_bytes', "
                "'gce_out_tunnel_download_bytes')",
                (op, start_day.isoformat(), end_day.isoformat()),
            ).fetchone()
        return int(row["total"])

    def leg_totals(
        self, operator_id: str, *, start_utc_date: str, end_utc_date: str
    ) -> dict[str, int]:
        """Return per-leg byte totals for an operator over an inclusive UTC date range."""
        op = validate_canonical_uuid(operator_id, label="operator_id")
        start = _validate_iso_date(start_utc_date)
        end = _validate_iso_date(end_utc_date)
        totals = {leg: 0 for leg in sorted(TRANSFER_LEGS)}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT transfer_leg, COALESCE(SUM(bytes), 0) AS total "
                "FROM daily_transfer_rollups "
                "WHERE operator_id = ? AND utc_date BETWEEN ? AND ? "
                "GROUP BY transfer_leg",
                (op, start, end),
            ).fetchall()
        for row in rows:
            totals[str(row["transfer_leg"])] = int(row["total"])
        return totals

    def evaluate_fair_use_alerts(
        self,
        operator_id: str,
        *,
        dedup_bytes: int,
        policy: BlobProxyPolicy,
        as_of_utc_date: str | None = None,
    ) -> FairUseAlerts:
        """Evaluate storage and 30-day rolling outbound fair-use alerts for an operator."""
        outbound = self.rolling_30d_outbound_bytes(operator_id, as_of_utc_date=as_of_utc_date)
        storage_alert = _threshold_level(
            dedup_bytes,
            soft=policy.storage_soft_alert_bytes,
            high=policy.storage_high_alert_bytes,
            labels=("soft_100gb", "high_500gb"),
        )
        egress_alert = _threshold_level(
            outbound,
            soft=policy.egress_30d_soft_alert_bytes,
            high=policy.egress_30d_high_alert_bytes,
            labels=("soft_250gib", "high_1000gib"),
        )
        return FairUseAlerts(
            storage_alert=storage_alert,
            egress_30d_alert=egress_alert,
            rolling_30d_outbound_bytes=outbound,
            dedup_bytes=dedup_bytes,
        )


def _threshold_level(value: int, *, soft: int, high: int, labels: tuple[str, str]) -> str | None:
    if value >= high:
        return labels[1]
    if value >= soft:
        return labels[0]
    return None


def _validate_iso_date(value: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise BlobProxyDenied("utc_date must be YYYY-MM-DD.") from error
    return parsed.isoformat()


class ReloadablePolicyLoader:
    """Loads /etc/epm/blob-proxy-policy.json and reloads automatically on mtime change."""

    def __init__(
        self, policy_path: Path | None = None, *, default_policy: BlobProxyPolicy | None = None
    ):
        self.policy_path = policy_path.resolve() if policy_path is not None else None
        self._lock = threading.Lock()
        self._cached = default_policy or BlobProxyPolicy()
        self._cached_mtime_ns: int | None = None
        if self.policy_path is not None and self.policy_path.exists():
            self.get()

    def get(self) -> BlobProxyPolicy:
        if self.policy_path is None:
            return self._cached
        with self._lock:
            try:
                stat_result = self.policy_path.stat()
            except FileNotFoundError:
                return self._cached
            if self._cached_mtime_ns == stat_result.st_mtime_ns:
                return self._cached
            raw = self.policy_path.read_bytes()
            if len(raw) > MAX_POLICY_BYTES:
                raise BlobProxyDenied("blob-proxy-policy.json exceeds max allowed size.")
            parsed = json.loads(raw.decode("utf-8"))
            self._cached = BlobProxyPolicy.model_validate(parsed)
            self._cached_mtime_ns = stat_result.st_mtime_ns
            return self._cached


class _OperatorRateState:
    def __init__(self) -> None:
        self.upload_minute: deque[float] = deque()
        self.upload_day: deque[tuple[float, int]] = deque()
        self.download_minute: deque[float] = deque()
        self.active_transfers: int = 0
        self.active_large_videos: int = 0


class BlobRateLimiter:
    """In-memory per-operator sliding-window rate limiter & concurrency cap."""

    def __init__(self, policy_loader: ReloadablePolicyLoader):
        self._policy_loader = policy_loader
        self._lock = threading.Lock()
        self._states: dict[str, _OperatorRateState] = {}

    def acquire_upload(
        self, operator_id: str, *, payload_bytes: int, now: float | None = None
    ) -> bool:
        """Reserve upload rate/concurrency slot; returns whether large-video slot was taken."""
        ts = time.monotonic() if now is None else now
        limits = self._policy_loader.get().effective_for(operator_id)
        is_large = payload_bytes > limits.large_video_threshold_bytes
        with self._lock:
            state = self._states.setdefault(operator_id, _OperatorRateState())
            self._prune_uploads(state, ts)
            self._check_upload_limits(state, limits, payload_bytes=payload_bytes, is_large=is_large)
            state.upload_minute.append(ts)
            state.upload_day.append((ts, payload_bytes))
            state.active_transfers += 1
            if is_large:
                state.active_large_videos += 1
            return is_large

    def release_upload(self, operator_id: str, *, is_large: bool) -> None:
        with self._lock:
            state = self._states.get(operator_id)
            if state is None:
                return
            state.active_transfers = max(0, state.active_transfers - 1)
            if is_large:
                state.active_large_videos = max(0, state.active_large_videos - 1)

    def acquire_download(self, operator_id: str, *, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        limits = self._policy_loader.get().effective_for(operator_id)
        with self._lock:
            state = self._states.setdefault(operator_id, _OperatorRateState())
            cutoff = ts - 60.0
            while state.download_minute and state.download_minute[0] <= cutoff:
                state.download_minute.popleft()
            if len(state.download_minute) >= limits.downloads_per_minute:
                raise BlobRateLimited(
                    "Per-operator download rate limit exceeded.", retry_after_seconds=60
                )
            if state.active_transfers >= limits.max_concurrent_transfers:
                raise BlobRateLimited(
                    "Per-operator concurrency limit exceeded.", retry_after_seconds=5
                )
            state.download_minute.append(ts)
            state.active_transfers += 1

    def release_download(self, operator_id: str) -> None:
        with self._lock:
            state = self._states.get(operator_id)
            if state is not None:
                state.active_transfers = max(0, state.active_transfers - 1)

    @staticmethod
    def _prune_uploads(state: _OperatorRateState, ts: float) -> None:
        min_cutoff = ts - 60.0
        while state.upload_minute and state.upload_minute[0] <= min_cutoff:
            state.upload_minute.popleft()
        day_cutoff = ts - 86400.0
        while state.upload_day and state.upload_day[0][0] <= day_cutoff:
            state.upload_day.popleft()

    @staticmethod
    def _check_upload_limits(
        state: _OperatorRateState, limits, *, payload_bytes: int, is_large: bool
    ) -> None:
        if state.active_transfers >= limits.max_concurrent_transfers:
            raise BlobRateLimited("Per-operator concurrency limit exceeded.", retry_after_seconds=5)
        if is_large and state.active_large_videos >= limits.max_concurrent_large_videos:
            raise BlobRateLimited(
                "Per-operator large video concurrency limit exceeded.", retry_after_seconds=15
            )
        if len(state.upload_minute) >= limits.uploads_per_minute:
            raise BlobRateLimited(
                "Per-operator uploads/minute limit exceeded.", retry_after_seconds=60
            )
        if len(state.upload_day) >= limits.uploads_per_day:
            raise BlobRateLimited(
                "Per-operator uploads/day limit exceeded.", retry_after_seconds=300
            )
        day_bytes = sum(size for _, size in state.upload_day)
        if day_bytes + payload_bytes > limits.upload_bytes_per_day:
            raise BlobRateLimited(
                "Per-operator daily ingress volume exceeded.", retry_after_seconds=300
            )
