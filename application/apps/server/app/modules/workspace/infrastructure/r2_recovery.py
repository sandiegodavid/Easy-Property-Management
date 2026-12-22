"""STORAGE-001.3: Complete-R2 backup gate, signed reference inventory, and 4-state restore."""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy import Engine, text

from app.modules.files.application.errors import FileError
from app.modules.files.infrastructure.cse_crypto import CseContext, decrypt_and_verify_full
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import BlobProxyClientPort
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobNotFound,
    BlobProxyDenied,
    BlobProxyError,
    BlobProxyUnavailable,
    BlobRateLimited,
)
from app.modules.hosted_recovery.domain.models import (
    BlobRefEntry,
    EvidenceKeySnapshot,
    HostedRecoveryError,
    canonical_json_bytes,
    validate_sha256_hex,
)
from app.platform.sqlite_engine import immediate_transaction

SCRATCH_RESTORE_MARGIN_BYTES = 64 * 1024 * 1024
WORKSPACE_WAL_SWITCH_MARGIN_BYTES = 128 * 1024 * 1024
EVIDENCE_REFS_FORMAT_VERSION = "epm-evidence-refs-v1"
EVIDENCE_REFS_FILENAME = "evidence-refs.json"


class CompleteR2GateError(HostedRecoveryError):
    code = "complete_r2_gate_failed"


class RestoreHeadroomError(HostedRecoveryError):
    code = "restore_insufficient_headroom"


class EvidenceRefsVerificationError(HostedRecoveryError):
    code = "evidence_refs_invalid"


@dataclass(frozen=True)
class InventoryScope:
    deployment_id: str
    operator_id: str
    workspace_id: str


@dataclass(frozen=True)
class RestoreHeadroomRequest:
    scratch_recovery_free_bytes: int
    workspace_free_bytes: int
    backup_archive_bytes: int
    restored_db_bytes: int


@dataclass(frozen=True)
class RestoreEvidenceReport:
    checked_digests: int
    missing_digests: tuple[str, ...]
    quarantined_digests: tuple[str, ...]
    pending_digests: tuple[str, ...]
    verified_digests: tuple[str, ...]
    deferred_digests: tuple[str, ...]
    transient_outage: bool


@dataclass(frozen=True)
class RestoreReconcileInputs:
    restored_db_path: Path
    blob_proxy: BlobProxyClientPort | None
    key_store: EvidenceKeyStore | None
    context: CseContext
    full_verify: bool = False


def enforce_complete_r2_gate(conn: sqlite3.Connection, workspace_dir: Path) -> None:
    """Decision 4.1: fail closed if any non-R2 location or local managed file exists."""
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM main.sqlite_master "
            "WHERE type='table' AND name='file_content_locations'"
        ).fetchall()
    }
    if "file_content_locations" in tables:
        non_r2_count = conn.execute(
            "SELECT COUNT(*) FROM main.file_content_locations WHERE storage_provider != 'r2'"
        ).fetchone()[0]
        if int(non_r2_count) > 0:
            raise CompleteR2GateError(
                "Reference-only R2 backup refused: workspace still contains non-R2 file records."
            )
    managed_dir = workspace_dir / "files" / "managed"
    if managed_dir.is_symlink():
        raise CompleteR2GateError(
            "Reference-only R2 backup refused: files/managed cannot be a symlink."
        )
    if managed_dir.is_dir():
        for entry in managed_dir.rglob("*"):
            if entry.is_symlink() or entry.is_file():
                raise CompleteR2GateError(
                    "Reference-only R2 backup refused: local files remain under files/managed/."
                )


def read_r2_blob_refs(conn: sqlite3.Connection) -> list[BlobRefEntry]:
    """Extract canonical sorted distinct (content_sha256, size_bytes) for R2 rows."""
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM main.sqlite_master "
            "WHERE type='table' AND name IN ('file_records', 'file_content_locations')"
        ).fetchall()
    }
    if tables != {"file_records", "file_content_locations"}:
        return []
    rows = conn.execute(
        "SELECT DISTINCT fr.content_sha256, fr.size_bytes "
        "FROM main.file_records fr "
        "JOIN main.file_content_locations fcl ON fcl.file_id = fr.id "
        "WHERE fcl.storage_provider = 'r2' "
        "ORDER BY fr.content_sha256, fr.size_bytes"
    ).fetchall()
    return [BlobRefEntry(content_sha256=str(sha), size_bytes=int(sz)) for sha, sz in rows]


def read_evidence_keys_snapshot(recovery_engine: Engine) -> list[EvidenceKeySnapshot]:
    """Read all wrapped workspace KEK rows (active + retired) from recovery.sqlite."""
    with recovery_engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT kek_id, kms_key_ref, kms_key_version_uri, "
                    "wrapped_kek_ciphertext, created_at, state "
                    "FROM evidence_keys ORDER BY created_at ASC, kek_id ASC"
                )
            )
            .mappings()
            .all()
        )
    return [
        EvidenceKeySnapshot(
            kek_id=str(row["kek_id"]),
            kms_key_ref=str(row["kms_key_ref"]),
            kms_key_version_uri=str(row["kms_key_version_uri"]),
            wrapped_kek_ciphertext=str(row["wrapped_kek_ciphertext"]),
            created_at=int(row["created_at"]),
            state=row["state"],
        )
        for row in rows
    ]


def restore_evidence_keys_snapshot(recovery_engine: Engine, keys: list[EvidenceKeySnapshot]) -> int:
    """Upsert wrapped evidence_keys from a restored manifest into recovery.sqlite."""
    if not keys:
        return 0
    inserted = 0
    with immediate_transaction(recovery_engine) as conn:
        for item in keys:
            existing = conn.execute(
                text("SELECT 1 FROM evidence_keys WHERE kek_id = :kid"),
                {"kid": item.kek_id},
            ).first()
            if existing is not None:
                continue
            conn.execute(
                text(
                    "INSERT INTO evidence_keys ("
                    "kek_id, kms_key_ref, kms_key_version_uri, "
                    "wrapped_kek_ciphertext, created_at, state"
                    ") VALUES (:kid, :ref, :ver, :ct, :ts, :st)"
                ),
                {
                    "kid": item.kek_id,
                    "ref": item.kms_key_ref,
                    "ver": item.kms_key_version_uri,
                    "ct": item.wrapped_kek_ciphertext,
                    "ts": item.created_at,
                    "st": item.state,
                },
            )
            inserted += 1
    return inserted


def _empty_inventory_buckets() -> dict[str, dict[str, list[str]]]:
    return {
        "pending_capture_refs": {},
        "retained_point_refs": {},
        "in_flight_restore_refs": {},
        "prior_incarnation_refs": {},
    }


def _sorted_unique_digests(digests: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    return sorted({validate_sha256_hex(d) for d in digests})


def _fsync_directory(directory: Path) -> None:
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


def _write_json_atomic(path: Path, payload_bytes: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        _fsync_directory(path.parent)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class EvidenceRefInventoryStore:
    """Authoritative recovery reference inventory & signed evidence-refs.json publisher."""

    def __init__(
        self,
        recovery_engine: Engine,
        scope: InventoryScope,
        *,
        output_path: Path,
        signer_key: Ed25519PrivateKey | None = None,
        key_id: str = "host-recovery-key",
    ) -> None:
        self.recovery_engine = recovery_engine
        self.scope = scope
        self.output_path = output_path
        self.signer_key = signer_key
        self.key_id = key_id

    def _load_or_init(
        self, conn, now: int
    ) -> tuple[int, int, int, dict[str, dict[str, list[str]]]]:
        row = (
            conn.execute(
                text(
                    "SELECT committed_generation, published_generation, "
                    "reconciliation_required, inventory_json "
                    "FROM evidence_ref_publication_state WHERE id = 1"
                )
            )
            .mappings()
            .first()
        )
        if row is not None:
            buckets = json.loads(str(row["inventory_json"]))
            return (
                int(row["committed_generation"]),
                int(row["published_generation"]),
                int(row["reconciliation_required"]),
                buckets,
            )
        buckets = _empty_inventory_buckets()
        conn.execute(
            text(
                "INSERT INTO evidence_ref_publication_state ("
                "id, deployment_id, operator_id, workspace_id, "
                "committed_generation, published_generation, reconciliation_required, "
                "inventory_json, updated_at"
                ") VALUES (1, :dep, :op, :ws, 0, 0, 0, :inv, :now)"
            ),
            {
                "dep": self.scope.deployment_id,
                "op": self.scope.operator_id,
                "ws": self.scope.workspace_id,
                "inv": json.dumps(buckets, sort_keys=True, separators=(",", ":")),
                "now": now,
            },
        )
        return 0, 0, 0, buckets

    def _commit_buckets(
        self,
        conn,
        buckets: dict[str, dict[str, list[str]]],
        now: int,
        *,
        reconciliation_required: int | None = None,
    ) -> int:
        committed, _, current_recon, _ = self._load_or_init(conn, now)
        next_gen = committed + 1
        recon = current_recon if reconciliation_required is None else reconciliation_required
        conn.execute(
            text(
                "UPDATE evidence_ref_publication_state SET "
                "committed_generation = :gen, reconciliation_required = :recon, "
                "inventory_json = :inv, updated_at = :now WHERE id = 1"
            ),
            {
                "gen": next_gen,
                "recon": recon,
                "inv": json.dumps(buckets, sort_keys=True, separators=(",", ":")),
                "now": now,
            },
        )
        return next_gen

    def record_capture_start(self, conn, op_id: str, digests: list[str], now: int) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["pending_capture_refs"][op_id] = _sorted_unique_digests(digests)
        return self._commit_buckets(conn, buckets, now)

    def record_capture_commit(
        self, conn, op_id: str, point_id: str, digests: list[str], now: int
    ) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["pending_capture_refs"].pop(op_id, None)
        buckets["retained_point_refs"][point_id] = _sorted_unique_digests(digests)
        return self._commit_buckets(conn, buckets, now)

    def record_capture_abort(self, conn, op_id: str, now: int) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["pending_capture_refs"].pop(op_id, None)
        return self._commit_buckets(conn, buckets, now)

    def record_retention_pruned(self, conn, pruned_point_ids: list[str], now: int) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        for pid in pruned_point_ids:
            buckets["retained_point_refs"].pop(pid, None)
        return self._commit_buckets(conn, buckets, now)

    def record_restore_start(self, conn, op_id: str, digests: list[str], now: int) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["in_flight_restore_refs"][op_id] = _sorted_unique_digests(digests)
        return self._commit_buckets(conn, buckets, now)

    def record_restore_complete(
        self, conn, op_id: str, prior_ref: str, prior_digests: list[str], now: int
    ) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["in_flight_restore_refs"].pop(op_id, None)
        buckets["prior_incarnation_refs"][prior_ref] = _sorted_unique_digests(prior_digests)
        return self._commit_buckets(conn, buckets, now)

    def record_restore_abort(self, conn, op_id: str, now: int) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["in_flight_restore_refs"].pop(op_id, None)
        return self._commit_buckets(conn, buckets, now)

    def record_prior_purged(self, conn, prior_ref: str, now: int) -> int:
        _, _, _, buckets = self._load_or_init(conn, now)
        buckets["prior_incarnation_refs"].pop(prior_ref, None)
        return self._commit_buckets(conn, buckets, now)

    def needs_reconciliation(self) -> bool:
        with self.recovery_engine.connect() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT committed_generation, published_generation, reconciliation_required "
                        "FROM evidence_ref_publication_state WHERE id = 1"
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return False
        return bool(int(row["reconciliation_required"])) or (
            int(row["published_generation"]) < int(row["committed_generation"])
        )

    def mark_reconciliation_required(self, now: int) -> int:
        with immediate_transaction(self.recovery_engine) as conn:
            _, _, _, buckets = self._load_or_init(conn, now)
            return self._commit_buckets(conn, buckets, now, reconciliation_required=1)

    def reconcile_and_publish(
        self,
        *,
        retained_point_refs: dict[str, list[str]],
        prior_incarnation_refs: dict[str, list[str]],
        now: int,
    ) -> int:
        buckets = {
            "pending_capture_refs": {},
            "retained_point_refs": {
                pid: _sorted_unique_digests(digs)
                for pid, digs in sorted(retained_point_refs.items())
            },
            "in_flight_restore_refs": {},
            "prior_incarnation_refs": {
                pref: _sorted_unique_digests(digs)
                for pref, digs in sorted(prior_incarnation_refs.items())
            },
        }
        with immediate_transaction(self.recovery_engine) as conn:
            self._commit_buckets(conn, buckets, now, reconciliation_required=0)
        return self.publish_signed_snapshot(now)

    def publish_signed_snapshot(self, now: int) -> int:
        """Write signed evidence-refs.json atomically, then advance published_generation."""
        if self.signer_key is None:
            raise HostedRecoveryError(
                "Evidence reference publication requires an Ed25519 signing key.",
                code="evidence_refs_signer_missing",
            )
        with self.recovery_engine.connect() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT committed_generation, reconciliation_required, inventory_json "
                        "FROM evidence_ref_publication_state WHERE id = 1"
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            raise HostedRecoveryError(
                "Evidence reference publication state is uninitialized.",
                code="evidence_refs_uninitialized",
            )
        generation = int(row["committed_generation"])
        buckets = json.loads(str(row["inventory_json"]))
        payload: dict[str, Any] = {
            "format_version": EVIDENCE_REFS_FORMAT_VERSION,
            "deployment_id": self.scope.deployment_id,
            "operator_id": self.scope.operator_id,
            "workspace_id": self.scope.workspace_id,
            "inventory_generation": generation,
            "published_at": now,
            "pending_capture_refs": buckets["pending_capture_refs"],
            "retained_point_refs": buckets["retained_point_refs"],
            "in_flight_restore_refs": buckets["in_flight_restore_refs"],
            "prior_incarnation_refs": buckets["prior_incarnation_refs"],
        }
        signature = self.signer_key.sign(canonical_json_bytes(payload))
        envelope = {
            "key_id": self.key_id,
            "payload": payload,
            "signature_b64": base64.b64encode(signature).decode("ascii"),
        }
        _write_json_atomic(
            self.output_path,
            (json.dumps(envelope, sort_keys=True, indent=2) + "\n").encode("utf-8"),
        )
        with immediate_transaction(self.recovery_engine) as conn:
            conn.execute(
                text(
                    "UPDATE evidence_ref_publication_state SET "
                    "published_generation = :gen, updated_at = :now "
                    "WHERE id = 1 AND committed_generation >= :gen"
                ),
                {"gen": generation, "now": now},
            )
        return generation


def verify_signed_evidence_refs(
    path: Path,
    public_key: Ed25519PublicKey,
    scope: InventoryScope,
) -> dict[str, Any]:
    """Verify Ed25519 signature and exact deployment/operator/workspace scope."""
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
        payload = envelope["payload"]
        sig = base64.b64decode(envelope["signature_b64"].encode("ascii"), validate=True)
    except Exception as error:
        raise EvidenceRefsVerificationError(
            "evidence-refs.json is unreadable or malformed."
        ) from error
    try:
        public_key.verify(sig, canonical_json_bytes(payload))
    except InvalidSignature as error:
        raise EvidenceRefsVerificationError("evidence-refs.json signature failed.") from error
    if (
        payload.get("format_version") != EVIDENCE_REFS_FORMAT_VERSION
        or payload.get("deployment_id") != scope.deployment_id
        or payload.get("operator_id") != scope.operator_id
        or payload.get("workspace_id") != scope.workspace_id
    ):
        raise EvidenceRefsVerificationError("evidence-refs.json scope mismatch.")
    return payload


def preflight_restore_headroom(request: RestoreHeadroomRequest) -> None:
    """Decision 6.2: preflight incremental scratch and workspace headroom separately."""
    required_scratch = (
        request.backup_archive_bytes + request.restored_db_bytes + SCRATCH_RESTORE_MARGIN_BYTES
    )
    if request.scratch_recovery_free_bytes < required_scratch:
        raise RestoreHeadroomError(
            f"Insufficient scratch recovery-lane headroom: need {required_scratch} bytes, "
            f"have {request.scratch_recovery_free_bytes} bytes."
        )
    required_workspace = request.restored_db_bytes + WORKSPACE_WAL_SWITCH_MARGIN_BYTES
    if request.workspace_free_bytes < required_workspace:
        raise RestoreHeadroomError(
            f"Insufficient workspace headroom: need {required_workspace} bytes, "
            f"have {request.workspace_free_bytes} bytes. Purge expired prior-N after verifying "
            "a valid off-host recovery point."
        )


def _check_single_digest(
    digest: str,
    expected_size: int,
    inputs: RestoreReconcileInputs,
) -> str:
    """Return one of: 'missing', 'pending', 'verified', 'quarantined', 'deferred'."""
    if inputs.blob_proxy is None:
        return "deferred"
    try:
        if not inputs.full_verify:
            meta = inputs.blob_proxy.head_blob(digest)
            return "pending" if meta.exists else "missing"
        if inputs.key_store is None:
            raise FileError(
                "Key store required for full verification.", "file_provider_unavailable"
            )
        _, stream = inputs.blob_proxy.get_blob_stream(digest)
        for _ in decrypt_and_verify_full(
            stream,
            context=inputs.context,
            kek_resolver=inputs.key_store.unwrap_key,
            expected_sha256_hex=digest,
            expected_plaintext_bytes=expected_size,
        ):
            pass
        return "verified"
    except BlobNotFound:
        return "missing"
    except FileError as error:
        if error.code == "file_integrity_failed":
            return "quarantined"
        if error.code == "file_content_unavailable":
            return "missing"
        return "deferred"
    except BlobProxyUnavailable, BlobRateLimited, BlobProxyDenied, BlobProxyError, TimeoutError:
        return "deferred"


def _record_restore_evidence_audit(
    conn: sqlite3.Connection, action: str, file_ids: list[str], digest: str, now_iso: str
) -> None:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM main.sqlite_master WHERE type='table' AND name='audit_events'"
        ).fetchall()
    }
    if "audit_events" not in tables:
        return
    for fid in file_ids:
        conn.execute(
            "INSERT INTO audit_events ("
            "id, occurred_at, entity_type, entity_id, action, before_snapshot, "
            "after_snapshot, changed_fields, reason, actor_kind, actor_reference, "
            "correlation_id, schema_version"
            ") VALUES (?, ?, 'file', ?, ?, NULL, ?, ?, ?, 'system', 'operator_recovery', ?, 1)",
            (
                str(uuid4()),
                now_iso,
                fid,
                action,
                json.dumps({"contentSha256": digest}, sort_keys=True),
                json.dumps(["storage_state"]),
                f"Restore reconciliation marked {action}",
                str(uuid4()),
            ),
        )


def _apply_digest_outcome(
    conn: sqlite3.Connection,
    outcome: str,
    file_ids: list[str],
    digest: str,
    now_iso: str,
) -> None:
    placeholders = ",".join("?" for _ in file_ids)
    if outcome == "missing":
        conn.execute(
            f"UPDATE file_content_locations SET storage_state = 'missing', "
            f"integrity_check_state = 'verification_pending' "
            f"WHERE file_id IN ({placeholders}) AND storage_provider = 'r2'",
            file_ids,
        )
        _record_restore_evidence_audit(conn, "restore_missing_evidence", file_ids, digest, now_iso)
    elif outcome == "quarantined":
        conn.execute(
            f"UPDATE file_content_locations SET storage_state = 'quarantined' "
            f"WHERE file_id IN ({placeholders}) AND storage_provider = 'r2'",
            file_ids,
        )
        _record_restore_evidence_audit(
            conn, "restore_quarantined_evidence", file_ids, digest, now_iso
        )
    elif outcome == "verified":
        conn.execute(
            f"UPDATE file_content_locations SET storage_state = 'available', "
            f"integrity_check_state = 'verified', verified_at = ? "
            f"WHERE file_id IN ({placeholders}) AND storage_provider = 'r2'",
            [now_iso, *file_ids],
        )
    else:
        # 'pending' or 'deferred': NEVER mutate storage_state to 'missing'; keep verification_pending.
        conn.execute(
            f"UPDATE file_content_locations SET integrity_check_state = 'verification_pending' "
            f"WHERE file_id IN ({placeholders}) AND storage_provider = 'r2' "
            f"AND storage_state = 'available'",
            file_ids,
        )


def reconcile_restored_r2_evidence(inputs: RestoreReconcileInputs) -> RestoreEvidenceReport:
    """Decision 4.3: 4-state batched reconciliation of restored R2 evidence rows."""
    conn = sqlite3.connect(inputs.restored_db_path)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM main.sqlite_master "
                "WHERE type='table' AND name IN ('file_records', 'file_content_locations')"
            ).fetchall()
        }
        if tables != {"file_records", "file_content_locations"}:
            return RestoreEvidenceReport(0, (), (), (), (), (), False)

        rows = conn.execute(
            "SELECT fr.id, fr.content_sha256, fr.size_bytes "
            "FROM main.file_records fr "
            "JOIN main.file_content_locations fcl ON fcl.file_id = fr.id "
            "WHERE fcl.storage_provider = 'r2' "
            "ORDER BY fr.content_sha256, fr.id"
        ).fetchall()
        grouped: dict[str, tuple[int, list[str]]] = {}
        for fid, sha, size in rows:
            entry = grouped.get(sha)
            if entry is None:
                grouped[sha] = (int(size), [str(fid)])
            else:
                entry[1].append(str(fid))

        outcomes: dict[str, list[str]] = {
            "missing": [],
            "quarantined": [],
            "pending": [],
            "verified": [],
            "deferred": [],
        }
        now_iso = datetime.now(UTC).isoformat()
        conn.execute("BEGIN IMMEDIATE")
        for digest, (size_bytes, file_ids) in grouped.items():
            result = _check_single_digest(digest, size_bytes, inputs)
            outcomes[result].append(digest)
            _apply_digest_outcome(conn, result, file_ids, digest, now_iso)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return RestoreEvidenceReport(
        checked_digests=len(grouped),
        missing_digests=tuple(outcomes["missing"]),
        quarantined_digests=tuple(outcomes["quarantined"]),
        pending_digests=tuple(outcomes["pending"]),
        verified_digests=tuple(outcomes["verified"]),
        deferred_digests=tuple(outcomes["deferred"]),
        transient_outage=bool(outcomes["deferred"]),
    )
