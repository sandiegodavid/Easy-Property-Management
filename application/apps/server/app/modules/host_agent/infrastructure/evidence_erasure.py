"""Host-side verified deployment-scoped true operator data erasure runner.

Implements Decision 5 of STORAGE-001:
1. Resolve exact `(deployment_id, operator_id, workspace_id, evidence_prefix, backup_prefix)` AND
   all three local host trees (`workspace`, `control`, `scratch`) inside the trusted runner from
   the migrated `host-inventory` (`host_identity`, `operator_principals`, `resource_bindings`).
2. Verify full-chain symlink safety, strict `data_root` containment, binding identity, and
   principal ownership BEFORE any remote or local mutation, and revalidate after fencing.
3. Fence and drain the Operator container (disable access, stop container, remove proxy binding).
4. Request prefix-scoped erasure credentials from `epm-r2-cred-issuer` for BOTH exact prefixes.
5. Delete all R2 objects across full paginated listings under BOTH `epm-evidence` and `epm-backups`.
6. Purge local host `workspace` (incl. `prior-N`), `control` (incl. `recovery.sqlite` /
   `evidence_keys` / `evidence-refs.json`), and `scratch` trees.
7. Re-list BOTH exact deployment-scoped prefixes and assert 0 remaining objects + absent host trees.
8. Durably persist verification to BOTH `host-inventory` (`cleanup_verified_at`) and `admin_audit`
   with a deterministic `operation_id`-keyed `audit_id` and stable timestamp so retry after a
   partial write produces exactly one audit record with a stable verification time.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
from typing import Any, Protocol
from uuid import UUID, uuid5

from app.modules.host_agent.infrastructure.blob_contracts import (
    ERASURE_ACTIONS,
    BlobProxyDenied,
    R2ScopedCredentials,
    backup_prefix,
    evidence_prefix,
    validate_canonical_uuid,
)
from app.modules.host_agent.infrastructure.r2_cred_issuer import UnixR2CredIssuerClient

DELETE_BATCH_SIZE = 1000
DEFAULT_CRED_ISSUER_UID = 941
ERASURE_AUDIT_NAMESPACE = UUID("f9f0a7e4-5c3d-5a12-8b01-7e9a3d2b1c44")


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
    container_ref: str | None = None


@dataclass(frozen=True)
class ErasureReceipt:
    """Tamper-evident zero-PII receipt recorded only after verified 0-object erasure."""

    operation_id: str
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


class UnixErasureCredentialAdapter:
    """Adapts UnixR2CredIssuerClient to ErasureCredentialPort."""

    def __init__(self, client: UnixR2CredIssuerClient):
        self._client = client

    def mint_erasure_credentials(
        self, operator_id: str
    ) -> tuple[R2ScopedCredentials, R2ScopedCredentials]:
        return self._client.get_erasure_credentials(operator_id)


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


def _resolve_binding_tree(data_root: Path, ref: str, *, expected_tree: str) -> Path:
    """Resolve a host-inventory resource_bindings ref (`<tree>:<id>`) inside data_root."""
    parts = ref.split(":", 1)
    if len(parts) != 2 or parts[0] != expected_tree or not parts[1] or "/" in parts[1]:
        raise ErasureFailed(f"Invalid resource binding tree reference: {ref}")
    return _resolve_contained_tree(data_root, f"{parts[0]}/{parts[1]}")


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


def resolve_erasure_target_from_inventory(
    inventory_db: Path,
    operator_id: str,
    *,
    data_root: Path,
    expected_binding_id: str | None = None,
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
            "access_relative_ref, scratch_relative_ref, container_ref "
            "FROM resource_bindings WHERE operator_id = ? "
            "ORDER BY (role = 'active') DESC, resource_generation DESC LIMIT 1",
            (op,),
        ).fetchone()
    if host_row is None or op_row is None or binding_row is None:
        raise ErasureFailed("Operator principal, binding, or deployment_id not found in inventory.")
    dep = validate_canonical_uuid(str(host_row["deployment_id"]), label="deployment_id")
    ws = validate_canonical_uuid(str(op_row["workspace_id"]), label="workspace_id")
    binding_id = str(binding_row["binding_id"])
    if str(binding_row["operator_id"]) != op or str(binding_row["workspace_id"]) != ws:
        raise ErasureFailed("Resource binding does not match operator principal.")
    if expected_binding_id is not None and binding_id != expected_binding_id:
        raise ErasureFailed(
            f"Binding mismatch for operator {op}: expected {expected_binding_id}, got {binding_id}."
        )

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
        binding_id=binding_id,
        container_ref=str(binding_row["container_ref"])
        if binding_row["container_ref"] is not None
        else None,
    )


def _receipt_to_dict(receipt: ErasureReceipt, stable_ts: int) -> dict[str, object]:
    return {
        "operation_id": receipt.operation_id,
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
        "erasure_verified_at_ms": stable_ts,
    }


def _load_persisted_erasure_receipt(
    inventory_db: Path, *, operation_id: str, operator_id: str, workspace_id: str
) -> ErasureReceipt | None:
    """Return an already-committed durable erasure receipt for this operation/scope if present."""
    if not inventory_db.is_file():
        return None
    uri = f"file:{inventory_db.resolve()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT observed_json FROM host_receipts "
            "WHERE operation_id = ? AND kind = 'retire_resources' AND state = 'applied'",
            (operation_id,),
        ).fetchone()
    if row is None or not row["observed_json"]:
        return None
    data = json.loads(str(row["observed_json"]))
    if data.get("operator_id") != operator_id or data.get("workspace_id") != workspace_id:
        raise ErasureFailed("Persisted erasure receipt scope does not match operator/workspace.")
    return ErasureReceipt(
        operation_id=str(data["operation_id"]),
        deployment_id=str(data["deployment_id"]),
        operator_id=str(data["operator_id"]),
        workspace_id=str(data["workspace_id"]),
        evidence_prefix=str(data["evidence_prefix"]),
        backup_prefix=str(data["backup_prefix"]),
        deleted_evidence_objects=int(data["deleted_evidence_objects"]),
        deleted_backup_objects=int(data["deleted_backup_objects"]),
        remaining_evidence_objects=int(data["remaining_evidence_objects"]),
        remaining_backup_objects=int(data["remaining_backup_objects"]),
        host_trees_removed=bool(data["host_trees_removed"]),
        erasure_verified_at_ms=int(data["erasure_verified_at_ms"]),
    )


def _persist_inventory_cleanup(
    inventory_db: Path, receipt: ErasureReceipt, *, binding_id: str
) -> int:
    """Commit cleanup_verified_at and durable host_receipts entry atomically."""
    req_payload = json.dumps(
        {
            "operation_id": receipt.operation_id,
            "deployment_id": receipt.deployment_id,
            "operator_id": receipt.operator_id,
            "workspace_id": receipt.workspace_id,
            "binding_id": binding_id,
        },
        sort_keys=True,
    )
    req_hash = hashlib.sha256(req_payload.encode("utf-8")).hexdigest()
    with closing(
        sqlite3.connect(str(inventory_db), timeout=10.0, isolation_level=None)
    ) as inv_conn:
        inv_conn.row_factory = sqlite3.Row
        inv_conn.execute("PRAGMA foreign_keys=ON")
        inv_conn.execute("BEGIN IMMEDIATE")
        try:
            row = inv_conn.execute(
                "SELECT retired_at, cleanup_verified_at FROM operator_principals "
                "WHERE operator_id = ? AND workspace_id = ?",
                (receipt.operator_id, receipt.workspace_id),
            ).fetchone()
            if row is None:
                raise ErasureFailed("Operator principal missing during cleanup verification.")
            existing_verified = row["cleanup_verified_at"]
            if existing_verified is not None:
                stable_ts = int(existing_verified)
            else:
                retired_at = (
                    int(row["retired_at"])
                    if row["retired_at"] is not None
                    else receipt.erasure_verified_at_ms
                )
                stable_ts = max(retired_at, receipt.erasure_verified_at_ms)
                inv_conn.execute(
                    "UPDATE operator_principals "
                    "SET retired_at = ?, cleanup_verified_at = ?, revision = revision + 1 "
                    "WHERE operator_id = ? AND workspace_id = ?",
                    (retired_at, stable_ts, receipt.operator_id, receipt.workspace_id),
                )
            inv_conn.execute(
                "UPDATE resource_bindings SET state = 'retired', revision = revision + 1 "
                "WHERE operator_id = ? AND workspace_id = ? AND state != 'retired'",
                (receipt.operator_id, receipt.workspace_id),
            )
            inv_conn.execute(
                "INSERT OR IGNORE INTO host_receipts ("
                "operation_id, parent_operation_id, idempotency_key, request_hash, "
                "request_json, binding_id, access_epoch, kind, state, observed_json, "
                "recorded_at, revision"
                ") VALUES (?, ?, ?, ?, ?, ?, 1, 'retire_resources', 'applied', ?, ?, 1)",
                (
                    receipt.operation_id,
                    receipt.operation_id,
                    f"erasure:{receipt.operation_id}",
                    req_hash,
                    req_payload,
                    binding_id,
                    json.dumps(_receipt_to_dict(receipt, stable_ts), sort_keys=True),
                    stable_ts,
                ),
            )
            inv_conn.execute("COMMIT")
            return stable_ts
        except Exception:
            if inv_conn.in_transaction:
                inv_conn.execute("ROLLBACK")
            raise


def _persist_admin_erasure_audit(
    admin_db: Path,
    receipt: ErasureReceipt,
    *,
    stable_ts: int,
    actor_ref: str,
) -> None:
    """Idempotently record one admin_audit row keyed by deterministic operation_id audit_id."""
    audit_id = str(uuid5(ERASURE_AUDIT_NAMESPACE, f"{receipt.operation_id}:{receipt.operator_id}"))
    safe_facts = json.dumps(
        {
            "operation_id": receipt.operation_id,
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
            "erasure_verified_at_ms": stable_ts,
        },
        sort_keys=True,
    )
    with closing(sqlite3.connect(str(admin_db), timeout=10.0, isolation_level=None)) as adm_conn:
        adm_conn.execute("PRAGMA foreign_keys=ON")
        adm_conn.execute("BEGIN IMMEDIATE")
        try:
            adm_conn.execute(
                "INSERT OR IGNORE INTO admin_audit "
                "(audit_id, actor_ref, action, operator_id, operation_id, "
                "recorded_at, safe_facts_json) "
                "VALUES (?, ?, 'erasure_verified', ?, NULL, ?, ?)",
                (audit_id, actor_ref, receipt.operator_id, stable_ts, safe_facts),
            )
            adm_conn.execute("COMMIT")
        except Exception:
            if adm_conn.in_transaction:
                adm_conn.execute("ROLLBACK")
            raise


def persist_erasure_verification(
    config: ErasureRunnerConfig,
    receipt: ErasureReceipt,
    *,
    binding_id: str,
) -> ErasureReceipt:
    """Durably persist erasure verification to host-inventory and admin_audit idempotently."""
    stable_ts = _persist_inventory_cleanup(config.inventory_db, receipt, binding_id=binding_id)
    writer = config.admin_audit_writer or (
        lambda db, rec, ts, actor: _persist_admin_erasure_audit(
            db, rec, stable_ts=ts, actor_ref=actor
        )
    )
    writer(config.admin_db, receipt, stable_ts, config.actor_ref)
    return ErasureReceipt(
        operation_id=receipt.operation_id,
        deployment_id=receipt.deployment_id,
        operator_id=receipt.operator_id,
        workspace_id=receipt.workspace_id,
        evidence_prefix=receipt.evidence_prefix,
        backup_prefix=receipt.backup_prefix,
        deleted_evidence_objects=receipt.deleted_evidence_objects,
        deleted_backup_objects=receipt.deleted_backup_objects,
        remaining_evidence_objects=receipt.remaining_evidence_objects,
        remaining_backup_objects=receipt.remaining_backup_objects,
        host_trees_removed=receipt.host_trees_removed,
        erasure_verified_at_ms=stable_ts,
    )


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


@dataclass(frozen=True)
class ErasureRunnerConfig:
    """Protected store paths and ports for EvidenceErasureRunner."""

    inventory_db: Path
    admin_db: Path
    data_root: Path
    cred_port: ErasureCredentialPort
    storage: ErasureStoragePort
    fence_and_drain: Callable[[ErasureNamespaces], None]
    actor_ref: str = "host-erasure-runner"
    admin_audit_writer: Callable[[Path, ErasureReceipt, int, str], None] | None = None


class EvidenceErasureRunner:
    """Privileged host-only runner for verified true operator data erasure."""

    def __init__(self, config: ErasureRunnerConfig):
        self._cfg = config

    def erase_operator(
        self,
        *,
        operator_id: str,
        operation_id: str,
        expected_binding_id: str | None = None,
        now_ms: int | None = None,
        verify_ownership: bool = False,
    ) -> ErasureReceipt:
        """Resolve binding from protected inventory, erase R2 + host trees, and persist receipt."""
        op = validate_canonical_uuid(operator_id, label="operator_id")
        op_id = validate_canonical_uuid(operation_id, label="operation_id")
        target = resolve_erasure_target_from_inventory(
            self._cfg.inventory_db,
            op,
            data_root=self._cfg.data_root,
            expected_binding_id=expected_binding_id,
            verify_ownership=verify_ownership,
        )
        namespaces = target.namespaces

        # If a durable pending receipt already exists for this operation/scope, replay ONLY the
        # missing admin_audit write without repeating remote deletes or overwriting counts!
        persisted = _load_persisted_erasure_receipt(
            self._cfg.inventory_db,
            operation_id=op_id,
            operator_id=namespaces.operator_id,
            workspace_id=namespaces.workspace_id,
        )
        if persisted is not None:
            writer = self._cfg.admin_audit_writer or (
                lambda db, rec, ts, actor: _persist_admin_erasure_audit(
                    db, rec, stable_ts=ts, actor_ref=actor
                )
            )
            writer(
                self._cfg.admin_db,
                persisted,
                persisted.erasure_verified_at_ms,
                self._cfg.actor_ref,
            )
            return persisted

        self._cfg.fence_and_drain(namespaces)

        # Revalidate binding & local trees immediately before any remote or local deletion.
        revalidated = resolve_erasure_target_from_inventory(
            self._cfg.inventory_db,
            op,
            data_root=self._cfg.data_root,
            expected_binding_id=target.binding_id,
            verify_ownership=verify_ownership,
        )
        if revalidated != target:
            raise ErasureFailed("Operator resource binding changed during fence and drain.")

        ev_creds, bk_creds = self._cfg.cred_port.mint_erasure_credentials(op)
        _validate_creds(ev_creds, namespaces.evidence_prefix)
        _validate_creds(bk_creds, namespaces.backup_prefix)

        ev_keys = self._cfg.storage.list_keys(ev_creds, namespaces.evidence_prefix)
        deleted_ev = self._cfg.storage.delete_keys(ev_creds, ev_keys)
        bk_keys = self._cfg.storage.list_keys(bk_creds, namespaces.backup_prefix)
        deleted_bk = self._cfg.storage.delete_keys(bk_creds, bk_keys)

        _purge_host_trees(revalidated.host_trees)

        rem_ev = self._cfg.storage.list_keys(ev_creds, namespaces.evidence_prefix)
        rem_bk = self._cfg.storage.list_keys(bk_creds, namespaces.backup_prefix)
        if rem_ev or rem_bk:
            raise ErasureFailed(
                f"Post-delete verification failed: {len(rem_ev)} evidence and "
                f"{len(rem_bk)} backup object(s) remain."
            )

        verified_at = int(time.time() * 1000) if now_ms is None else int(now_ms)
        receipt = ErasureReceipt(
            operation_id=op_id,
            deployment_id=namespaces.deployment_id,
            operator_id=namespaces.operator_id,
            workspace_id=namespaces.workspace_id,
            evidence_prefix=namespaces.evidence_prefix,
            backup_prefix=namespaces.backup_prefix,
            deleted_evidence_objects=deleted_ev,
            deleted_backup_objects=deleted_bk,
            remaining_evidence_objects=0,
            remaining_backup_objects=0,
            host_trees_removed=True,
            erasure_verified_at_ms=verified_at,
        )
        return persist_erasure_verification(
            self._cfg,
            receipt,
            binding_id=revalidated.binding_id,
        )


def _docker_fence_and_drain(
    container_name: str,
    *,
    docker_bin: str = "docker",
    stops_dir: Path | None = None,
) -> None:
    """Hold a restart fence, disable restart policy, stop container, and positively verify shutdown."""
    if not container_name or not container_name.strip():
        raise ErasureFailed("Container name must be non-empty for erasure drain.")
    if stops_dir is not None:
        stops_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        fence_path = stops_dir / f"erasure-fence-{container_name}.json"
        fence_path.write_text(
            json.dumps({"container": container_name, "fenced": True}, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.chmod(fence_path, 0o600)

    def _inspect() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                docker_bin,
                "inspect",
                "--format",
                "{{.State.Status}}|{{.State.Running}}",
                container_name,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )

    pre = _inspect()
    if pre.returncode != 0:
        err = (pre.stderr or "").lower()
        if "no such object" in err or "no such container" in err:
            return
        raise ErasureFailed(
            f"Unable to verify container {container_name} state before erasure "
            f"(exit {pre.returncode}): {pre.stderr.strip() or 'inspect failed'}"
        )

    update = subprocess.run(
        [docker_bin, "update", "--restart=no", container_name],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if update.returncode != 0:
        raise ErasureFailed(
            f"Failed to disable restart policy on {container_name} "
            f"(exit {update.returncode}): {update.stderr.strip() or 'update failed'}"
        )

    stop = subprocess.run(
        [docker_bin, "stop", "--time", "15", container_name],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if stop.returncode != 0:
        raise ErasureFailed(
            f"Failed to stop operator container {container_name} "
            f"(exit {stop.returncode}): {stop.stderr.strip() or 'stop failed'}"
        )

    post = _inspect()
    if post.returncode != 0:
        raise ErasureFailed(
            f"Failed to confirm container {container_name} shutdown after stop "
            f"(exit {post.returncode}): {post.stderr.strip() or 'inspect failed'}"
        )
    parts = post.stdout.strip().lower().split("|")
    if len(parts) != 2 or parts[0] not in {"exited", "dead", "created"} or parts[1] != "false":
        raise ErasureFailed(
            f"Container {container_name} did not reach confirmed stopped state: "
            f"{post.stdout.strip()!r}"
        )


def build_erasure_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Privileged host-side verified deployment-scoped operator data erasure runner."
    )
    parser.add_argument("--operator-id", required=True)
    parser.add_argument("--operation-id", required=True)
    parser.add_argument("--binding-id", default=None)
    parser.add_argument("--container-name", default=None)
    parser.add_argument("--stops-dir", type=Path, default=None)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--admin-db", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=Path("/srv/epm/data"))
    parser.add_argument("--cred-issuer-socket", type=Path, required=True)
    parser.add_argument("--cred-issuer-uid", type=int, default=DEFAULT_CRED_ISSUER_UID)
    parser.add_argument("--now-ms", type=int, default=None)
    return parser


def run_erasure_cli(
    argv: list[str] | None = None,
    *,
    cred_port: ErasureCredentialPort | None = None,
    storage: ErasureStoragePort | None = None,
    fence_and_drain: Callable[[ErasureNamespaces], None] | None = None,
) -> int:
    """Production entrypoint wiring real container drain + durable inventory/admin receipts."""
    args = build_erasure_cli_parser().parse_args(argv)
    if cred_port is None and args.cred_issuer_uid <= 0:
        raise BlobProxyDenied("A non-root --cred-issuer-uid is required for erasure.")

    def _default_drain(namespaces: ErasureNamespaces) -> None:
        resolved = resolve_erasure_target_from_inventory(
            args.inventory,
            namespaces.operator_id,
            data_root=args.data_root,
            expected_binding_id=args.binding_id,
        )
        if not resolved.container_ref:
            raise ErasureFailed(
                "Protected inventory resource_bindings.container_ref is required before erasure."
            )
        if args.container_name is not None and args.container_name != resolved.container_ref:
            raise ErasureFailed(
                f"Container name {args.container_name!r} does not match protected inventory "
                f"container_ref {resolved.container_ref!r}."
            )
        _docker_fence_and_drain(resolved.container_ref, stops_dir=args.stops_dir)

    resolved_creds = cred_port or UnixErasureCredentialAdapter(
        UnixR2CredIssuerClient(
            args.cred_issuer_socket,
            expected_issuer_uid=args.cred_issuer_uid,
        )
    )
    runner = EvidenceErasureRunner(
        ErasureRunnerConfig(
            inventory_db=args.inventory,
            admin_db=args.admin_db,
            data_root=args.data_root,
            cred_port=resolved_creds,
            storage=storage or S3ErasureStorageClient(),
            fence_and_drain=fence_and_drain or _default_drain,
        )
    )
    receipt = runner.erase_operator(
        operator_id=args.operator_id,
        operation_id=args.operation_id,
        expected_binding_id=args.binding_id,
        now_ms=args.now_ms,
    )
    print(
        json.dumps(
            {
                "operation_id": receipt.operation_id,
                "operator_id": receipt.operator_id,
                "evidence_prefix": receipt.evidence_prefix,
                "backup_prefix": receipt.backup_prefix,
                "deleted_evidence_objects": receipt.deleted_evidence_objects,
                "deleted_backup_objects": receipt.deleted_backup_objects,
                "erasure_verified_at_ms": receipt.erasure_verified_at_ms,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(run_erasure_cli())
