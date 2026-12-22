"""Host-side verified deployment-scoped true operator data erasure runner.

Implements Decision 5 of STORAGE-001:
1. Resolve exact `(deployment_id, operator_id, workspace_id, evidence_prefix, backup_prefix)`
   from `host-inventory` BEFORE modifying inventory or removing the assignment.
2. Fence and drain the Operator container (disable access, stop container, remove proxy binding).
3. Request prefix-scoped erasure credentials from `epm-r2-cred-issuer` for BOTH exact prefixes.
4. Delete all R2 objects across full paginated listings under BOTH `epm-evidence` and `epm-backups`.
5. Purge local host `workspace` (incl. `prior-N`), `control` (incl. `recovery.sqlite` /
   `evidence_keys` / `evidence-refs.json`), and `scratch` trees.
6. Re-list BOTH exact deployment-scoped prefixes and assert 0 remaining objects + absent host trees.
7. Record a tamper-evident erasure receipt (zero PII or file contents).
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import shutil
import sqlite3
import time
from typing import Any, Protocol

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
    """Local host storage trees for an operator."""

    workspace_dir: Path
    control_dir: Path
    scratch_dir: Path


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


def resolve_erasure_namespaces_from_inventory(
    inventory_db: Path, operator_id: str
) -> ErasureNamespaces:
    """Resolve exact deployment-scoped prefixes from host-inventory before any mutation."""
    op = validate_canonical_uuid(operator_id, label="operator_id")
    if not inventory_db.is_file():
        raise ErasureFailed("Host inventory database does not exist.")
    uri = f"file:{inventory_db.resolve()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
        conn.row_factory = sqlite3.Row
        host_row = conn.execute("SELECT deployment_id FROM host_identity WHERE id = 1").fetchone()
        op_row = conn.execute(
            "SELECT operator_id, workspace_id FROM operator_assignments WHERE operator_id = ?",
            (op,),
        ).fetchone()
    if host_row is None or op_row is None:
        raise ErasureFailed("Operator assignment or host deployment_id not found in inventory.")
    dep = validate_canonical_uuid(str(host_row["deployment_id"]), label="deployment_id")
    ws = validate_canonical_uuid(str(op_row["workspace_id"]), label="workspace_id")
    return ErasureNamespaces(
        deployment_id=dep,
        operator_id=op,
        workspace_id=ws,
        evidence_prefix=evidence_prefix(dep, op),
        backup_prefix=backup_prefix(dep, op),
    )


def _validate_creds(creds: R2ScopedCredentials, expected_prefix: str) -> None:
    if creds.prefix != expected_prefix:
        raise BlobProxyDenied("Erasure credentials prefix does not match resolved namespace.")
    if not set(creds.actions).issubset(set(ERASURE_ACTIONS)):
        raise BlobProxyDenied("Erasure credentials contain disallowed actions.")


def _purge_host_trees(trees: ErasureHostTrees) -> None:
    for path in (trees.workspace_dir, trees.control_dir, trees.scratch_dir):
        if path.is_symlink():
            raise ErasureFailed(f"Refusing to purge symlinked host tree: {path}")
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
        record_receipt: Callable[[ErasureReceipt], None] | None = None,
    ):
        self._cred_port = cred_port
        self._storage = storage
        self._fence_and_drain = fence_and_drain
        self._record_receipt = record_receipt

    def erase_operator(
        self,
        *,
        namespaces: ErasureNamespaces,
        host_trees: ErasureHostTrees,
        now_ms: int | None = None,
    ) -> ErasureReceipt:
        """Execute verified 7-step deployment-scoped erasure across R2 + local host trees."""
        dep = validate_canonical_uuid(namespaces.deployment_id, label="deployment_id")
        op = validate_canonical_uuid(namespaces.operator_id, label="operator_id")
        ws = validate_canonical_uuid(namespaces.workspace_id, label="workspace_id")
        expected_ev = evidence_prefix(dep, op)
        expected_bk = backup_prefix(dep, op)
        if namespaces.evidence_prefix != expected_ev or namespaces.backup_prefix != expected_bk:
            raise ErasureFailed(
                "Resolved erasure prefixes do not match canonical deployment scope."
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
        if self._record_receipt is not None:
            self._record_receipt(receipt)
        return receipt
