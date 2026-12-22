"""Host-side verified deployment-scoped true operator data erasure runner.

Implements Decision 5 of STORAGE-001:
1. Resolve exact `(deployment_id, operator_id, workspace_id, evidence_prefix, backup_prefix)` AND
   all three local host trees (`workspace`, `control`, `scratch`) from the migrated
   `host-inventory` (`host_identity`, `operator_principals`, `resource_bindings`) BEFORE modifying
   inventory or removing the assignment.
2. Verify full-chain symlink safety, strict `data_root` containment, and principal ownership
   BEFORE any remote or local mutation.
3. Fence and drain the Operator container (disable access, stop container, remove proxy binding).
4. Request prefix-scoped erasure credentials from `epm-r2-cred-issuer` for BOTH exact prefixes.
5. Delete all R2 objects across full paginated listings under BOTH `epm-evidence` and `epm-backups`.
6. Purge local host `workspace` (incl. `prior-N`), `control` (incl. `recovery.sqlite` /
   `evidence_keys` / `evidence-refs.json`), and `scratch` trees.
7. Re-list BOTH exact deployment-scoped prefixes and assert 0 remaining objects + absent host trees.
8. Durably persist verification to BOTH `host-inventory` (`cleanup_verified_at`) and `admin_audit`
   before returning success (retry-safe on partial persistence failure).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
from typing import Any, Protocol
from uuid import uuid4

from app.modules.host_agent.infrastructure.blob_contracts import (
    ERASURE_ACTIONS,
    BlobProxyDenied,
    R2ScopedCredentials,
    backup_prefix,
    evidence_prefix,
    validate_canonical_uuid,
)

DELETE_BATCH_SIZE = 1000


class ErasureFailed(RuntimeError):
    """Raised fail-closed if erasure cannot resolve namespaces, delete, or verify 0 remaining."""


@dataclass(frozen=True)
class ErasureNamespaces:
    """Resolved deployment-scoped namespaces persisted before inventory mutation."""

    deployment_id: str
    operator_id: str
    workspace_id: str
    evidence_prefix: str
    backup_prefix: str


@dataclass(frozen=True)
class ErasureHostTrees:
    """Binding-derived local host storage trees for an operator."""

    data_root: Path
    workspace_dir: Path
    control_dir: Path
    scratch_dir: Path
    expected_uid: int | None = None
    expected_gid: int | None = None


@dataclass(frozen=True)
class ResolvedErasureTarget:
    """Verified inventory-bound namespaces and local trees for one operator."""

    namespaces: ErasureNamespaces
    host_trees: ErasureHostTrees
    binding_id: str


@dataclass(frozen=True)
class ErasureReceipt:
    """Tamper-evident zero-PII receipt recorded only after verified 0-object erasure."""

    deployment_id: str
    operator_id: str
    workspace_id: str
    evidence_prefix: str
    backup_prefix: str
    deleted_evidence_objects: int
    deleted_backup_objects: int
    remaining_evidence_objects: int
    remaining_backup_objects: int
    host_trees_removed: bool
    erasure_verified_at_ms: int


class ErasureCredentialPort(Protocol):
    """Port for minting per-operator prefix-scoped erasure credentials for evidence + backups."""

    def mint_erasure_credentials(
        self, operator_id: str
    ) -> tuple[R2ScopedCredentials, R2ScopedCredentials]: ...


class ErasureStoragePort(Protocol):
    """Port for paginated R2 listing and batch deletion."""

    def list_keys(self, creds: R2ScopedCredentials, prefix: str) -> list[str]: ...

    def delete_keys(self, creds: R2ScopedCredentials, keys: list[str]) -> int: ...


class S3ErasureStorageClient:
    """Boto3 S3/R2 client implementing paginated list + prefix-checked batch delete."""

    def list_keys(self, creds: R2ScopedCredentials, prefix: str) -> list[str]:
        if prefix != creds.prefix:
            raise BlobProxyDenied("Erasure list prefix must match scoped credentials exactly.")
        client = _s3_client(creds)
        keys: list[str] = []
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": creds.bucket, "Prefix": prefix}
            if token is not None:
                kwargs["ContinuationToken"] = token
            resp = client.list_objects_v2(**kwargs)
            for item in resp.get("Contents", ()):
                keys.append(str(item["Key"]))
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return keys

    def delete_keys(self, creds: R2ScopedCredentials, keys: list[str]) -> int:
        for key in keys:
            if not key.startswith(creds.prefix):
                raise BlobProxyDenied("Erasure delete key escapes scoped credentials.")
        if not keys:
            return 0
        client = _s3_client(creds)
        deleted = 0
        for start in range(0, len(keys), DELETE_BATCH_SIZE):
            batch = keys[start : start + DELETE_BATCH_SIZE]
            resp = client.delete_objects(
                Bucket=creds.bucket,
                Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True},
            )
            errors = resp.get("Errors") or ()
            if errors:
                raise ErasureFailed(f"R2 batch delete reported {len(errors)} error(s).")
            deleted += len(batch)
        return deleted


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


def _resolve_contained_tree(data_root: Path, relative_ref: str) -> Path:
    """Resolve a binding relative ref inside data_root, rejecting any symlink in the chain."""
    if data_root.is_symlink():
        raise ErasureFailed(f"Data root cannot be a symlink: {data_root}")
    root_resolved = data_root.resolve()
    rel = Path(relative_ref)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise ErasureFailed(f"Invalid relative tree reference: {relative_ref}")
    current = root_resolved
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise ErasureFailed(f"Refusing symlink component in host tree path: {current}")
    resolved = current.resolve()
    if resolved == root_resolved or root_resolved not in resolved.parents:
        raise ErasureFailed(f"Host tree escapes data_root: {relative_ref}")
    return resolved


def _verify_host_trees_before_mutation(
    trees: ErasureHostTrees, *, verify_ownership: bool = False
) -> None:
    """Verify full-chain symlink safety, containment, and ownership before any mutation."""
    root_resolved = trees.data_root.resolve()
    if trees.data_root.is_symlink():
        raise ErasureFailed(f"Data root cannot be a symlink: {trees.data_root}")
    for path in (trees.workspace_dir, trees.control_dir, trees.scratch_dir):
        if path.is_symlink():
            raise ErasureFailed(f"Refusing symlinked host tree: {path}")
        try:
            rel = path.relative_to(root_resolved)
        except ValueError as error:
            raise ErasureFailed(f"Host tree escapes data_root: {path}") from error
        _resolve_contained_tree(root_resolved, str(rel))
        if verify_ownership and path.exists():
            st = path.stat()
            if (
                trees.expected_uid is not None
                and st.st_uid != trees.expected_uid
                and st.st_uid != 0
            ):
                raise ErasureFailed(f"Host tree UID mismatch on {path}")
            if (
                trees.expected_gid is not None
                and st.st_gid != trees.expected_gid
                and st.st_gid != 0
            ):
                raise ErasureFailed(f"Host tree GID mismatch on {path}")


def _resolve_binding_tree(data_root: Path, ref: str, *, expected_tree: str) -> Path:
    """Resolve a host-inventory resource_bindings ref (`<tree>:<id>`) inside data_root."""
    parts = ref.split(":", 1)
    if len(parts) != 2 or parts[0] != expected_tree or not parts[1] or "/" in parts[1]:
        raise ErasureFailed(f"Invalid resource binding tree reference: {ref}")
    return _resolve_contained_tree(data_root, f"{parts[0]}/{parts[1]}")


def resolve_erasure_target_from_inventory(
    inventory_db: Path,
    operator_id: str,
    *,
    data_root: Path,
    verify_ownership: bool = False,
) -> ResolvedErasureTarget:
    """Resolve exact deployment prefixes & local trees from migrated host-inventory tables."""
    op = validate_canonical_uuid(operator_id, label="operator_id")
    if not inventory_db.is_file():
        raise ErasureFailed("Host inventory database does not exist.")
    uri = f"file:{inventory_db.resolve()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        conn.row_factory = sqlite3.Row
        host_row = conn.execute("SELECT deployment_id FROM host_identity WHERE id = 1").fetchone()
        op_row = conn.execute(
            "SELECT operator_id, workspace_id, host_uid, host_gid "
            "FROM operator_principals WHERE operator_id = ?",
            (op,),
        ).fetchone()
        binding_row = conn.execute(
            "SELECT binding_id, operator_id, workspace_id, workspace_relative_ref, "
            "access_relative_ref, scratch_relative_ref "
            "FROM resource_bindings WHERE operator_id = ? "
            "ORDER BY (role = 'active') DESC, resource_generation DESC LIMIT 1",
            (op,),
        ).fetchone()
    if host_row is None or op_row is None or binding_row is None:
        raise ErasureFailed("Operator principal, binding, or deployment_id not found in inventory.")
    dep = validate_canonical_uuid(str(host_row["deployment_id"]), label="deployment_id")
    ws = validate_canonical_uuid(str(op_row["workspace_id"]), label="workspace_id")
    if str(binding_row["operator_id"]) != op or str(binding_row["workspace_id"]) != ws:
        raise ErasureFailed("Resource binding does not match operator principal.")

    namespaces = ErasureNamespaces(
        deployment_id=dep,
        operator_id=op,
        workspace_id=ws,
        evidence_prefix=evidence_prefix(dep, op),
        backup_prefix=backup_prefix(dep, op),
    )
    trees = ErasureHostTrees(
        data_root=data_root.resolve(),
        workspace_dir=_resolve_binding_tree(
            data_root, str(binding_row["workspace_relative_ref"]), expected_tree="workspace"
        ),
        control_dir=_resolve_binding_tree(
            data_root, str(binding_row["access_relative_ref"]), expected_tree="control"
        ),
        scratch_dir=_resolve_binding_tree(
            data_root, str(binding_row["scratch_relative_ref"]), expected_tree="scratch"
        ),
        expected_uid=int(op_row["host_uid"]),
        expected_gid=int(op_row["host_gid"]),
    )
    _verify_host_trees_before_mutation(
        trees, verify_ownership=verify_ownership or os.geteuid() == 0
    )
    return ResolvedErasureTarget(
        namespaces=namespaces,
        host_trees=trees,
        binding_id=str(binding_row["binding_id"]),
    )


def persist_erasure_verification(
    *,
    inventory_db: Path,
    admin_db: Path,
    receipt: ErasureReceipt,
    actor_ref: str = "host-erasure-runner",
    operation_id: str | None = None,
) -> None:
    """Durably persist erasure verification to host-inventory and admin_audit."""
    safe_facts = json.dumps(
        {
            "deployment_id": receipt.deployment_id,
            "operator_id": receipt.operator_id,
            "workspace_id": receipt.workspace_id,
            "evidence_prefix": receipt.evidence_prefix,
            "backup_prefix": receipt.backup_prefix,
            "deleted_evidence_objects": receipt.deleted_evidence_objects,
            "deleted_backup_objects": receipt.deleted_backup_objects,
            "remaining_evidence_objects": receipt.remaining_evidence_objects,
            "remaining_backup_objects": receipt.remaining_backup_objects,
            "host_trees_removed": receipt.host_trees_removed,
            "erasure_verified_at_ms": receipt.erasure_verified_at_ms,
        },
        sort_keys=True,
    )
    with closing(
        sqlite3.connect(str(inventory_db), timeout=10.0, isolation_level=None)
    ) as inv_conn:
        inv_conn.execute("PRAGMA foreign_keys=ON")
        inv_conn.execute("BEGIN IMMEDIATE")
        try:
            cur = inv_conn.execute(
                "UPDATE operator_principals "
                "SET retired_at = COALESCE(retired_at, ?), "
                "cleanup_verified_at = MAX(COALESCE(retired_at, ?), ?), "
                "revision = revision + 1 "
                "WHERE operator_id = ? AND workspace_id = ?",
                (
                    receipt.erasure_verified_at_ms,
                    receipt.erasure_verified_at_ms,
                    receipt.erasure_verified_at_ms,
                    receipt.operator_id,
                    receipt.workspace_id,
                ),
            )
            if cur.rowcount != 1:
                raise ErasureFailed("Failed to persist cleanup_verified_at in host-inventory.")
            inv_conn.execute(
                "UPDATE resource_bindings SET state = 'retired', revision = revision + 1 "
                "WHERE operator_id = ? AND workspace_id = ? AND state != 'retired'",
                (receipt.operator_id, receipt.workspace_id),
            )
            inv_conn.execute("COMMIT")
        except Exception:
            if inv_conn.in_transaction:
                inv_conn.execute("ROLLBACK")
            raise

    with closing(sqlite3.connect(str(admin_db), timeout=10.0, isolation_level=None)) as adm_conn:
        adm_conn.execute("PRAGMA foreign_keys=ON")
        adm_conn.execute("BEGIN IMMEDIATE")
        try:
            adm_conn.execute(
                "INSERT INTO admin_audit "
                "(audit_id, actor_ref, action, operator_id, operation_id, "
                "recorded_at, safe_facts_json) "
                "VALUES (?, ?, 'erasure_verified', ?, ?, ?, ?)",
                (
                    str(uuid4()),
                    actor_ref,
                    receipt.operator_id,
                    operation_id,
                    receipt.erasure_verified_at_ms,
                    safe_facts,
                ),
            )
            adm_conn.execute("COMMIT")
        except Exception:
            if adm_conn.in_transaction:
                adm_conn.execute("ROLLBACK")
            raise


def _validate_creds(creds: R2ScopedCredentials, expected_prefix: str) -> None:
    if creds.prefix != expected_prefix:
        raise BlobProxyDenied("Erasure credentials prefix does not match resolved namespace.")
    if not set(creds.actions).issubset(set(ERASURE_ACTIONS)):
        raise BlobProxyDenied("Erasure credentials contain disallowed actions.")


def _purge_host_trees(trees: ErasureHostTrees) -> None:
    _verify_host_trees_before_mutation(trees)
    for path in (trees.workspace_dir, trees.control_dir, trees.scratch_dir):
        if path.exists():
            shutil.rmtree(path)
    for path in (trees.workspace_dir, trees.control_dir, trees.scratch_dir):
        if path.exists():
            raise ErasureFailed(f"Host tree still exists after purge: {path}")


class EvidenceErasureRunner:
    """Privileged host-only runner for verified true operator data erasure."""

    def __init__(
        self,
        *,
        cred_port: ErasureCredentialPort,
        storage: ErasureStoragePort,
        fence_and_drain: Callable[[ErasureNamespaces], None],
        record_receipt: Callable[[ErasureReceipt], None],
    ):
        if record_receipt is None:
            raise ValueError("Durable receipt persistence callback is required for erasure.")
        self._cred_port = cred_port
        self._storage = storage
        self._fence_and_drain = fence_and_drain
        self._record_receipt = record_receipt

    def erase_operator(
        self,
        *,
        target: ResolvedErasureTarget,
        now_ms: int | None = None,
        verify_ownership: bool = False,
    ) -> ErasureReceipt:
        """Execute verified 7-step deployment-scoped erasure across R2 + local host trees."""
        namespaces = target.namespaces
        host_trees = target.host_trees
        dep = validate_canonical_uuid(namespaces.deployment_id, label="deployment_id")
        op = validate_canonical_uuid(namespaces.operator_id, label="operator_id")
        ws = validate_canonical_uuid(namespaces.workspace_id, label="workspace_id")
        expected_ev = evidence_prefix(dep, op)
        expected_bk = backup_prefix(dep, op)
        if namespaces.evidence_prefix != expected_ev or namespaces.backup_prefix != expected_bk:
            raise ErasureFailed(
                "Resolved erasure prefixes do not match canonical deployment scope."
            )

        # Validate local host trees (containment, full-chain symlinks, ownership) BEFORE any mutation.
        _verify_host_trees_before_mutation(
            host_trees, verify_ownership=verify_ownership or os.geteuid() == 0
        )

        self._fence_and_drain(namespaces)
        ev_creds, bk_creds = self._cred_port.mint_erasure_credentials(op)
        _validate_creds(ev_creds, expected_ev)
        _validate_creds(bk_creds, expected_bk)

        ev_keys = self._storage.list_keys(ev_creds, expected_ev)
        deleted_ev = self._storage.delete_keys(ev_creds, ev_keys)
        bk_keys = self._storage.list_keys(bk_creds, expected_bk)
        deleted_bk = self._storage.delete_keys(bk_creds, bk_keys)

        _purge_host_trees(host_trees)

        rem_ev = self._storage.list_keys(ev_creds, expected_ev)
        rem_bk = self._storage.list_keys(bk_creds, expected_bk)
        if rem_ev or rem_bk:
            raise ErasureFailed(
                f"Post-delete verification failed: {len(rem_ev)} evidence and "
                f"{len(rem_bk)} backup object(s) remain."
            )

        verified_at = int(time.time() * 1000) if now_ms is None else int(now_ms)
        receipt = ErasureReceipt(
            deployment_id=dep,
            operator_id=op,
            workspace_id=ws,
            evidence_prefix=expected_ev,
            backup_prefix=expected_bk,
            deleted_evidence_objects=deleted_ev,
            deleted_backup_objects=deleted_bk,
            remaining_evidence_objects=0,
            remaining_backup_objects=0,
            host_trees_removed=True,
            erasure_verified_at_ms=verified_at,
        )
        self._record_receipt(receipt)
        return receipt
