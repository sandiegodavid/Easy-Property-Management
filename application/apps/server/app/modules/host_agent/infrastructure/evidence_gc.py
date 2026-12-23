"""Host-side epm-evidence-gc: commit-fenced 7-day-grace uncommitted orphan sweep.

Implements Decision 5 of STORAGE-001:
- Uses short-lived GC credentials (`ListObjectsV2`, `HeadObject`, `DeleteObject`, `DeleteObjects`)
  from `epm-r2-cred-issuer`.
- Coordinates with `epm-blob-proxy` via `blob-reservations.sqlite`:
  1. Acquires an exclusive deletion fence per `(deployment_id, operator_id, content_sha256)`.
  2. Under the fence, validates BOTH `recovery.sqlite.evidence_ref_publication_state` AND
     signed `control/evidence-refs.json` (signature, scope, generation equality,
     `reconciliation_required == 0`, age, and zero unfinalized pending/in-flight ops).
  3. Under the fence, resolves the explicit active business DB and every on-disk `prior-*` DB
     using the exact recovery layout rules (nested or flat `property-management.sqlite`), failing
     closed on any missing, unreadable, or incomplete DB, and verifies the digest is absent from
     live SQLite, signed `evidence-refs.json`, and every `prior-*` snapshot.
  4. Holds the exclusive deletion fence through `DeleteObject` completion, then releases it.
"""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from typing import Any, Protocol

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.modules.host_agent.infrastructure.blob_contracts import (
    GC_ACTIONS,
    BlobProxyDenied,
    R2ScopedCredentials,
    evidence_prefix,
    validate_canonical_uuid,
    validate_sha256_digest,
)
from app.modules.host_agent.infrastructure.blob_metrics import ReloadablePolicyLoader
from app.modules.host_agent.infrastructure.blob_reservations import (
    BlobReservationStore,
    LeaseTarget,
)
from app.modules.host_agent.infrastructure.r2_cred_issuer import UnixR2CredIssuerClient
from app.modules.workspace.infrastructure.r2_recovery import (
    EVIDENCE_REFS_FILENAME,
    EvidenceRefsVerificationError,
    InventoryScope,
    verify_signed_evidence_refs,
)

DEFAULT_GC_GRACE_SECONDS = 7 * 86400
DEFAULT_MAX_INVENTORY_AGE_SECONDS = 48 * 3600
DEFAULT_CRED_ISSUER_UID = 941
REQUIRED_EVIDENCE_TABLES = frozenset({"file_records", "file_content_locations"})


@dataclass(frozen=True)
class GcObjectEntry:
    """Metadata for an R2 object under an operator's evidence prefix."""

    key: str
    last_modified_epoch_ms: int
    size_bytes: int


class GcCredentialPort(Protocol):
    """Port for minting per-operator short-lived GC R2 credentials."""

    def mint_gc_credentials(self, operator_id: str) -> R2ScopedCredentials: ...


class GcStoragePort(Protocol):
    """Port for paginated listing and single-object deletion on epm-evidence."""

    def list_objects(self, creds: R2ScopedCredentials, prefix: str) -> list[GcObjectEntry]: ...

    def delete_object(self, creds: R2ScopedCredentials, key: str) -> None: ...


@dataclass(frozen=True)
class OperatorGcTarget:
    """Host paths and identity scope for one operator's GC sweep."""

    deployment_id: str
    operator_id: str
    workspace_id: str
    workspace_dir: Path
    control_dir: Path
    recovery_public_key: Ed25519PublicKey | None = None
    live_container_instance_ids: frozenset[str] | None = None


@dataclass(frozen=True)
class GcPolicyConfig:
    """Configurable GC grace period, inventory freshness, and fence identity."""

    grace_period_seconds: int = DEFAULT_GC_GRACE_SECONDS
    max_inventory_age_seconds: int = DEFAULT_MAX_INVENTORY_AGE_SECONDS
    fence_owner: str = "epm-evidence-gc"


@dataclass(frozen=True)
class GcSweepReport:
    """Outcome summary of one operator's fenced GC sweep."""

    operator_id: str
    scanned_objects: int
    deleted_digests: tuple[str, ...]
    skipped_grace: int
    skipped_fenced: int
    skipped_referenced: int
    aborted_reason: str | None
    alerts: tuple[str, ...]


class UnixGcCredentialAdapter:
    """Adapts UnixR2CredIssuerClient to GcCredentialPort."""

    def __init__(self, client: UnixR2CredIssuerClient):
        self._client = client

    def mint_gc_credentials(self, operator_id: str) -> R2ScopedCredentials:
        return self._client.get_gc_credentials(operator_id)


class S3GcStorageClient:
    """Boto3 S3/R2 client implementing paginated ListObjectsV2 and DeleteObject for GC."""

    def list_objects(self, creds: R2ScopedCredentials, prefix: str) -> list[GcObjectEntry]:
        if not prefix.startswith(creds.prefix):
            raise BlobProxyDenied("GC list prefix escapes scoped credentials.")
        client = _s3_client(creds)
        results: list[GcObjectEntry] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": creds.bucket, "Prefix": prefix}
            if token is not None:
                kwargs["ContinuationToken"] = token
            resp = client.list_objects_v2(**kwargs)
            for item in resp.get("Contents", ()):
                last_mod = item["LastModified"]
                ts_ms = int(last_mod.timestamp() * 1000)
                results.append(
                    GcObjectEntry(
                        key=str(item["Key"]),
                        last_modified_epoch_ms=ts_ms,
                        size_bytes=int(item.get("Size", 0)),
                    )
                )
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return results

    def delete_object(self, creds: R2ScopedCredentials, key: str) -> None:
        if not key.startswith(creds.prefix):
            raise BlobProxyDenied("GC delete key escapes scoped credentials.")
        client = _s3_client(creds)
        client.delete_object(Bucket=creds.bucket, Key=key)


def _s3_client(creds: R2ScopedCredentials):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=creds.endpoint_url,
        aws_access_key_id=creds.access_key_id,
        aws_secret_access_key=creds.secret_access_key,
        aws_session_token=creds.session_token,
        region_name="auto",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _resolve_contained_path(base_dir: Path, relative_ref: str) -> Path:
    """Resolve a relative reference strictly inside base_dir without symlink escape."""
    base_resolved = base_dir.resolve()
    rel = Path(relative_ref)
    if rel.is_absolute() or ".." in rel.parts:
        raise EvidenceRefsVerificationError(f"Unsafe relative path reference: {relative_ref}")
    candidate = base_resolved / rel
    current = base_resolved
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise EvidenceRefsVerificationError(f"Symlink component forbidden: {current}")
    resolved = candidate.resolve()
    if resolved != base_resolved and base_resolved not in resolved.parents:
        raise EvidenceRefsVerificationError(f"Path escapes base directory: {relative_ref}")
    return resolved


def _resolve_incarnation_db_path(incarnation_dir: Path) -> Path:
    """Match hosted_recovery._business_db_path: nested database/ or flat layout."""
    if not incarnation_dir.is_dir() or incarnation_dir.is_symlink():
        raise EvidenceRefsVerificationError(f"Incarnation directory missing: {incarnation_dir}")
    nested_dir = incarnation_dir / "database"
    if nested_dir.is_symlink():
        raise EvidenceRefsVerificationError(f"Incarnation database dir is symlink: {nested_dir}")
    nested = nested_dir / "property-management.sqlite"
    if nested.is_file() or nested_dir.is_dir():
        return nested
    return incarnation_dir / "property-management.sqlite"


@contextmanager
def _open_readonly_sqlite(db_path: Path):
    """Open SQLite read-only, handling WAL DBs on ReadOnlyPaths without mutating source."""
    resolved = db_path.resolve()
    uri = f"file:{resolved}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            conn.close()
            raise
        try:
            yield conn
        finally:
            conn.close()
        return
    except sqlite3.OperationalError:
        pass

    wal_path = Path(f"{resolved}-wal")
    if not wal_path.exists() or wal_path.stat().st_size == 0:
        with closing(sqlite3.connect(f"file:{resolved}?mode=ro&immutable=1", uri=True)) as conn:
            yield conn
        return

    with tempfile.TemporaryDirectory(prefix="epm-gc-ro-") as tmpdir:
        tmp_db = Path(tmpdir) / resolved.name
        shutil.copy2(resolved, tmp_db)
        shutil.copy2(wal_path, Path(f"{tmp_db}-wal"))
        with closing(sqlite3.connect(tmp_db, timeout=5.0)) as conn:
            conn.execute("PRAGMA query_only=ON")
            yield conn


def _read_required_sqlite_digests(db_path: Path, *, label: str) -> set[str]:
    """Read all referenced content_sha256 digests; fail closed if missing or incomplete."""
    if db_path.is_symlink() or not db_path.is_file():
        raise EvidenceRefsVerificationError(f"Required {label} business DB is missing: {db_path}")
    with _open_readonly_sqlite(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM main.sqlite_master "
                "WHERE type='table' AND name IN ('file_records', 'file_content_locations')"
            ).fetchall()
        }
        if tables != REQUIRED_EVIDENCE_TABLES:
            raise EvidenceRefsVerificationError(
                f"Required {label} business DB is missing evidence tables: {sorted(tables)}"
            )
        digests: set[str] = set()
        for (sha,) in conn.execute("SELECT DISTINCT content_sha256 FROM main.file_records"):
            if isinstance(sha, str) and sha:
                digests.add(sha)
        for (obj_key,) in conn.execute(
            "SELECT DISTINCT r2_object_key FROM main.file_content_locations "
            "WHERE r2_object_key IS NOT NULL"
        ):
            if isinstance(obj_key, str) and "/" in obj_key:
                digests.add(obj_key.rsplit("/", 1)[-1])
        return digests


def _collect_live_and_prior_digests(workspace_dir: Path, active_business_ref: str) -> set[str]:
    """Fail-closed digest collection across explicit active incarnation and every prior-* DB."""
    if not workspace_dir.is_dir() or workspace_dir.is_symlink():
        raise EvidenceRefsVerificationError("Workspace directory is missing or symlinked.")
    if active_business_ref in {"workspace", "."}:
        active_dir = workspace_dir.resolve()
    else:
        active_dir = _resolve_contained_path(workspace_dir, active_business_ref)
    active_db = _resolve_incarnation_db_path(active_dir)
    digests = _read_required_sqlite_digests(active_db, label="active")

    for entry in sorted(workspace_dir.iterdir()):
        if entry.name.startswith("prior-"):
            if entry.is_symlink() or not entry.is_dir():
                raise EvidenceRefsVerificationError(
                    f"Prior incarnation entry is invalid or symlinked: {entry.name}"
                )
            prior_db = _resolve_incarnation_db_path(entry)
            digests.update(_read_required_sqlite_digests(prior_db, label=entry.name))
    return digests


def _extract_inventory_digests(payload: dict[str, Any]) -> set[str]:
    """Union all digests pinned across every bucket of a verified evidence-refs.json."""
    digests: set[str] = set()
    for bucket_name in (
        "retained_point_refs",
        "pending_capture_refs",
        "in_flight_restore_refs",
        "prior_incarnation_refs",
    ):
        bucket = payload.get(bucket_name)
        if isinstance(bucket, dict):
            for refs in bucket.values():
                if isinstance(refs, list):
                    digests.update(str(d) for d in refs)
    return digests


def _validate_publication_row(pub, meta, target: OperatorGcTarget) -> tuple[int, str]:
    if pub is None:
        raise EvidenceRefsVerificationError("evidence_ref_publication_state row is missing.")
    if meta is None or not str(meta["active_business_ref"] or "").strip():
        raise EvidenceRefsVerificationError("recovery_meta.active_business_ref is missing.")
    if (
        str(pub["deployment_id"]) != target.deployment_id
        or str(pub["operator_id"]) != target.operator_id
        or str(pub["workspace_id"]) != target.workspace_id
    ):
        raise EvidenceRefsVerificationError("recovery.sqlite publication scope mismatch.")
    if int(pub["reconciliation_required"]) != 0:
        raise EvidenceRefsVerificationError("GC blocked: reconciliation_required == 1.")
    committed_gen = int(pub["committed_generation"])
    if committed_gen != int(pub["published_generation"]):
        raise EvidenceRefsVerificationError(
            "GC blocked: published_generation trails committed_generation."
        )
    return committed_gen, str(meta["active_business_ref"]).strip()


def _validate_authoritative_inventory(
    target: OperatorGcTarget,
    *,
    now_ms: int,
    max_inventory_age_seconds: int,
) -> tuple[set[str], str]:
    """Validate recovery.sqlite publication state + signed evidence-refs.json fail-closed."""
    recovery_db = target.control_dir / "recovery.sqlite"
    refs_path = target.control_dir / EVIDENCE_REFS_FILENAME
    if not recovery_db.is_file() or not refs_path.is_file():
        raise EvidenceRefsVerificationError("Missing recovery.sqlite or evidence-refs.json.")

    with _open_readonly_sqlite(recovery_db) as conn:
        conn.row_factory = sqlite3.Row
        pub = conn.execute(
            "SELECT deployment_id, operator_id, workspace_id, committed_generation, "
            "published_generation, reconciliation_required "
            "FROM evidence_ref_publication_state WHERE id = 1"
        ).fetchone()
        meta = conn.execute("SELECT active_business_ref FROM recovery_meta WHERE id = 1").fetchone()
    committed_gen, active_ref = _validate_publication_row(pub, meta, target)

    if target.recovery_public_key is None:
        raise EvidenceRefsVerificationError("Missing recovery public key for direct GC check.")
    scope = InventoryScope(target.deployment_id, target.operator_id, target.workspace_id)
    payload = verify_signed_evidence_refs(refs_path, target.recovery_public_key, scope)
    if int(payload.get("inventory_generation", -1)) != committed_gen:
        raise EvidenceRefsVerificationError(
            "GC blocked: evidence-refs.json inventory_generation != committed_generation."
        )
    published_at = int(payload.get("published_at", 0))
    max_age_ms = max(1, int(max_inventory_age_seconds)) * 1000
    if published_at <= 0 or (now_ms - published_at) > max_age_ms:
        raise EvidenceRefsVerificationError("GC blocked: evidence-refs.json exceeds max age.")
    if payload.get("pending_capture_refs") or payload.get("in_flight_restore_refs"):
        raise EvidenceRefsVerificationError(
            "GC blocked: unfinalized pending_capture or in_flight_restore entries present."
        )
    return _extract_inventory_digests(payload), active_ref


def _extract_candidate_digest(key: str, prefix: str) -> str | None:
    if not key.startswith(prefix):
        return None
    suffix = key[len(prefix) :]
    try:
        return validate_sha256_digest(suffix)
    except BlobProxyDenied:
        return None


class EvidenceGcRunner:
    """Host-only fenced orphan garbage collector for epm-evidence."""

    def __init__(
        self,
        *,
        reservations: BlobReservationStore,
        cred_port: GcCredentialPort,
        storage: GcStoragePort,
        policy: GcPolicyConfig | None = None,
        inventory_reader: Any = None,
    ):
        self._reservations = reservations
        self._cred_port = cred_port
        self._storage = storage
        self._policy = policy or GcPolicyConfig()
        self._inventory_reader = inventory_reader

    def _clear_dead_committing_leases(self, target: OperatorGcTarget, lease_target: LeaseTarget):
        if target.live_container_instance_ids is None:
            return
        leases = self._reservations.list_leases(lease_target)
        dead_ids = {
            lease.owner_container_instance_id
            for lease in leases
            if lease.state == "committing"
            and lease.owner_container_instance_id not in target.live_container_instance_ids
        }
        if dead_ids:
            self._reservations.clear_crashed_committing_leases(
                deployment_id=target.deployment_id,
                operator_id=target.operator_id,
                dead_container_instance_ids=dead_ids,
            )

    def _evaluate_candidate(
        self,
        target: OperatorGcTarget,
        creds: R2ScopedCredentials,
        obj: GcObjectEntry,
        digest: str,
        now_ms: int,
    ) -> str:
        """Process one grace-eligible candidate under an exclusive deletion fence."""
        lease_target = LeaseTarget(target.deployment_id, target.operator_id, digest)
        self._clear_dead_committing_leases(target, lease_target)
        acquired = self._reservations.acquire_gc_fence(
            lease_target, fence_owner=self._policy.fence_owner, now_ms=now_ms
        )
        if not acquired:
            return "fenced"
        try:
            if self._inventory_reader is not None:
                referenced = self._inventory_reader.read_fenced_inventory(
                    target,
                    now_ms=now_ms,
                    max_inventory_age_seconds=self._policy.max_inventory_age_seconds,
                )
                if digest in referenced:
                    return "referenced"
            else:
                inv_digests, active_ref = _validate_authoritative_inventory(
                    target,
                    now_ms=now_ms,
                    max_inventory_age_seconds=self._policy.max_inventory_age_seconds,
                )
                disk_digests = _collect_live_and_prior_digests(target.workspace_dir, active_ref)
                if digest in inv_digests or digest in disk_digests:
                    return "referenced"
            self._storage.delete_object(creds, obj.key)
            return "deleted"
        finally:
            self._reservations.release_gc_fence(lease_target, fence_owner=self._policy.fence_owner)

    def sweep_operator(
        self,
        target: OperatorGcTarget,
        *,
        now_ms: int | None = None,
    ) -> GcSweepReport:
        """Sweep one operator's prefix fail-closed under per-digest deletion fences."""
        dep = validate_canonical_uuid(target.deployment_id, label="deployment_id")
        op = validate_canonical_uuid(target.operator_id, label="operator_id")
        validate_canonical_uuid(target.workspace_id, label="workspace_id")
        ts = int(time.time() * 1000) if now_ms is None else int(now_ms)

        prefix = evidence_prefix(dep, op)
        creds = self._cred_port.mint_gc_credentials(op)
        if creds.prefix != prefix or not set(creds.actions).issubset(set(GC_ACTIONS)):
            raise BlobProxyDenied("GC credentials do not match operator evidence prefix/actions.")

        objects = self._storage.list_objects(creds, prefix)
        grace_ms = max(0, int(self._policy.grace_period_seconds)) * 1000
        deleted: list[str] = []
        skipped_grace = 0
        skipped_fenced = 0
        skipped_referenced = 0

        for obj in objects:
            digest = _extract_candidate_digest(obj.key, prefix)
            if digest is None:
                continue
            if (ts - obj.last_modified_epoch_ms) < grace_ms:
                skipped_grace += 1
                continue
            try:
                outcome = self._evaluate_candidate(target, creds, obj, digest, ts)
            except (EvidenceRefsVerificationError, sqlite3.Error, OSError) as error:
                reason = f"gc_inventory_blocked:{error}"
                return GcSweepReport(
                    operator_id=op,
                    scanned_objects=len(objects),
                    deleted_digests=tuple(deleted),
                    skipped_grace=skipped_grace,
                    skipped_fenced=skipped_fenced,
                    skipped_referenced=skipped_referenced,
                    aborted_reason=reason,
                    alerts=(reason,),
                )
            if outcome == "deleted":
                deleted.append(digest)
            elif outcome == "fenced":
                skipped_fenced += 1
            elif outcome == "referenced":
                skipped_referenced += 1

        return GcSweepReport(
            operator_id=op,
            scanned_objects=len(objects),
            deleted_digests=tuple(deleted),
            skipped_grace=skipped_grace,
            skipped_fenced=skipped_fenced,
            skipped_referenced=skipped_referenced,
            aborted_reason=None,
            alerts=(),
        )


def _load_ed25519_public_key(path: Path) -> Ed25519PublicKey:
    raw = path.read_bytes()
    if raw.startswith(b"-----BEGIN"):
        loaded = serialization.load_pem_public_key(raw)
        if not isinstance(loaded, Ed25519PublicKey):
            raise EvidenceRefsVerificationError("Recovery public key must be Ed25519.")
        return loaded
    return Ed25519PublicKey.from_public_bytes(raw)


def _resolve_binding_ref(data_root: Path, ref: str, *, expected_tree: str) -> Path:
    """Resolve a host-inventory resource_bindings ref (`<tree>:<id>`) inside data_root."""
    parts = ref.split(":", 1)
    if len(parts) != 2 or parts[0] != expected_tree or not parts[1] or "/" in parts[1]:
        raise EvidenceRefsVerificationError(f"Invalid resource binding ref: {ref}")
    return _resolve_contained_path(data_root, f"{parts[0]}/{parts[1]}")


def discover_gc_targets_from_inventory(
    inventory_db: Path,
    *,
    data_root: Path,
    recovery_public_key: Ed25519PublicKey | None = None,
) -> list[OperatorGcTarget]:
    """Discover active operator GC targets from the migrated host-inventory database."""
    if not inventory_db.is_file():
        raise EvidenceRefsVerificationError("Host inventory database is missing.")
    with _open_readonly_sqlite(inventory_db) as conn:
        conn.row_factory = sqlite3.Row
        host_row = conn.execute("SELECT deployment_id FROM host_identity WHERE id = 1").fetchone()
        if host_row is None:
            raise EvidenceRefsVerificationError("host_identity row is missing in inventory.")
        dep_id = validate_canonical_uuid(str(host_row["deployment_id"]), label="deployment_id")
        rows = conn.execute(
            "SELECT p.operator_id, p.workspace_id, b.workspace_relative_ref, b.access_relative_ref "
            "FROM operator_principals p "
            "JOIN resource_bindings b "
            "  ON b.operator_id = p.operator_id AND b.workspace_id = p.workspace_id "
            "WHERE p.retired_at IS NULL AND b.role = 'active' AND b.state != 'retired' "
            "ORDER BY p.operator_id"
        ).fetchall()
    targets: list[OperatorGcTarget] = []
    for row in rows:
        ws_dir = _resolve_binding_ref(
            data_root, str(row["workspace_relative_ref"]), expected_tree="workspace"
        )
        ctrl_dir = _resolve_binding_ref(
            data_root, str(row["access_relative_ref"]), expected_tree="control"
        )
        targets.append(
            OperatorGcTarget(
                deployment_id=dep_id,
                operator_id=str(row["operator_id"]),
                workspace_id=str(row["workspace_id"]),
                workspace_dir=ws_dir,
                control_dir=ctrl_dir,
                recovery_public_key=recovery_public_key,
            )
        )
    return targets


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Host-side epm-evidence-gc fenced 7-day-grace orphan garbage collector."
    )
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--cred-issuer-socket", type=Path, required=True)
    parser.add_argument("--cred-issuer-uid", type=int, default=DEFAULT_CRED_ISSUER_UID)
    parser.add_argument("--inventory-reader-socket", type=Path, default=None)
    parser.add_argument("--inventory-reader-uid", type=int, default=944)
    parser.add_argument("--reservations-db", type=Path, required=True)
    parser.add_argument("--policy-file", type=Path, default=None)
    parser.add_argument("--data-root", type=Path, default=Path("/srv/epm/data"))
    parser.add_argument("--recovery-public-key", type=Path, default=None)
    parser.add_argument("--now-ms", type=int, default=None)
    return parser


def _resolve_gc_policy_path(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    cred_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if cred_dir:
        candidate = Path(cred_dir) / "blob-proxy-policy.json"
        if candidate.is_file():
            return candidate
    return None


def _resolve_gc_inventory_reader(args, explicit: Any) -> Any:
    if explicit is not None or args.inventory_reader_socket is None:
        return explicit
    if args.inventory_reader_uid <= 0:
        raise BlobProxyDenied("A non-root --inventory-reader-uid is required for epm-evidence-gc.")
    from app.modules.host_agent.infrastructure.evidence_gc_reader import (
        UnixGcInventoryReaderClient,
    )

    return UnixGcInventoryReaderClient(
        args.inventory_reader_socket,
        expected_reader_uid=args.inventory_reader_uid,
    )


def run_gc_cli(
    argv: list[str] | None = None,
    *,
    cred_port: GcCredentialPort | None = None,
    storage: GcStoragePort | None = None,
    inventory_reader: Any = None,
) -> int:
    """Execute one fenced GC sweep across all active operators in host-inventory."""
    args = build_cli_parser().parse_args(argv)
    if cred_port is None and args.cred_issuer_uid <= 0:
        raise BlobProxyDenied("A non-root --cred-issuer-uid is required for epm-evidence-gc.")
    resolved_reader = _resolve_gc_inventory_reader(args, inventory_reader)
    if resolved_reader is None and args.recovery_public_key is None:
        raise BlobProxyDenied(
            "--recovery-public-key is required when --inventory-reader-socket is not configured."
        )
    pub_key = (
        _load_ed25519_public_key(args.recovery_public_key)
        if args.recovery_public_key is not None
        else None
    )
    loaded_policy = ReloadablePolicyLoader(_resolve_gc_policy_path(args.policy_file)).get()
    gc_policy = GcPolicyConfig(grace_period_seconds=loaded_policy.orphan_grace_days * 86400)
    resolved_cred_port = cred_port or UnixGcCredentialAdapter(
        UnixR2CredIssuerClient(
            args.cred_issuer_socket,
            expected_issuer_uid=args.cred_issuer_uid,
        )
    )
    runner = EvidenceGcRunner(
        reservations=BlobReservationStore(args.reservations_db),
        cred_port=resolved_cred_port,
        storage=storage or S3GcStorageClient(),
        policy=gc_policy,
        inventory_reader=resolved_reader,
    )
    targets = discover_gc_targets_from_inventory(
        args.inventory,
        data_root=args.data_root,
        recovery_public_key=pub_key,
    )
    reports: list[dict[str, object]] = []
    blocked = False
    for target in targets:
        report = runner.sweep_operator(target, now_ms=args.now_ms)
        if report.aborted_reason is not None:
            blocked = True
        reports.append(
            {
                "operator_id": report.operator_id,
                "scanned_objects": report.scanned_objects,
                "deleted_count": len(report.deleted_digests),
                "skipped_grace": report.skipped_grace,
                "skipped_fenced": report.skipped_fenced,
                "skipped_referenced": report.skipped_referenced,
                "aborted_reason": report.aborted_reason,
                "alerts": list(report.alerts),
            }
        )
    print(json.dumps({"swept_operators": len(reports), "blocked": blocked, "reports": reports}))
    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(run_gc_cli())
