"""Durable host-side SQLite reservation & GC fence store (blob-reservations.sqlite).

Coordinates two-phase publication commit leases between epm-blob-proxy and
epm-evidence-gc across proxy restarts (Decision 5 of STORAGE-001):
  1. Pre-commit (`active`) lease with TTL.
  2. In-TX `confirm_lease_for_commit` transitions `active` -> `committing`.
  3. Non-expiring `committing` invariant: GC never clears `committing` leases
     by wall-clock timeout while the owning container instance is alive.
  4. Exclusive GC deletion fence succeeds only when zero non-expired `active`
     and zero `committing` leases exist for `(deployment_id, operator_id, sha256)`.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobLeaseExpired,
    BlobProxyDenied,
    validate_canonical_uuid,
    validate_sha256_digest,
)

DEFAULT_LEASE_TTL_SECONDS = 300

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS blob_leases (
    lease_id TEXT PRIMARY KEY,
    deployment_id TEXT NOT NULL,
    operator_id TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('active', 'committing')),
    owner_container_instance_id TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_blob_leases_digest
    ON blob_leases (deployment_id, operator_id, content_sha256, state);

CREATE TABLE IF NOT EXISTS gc_deletion_fences (
    deployment_id TEXT NOT NULL,
    operator_id TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    fence_owner TEXT NOT NULL,
    fenced_at_ms INTEGER NOT NULL,
    PRIMARY KEY (deployment_id, operator_id, content_sha256)
);
"""


@dataclass(frozen=True)
class LeaseTarget:
    """Identifies a deployment/operator/digest target for reservation operations."""

    deployment_id: str
    operator_id: str
    content_sha256: str

    def validated(self) -> LeaseTarget:
        return LeaseTarget(
            deployment_id=validate_canonical_uuid(self.deployment_id, label="deployment_id"),
            operator_id=validate_canonical_uuid(self.operator_id, label="operator_id"),
            content_sha256=validate_sha256_digest(self.content_sha256),
        )


@dataclass(frozen=True)
class LeaseRecord:
    """Snapshot of a persisted blob reservation lease."""

    lease_id: str
    deployment_id: str
    operator_id: str
    content_sha256: str
    state: Literal["active", "committing"]
    owner_container_instance_id: str
    expires_at_ms: int


def _now_ms(now_ms: int | None) -> int:
    return int(time.time() * 1000) if now_ms is None else int(now_ms)


class BlobReservationStore:
    """Persistent WAL-mode SQLite store for blob leases and GC deletion fences."""

    def __init__(self, db_path: Path):
        self.db_path = db_path.resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)
        self._ensure_shared_group_mode()

    def _ensure_shared_group_mode(self) -> None:
        """If parent dir is group-writable (e.g. 2770), ensure DB + WAL/SHM are 0660."""
        parent_mode = stat.S_IMODE(self.db_path.parent.stat().st_mode)
        if not (parent_mode & stat.S_IWGRP):
            return
        for candidate in (
            self.db_path,
            Path(f"{self.db_path}-wal"),
            Path(f"{self.db_path}-shm"),
        ):
            if candidate.exists():
                try:
                    os.chmod(candidate, 0o660)
                except PermissionError:
                    pass

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def acquire_lease(
        self,
        target: LeaseTarget,
        *,
        owner_container_instance_id: str,
        ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS,
        now_ms: int | None = None,
    ) -> LeaseRecord:
        """Create a durable `active` lease unless an exclusive GC fence is held."""
        clean = target.validated()
        if not isinstance(owner_container_instance_id, str) or not owner_container_instance_id:
            raise BlobProxyDenied("owner_container_instance_id must be a non-empty string.")
        ts = _now_ms(now_ms)
        expires_at_ms = ts + max(1, int(ttl_seconds)) * 1000
        lease_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if self._has_gc_fence(conn, clean):
                    conn.execute("ROLLBACK")
                    raise BlobLeaseExpired("Digest is currently fenced for GC deletion.")
                conn.execute(
                    "INSERT INTO blob_leases "
                    "(lease_id, deployment_id, operator_id, content_sha256, state, "
                    "owner_container_instance_id, created_at_ms, expires_at_ms, updated_at_ms) "
                    "VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?)",
                    (
                        lease_id,
                        clean.deployment_id,
                        clean.operator_id,
                        clean.content_sha256,
                        owner_container_instance_id,
                        ts,
                        expires_at_ms,
                        ts,
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return LeaseRecord(
            lease_id=lease_id,
            deployment_id=clean.deployment_id,
            operator_id=clean.operator_id,
            content_sha256=clean.content_sha256,
            state="active",
            owner_container_instance_id=owner_container_instance_id,
            expires_at_ms=expires_at_ms,
        )

    def confirm_lease_for_commit(
        self,
        lease_id: str,
        target: LeaseTarget,
        *,
        now_ms: int | None = None,
    ) -> LeaseRecord:
        """Atomically transition an unfenced, non-expired `active` lease to `committing`."""
        valid_id = validate_canonical_uuid(lease_id, label="lease_id")
        clean = target.validated()
        ts = _now_ms(now_ms)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if self._has_gc_fence(conn, clean):
                    conn.execute("ROLLBACK")
                    raise BlobLeaseExpired("Digest is fenced for GC deletion.")
                row = self._load_lease_row(conn, valid_id, clean)
                if row is None:
                    conn.execute("ROLLBACK")
                    raise BlobLeaseExpired("Reservation lease does not exist.")
                if row["state"] == "committing":
                    conn.execute("COMMIT")
                    return self._row_to_record(row)
                if int(row["expires_at_ms"]) <= ts:
                    conn.execute("DELETE FROM blob_leases WHERE lease_id = ?", (valid_id,))
                    conn.execute("COMMIT")
                    raise BlobLeaseExpired("Reservation lease expired before commit.")
                conn.execute(
                    "UPDATE blob_leases SET state = 'committing', updated_at_ms = ? "
                    "WHERE lease_id = ?",
                    (ts, valid_id),
                )
                updated = self._load_lease_row(conn, valid_id, clean)
                conn.execute("COMMIT")
                assert updated is not None
                return self._row_to_record(updated)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def release_lease(self, lease_id: str, *, deployment_id: str, operator_id: str) -> bool:
        """Delete a lease owned by (deployment_id, operator_id)."""
        valid_id = validate_canonical_uuid(lease_id, label="lease_id")
        dep = validate_canonical_uuid(deployment_id, label="deployment_id")
        op = validate_canonical_uuid(operator_id, label="operator_id")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    "DELETE FROM blob_leases "
                    "WHERE lease_id = ? AND deployment_id = ? AND operator_id = ?",
                    (valid_id, dep, op),
                )
                conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def acquire_gc_fence(
        self,
        target: LeaseTarget,
        *,
        fence_owner: str,
        now_ms: int | None = None,
    ) -> bool:
        """Acquire exclusive GC deletion fence iff zero active (unexpired) & committing leases."""
        clean = target.validated()
        if not isinstance(fence_owner, str) or not fence_owner:
            raise BlobProxyDenied("fence_owner must be a non-empty string.")
        ts = _now_ms(now_ms)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if self._has_gc_fence(conn, clean):
                    conn.execute("ROLLBACK")
                    return False
                # Prune strictly expired `active` leases; NEVER expire `committing` leases.
                conn.execute(
                    "DELETE FROM blob_leases "
                    "WHERE deployment_id = ? AND operator_id = ? AND content_sha256 = ? "
                    "AND state = 'active' AND expires_at_ms <= ?",
                    (clean.deployment_id, clean.operator_id, clean.content_sha256, ts),
                )
                remaining = conn.execute(
                    "SELECT COUNT(*) FROM blob_leases "
                    "WHERE deployment_id = ? AND operator_id = ? AND content_sha256 = ?",
                    (clean.deployment_id, clean.operator_id, clean.content_sha256),
                ).fetchone()[0]
                if remaining > 0:
                    conn.execute("ROLLBACK")
                    return False
                conn.execute(
                    "INSERT INTO gc_deletion_fences "
                    "(deployment_id, operator_id, content_sha256, fence_owner, fenced_at_ms) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (clean.deployment_id, clean.operator_id, clean.content_sha256, fence_owner, ts),
                )
                conn.execute("COMMIT")
                return True
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def release_gc_fence(self, target: LeaseTarget, *, fence_owner: str) -> bool:
        """Release an exclusive GC deletion fence held by fence_owner."""
        clean = target.validated()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    "DELETE FROM gc_deletion_fences "
                    "WHERE deployment_id = ? AND operator_id = ? "
                    "AND content_sha256 = ? AND fence_owner = ?",
                    (clean.deployment_id, clean.operator_id, clean.content_sha256, fence_owner),
                )
                conn.execute("COMMIT")
                return cur.rowcount > 0
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def clear_crashed_committing_leases(
        self,
        *,
        deployment_id: str,
        operator_id: str,
        dead_container_instance_ids: set[str] | frozenset[str],
    ) -> int:
        """Clear `committing` leases ONLY for verified stopped/restarted container instances."""
        dep = validate_canonical_uuid(deployment_id, label="deployment_id")
        op = validate_canonical_uuid(operator_id, label="operator_id")
        if not dead_container_instance_ids:
            return 0
        placeholders = ",".join("?" for _ in dead_container_instance_ids)
        params = [dep, op, *sorted(dead_container_instance_ids)]
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.execute(
                    f"DELETE FROM blob_leases "
                    f"WHERE deployment_id = ? AND operator_id = ? AND state = 'committing' "
                    f"AND owner_container_instance_id IN ({placeholders})",
                    params,
                )
                conn.execute("COMMIT")
                return cur.rowcount
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def list_leases(self, target: LeaseTarget) -> list[LeaseRecord]:
        """List all persisted leases for a digest (diagnostic/testing helper)."""
        clean = target.validated()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM blob_leases "
                "WHERE deployment_id = ? AND operator_id = ? AND content_sha256 = ?",
                (clean.deployment_id, clean.operator_id, clean.content_sha256),
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    @staticmethod
    def _has_gc_fence(conn: sqlite3.Connection, target: LeaseTarget) -> bool:
        row = conn.execute(
            "SELECT 1 FROM gc_deletion_fences "
            "WHERE deployment_id = ? AND operator_id = ? AND content_sha256 = ?",
            (target.deployment_id, target.operator_id, target.content_sha256),
        ).fetchone()
        return row is not None

    @staticmethod
    def _load_lease_row(
        conn: sqlite3.Connection, lease_id: str, target: LeaseTarget
    ) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM blob_leases "
            "WHERE lease_id = ? AND deployment_id = ? "
            "AND operator_id = ? AND content_sha256 = ?",
            (lease_id, target.deployment_id, target.operator_id, target.content_sha256),
        ).fetchone()

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> LeaseRecord:
        return LeaseRecord(
            lease_id=str(row["lease_id"]),
            deployment_id=str(row["deployment_id"]),
            operator_id=str(row["operator_id"]),
            content_sha256=str(row["content_sha256"]),
            state=row["state"],
            owner_container_instance_id=str(row["owner_container_instance_id"]),
            expires_at_ms=int(row["expires_at_ms"]),
        )
