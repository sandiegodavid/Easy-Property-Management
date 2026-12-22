"""Host-side epm-evidence-gc: commit-fenced 7-day-grace uncommitted orphan sweep.

Implements Decision 5 of STORAGE-001:
- Uses short-lived GC credentials (`ListObjectsV2`, `HeadObject`, `DeleteObject`, `DeleteObjects`)
  from `epm-r2-cred-issuer`.
- Coordinates with `epm-blob-proxy` via `blob-reservations.sqlite`:
  1. Acquires an exclusive deletion fence per `(deployment_id, operator_id, content_sha256)`.
  2. Under the fence, validates BOTH `recovery.sqlite.evidence_ref_publication_state` AND
     signed `control/evidence-refs.json` (signature, scope, generation equality,
     `reconciliation_required == 0`, age, and zero unfinalized pending/in-flight ops).
  3. Under the fence, verifies the digest is absent from live SQLite, signed `evidence-refs.json`,
     and every on-disk `prior-*` SQLite snapshot.
  4. Holds the exclusive deletion fence through `DeleteObject` completion, then releases it.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import time
from typing import Any, Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.modules.host_agent.infrastructure.blob_contracts import (
    GC_ACTIONS,
    BlobProxyDenied,
    R2ScopedCredentials,
    evidence_prefix,
    validate_canonical_uuid,
    validate_sha256_digest,
)
from app.modules.host_agent.infrastructure.blob_reservations import (
    BlobReservationStore,
    LeaseTarget,
)
from app.modules.workspace.infrastructure.r2_recovery import (
    EVIDENCE_REFS_FILENAME,
    EvidenceRefsVerificationError,
    InventoryScope,
    verify_signed_evidence_refs,
)

DEFAULT_GC_GRACE_SECONDS = 7 * 86400
DEFAULT_MAX_INVENTORY_AGE_SECONDS = 48 * 3600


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
    recovery_public_key: Ed25519PublicKey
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


def _read_sqlite_digests(db_path: Path) -> set[str]:
    """Read all referenced content_sha256 digests from a business SQLite DB read-only."""
    if not db_path.is_file():
        return set()
    uri = f"file:{db_path.resolve()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM main.sqlite_master "
                "WHERE type='table' AND name IN ('file_records', 'file_content_locations')"
            ).fetchall()
        }
        digests: set[str] = set()
        if "file_records" in tables:
            for (sha,) in conn.execute("SELECT DISTINCT content_sha256 FROM main.file_records"):
                if isinstance(sha, str) and sha:
                    digests.add(sha)
        if "file_content_locations" in tables:
            for (obj_key,) in conn.execute(
                "SELECT DISTINCT r2_object_key FROM main.file_content_locations "
                "WHERE r2_object_key IS NOT NULL"
            ):
                if isinstance(obj_key, str) and "/" in obj_key:
                    digests.add(obj_key.rsplit("/", 1)[-1])
        return digests


def _collect_live_and_prior_digests(workspace_dir: Path, active_business_ref: str) -> set[str]:
    """Collect digests from active live DB plus every on-disk prior-* incarnation DB."""
    digests: set[str] = set()
    candidates = [
        workspace_dir / "database" / "property-management.sqlite",
        workspace_dir / active_business_ref / "database" / "property-management.sqlite",
        workspace_dir / "live" / "database" / "property-management.sqlite",
    ]
    seen_paths: set[Path] = set()
    for path in candidates:
        resolved = path.resolve() if path.exists() else path
        if resolved in seen_paths or not path.is_file():
            continue
        seen_paths.add(resolved)
        digests.update(_read_sqlite_digests(path))
    if workspace_dir.is_dir():
        for entry in sorted(workspace_dir.iterdir()):
            if entry.is_dir() and entry.name.startswith("prior-"):
                prior_db = entry / "database" / "property-management.sqlite"
                if prior_db.is_file():
                    digests.update(_read_sqlite_digests(prior_db))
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

    uri = f"file:{recovery_db.resolve()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        conn.row_factory = sqlite3.Row
        pub = conn.execute(
            "SELECT deployment_id, operator_id, workspace_id, committed_generation, "
            "published_generation, reconciliation_required "
            "FROM evidence_ref_publication_state WHERE id = 1"
        ).fetchone()
        meta = conn.execute("SELECT active_business_ref FROM recovery_meta WHERE id = 1").fetchone()
    if pub is None:
        raise EvidenceRefsVerificationError("evidence_ref_publication_state row is missing.")
    if (
        str(pub["deployment_id"]) != target.deployment_id
        or str(pub["operator_id"]) != target.operator_id
        or str(pub["workspace_id"]) != target.workspace_id
    ):
        raise EvidenceRefsVerificationError("recovery.sqlite publication scope mismatch.")
    if int(pub["reconciliation_required"]) != 0:
        raise EvidenceRefsVerificationError("GC blocked: reconciliation_required == 1.")
    committed_gen = int(pub["committed_generation"])
    published_gen = int(pub["published_generation"])
    if committed_gen != published_gen:
        raise EvidenceRefsVerificationError(
            "GC blocked: published_generation trails committed_generation."
        )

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
    active_ref = str(meta["active_business_ref"]) if meta is not None else "live"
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
    ):
        self._reservations = reservations
        self._cred_port = cred_port
        self._storage = storage
        self._policy = policy or GcPolicyConfig()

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
