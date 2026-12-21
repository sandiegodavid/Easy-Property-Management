"""Durable per-workspace `evidence_keys` store in `recovery.sqlite` + 30-min KEK cache.

Implements Decision 3.1(1) of STORAGE-001:
- Before any R2 evidence blob may be published, a 256-bit CSPRNG `evidence_kek` is
  wrapped via Cloud KMS (through epm-blob-proxy) and durably committed to `evidence_keys`
  in `recovery.sqlite`.
- Unwrapped workspace KEKs are cached in memory for 30 minutes (`1800s`) so steady-state
  uploads and downloads incur 0 ms Cloud KMS latency.
"""

from __future__ import annotations

import base64
import os
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from app.modules.files.application.errors import FileError
from app.modules.files.infrastructure.cse_crypto import KEY_BYTES

DEFAULT_KEK_CACHE_TTL_SECONDS = 1800  # 30 minutes


class KmsProxyPort(Protocol):
    """Subset of UnixBlobProxyClient used for wrapping/unwrapping workspace KEKs."""

    def kms_wrap(self, key_ref: str, plaintext_kek: bytes, *, aad: bytes) -> bytes: ...

    def kms_unwrap(self, key_ref: str, wrapped_kek: bytes, *, aad: bytes) -> bytes: ...


@dataclass(frozen=True)
class EvidenceKeyRecord:
    """Persisted wrapped workspace KEK row in `recovery.sqlite` -> `evidence_keys`."""

    kek_id: str
    kms_key_ref: str
    kms_key_version_uri: str
    wrapped_kek_ciphertext: str
    created_at: int
    state: str


def _kek_aad(kek_id: str) -> bytes:
    return f"epm-evidence-kek-v1:{kek_id}".encode("ascii")


class EvidenceKeyStore:
    """Manages durable `evidence_keys` rows in `recovery.sqlite` with bounded KEK caching."""

    def __init__(
        self,
        recovery_db_path: Path,
        *,
        kms_proxy: KmsProxyPort,
        kms_key_ref: str,
        cache_ttl_seconds: int = DEFAULT_KEK_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.time,
    ):
        self.recovery_db_path = recovery_db_path.resolve()
        self.kms_proxy = kms_proxy
        self.kms_key_ref = kms_key_ref
        self.cache_ttl_seconds = max(1, int(cache_ttl_seconds))
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[bytes, float]] = {}

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.recovery_db_path), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def ensure_active_key(self) -> tuple[str, bytes]:
        """Return `(kek_id, plaintext_kek)`, durably creating & committing one if none exists."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT kek_id, kms_key_ref, kms_key_version_uri, wrapped_kek_ciphertext, "
                "created_at, state FROM evidence_keys WHERE state = 'active' "
                "ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        if row is not None:
            kek_id = str(row["kek_id"])
            return kek_id, self.unwrap_key(kek_id)
        return self._create_and_commit_active_key()

    def _create_and_commit_active_key(self) -> tuple[str, bytes]:
        kek_id = str(uuid4())
        plaintext_kek = os.urandom(KEY_BYTES)
        try:
            wrapped = self.kms_proxy.kms_wrap(self.kms_key_ref, plaintext_kek, aad=_kek_aad(kek_id))
        except Exception as error:
            raise FileError(
                "Unable to wrap workspace evidence key.", "file_provider_unavailable"
            ) from error
        wrapped_b64 = base64.b64encode(wrapped).decode("ascii")
        now_ms = int(self._clock() * 1000)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT kek_id FROM evidence_keys WHERE state = 'active' "
                    "ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                if existing is not None:
                    conn.execute("ROLLBACK")
                    existing_id = str(existing["kek_id"])
                    return existing_id, self.unwrap_key(existing_id)
                conn.execute(
                    "INSERT INTO evidence_keys "
                    "(kek_id, kms_key_ref, kms_key_version_uri, wrapped_kek_ciphertext, "
                    "created_at, state) VALUES (?, ?, ?, ?, ?, 'active')",
                    (kek_id, self.kms_key_ref, self.kms_key_ref, wrapped_b64, now_ms),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        with self._lock:
            self._cache[kek_id] = (plaintext_kek, self._clock() + self.cache_ttl_seconds)
        return kek_id, plaintext_kek

    def unwrap_key(self, kek_id: str) -> bytes:
        """Return plaintext workspace KEK for `kek_id` (active or retired), using 30-min cache."""
        now = self._clock()
        with self._lock:
            cached = self._cache.get(kek_id)
            if cached is not None and now < cached[1]:
                return cached[0]
        with self._connect() as conn:
            row = conn.execute(
                "SELECT kms_key_ref, wrapped_kek_ciphertext FROM evidence_keys WHERE kek_id = ?",
                (kek_id,),
            ).fetchone()
        if row is None:
            raise FileError(
                "Referenced evidence encryption key was not found.", "file_integrity_failed"
            )
        wrapped = base64.b64decode(
            str(row["wrapped_kek_ciphertext"]).encode("ascii"), validate=True
        )
        try:
            plaintext = self.kms_proxy.kms_unwrap(
                str(row["kms_key_ref"]), wrapped, aad=_kek_aad(kek_id)
            )
        except Exception as error:
            raise FileError(
                "Unable to unwrap workspace evidence key.", "file_provider_unavailable"
            ) from error
        if len(plaintext) != KEY_BYTES:
            raise FileError(
                "Unwrapped workspace evidence key has invalid length.", "file_integrity_failed"
            )
        with self._lock:
            self._cache[kek_id] = (plaintext, self._clock() + self.cache_ttl_seconds)
        return plaintext

    def list_keys(self) -> list[EvidenceKeyRecord]:
        """Return all active and retired wrapped keys (for backup manifest embedding)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT kek_id, kms_key_ref, kms_key_version_uri, wrapped_kek_ciphertext, "
                "created_at, state FROM evidence_keys ORDER BY created_at, kek_id"
            ).fetchall()
        return [
            EvidenceKeyRecord(
                kek_id=str(row["kek_id"]),
                kms_key_ref=str(row["kms_key_ref"]),
                kms_key_version_uri=str(row["kms_key_version_uri"]),
                wrapped_kek_ciphertext=str(row["wrapped_kek_ciphertext"]),
                created_at=int(row["created_at"]),
                state=str(row["state"]),
            )
            for row in rows
        ]
