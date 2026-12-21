"""Focused tests for STORAGE-001.1: R2 Cred Issuer, Create-Only Worker, and Host Blob Proxy."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest

from app.modules.host_agent.infrastructure.backup_proxy import backup_proxy_listener
from app.modules.host_agent.infrastructure.blob_contracts import (
    ERASURE_ACTIONS,
    GC_ACTIONS,
    PROXY_READ_ACTIONS,
    BlobAlreadyExists,
    BlobLeaseExpired,
    BlobNotFound,
    BlobProxyDenied,
    BlobProxyPolicy,
    BlobProxyUnavailable,
    BlobRateLimited,
    OperatorPolicyOverride,
    evidence_object_key,
    evidence_prefix,
    generate_worker_signing_keypair,
)
from app.modules.host_agent.infrastructure.blob_metrics import (
    ReloadablePolicyLoader,
    TransferMetricsStore,
)
from app.modules.host_agent.infrastructure.blob_proxy import (
    BlobCallerPrincipal,
    BlobPeerResolver,
)
from app.modules.host_agent.infrastructure.blob_reservations import (
    BlobReservationStore,
    LeaseTarget,
)
from app.modules.host_agent.infrastructure.blob_transport import (
    ByteRange,
    CreateOnlyWorkerClient,
)
from app.modules.host_agent.infrastructure.host_services import service_unit
from app.modules.host_agent.infrastructure.r2_cred_issuer import (
    InventoryOperatorVerifier,
    IssuerDependencies,
    IssuerUidAllowlist,
    LocalR2TempCredentialProvider,
    R2CredIssuerHandler,
    R2CredIssuerServer,
    UnixR2CredIssuerClient,
)
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore

LOCAL_TEST_DIR = application_root() / "deploy" / "hosted-mvp" / "local-test"
if str(LOCAL_TEST_DIR) not in sys.path:
    sys.path.insert(0, str(LOCAL_TEST_DIR))

from local_blob_storage import HarnessConfig, start_local_blob_storage_harness  # noqa: E402

OPERATOR_KEY_REF = "projects/epm-test/locations/us-west1/keyRings/epm/cryptoKeys/op-kek"
OTHER_KEY_REF = "projects/epm-test/locations/us-west1/keyRings/epm/cryptoKeys/admin-kek"


def _seed_inventory(
    inv_path: Path, *, deployment_id: str, operator_id: str, workspace_id: str, host_uid: int
) -> None:
    initialize_store(HostedStore.HOST_INVENTORY, inv_path, application_directory=application_root())
    now_ms = int(time.time() * 1000)
    with sqlite3.connect(inv_path) as conn:
        conn.execute(
            "INSERT INTO host_identity "
            "(id, host_id, deployment_id, filesystem_identity, agent_contract_version, created_at) "
            "VALUES (1, ?, ?, ?, ?, ?)",
            (str(uuid4()), deployment_id, "ext4:prjquota", "storage-001.1", now_ms),
        )
        conn.execute(
            "INSERT INTO operator_principals "
            "(operator_id, workspace_id, host_uid, host_gid, assigned_at, revision) "
            "VALUES (?, ?, ?, ?, ?, 1)",
            (operator_id, workspace_id, host_uid, os.getgid(), now_ms),
        )
        conn.commit()


def test_cred_issuer_role_isolation_renewal_and_fail_closed_expiry(tmp_path):
    deployment_id = str(uuid4())
    op_a = str(uuid4())
    op_unassigned = str(uuid4())
    now = [1_700_000_000.0]

    priv_key, _ = generate_worker_signing_keypair()
    provider = LocalR2TempCredentialProvider(clock=lambda: now[0])

    def _verify(op_id: str, _allow_retired: bool) -> None:
        if op_id != op_a:
            raise BlobProxyDenied("Not assigned.")

    # Handler tests for role isolation (proxy vs gc vs erasure vs unauthorized container UID).
    handler = R2CredIssuerHandler(
        IssuerDependencies(
            deployment_id=deployment_id,
            evidence_bucket="epm-evidence",
            backup_bucket="epm-backups",
            allowlist=IssuerUidAllowlist(
                blob_proxy_uid=1001, evidence_gc_uid=1002, erasure_runner_uid=1003
            ),
            inventory_verifier=_verify,
            r2_provider=provider,
            worker_signing_key=priv_key,
            ttl_seconds=900,
            clock=lambda: now[0],
        )
    )
    read_resp = handler.dispatch(
        1001, {"version": 1, "op": "issue_proxy_read_creds", "operator_id": op_a}
    )
    assert tuple(read_resp["credentials"]["actions"]) == PROXY_READ_ACTIONS
    assert read_resp["credentials"]["prefix"] == evidence_prefix(deployment_id, op_a)

    gc_resp = handler.dispatch(1002, {"version": 1, "op": "issue_gc_creds", "operator_id": op_a})
    assert tuple(gc_resp["credentials"]["actions"]) == GC_ACTIONS

    erasure_resp = handler.dispatch(
        1003, {"version": 1, "op": "issue_erasure_creds", "operator_id": op_a}
    )
    assert tuple(erasure_resp["evidence_credentials"]["actions"]) == ERASURE_ACTIONS
    assert erasure_resp["backup_credentials"]["bucket"] == "epm-backups"

    # Cross-role and container UID denials.
    with pytest.raises(BlobProxyDenied):
        handler.dispatch(1001, {"version": 1, "op": "issue_gc_creds", "operator_id": op_a})
    with pytest.raises(BlobProxyDenied):
        handler.dispatch(1002, {"version": 1, "op": "issue_proxy_read_creds", "operator_id": op_a})
    with pytest.raises(BlobProxyDenied):
        handler.dispatch(99999, {"version": 1, "op": "issue_proxy_read_creds", "operator_id": op_a})
    with pytest.raises(BlobProxyDenied):
        handler.dispatch(
            1001, {"version": 1, "op": "issue_proxy_read_creds", "operator_id": op_unassigned}
        )

    # Socket client: 50% TTL proactive renewal & fail-closed on expiry when issuer stops.
    uid = os.getuid()
    with TemporaryDirectory(dir="/tmp", prefix="epm-i-") as td:
        sock_dir = Path(td).resolve()
        sock_dir.chmod(0o700)
        sock = sock_dir / "i.sock"
        live_handler = R2CredIssuerHandler(
            IssuerDependencies(
                deployment_id=deployment_id,
                evidence_bucket="epm-evidence",
                backup_bucket="epm-backups",
                allowlist=IssuerUidAllowlist(blob_proxy_uid=uid),
                inventory_verifier=_verify,
                r2_provider=provider,
                worker_signing_key=priv_key,
                ttl_seconds=900,
                clock=lambda: now[0],
            )
        )
        with backup_proxy_listener(sock) as listener:
            server = R2CredIssuerServer(listener, live_handler)
            server.start()
            client = UnixR2CredIssuerClient(sock, expected_issuer_uid=uid, clock=lambda: now[0])
            try:
                c1 = client.get_proxy_read_credentials(op_a)
                # Before 50% TTL (450s), cached cred is reused.
                now[0] += 400
                c2 = client.get_proxy_read_credentials(op_a)
                assert c2.access_key_id == c1.access_key_id

                # Past 50% TTL (450s), proactive renewal mints a fresh credential.
                now[0] += 100
                c3 = client.get_proxy_read_credentials(op_a)
                assert c3.access_key_id != c1.access_key_id
            finally:
                server.stop()

            # Issuer stopped: unexpired cached cred still works, but expired cred FAILS CLOSED.
            now[0] += 100
            assert client.get_proxy_read_credentials(op_a).access_key_id == c3.access_key_id
            now[0] += 900
            with pytest.raises(BlobProxyUnavailable):
                client.get_proxy_read_credentials(op_a)


def test_end_to_end_local_harness_put_412_range_kms_and_metrics(tmp_path):
    deployment_id = str(uuid4())
    op_a, ws_a = str(uuid4()), str(uuid4())
    op_b = str(uuid4())
    uid = os.getuid()
    principal_a = BlobCallerPrincipal(
        uid=uid,
        deployment_id=deployment_id,
        operator_id=op_a,
        workspace_id=ws_a,
        namespace_prefix=evidence_prefix(deployment_id, op_a),
        allowed_key_refs=frozenset({OPERATOR_KEY_REF}),
    )
    with TemporaryDirectory(dir="/tmp", prefix="epm-h-") as td:
        harness = start_local_blob_storage_harness(
            Path(td),
            HarnessConfig(
                deployment_id=deployment_id,
                principals={uid: principal_a},
                assigned_operators={op_a, op_b},
            ),
        )
        try:
            payload = b"0123456789abcdef" * 40_000  # 640 KiB (> 2 stream chunks)
            digest = hashlib.sha256(payload).hexdigest()

            # Head before upload -> exists=False.
            assert harness.proxy_client.head_blob(digest).exists is False
            with pytest.raises(BlobNotFound):
                harness.proxy_client.get_blob_stream(digest)

            # Create-only upload -> 201 Created.
            meta = harness.proxy_client.put_blob(
                digest,
                content_length=len(payload),
                chunks=(payload[:300_000], payload[300_000:]),
            )
            assert meta.exists is True
            assert meta.size == len(payload)

            # Second create-only upload -> 412 BlobAlreadyExists, original bytes untouched.
            with pytest.raises(BlobAlreadyExists):
                harness.proxy_client.put_blob(digest, content_length=9, chunks=(b"overwrite",))

            # Full stream + Range stream return original untouched bytes.
            _, full_iter = harness.proxy_client.get_blob_stream(digest)
            assert b"".join(full_iter) == payload
            range_meta, range_iter = harness.proxy_client.get_blob_stream(
                digest, byte_range=ByteRange(start=100, end=199)
            )
            assert range_meta.content_range == f"bytes 100-199/{len(payload)}"
            assert b"".join(range_iter) == payload[100:200]

            # Worker rejects cross-operator key with 403 (BlobProxyDenied).
            token_a = harness.issuer_client.get_worker_write_token(op_a)
            worker_client = CreateOnlyWorkerClient(harness.worker.url)
            with pytest.raises(BlobProxyDenied):
                worker_client.put_create_only(
                    full_key=evidence_object_key(deployment_id, op_b, digest),
                    content_length=4,
                    chunks=(b"nope",),
                    write_token=token_a,
                )

            # KMS wrap/unwrap succeeds for allowed operator key, denies admin key.
            dek = os.urandom(32)
            wrapped = harness.proxy_client.kms_wrap(OPERATOR_KEY_REF, dek, aad=b"ev-v1")
            assert harness.proxy_client.kms_unwrap(OPERATOR_KEY_REF, wrapped, aad=b"ev-v1") == dek
            with pytest.raises(BlobProxyDenied):
                harness.proxy_client.kms_wrap(OTHER_KEY_REF, dek, aad=b"ev-v1")

            # Metrics: upload recorded on gce_out_worker_upload_bytes; read on r2_inbound_read_bytes.
            today = time.strftime("%Y-%m-%d", time.gmtime())
            totals = harness.metrics.leg_totals(op_a, start_utc_date=today, end_utc_date=today)
            assert totals["gce_out_worker_upload_bytes"] == len(payload) + 9
            assert totals["r2_inbound_read_bytes"] == len(payload) + 100
            assert totals["gce_out_tunnel_download_bytes"] == 0
        finally:
            harness.close()


def test_reservation_store_two_phase_commit_restart_and_gc_fence(tmp_path):
    db_path = tmp_path / "blob-reservations.sqlite"
    store = BlobReservationStore(db_path)
    target = LeaseTarget(str(uuid4()), str(uuid4()), "b" * 64)

    # 1. Acquire active lease, restart store, confirm to committing.
    lease = store.acquire_lease(
        target, owner_container_instance_id="ctr-1", ttl_seconds=60, now_ms=1_000_000
    )
    restarted = BlobReservationStore(db_path)
    committing = restarted.confirm_lease_for_commit(lease.lease_id, target, now_ms=1_030_000)
    assert committing.state == "committing"

    # 2. Non-expiring committing invariant: GC fence denied even far past expires_at_ms!
    assert restarted.acquire_gc_fence(target, fence_owner="gc-1", now_ms=9_999_999) is False

    # 3. Clearing crashed committing leases only works for verified dead container IDs.
    assert (
        restarted.clear_crashed_committing_leases(
            deployment_id=target.deployment_id,
            operator_id=target.operator_id,
            dead_container_instance_ids={"ctr-other"},
        )
        == 0
    )
    assert (
        restarted.clear_crashed_committing_leases(
            deployment_id=target.deployment_id,
            operator_id=target.operator_id,
            dead_container_instance_ids={"ctr-1"},
        )
        == 1
    )

    # 4. Expired active lease -> GC acquires fence -> resumed publisher fails with BlobLeaseExpired.
    l2 = restarted.acquire_lease(
        target, owner_container_instance_id="ctr-2", ttl_seconds=10, now_ms=2_000_000
    )
    assert restarted.acquire_gc_fence(target, fence_owner="gc-2", now_ms=2_020_000) is True
    with pytest.raises(BlobLeaseExpired):
        restarted.confirm_lease_for_commit(l2.lease_id, target, now_ms=2_025_000)
    assert restarted.release_gc_fence(target, fence_owner="gc-2") is True


def test_rate_limiter_policy_reload_and_30d_rollup_alerts(tmp_path):
    op_a = str(uuid4())
    policy_file = tmp_path / "blob-proxy-policy.json"
    policy_file.write_text(
        json.dumps(
            {
                "uploads_per_minute": 2,
                "operator_overrides": {op_a: {"uploads_per_minute": 1}},
            }
        ),
        encoding="utf-8",
    )
    loader = ReloadablePolicyLoader(policy_file)
    assert loader.get().effective_for(op_a).uploads_per_minute == 1

    # Rate limit enforcement through harness.
    deployment_id, ws_a = str(uuid4()), str(uuid4())
    uid = os.getuid()
    with TemporaryDirectory(dir="/tmp", prefix="epm-r-") as td:
        harness = start_local_blob_storage_harness(
            Path(td),
            HarnessConfig(
                deployment_id=deployment_id,
                principals={
                    uid: BlobCallerPrincipal(
                        uid=uid,
                        deployment_id=deployment_id,
                        operator_id=op_a,
                        workspace_id=ws_a,
                        namespace_prefix=evidence_prefix(deployment_id, op_a),
                        allowed_key_refs=frozenset({OPERATOR_KEY_REF}),
                    )
                },
                assigned_operators={op_a},
                policy=BlobProxyPolicy(
                    uploads_per_minute=2,
                    operator_overrides={op_a: OperatorPolicyOverride(uploads_per_minute=1)},
                ),
            ),
        )
        try:
            d1 = hashlib.sha256(b"one").hexdigest()
            d2 = hashlib.sha256(b"two").hexdigest()
            harness.proxy_client.put_blob(d1, content_length=3, chunks=(b"one",))
            with pytest.raises(BlobRateLimited) as exc_info:
                harness.proxy_client.put_blob(d2, content_length=3, chunks=(b"two",))
            assert exc_info.value.retry_after_seconds >= 1
        finally:
            harness.close()

    # 30-day rolling UTC daily rollup alerts & heartbeat staleness.
    metrics = TransferMetricsStore(tmp_path / "metrics.sqlite")
    policy = BlobProxyPolicy()
    metrics.record_transfer(
        operator_id=op_a,
        transfer_leg="gce_out_tunnel_download_bytes",
        byte_count=260 * 1024**3,
        utc_day="2026-11-01",
    )
    metrics.record_transfer(
        operator_id=op_a,
        transfer_leg="r2_inbound_read_bytes",
        byte_count=2_000 * 1024**3,  # Non-billable internal read must NOT trigger outbound alert!
        utc_day="2026-12-05",
    )
    # Within 30 UTC days of 2026-11-01 (2026-11-30 is day 30): soft_250gib fires.
    a1 = metrics.evaluate_fair_use_alerts(
        op_a, dedup_bytes=120_000_000_000, policy=policy, as_of_utc_date="2026-11-30"
    )
    assert a1.egress_30d_alert == "soft_250gib"
    assert a1.storage_alert == "soft_100gb"

    # Once 2026-11-01 ages out (2026-12-05): egress alert auto-clears despite 2 TiB inbound read.
    a2 = metrics.evaluate_fair_use_alerts(
        op_a, dedup_bytes=550_000_000_000, policy=policy, as_of_utc_date="2026-12-05"
    )
    assert a2.egress_30d_alert is None
    assert a2.storage_alert == "high_500gb"

    # Heartbeat staleness (> 1 hour).
    metrics.record_heartbeat("epm-blob-proxy", now_ms=10_000)
    assert metrics.stale_emitters(now_ms=10_000 + 3500 * 1000) == []
    assert metrics.stale_emitters(now_ms=10_000 + 3700 * 1000) == ["epm-blob-proxy"]


def test_inventory_peer_resolver_and_systemd_unit_isolation(tmp_path):
    deployment_id, op_a, ws_a = str(uuid4()), str(uuid4()), str(uuid4())
    inv_path = (tmp_path / "inventory.sqlite").resolve()
    _seed_inventory(
        inv_path,
        deployment_id=deployment_id,
        operator_id=op_a,
        workspace_id=ws_a,
        host_uid=20001,
    )
    resolver = BlobPeerResolver(
        inv_path,
        expected_deployment_id=deployment_id,
        application_directory=application_root(),
        operator_key_refs={OPERATOR_KEY_REF},
    )
    principal = resolver.resolve(20001)
    assert principal.operator_id == op_a
    # Admin or unknown UID is unconditionally denied.
    with pytest.raises(BlobProxyDenied):
        resolver.resolve(99999)

    verifier = InventoryOperatorVerifier(
        inv_path, expected_deployment_id=deployment_id, application_directory=application_root()
    )
    verifier.verify_operator_assigned(op_a)
    with pytest.raises(BlobProxyDenied):
        verifier.verify_operator_assigned(str(uuid4()))

    # Systemd unit hardening checks.
    issuer_unit = service_unit("r2_cred_issuer")
    assert "User=epm-r2-cred-issuer" in issuer_unit
    assert "LoadCredential=r2-parent.json:" in issuer_unit
    assert "LoadCredential=worker-signing.key:" in issuer_unit
    assert "NoNewPrivileges=yes" in issuer_unit
    assert "CapabilityBoundingSet=\n" in issuer_unit

    proxy_unit = service_unit("blob_proxy")
    assert "User=epm-blob-proxy" in proxy_unit
    assert "LoadCredential=" not in proxy_unit
    assert "-/run/credentials/epm-r2-cred-issuer.service" in proxy_unit
    assert "Requires=epm-r2-cred-issuer.service" in proxy_unit
