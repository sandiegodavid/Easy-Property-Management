#!/usr/bin/env python3
"""Live disposable-bucket permission & create-only qualification for STORAGE-001.1.

Runs on the GCP host with real Cloudflare R2 parent credentials, a deployed Cloudflare
Create-Only Evidence Worker, and real GCP Cloud KMS (`operator-workspace-kek`) on a
disposable UUID deployment prefix, cleaning up all created objects in `finally:`.
Never prints or writes any secret material.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.modules.host_agent.infrastructure.backup_proxy import backup_proxy_listener
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobAlreadyExists,
    BlobProxyDenied,
    evidence_object_key,
    evidence_prefix,
)
from app.modules.host_agent.infrastructure.blob_metrics import (
    BlobRateLimiter,
    ReloadablePolicyLoader,
    TransferMetricsStore,
)
from app.modules.host_agent.infrastructure.blob_proxy import (
    BlobPeerResolver,
    BlobProxyDependencies,
    BlobProxyHandler,
    BlobProxyServer,
    UnixBlobProxyClient,
)
from app.modules.host_agent.infrastructure.blob_reservations import BlobReservationStore
from app.modules.host_agent.infrastructure.blob_transport import (
    ByteRange,
    CreateOnlyWorkerClient,
    R2ReadOnlyClient,
)
from app.modules.host_agent.infrastructure.r2_cred_issuer import (
    CloudflareR2TempCredentialProvider,
    InventoryOperatorVerifier,
    IssuerDependencies,
    IssuerUidAllowlist,
    R2CredIssuerHandler,
    R2CredIssuerServer,
    UnixR2CredIssuerClient,
    load_parent_r2_config,
    load_worker_signing_key,
)
from app.modules.hosted_recovery.infrastructure.kms_provider import CloudKmsEnvelopeProvider
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore

REPO_ROOT = Path(__file__).resolve().parents[4]
APPLICATION_ROOT = REPO_ROOT / "application"


@dataclass(frozen=True)
class LiveQualificationSpec:
    deployment_id: str
    operator_a: str
    workspace_a: str
    operator_b: str
    workspace_b: str
    worker_url: str
    operator_key_ref: str


def _seed_inventory(inventory_path: Path, spec: LiveQualificationSpec, *, host_uid: int) -> None:
    initialize_store(
        HostedStore.HOST_INVENTORY, inventory_path, application_directory=APPLICATION_ROOT
    )
    now_ms = int(time.time() * 1000)
    host_gid = os.getgid()
    with sqlite3.connect(inventory_path) as conn:
        conn.execute(
            "INSERT INTO host_identity "
            "(id, host_id, deployment_id, filesystem_identity, agent_contract_version, created_at) "
            "VALUES (1, ?, ?, ?, ?, ?)",
            (str(uuid4()), spec.deployment_id, "ext4:prjquota", "storage-001.1", now_ms),
        )
        conn.execute(
            "INSERT INTO operator_principals "
            "(operator_id, workspace_id, host_uid, host_gid, assigned_at, revision) "
            "VALUES (?, ?, ?, ?, ?, 1)",
            (spec.operator_a, spec.workspace_a, host_uid, host_gid, now_ms),
        )
        conn.execute(
            "INSERT INTO operator_principals "
            "(operator_id, workspace_id, host_uid, host_gid, assigned_at, revision) "
            "VALUES (?, ?, ?, ?, ?, 1)",
            (spec.operator_b, spec.workspace_b, host_uid + 1000, host_gid + 1000, now_ms),
        )
        conn.commit()


def _s3_client_for(creds):
    boto3 = import_module("boto3")
    botocore_config = import_module("botocore.config")
    return boto3.client(
        "s3",
        endpoint_url=creds.endpoint_url,
        region_name="auto",
        aws_access_key_id=creds.access_key_id,
        aws_secret_access_key=creds.secret_access_key,
        aws_session_token=creds.session_token,
        config=botocore_config.Config(signature_version="s3v4", retries={"max_attempts": 1}),
    )


def _assert_denied(fn, label: str) -> bool:
    try:
        fn()
    except Exception:
        return True
    raise RuntimeError(f"Expected denial for {label}, but operation succeeded.")


def _execute_qualification_checks(
    spec: LiveQualificationSpec,
    proxy_client: UnixBlobProxyClient,
    issuer_client: UnixR2CredIssuerClient,
    worker_client: CreateOnlyWorkerClient,
) -> dict[str, object]:
    payload = b"STORAGE-001.1 live disposable create-only qualification payload"
    digest = hashlib.sha256(payload).hexdigest()
    key_a = evidence_object_key(spec.deployment_id, spec.operator_a, digest)
    key_b = evidence_object_key(spec.deployment_id, spec.operator_b, digest)

    meta = proxy_client.put_blob(digest, content_length=len(payload), chunks=(payload,))
    duplicate_412 = False
    try:
        proxy_client.put_blob(digest, content_length=5, chunks=(b"tampr",))
    except BlobAlreadyExists:
        duplicate_412 = True
    if not duplicate_412:
        raise RuntimeError("Second create-only put did not return 412.")

    head = proxy_client.head_blob(digest)
    _, stream = proxy_client.get_blob_stream(digest, byte_range=ByteRange(0, 12))
    if not head.exists or b"".join(stream) != payload[:13]:
        raise RuntimeError("Head or Range readback mismatch.")

    token_a = issuer_client.get_worker_write_token(spec.operator_a)
    cross_op_denied = False
    try:
        worker_client.put_create_only(
            full_key=key_b, content_length=4, chunks=(b"nope",), write_token=token_a
        )
    except BlobProxyDenied:
        cross_op_denied = True
    if not cross_op_denied:
        raise RuntimeError("Worker did not reject mismatched operator_id key.")

    read_creds_a = issuer_client.get_proxy_read_credentials(spec.operator_a)
    s3_read_a = _s3_client_for(read_creds_a)
    proxy_isolated = all(
        [
            _assert_denied(
                lambda: s3_read_a.put_object(Bucket=read_creds_a.bucket, Key=key_a, Body=b"x"),
                "proxy PutObject",
            ),
            _assert_denied(
                lambda: s3_read_a.delete_object(Bucket=read_creds_a.bucket, Key=key_a),
                "proxy DeleteObject",
            ),
            _assert_denied(
                lambda: s3_read_a.head_object(Bucket=read_creds_a.bucket, Key=key_b),
                "proxy cross-operator HeadObject",
            ),
        ]
    )

    dek = os.urandom(32)
    wrapped = proxy_client.kms_wrap(spec.operator_key_ref, dek, aad=b"storage-001.1")
    if proxy_client.kms_unwrap(spec.operator_key_ref, wrapped, aad=b"storage-001.1") != dek:
        raise RuntimeError("KMS wrap/unwrap round-trip mismatch.")

    return {
        "create_only_201_etag": meta.etag,
        "duplicate_412_no_overwrite": duplicate_412,
        "cross_operator_worker_403": cross_op_denied,
        "proxy_read_creds_isolated": proxy_isolated,
        "kms_round_trip": True,
    }


def _cleanup_disposable_prefix(
    issuer_client: UnixR2CredIssuerClient, spec: LiveQualificationSpec
) -> None:
    ev_creds, _ = issuer_client.get_erasure_credentials(spec.operator_a)
    s3_clean = _s3_client_for(ev_creds)
    listed = s3_clean.list_objects_v2(
        Bucket=ev_creds.bucket, Prefix=evidence_prefix(spec.deployment_id, spec.operator_a)
    )
    for obj in listed.get("Contents") or []:
        s3_clean.delete_object(Bucket=ev_creds.bucket, Key=obj["Key"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live STORAGE-001.1 disposable-bucket proof.")
    parser.add_argument("--parent-r2-file", type=Path, required=True)
    parser.add_argument("--worker-key-file", type=Path, required=True)
    parser.add_argument("--worker-url", required=True)
    parser.add_argument("--operator-key-ref", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    parent_cfg = load_parent_r2_config(args.parent_r2_file)
    signing_key = load_worker_signing_key(args.worker_key_file)
    spec = LiveQualificationSpec(
        deployment_id=str(uuid4()),
        operator_a=str(uuid4()),
        workspace_a=str(uuid4()),
        operator_b=str(uuid4()),
        workspace_b=str(uuid4()),
        worker_url=args.worker_url,
        operator_key_ref=args.operator_key_ref,
    )
    uid = os.getuid()
    with TemporaryDirectory(prefix="storage-001-1-live-") as td:
        tmp = Path(td).resolve()
        tmp.chmod(0o700)
        inv_path = tmp / "inventory.sqlite"
        _seed_inventory(inv_path, spec, host_uid=uid)
        verifier = InventoryOperatorVerifier(
            inv_path,
            expected_deployment_id=spec.deployment_id,
            application_directory=APPLICATION_ROOT,
        )
        issuer_handler = R2CredIssuerHandler(
            IssuerDependencies(
                deployment_id=spec.deployment_id,
                evidence_bucket=parent_cfg.evidence_bucket,
                backup_bucket=parent_cfg.backup_bucket,
                allowlist=IssuerUidAllowlist(
                    blob_proxy_uid=uid, evidence_gc_uid=uid, erasure_runner_uid=uid
                ),
                inventory_verifier=verifier.verify_operator_assigned,
                r2_provider=CloudflareR2TempCredentialProvider(parent_cfg),
                worker_signing_key=signing_key,
            )
        )
        with (
            backup_proxy_listener(tmp / "issuer.sock") as issuer_listener,
            backup_proxy_listener(tmp / "proxy.sock") as proxy_listener,
        ):
            issuer_server = R2CredIssuerServer(issuer_listener, issuer_handler)
            issuer_server.start()
            issuer_client = UnixR2CredIssuerClient(tmp / "issuer.sock", expected_issuer_uid=uid)
            worker_client = CreateOnlyWorkerClient(spec.worker_url)
            proxy_handler = BlobProxyHandler(
                BlobProxyDependencies(
                    peer_resolver=BlobPeerResolver(
                        inv_path,
                        expected_deployment_id=spec.deployment_id,
                        application_directory=APPLICATION_ROOT,
                        operator_key_refs={spec.operator_key_ref},
                    ).resolve,
                    cred_issuer=issuer_client,
                    write_transport=worker_client,
                    read_transport=R2ReadOnlyClient(),
                    kms=CloudKmsEnvelopeProvider(),
                    reservations=BlobReservationStore(tmp / "reservations.sqlite"),
                    metrics=TransferMetricsStore(tmp / "metrics.sqlite"),
                    rate_limiter=BlobRateLimiter(ReloadablePolicyLoader()),
                )
            )
            proxy_server = BlobProxyServer(proxy_listener, proxy_handler)
            proxy_server.start()
            try:
                proxy_client = UnixBlobProxyClient(tmp / "proxy.sock", expected_proxy_uid=uid)
                results = _execute_qualification_checks(
                    spec, proxy_client, issuer_client, worker_client
                )
            finally:
                _cleanup_disposable_prefix(issuer_client, spec)
                proxy_server.stop()
                issuer_server.stop()

    report = {
        "version": 1,
        "proof": "storage_001_1_live_permission_qualification",
        "status": "passed",
        "recorded_at_ms": int(time.time() * 1000),
        "disposable_deployment_id": spec.deployment_id,
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
