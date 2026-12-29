"""Focused verification tests for STORAGE-001.4 and all 11 review findings:
- Fenced epm-evidence-gc (fail-closed DB layout resolution incl. flat layout, CLI + timer)
- Verified deployment-scoped true erasure (migrated host-inventory, binding-derived trees,
  pre-mutation containment/symlink checks, required durable receipt + partial-write retry)
- AdmittedWorkspacePolicy (unmetered_fair_use & unit_limited null usable_bytes) + >50 MB
- Flat r2-sqlite-v1 capacity profile in candidate_onboarding.py + free_sizing_actor.py import
- Exact unrounded budget thresholds (1 cent below & at 80%/100%) + periodic alert publication
"""

from __future__ import annotations

from contextlib import closing
from decimal import Decimal
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.files.infrastructure.upload_scratch import UploadScratchPool
from app.modules.host_agent.application.capacity import CandidateCapacityProfile, Resources
from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.host_agent.infrastructure.blob_contracts import (
    ERASURE_ACTIONS,
    GC_ACTIONS,
    BlobLeaseExpired,
    BlobProxyDenied,
    R2ScopedCredentials,
    backup_prefix,
    evidence_prefix,
)
from app.modules.host_agent.infrastructure.blob_metrics import TransferMetricsStore
from app.modules.host_agent.infrastructure.blob_reservations import (
    BlobReservationStore,
    LeaseTarget,
)
from app.modules.host_agent.infrastructure.evidence_erasure import (
    ErasureFailed,
    ErasureReceipt,
    ErasureRunnerConfig,
    EvidenceErasureRunner,
    resolve_erasure_target_from_inventory,
    run_erasure_cli,
)
from app.modules.host_agent.infrastructure.evidence_gc import (
    EvidenceGcRunner,
    GcObjectEntry,
    GcPolicyConfig,
    OperatorGcTarget,
    build_cli_parser,
    run_gc_cli,
)
from app.modules.host_agent.infrastructure.evidence_gc_reader import (
    GcInventoryReaderHandler,
    GcInventoryReaderServer,
)
from app.modules.host_agent.infrastructure.host_services import (
    EVIDENCE_GC_READER_UID,
    EVIDENCE_GC_UID,
    R2_CRED_ISSUER_UID,
    service_unit,
)
from app.modules.host_agent.infrastructure.stop_registry import StopRegistry
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    ApplyPolicy,
)
from app.modules.hosted_access.infrastructure.schema_store import DisabledAccessMetadata
from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.hosted_admin.infrastructure.capacity_store import (
    R2_SQLITE_V1_CONTROL_BYTES,
    R2_SQLITE_V1_CONTROL_INODES,
    R2_SQLITE_V1_PROFILE_REF,
    R2_SQLITE_V1_PROFILE_REVISION,
    R2_SQLITE_V1_SCRATCH_BYTES,
    R2_SQLITE_V1_SCRATCH_INODES,
    R2_SQLITE_V1_TOTAL_BYTES,
    R2_SQLITE_V1_TOTAL_INODES,
    R2_SQLITE_V1_WORKSPACE_BYTES,
    R2_SQLITE_V1_WORKSPACE_INODES,
    bootstrap_r2_sqlite_v1_capacity_profile,
)
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    UNMETERED_STORAGE_MODE,
    bootstrap_pilot_v1_policy,
)
from app.modules.hosted_admin.api.router import (
    DEFAULT_STORAGE_BUDGET_BADGE_PATH,
    build_admin_lite_router,
)
from app.modules.hosted_admin.infrastructure.storage_alert_collectors import (
    build_collectors_cli_parser,
    run_collectors_cli,
)
from app.modules.hosted_admin.infrastructure.storage_alerts import (
    GROWTH_100_BUDGET_ENVELOPE,
    PILOT_0_BUDGET_ENVELOPE,
    CombinedGrossSpendInput,
    build_storage_alerts_cli_parser,
    evaluate_combined_gross_budget,
    load_storage_budget_badge,
    run_storage_alerts_cli,
    write_deployment_id_file,
)
from app.modules.workspace.infrastructure.r2_recovery import (
    EVIDENCE_REFS_FILENAME,
    EvidenceRefInventoryStore,
    InventoryScope,
    RestoreHeadroomRequest,
    preflight_restore_headroom,
)
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

MIB = 1024 * 1024
GIB = 1024 * 1024 * 1024
GB = 1_000_000_000


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _init_business_db(db_path: Path, digests: list[str], *, complete: bool = True) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "CREATE TABLE file_records (id TEXT PRIMARY KEY, content_sha256 TEXT NOT NULL)"
        )
        if complete:
            conn.execute(
                "CREATE TABLE file_content_locations ("
                "file_id TEXT PRIMARY KEY, storage_provider TEXT NOT NULL, r2_object_key TEXT)"
            )
            for digest in digests:
                fid = str(uuid4())
                conn.execute("INSERT INTO file_records VALUES (?, ?)", (fid, digest))
                conn.execute(
                    "INSERT INTO file_content_locations VALUES (?, 'r2', ?)",
                    (fid, f"deployments/x/operators/y/blobs/{digest}"),
                )
        conn.commit()


def _seed_migrated_inventory(
    inv_db: Path,
    *,
    dep_id: str,
    op_id: str,
    ws_id: str,
    uid: int = 100001,
    container_ref: str | None = None,
) -> str:
    inv_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fresh = not inv_db.exists()
    if fresh:
        initialize_store(
            HostedStore.HOST_INVENTORY, inv_db, application_directory=application_root()
        )
    bid = str(uuid4())
    eng = create_sqlite_engine(inv_db)
    try:
        with immediate_transaction(eng) as conn:
            if fresh:
                conn.execute(
                    text(
                        "INSERT INTO host_identity ("
                        "id, host_id, deployment_id, filesystem_identity, agent_contract_version, created_at"
                        ") VALUES (1, :hid, :dep, 'gcp-data:test', 'host-agent-v1', 1000)"
                    ),
                    {"hid": str(uuid4()), "dep": dep_id},
                )
            conn.execute(
                text(
                    "INSERT INTO operator_principals ("
                    "operator_id, workspace_id, host_uid, host_gid, assigned_at, "
                    "retired_at, cleanup_verified_at, revision"
                    ") VALUES (:op, :ws, :uid, :gid, 1000, NULL, NULL, 1)"
                ),
                {"op": op_id, "ws": ws_id, "uid": uid, "gid": uid},
            )
            conn.execute(
                text(
                    "INSERT INTO resource_bindings ("
                    "binding_id, operator_id, workspace_id, resource_generation, role, "
                    "workspace_relative_ref, access_relative_ref, scratch_relative_ref, "
                    "container_ref, image_digest, "
                    "workspace_byte_ceiling, workspace_inode_ceiling, "
                    "control_byte_ceiling, control_inode_ceiling, "
                    "scratch_byte_ceiling, scratch_inode_ceiling, "
                    "state, provision_operation_id, last_verified_at, revision"
                    ") VALUES ("
                    ":bid, :op, :ws, 1, 'active', "
                    ":ws_ref, :ctrl_ref, :scr_ref, :cref, :img, "
                    ":wb, :wi, :cb, :ci, :sb, :si, 'running', :pop, 1000, 1)"
                ),
                {
                    "bid": bid,
                    "op": op_id,
                    "ws": ws_id,
                    "ws_ref": f"workspace:{op_id}",
                    "ctrl_ref": f"control:{op_id}",
                    "scr_ref": f"scratch:{op_id}",
                    "cref": container_ref,
                    "img": "a" * 64,
                    "wb": R2_SQLITE_V1_WORKSPACE_BYTES,
                    "wi": R2_SQLITE_V1_WORKSPACE_INODES,
                    "cb": R2_SQLITE_V1_CONTROL_BYTES,
                    "ci": R2_SQLITE_V1_CONTROL_INODES,
                    "sb": R2_SQLITE_V1_SCRATCH_BYTES,
                    "si": R2_SQLITE_V1_SCRATCH_INODES,
                    "pop": str(uuid4()),
                },
            )
    finally:
        eng.dispose()
    return bid


class _FakeGcStorage:
    def __init__(self) -> None:
        self.objects: dict[str, GcObjectEntry] = {}
        self.deleted: list[str] = []

    def put(self, key: str, last_modified_ms: int, size_bytes: int = 1024) -> None:
        self.objects[key] = GcObjectEntry(
            key=key, last_modified_epoch_ms=last_modified_ms, size_bytes=size_bytes
        )

    def list_objects(self, _creds: R2ScopedCredentials, prefix: str) -> list[GcObjectEntry]:
        return [obj for k, obj in sorted(self.objects.items()) if k.startswith(prefix)]

    def delete_object(self, _creds: R2ScopedCredentials, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)


class _FakeGcCredPort:
    def __init__(self, dep_id: str) -> None:
        self.dep_id = dep_id

    def mint_gc_credentials(self, operator_id: str) -> R2ScopedCredentials:
        return R2ScopedCredentials(
            bucket="epm-evidence",
            endpoint_url="https://r2.example.invalid",
            prefix=evidence_prefix(self.dep_id, operator_id),
            actions=GC_ACTIONS,
            access_key_id="ak",
            secret_access_key="sk",
            session_token="st",
            issued_at=1_000_000,
            expires_at=9_999_999_999,
        )


def _setup_gc_env(tmp_path: Path, *, active_ref: str = "live"):
    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    data_root = tmp_path / "data"
    ws_dir = data_root / "workspace" / op_id
    ctrl_dir = data_root / "control" / op_id
    ws_dir.mkdir(mode=0o700, parents=True)
    ctrl_dir.mkdir(mode=0o700, parents=True)
    rec_db = ctrl_dir / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())
    rec_engine = create_sqlite_engine(rec_db)
    with immediate_transaction(rec_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta ("
                "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                ") VALUES (1, :ws, :dep, 1, 1, :aref, 'kms:test', 'epm/demo', 1)"
            ),
            {"ws": ws_id, "dep": f"dep:{dep_id}", "aref": active_ref},
        )
    signer = Ed25519PrivateKey.generate()
    scope = InventoryScope(dep_id, op_id, ws_id)
    inv_store = EvidenceRefInventoryStore(
        rec_engine,
        scope=scope,
        output_path=ctrl_dir / EVIDENCE_REFS_FILENAME,
        signer_key=signer,
    )
    res_store = BlobReservationStore(tmp_path / "blob-reservations.sqlite")
    return {
        "dep_id": dep_id,
        "op_id": op_id,
        "ws_id": ws_id,
        "data_root": data_root,
        "ws_dir": ws_dir,
        "ctrl_dir": ctrl_dir,
        "rec_engine": rec_engine,
        "inv_store": inv_store,
        "res_store": res_store,
        "signer": signer,
    }


def test_fenced_gc_races_fail_closed_db_layouts_and_cli(tmp_path):
    """Findings #1 & #2: fail-closed active/prior/flat DB resolution, GC races, and real CLI."""
    env = _setup_gc_env(tmp_path)
    dep_id, op_id, ws_id = env["dep_id"], env["op_id"], env["ws_id"]
    now_ms = 20 * 86400 * 1000
    old_ts = now_ms - (8 * 86400 * 1000)
    fresh_ts = now_ms - (2 * 86400 * 1000)

    sha_live = _sha("live-committed")
    sha_prior = _sha("prior-incarnation-unique")
    sha_orphan_old = _sha("uncommitted-old-orphan")
    sha_orphan_fresh = _sha("uncommitted-fresh-orphan")
    sha_paused_expired = _sha("paused-past-expiry")
    sha_committing_live = _sha("committing-live-container")
    sha_committing_dead = _sha("committing-crashed-container")

    # Flat layout for active live DB (supported by hosted_recovery._business_db_path)!
    _init_business_db(env["ws_dir"] / "live" / "property-management.sqlite", [sha_live])
    _init_business_db(
        env["ws_dir"] / "prior-1" / "database" / "property-management.sqlite", [sha_prior]
    )
    with immediate_transaction(env["rec_engine"]) as conn:
        env["inv_store"].record_capture_commit(conn, "op-init", "pt-init", [], now_ms)
    env["inv_store"].publish_signed_snapshot(now_ms)

    prefix = evidence_prefix(dep_id, op_id)
    storage = _FakeGcStorage()
    for sha, ts in (
        (sha_live, old_ts),
        (sha_prior, old_ts),
        (sha_orphan_old, old_ts),
        (sha_orphan_fresh, fresh_ts),
        (sha_paused_expired, old_ts),
        (sha_committing_live, old_ts),
        (sha_committing_dead, old_ts),
    ):
        storage.put(prefix + sha, ts)

    l_expired = env["res_store"].acquire_lease(
        LeaseTarget(dep_id, op_id, sha_paused_expired),
        owner_container_instance_id="ctr-live",
        ttl_seconds=10,
        now_ms=now_ms - 60_000,
    )
    l_comm_live = env["res_store"].acquire_lease(
        LeaseTarget(dep_id, op_id, sha_committing_live),
        owner_container_instance_id="ctr-live",
        ttl_seconds=10,
        now_ms=now_ms - 60_000,
    )
    env["res_store"].confirm_lease_for_commit(
        l_comm_live.lease_id,
        LeaseTarget(dep_id, op_id, sha_committing_live),
        now_ms=now_ms - 55_000,
    )
    l_comm_dead = env["res_store"].acquire_lease(
        LeaseTarget(dep_id, op_id, sha_committing_dead),
        owner_container_instance_id="ctr-crashed-old",
        ttl_seconds=10,
        now_ms=now_ms - 60_000,
    )
    env["res_store"].confirm_lease_for_commit(
        l_comm_dead.lease_id,
        LeaseTarget(dep_id, op_id, sha_committing_dead),
        now_ms=now_ms - 55_000,
    )

    restarted_res_store = BlobReservationStore(tmp_path / "blob-reservations.sqlite")
    runner = EvidenceGcRunner(
        reservations=restarted_res_store,
        cred_port=_FakeGcCredPort(dep_id),
        storage=storage,
        policy=GcPolicyConfig(),
    )
    target = OperatorGcTarget(
        deployment_id=dep_id,
        operator_id=op_id,
        workspace_id=ws_id,
        workspace_dir=env["ws_dir"],
        control_dir=env["ctrl_dir"],
        recovery_public_key=env["signer"].public_key(),
        live_container_instance_ids=frozenset({"ctr-live"}),
    )
    report = runner.sweep_operator(target, now_ms=now_ms)
    assert report.aborted_reason is None
    assert set(report.deleted_digests) == {sha_orphan_old, sha_paused_expired, sha_committing_dead}
    assert (prefix + sha_live) in storage.objects  # Flat-layout live DB blob survived!
    assert (prefix + sha_prior) in storage.objects  # prior-1 blob survived!
    assert (prefix + sha_orphan_fresh) in storage.objects
    assert (prefix + sha_committing_live) in storage.objects

    with pytest.raises(BlobLeaseExpired):
        restarted_res_store.confirm_lease_for_commit(
            l_expired.lease_id, LeaseTarget(dep_id, op_id, sha_paused_expired), now_ms=now_ms + 1000
        )

    # Finding #1a: Incomplete prior-2 DB (missing file_content_locations) -> 0 deletes!
    sha_guard = _sha("must-not-delete-on-bad-db")
    storage.put(prefix + sha_guard, old_ts)
    _init_business_db(
        env["ws_dir"] / "prior-2" / "database" / "property-management.sqlite", [], complete=False
    )
    bad_prior = runner.sweep_operator(target, now_ms=now_ms)
    assert bad_prior.aborted_reason is not None
    assert "missing evidence tables" in bad_prior.aborted_reason
    assert (prefix + sha_guard) in storage.objects
    (env["ws_dir"] / "prior-2" / "database" / "property-management.sqlite").unlink()
    (env["ws_dir"] / "prior-2" / "database").rmdir()
    (env["ws_dir"] / "prior-2").rmdir()

    # Finding #1b: Missing active live DB -> 0 deletes!
    active_flat = env["ws_dir"] / "live" / "property-management.sqlite"
    backup_bytes = active_flat.read_bytes()
    active_flat.unlink()
    missing_active = runner.sweep_operator(target, now_ms=now_ms)
    assert missing_active.aborted_reason is not None
    assert "Required active business DB is missing" in missing_active.aborted_reason
    assert (prefix + sha_guard) in storage.objects
    active_flat.write_bytes(backup_bytes)

    # Finding #2: Actual run_gc_cli() against a migrated host-inventory DB!
    inv_db = tmp_path / "inventory" / "inventory.sqlite"
    _seed_migrated_inventory(inv_db, dep_id=dep_id, op_id=op_id, ws_id=ws_id)
    pub_pem = tmp_path / "recovery.pub"
    pub_pem.write_bytes(
        env["signer"].public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    )
    cli_argv = [
        "--inventory",
        str(inv_db),
        "--cred-issuer-socket",
        str(tmp_path / "unused.sock"),
        "--reservations-db",
        str(tmp_path / "blob-reservations.sqlite"),
        "--data-root",
        str(env["data_root"]),
        "--recovery-public-key",
        str(pub_pem),
        "--now-ms",
        str(now_ms),
    ]
    rc_ok = run_gc_cli(cli_argv, cred_port=_FakeGcCredPort(dep_id), storage=storage)
    assert rc_ok == 0
    assert (prefix + sha_guard) not in storage.objects  # CLI actually ran the sweep!

    # Blocked sweep (reconciliation_required == 1) surfaces non-zero exit code!
    storage.put(prefix + sha_guard, old_ts)
    env["inv_store"].mark_reconciliation_required(now_ms)
    rc_blocked = run_gc_cli(cli_argv, cred_port=_FakeGcCredPort(dep_id), storage=storage)
    assert rc_blocked == 1
    assert (prefix + sha_guard) in storage.objects

    env["rec_engine"].dispose()


def test_verified_erasure_migrated_inventory_binding_guards_and_durable_receipt(
    tmp_path, monkeypatch
):
    """Findings #3, #4 & #5: migrated inventory lookup, pre-mutation guards, required receipt & retry."""
    dep_id, other_dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    data_root = tmp_path / "data"
    inv_db = tmp_path / "inventory" / "inventory.sqlite"
    _seed_migrated_inventory(inv_db, dep_id=dep_id, op_id=op_id, ws_id=ws_id)

    admin_db = tmp_path / "admin" / "admin.sqlite"
    admin_db.parent.mkdir(mode=0o700, parents=True)
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=application_root())
    admin_eng = create_sqlite_engine(admin_db)
    with immediate_transaction(admin_eng) as conn:
        conn.execute(
            text(
                "INSERT INTO control_meta "
                "(id, deployment_id, public_base_domain, login_origin, registry_generation, created_at) "
                "VALUES (1, :dep, 'demo.example.invalid', 'https://login.example.invalid', 1, 1000)"
            ),
            {"dep": dep_id},
        )
        pol, _ = bootstrap_pilot_v1_policy(
            conn, created_at=1000, application_directory=application_root()
        )
        conn.execute(
            text(
                "INSERT INTO operators ("
                "operator_id, workspace_id, display_name, invited_email, email_key, workspace_slug, "
                "issuer, subject, desired_policy_id, desired_access, setup_state, support_contact, "
                "access_epoch, revision, created_at, updated_at, retired_at"
                ") VALUES ("
                ":op, :ws, 'Demo Op', 'a@b.test', 'iss:a@b.test', 'demo-op', 'iss', 'sub-1', "
                ":pid, 'retired', 'retired', 'support@b.test', 1, 1, 1000, 1000, 1000)"
            ),
            {"op": op_id, "ws": ws_id, "pid": pol.policy_id},
        )
    admin_eng.dispose()

    target = resolve_erasure_target_from_inventory(inv_db, op_id, data_root=data_root)
    assert target.namespaces.evidence_prefix == evidence_prefix(dep_id, op_id)
    assert target.namespaces.backup_prefix == backup_prefix(dep_id, op_id)

    (target.host_trees.workspace_dir / "prior-1").mkdir(parents=True)
    (target.host_trees.workspace_dir / "prior-1" / "db.sqlite").write_bytes(b"prior")
    target.host_trees.control_dir.mkdir(parents=True)
    (target.host_trees.control_dir / "recovery.sqlite").write_bytes(b"rec")
    target.host_trees.scratch_dir.mkdir(parents=True)

    ev_target = target.namespaces.evidence_prefix + _sha("target-ev")
    bk_target = target.namespaces.backup_prefix + "manifests/pt1.json.enc"
    ev_neighbor = evidence_prefix(other_dep_id, op_id) + _sha("neighbor-ev")
    bk_neighbor = backup_prefix(other_dep_id, op_id) + "manifests/pt1.json.enc"
    buckets = {"epm-evidence": {ev_target, ev_neighbor}, "epm-backups": {bk_target, bk_neighbor}}

    delete_calls: list[list[str]] = []

    class _FakeErasureStorage:
        def list_keys(self, creds: R2ScopedCredentials, prefix: str) -> list[str]:
            return sorted(k for k in buckets[creds.bucket] if k.startswith(prefix))

        def delete_keys(self, creds: R2ScopedCredentials, keys: list[str]) -> int:
            delete_calls.append(list(keys))
            for k in keys:
                assert k.startswith(creds.prefix)
                buckets[creds.bucket].discard(k)
            return len(keys)

    class _FakeErasureCreds:
        def mint_erasure_credentials(self, operator_id: str):
            return (
                R2ScopedCredentials(
                    bucket="epm-evidence",
                    endpoint_url="https://r2.example.invalid",
                    prefix=evidence_prefix(dep_id, operator_id),
                    actions=ERASURE_ACTIONS,
                    access_key_id="ak",
                    secret_access_key="sk",
                    session_token="st",
                    issued_at=1_000_000,
                    expires_at=9_999_999_999,
                ),
                R2ScopedCredentials(
                    bucket="epm-backups",
                    endpoint_url="https://r2.example.invalid",
                    prefix=backup_prefix(dep_id, operator_id),
                    actions=ERASURE_ACTIONS,
                    access_key_id="ak",
                    secret_access_key="sk",
                    session_token="st",
                    issued_at=1_000_000,
                    expires_at=9_999_999_999,
                ),
            )

    # Finding #4: Seed a SECOND valid operator B under the SAME data_root; binding mismatch must do 0 deletes!
    op_b, ws_b = str(uuid4()), str(uuid4())
    binding_b = _seed_migrated_inventory(inv_db, dep_id=dep_id, op_id=op_b, ws_id=ws_b, uid=100002)
    target_b = resolve_erasure_target_from_inventory(inv_db, op_b, data_root=data_root)
    target_b.host_trees.workspace_dir.mkdir(parents=True)
    (target_b.host_trees.workspace_dir / "keep.txt").write_bytes(b"operator-b-data")

    # Inject failure AFTER inventory.sqlite commits cleanup_verified_at, before admin_audit commits!
    fail_admin_once = [True]

    def _flaky_admin_writer(adm_db: Path, rec: ErasureReceipt, stable_ts: int, actor: str) -> None:
        if fail_admin_once[0]:
            fail_admin_once[0] = False
            raise RuntimeError("Simulated admin_audit failure after inventory commit")
        from app.modules.host_agent.infrastructure.evidence_erasure import (
            _persist_admin_erasure_audit,
        )

        _persist_admin_erasure_audit(adm_db, rec, stable_ts=stable_ts, actor_ref=actor)

    runner = EvidenceErasureRunner(
        ErasureRunnerConfig(
            inventory_db=inv_db,
            admin_db=admin_db,
            data_root=data_root,
            cred_port=_FakeErasureCreds(),
            storage=_FakeErasureStorage(),
            fence_and_drain=lambda _ns: None,
            admin_audit_writer=_flaky_admin_writer,
        )
    )
    erasure_op_id = str(uuid4())

    # Pairing operator A with operator B's valid binding_id under the same root fails BEFORE any mutation!
    with pytest.raises(ErasureFailed, match="Binding mismatch"):
        runner.erase_operator(
            operator_id=op_id,
            operation_id=erasure_op_id,
            expected_binding_id=binding_b,
            now_ms=2000,
        )
    assert ev_target in buckets["epm-evidence"]  # Zero remote deletes!
    assert target.host_trees.workspace_dir.exists()  # Operator A untouched!
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()  # Operator B untouched!

    # Finding #5: Failure AFTER inventory commit keeps completion pending; retry preserves exact stable timestamp & 1 audit row!
    with pytest.raises(RuntimeError, match="Simulated admin_audit failure after inventory commit"):
        runner.erase_operator(operator_id=op_id, operation_id=erasure_op_id, now_ms=2000)
    with closing(sqlite3.connect(inv_db)) as conn:
        assert (
            conn.execute(
                "SELECT cleanup_verified_at FROM operator_principals WHERE operator_id = ?",
                (op_id,),
            ).fetchone()[0]
            == 2000
        )
    with closing(sqlite3.connect(admin_db)) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM admin_audit WHERE operator_id = ?", (op_id,)
            ).fetchone()[0]
            == 0
        )

    # Finding #5: run_erasure_cli requires --stops-dir & protected container_ref (0 deletes)!
    stops_dir = tmp_path / "stops"
    stops_dir.mkdir(mode=0o700)
    os.chmod(stops_dir, 0o700)
    delete_calls_before_guard = len(delete_calls)
    with pytest.raises(ErasureFailed, match="Protected inventory resource_bindings.container_ref"):
        run_erasure_cli(
            [
                "--operator-id",
                op_b,
                "--operation-id",
                str(uuid4()),
                "--binding-id",
                binding_b,
                "--stops-dir",
                str(stops_dir),
                "--inventory",
                str(inv_db),
                "--admin-db",
                str(admin_db),
                "--data-root",
                str(data_root),
                "--cred-issuer-socket",
                str(tmp_path / "unused.sock"),
                "--now-ms",
                "2500",
            ],
            cred_port=_FakeErasureCreds(),
            storage=_FakeErasureStorage(),
        )
    assert len(delete_calls) == delete_calls_before_guard
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()

    # Bind container_ref on operator B to test mismatched --container-name, failed inspect, & unknown state!
    op_b_container = f"epm-op-{op_b}"
    with closing(sqlite3.connect(inv_db)) as conn:
        conn.execute(
            "UPDATE resource_bindings SET container_ref = ? WHERE binding_id = ?",
            (op_b_container, binding_b),
        )
        conn.commit()
    base_b_argv = [
        "--operator-id",
        op_b,
        "--operation-id",
        str(uuid4()),
        "--binding-id",
        binding_b,
        "--stops-dir",
        str(stops_dir),
        "--inventory",
        str(inv_db),
        "--admin-db",
        str(admin_db),
        "--data-root",
        str(data_root),
        "--cred-issuer-socket",
        str(tmp_path / "unused.sock"),
        "--now-ms",
        "2500",
    ]
    # 5a. Typo / mismatched --container-name must NOT override protected inventory container_ref!
    with pytest.raises(ErasureFailed, match="does not match protected inventory container_ref"):
        run_erasure_cli(
            [*base_b_argv, "--container-name", "epm-op-typo"],
            cred_port=_FakeErasureCreds(),
            storage=_FakeErasureStorage(),
        )
    assert len(delete_calls) == delete_calls_before_guard
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()

    # 5b. Failed inspect / stop ("daemon unavailable", exit 1) -> fails closed with 0 deletes!
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess([], 1, "", "daemon unavailable"),
    )
    with pytest.raises(ErasureFailed, match="daemon unavailable"):
        run_erasure_cli(
            [*base_b_argv, "--container-name", op_b_container],
            cred_port=_FakeErasureCreds(),
            storage=_FakeErasureStorage(),
        )
    assert len(delete_calls) == delete_calls_before_guard
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()

    # 5c. Unknown/unconfirmed post-stop state ("restarting|false") -> fails closed with 0 deletes!
    def _mock_unknown_state(cmd, **_kw):
        if "inspect" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "restarting|false\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _mock_unknown_state)
    with pytest.raises(ErasureFailed, match="confirmed stopped state"):
        run_erasure_cli(
            [*base_b_argv, "--container-name", op_b_container],
            cred_port=_FakeErasureCreds(),
            storage=_FakeErasureStorage(),
        )
    assert len(delete_calls) == delete_calls_before_guard
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()

    # 5d. Explicit start attempted AFTER shutdown confirmation while deletion is paused MUST fail!
    def _mock_clean_stop(cmd, **_kw):
        if "inspect" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "exited|false\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", _mock_clean_stop)
    stop_reg = StopRegistry(stops_dir)
    start_blocked = [False]

    class _PausingErasureStorage(_FakeErasureStorage):
        def list_keys(self, creds: R2ScopedCredentials, prefix: str) -> list[str]:
            if not start_blocked[0]:
                # Simulate an explicit HostAgent/NativeEffects start via StopRegistry.starting()
                # right after shutdown confirmation while deletion is paused!
                class _StubAlloc:
                    binding_id = binding_b
                    image_digest = "a" * 64
                    host_uid = 100002
                    host_gid = 100002

                with stop_reg.owner_lease() as ready:
                    ready()
                    with pytest.raises(HostAgentDenied):
                        with stop_reg.starting(object(), _StubAlloc(), {"Id": "b" * 64}):
                            pass  # pragma: no cover
                start_blocked[0] = True
                raise RuntimeError("Paused deletion after verifying start fence")
            return super().list_keys(creds, prefix)

    with pytest.raises(RuntimeError, match="Paused deletion"):
        run_erasure_cli(
            [*base_b_argv, "--container-name", op_b_container],
            cred_port=_FakeErasureCreds(),
            storage=_PausingErasureStorage(),
        )
    assert start_blocked[0] is True
    assert stop_reg.is_erasure_fenced(binding_b) is True
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()
    monkeypatch.undo()

    # Retry with a LATER clock (2500) via production run_erasure_cli -> replays ONLY missing admin_audit
    # from persisted host_receipts with 0 further delete calls and original deleted counts preserved!
    delete_calls_before_retry = len(delete_calls)
    drain_calls: list[str] = []
    rc = run_erasure_cli(
        [
            "--operator-id",
            op_id,
            "--operation-id",
            erasure_op_id,
            "--binding-id",
            target.binding_id,
            "--stops-dir",
            str(stops_dir),
            "--inventory",
            str(inv_db),
            "--admin-db",
            str(admin_db),
            "--data-root",
            str(data_root),
            "--cred-issuer-socket",
            str(tmp_path / "unused.sock"),
            "--now-ms",
            "2500",
        ],
        cred_port=_FakeErasureCreds(),
        storage=_FakeErasureStorage(),
        fence_and_drain=lambda ns: drain_calls.append(ns.operator_id),
    )
    assert rc == 0
    assert len(delete_calls) == delete_calls_before_retry  # 0 further deletes on replay!
    assert drain_calls == []  # No redundant drain on receipt-only replay!
    assert buckets["epm-evidence"] == {ev_neighbor}
    assert buckets["epm-backups"] == {bk_neighbor}
    assert (target_b.host_trees.workspace_dir / "keep.txt").exists()  # Operator B still untouched!
    with closing(sqlite3.connect(inv_db)) as conn:
        assert (
            conn.execute(
                "SELECT cleanup_verified_at FROM operator_principals WHERE operator_id = ?",
                (op_id,),
            ).fetchone()[0]
            == 2000
        )
    with closing(sqlite3.connect(admin_db)) as conn:
        rows = conn.execute(
            "SELECT action, recorded_at, safe_facts_json FROM admin_audit WHERE operator_id = ?",
            (op_id,),
        ).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "erasure_verified"
        assert rows[0][1] == 2000
        facts = json.loads(rows[0][2])
        assert facts["erasure_verified_at_ms"] == 2000
        assert facts["deleted_evidence_objects"] == 1  # Original deleted counts preserved!
        assert facts["deleted_backup_objects"] == 1
        assert facts["remaining_evidence_objects"] == 0
        assert facts["remaining_backup_objects"] == 0


def test_policy_null_limit_across_both_modes_and_above_50mb_workspace(tmp_path):
    """SUB-001 & STORAGE-001.4: unmetered_fair_use rejects positive usable_bytes and unit_limited is removed."""
    for mode in ("unmetered_fair_use", "unit_limited"):
        with pytest.raises(ValidationError):
            AdmittedWorkspacePolicy(
                policy_id=str(uuid4()),
                plan_code="pilot",
                policy_version=1,
                max_units=None,
                storage_mode=mode,
                usable_bytes=50_000_000,
                subscription_lifecycle="active",
                subscription_effective_at=1000,
                subscription_expires_at=None,
                policy_revision=1,
                admission_hash="a" * 64,
            )
        with pytest.raises(ValidationError):
            ApplyPolicy(
                binding_id=str(uuid4()),
                resource_generation=1,
                policy_id=str(uuid4()),
                plan_code="pilot",
                policy_version=1,
                max_units=None,
                storage_mode=mode,
                usable_bytes=50_000_000,
                subscription_lifecycle="active",
                subscription_effective_at=1000,
                subscription_expires_at=None,
                policy_revision=2,
                admission_hash="a" * 64,
            )
        with pytest.raises(ValidationError):
            DisabledAccessMetadata(
                deployment_id=str(uuid4()),
                operator_id=str(uuid4()),
                workspace_id=str(uuid4()),
                binding_id=str(uuid4()),
                resource_generation=1,
                issuer="iss",
                email_key="iss:a@b.test",
                access_epoch=1,
                session_generation=1,
                not_before=1000,
                effective_policy_id=str(uuid4()),
                plan_code="pilot",
                policy_version=1,
                max_units=None,
                storage_mode=mode,
                usable_bytes=50_000_000,
                subscription_lifecycle="active",
                subscription_effective_at=1000,
                subscription_expires_at=None,
                policy_revision=1,
                restore_generation=1,
                revision=1,
            )

    # admin.sqlite & access.sqlite enforce NULL usable_bytes and UsageAccountingStore allows >50 MB.
    admin_db = tmp_path / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=application_root())
    admin_eng = create_sqlite_engine(admin_db)
    dep_id = str(uuid4())
    with immediate_transaction(admin_eng) as conn:
        conn.execute(
            text(
                "INSERT INTO control_meta "
                "(id, deployment_id, public_base_domain, login_origin, registry_generation, created_at) "
                "VALUES (1, :dep, 'demo.example.invalid', 'https://login.example.invalid', 1, 1000)"
            ),
            {"dep": dep_id},
        )
        policy, inserted = bootstrap_pilot_v1_policy(
            conn, created_at=1000, application_directory=application_root()
        )
        assert inserted is True
        assert policy.storage_mode == UNMETERED_STORAGE_MODE
        assert policy.usable_bytes is None
    with pytest.raises(IntegrityError):
        with immediate_transaction(admin_eng) as conn:
            conn.execute(
                text(
                    "INSERT INTO workspace_policies "
                    "(policy_id, plan_code, policy_version, max_units, max_members, storage_mode, "
                    "usable_bytes, backup_interval_seconds, retained_nightly_points, keep_warm, "
                    "is_test_only, created_at) "
                    "VALUES (:pid, 'pilot', 2, NULL, 1, 'unit_limited', 50000000, 86400, 7, 1, 0, 1000)"
                ),
                {"pid": str(uuid4())},
            )
    admin_eng.dispose()

    access_db = tmp_path / "access.sqlite"
    biz_db = tmp_path / "business.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=application_root())
    _init_business_db(biz_db, [])
    access_eng = create_sqlite_engine(access_db)
    biz_eng = create_sqlite_engine(biz_db)
    with immediate_transaction(access_eng) as conn:
        conn.execute(
            text(
                "INSERT INTO access_meta ("
                "id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                "issuer, subject, email_key, effective_access, access_epoch, session_generation, "
                "not_before, effective_policy_id, plan_code, policy_version, max_units, "
                "max_members, storage_mode, usable_bytes, subscription_lifecycle, "
                "subscription_effective_at, subscription_expires_at, policy_revision, "
                "maintenance_operation_id, restore_generation, revision"
                ") VALUES ("
                "1, :d, :o, :w, :b, 1, 'iss', NULL, 'iss:a@b.test', 'disabled', 1, 1, 1000, "
                ":p, 'pilot', 1, NULL, 1, 'unmetered_fair_use', NULL, 'active', 1000, NULL, 1, NULL, 1, 1)"
            ),
            {
                "d": dep_id,
                "o": str(uuid4()),
                "w": str(uuid4()),
                "b": str(uuid4()),
                "p": str(uuid4()),
            },
        )
        from app.modules.hosted_access.infrastructure.schema_store import record_initial_binding

        record_initial_binding(conn)
        conn.execute(
            text(
                "INSERT INTO usage_state "
                "(id, business_revision, committed_db_bytes, retained_file_bytes, "
                "observed_at, measurement_version, revision) "
                "VALUES (1, 'rev:1', 80000000, 0, 1000, 'logical-v1', 1)"
            )
        )
    accounting = UsageAccountingStore(access_eng, biz_eng, clock=lambda: 2000)
    res = accounting.reserve(
        str(uuid4()), "b" * 64, reserved_bytes=60_000_000, purpose="upload", source_epoch=1
    )
    assert res.state == "held"
    access_eng.dispose()
    biz_eng.dispose()


def test_r2_sqlite_v1_onboarding_sizing_actor_and_near_cap_restore(tmp_path, monkeypatch):
    """Findings #6 & #7: candidate_onboarding uses r2-sqlite-v1, free_sizing_actor imports cleanly."""
    gcp_dir = application_root() / "deploy" / "hosted-mvp" / "gcp"
    monkeypatch.syspath_prepend(str(gcp_dir))

    # Finding #6: candidate_onboarding.py uses r2-sqlite-v1 for profile & budget.
    ob_spec = importlib.util.spec_from_file_location(
        "gcp_candidate_onboarding_test", gcp_dir / "candidate_onboarding.py"
    )
    assert ob_spec is not None and ob_spec.loader is not None
    ob_mod = importlib.util.module_from_spec(ob_spec)
    monkeypatch.setitem(sys.modules, ob_spec.name, ob_mod)
    ob_spec.loader.exec_module(ob_mod)
    assert ob_mod.PROFILE_REF == R2_SQLITE_V1_PROFILE_REF
    budget = ob_mod.free_budget()
    assert budget.trees.workspace.byte_ceiling == R2_SQLITE_V1_WORKSPACE_BYTES == 1024 * MIB
    assert budget.trees.control.byte_ceiling == R2_SQLITE_V1_CONTROL_BYTES == 64 * MIB
    assert budget.trees.scratch.byte_ceiling == R2_SQLITE_V1_SCRATCH_BYTES == 1280 * MIB
    assert budget.reservation().data_bytes == R2_SQLITE_V1_TOTAL_BYTES
    assert budget.reservation().data_inodes == R2_SQLITE_V1_TOTAL_INODES

    # Finding #6b: qualify_free_sizing._mode_limits() uses r2-sqlite-v1 for normal sizing & keeps exhaustion modes.
    qfs_spec = importlib.util.spec_from_file_location(
        "gcp_qualify_free_sizing_test", gcp_dir / "qualify_free_sizing.py"
    )
    assert qfs_spec is not None and qfs_spec.loader is not None
    qfs_mod = importlib.util.module_from_spec(qfs_spec)
    monkeypatch.setitem(sys.modules, qfs_spec.name, qfs_mod)
    qfs_spec.loader.exec_module(qfs_mod)
    normal_limits = qfs_mod._mode_limits("database_heavy")
    assert normal_limits.workspace.byte_ceiling == R2_SQLITE_V1_WORKSPACE_BYTES == 1024 * MIB
    assert normal_limits.scratch.byte_ceiling == R2_SQLITE_V1_SCRATCH_BYTES == 1280 * MIB
    assert qfs_mod._mode_limits("byte_exhaustion").workspace.byte_ceiling == 16 * MIB

    # Finding #7: free_sizing_actor.py imports cleanly without removed AdmittedFreePolicy.
    fs_spec = importlib.util.spec_from_file_location(
        "gcp_free_sizing_actor_test", gcp_dir / "free_sizing_actor.py"
    )
    assert fs_spec is not None and fs_spec.loader is not None
    fs_mod = importlib.util.module_from_spec(fs_spec)
    monkeypatch.setitem(sys.modules, fs_spec.name, fs_mod)
    fs_spec.loader.exec_module(fs_mod)
    assert hasattr(fs_mod, "AdmittedWorkspacePolicy")

    # Near-cap 320 MiB live DB restoring 320 MiB backup with 512 MiB upload pool full.
    admin_db = tmp_path / "admin-cap.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=application_root())
    admin_eng = create_sqlite_engine(admin_db)
    profile = CandidateCapacityProfile(
        reference=R2_SQLITE_V1_PROFILE_REF,
        revision=R2_SQLITE_V1_PROFILE_REVISION,
        measurement_sha256="1" * 64,
        source_sha256="2" * 64,
        runtime_policy_sha256="3" * 64,
        maximum_observation_age_ms=300_000,
        shared_reserve=Resources(memory_bytes=512 * MIB, boot_bytes=1 * GIB),
        recovery_reserve=Resources(data_bytes=768 * MIB, data_inodes=256),
    )
    with immediate_transaction(admin_eng) as conn:
        _, inserted = bootstrap_r2_sqlite_v1_capacity_profile(
            conn, profile=profile, created_at=1000, budget=budget
        )
        assert inserted is True
    admin_eng.dispose()

    pool = UploadScratchPool(scratch_free_reader=lambda: R2_SQLITE_V1_SCRATCH_BYTES)
    with pool.reserve(256 * MIB), pool.reserve(256 * MIB):
        scratch_recovery_free = R2_SQLITE_V1_SCRATCH_BYTES - pool.snapshot()["used_bytes"]
        preflight_restore_headroom(
            RestoreHeadroomRequest(
                scratch_recovery_free_bytes=scratch_recovery_free,
                workspace_free_bytes=R2_SQLITE_V1_WORKSPACE_BYTES - 320 * MIB,
                backup_archive_bytes=320 * MIB,
                restored_db_bytes=320 * MIB,
            )
        )

    # Finding #6: Runnable r2-sqlite-v1 qualification harness fails closed without ext4 prjquota
    # unless --allow-simulation is passed, and materializes real upload files + measures blocks!
    qr2_spec = importlib.util.spec_from_file_location(
        "gcp_qualify_r2_sqlite_v1_test", gcp_dir / "qualify_r2_sqlite_v1.py"
    )
    assert qr2_spec is not None and qr2_spec.loader is not None
    qr2_mod = importlib.util.module_from_spec(qr2_spec)
    monkeypatch.setitem(sys.modules, qr2_spec.name, qr2_mod)
    qr2_spec.loader.exec_module(qr2_mod)
    with pytest.raises(RuntimeError, match="ext4 prjquota verification"):
        qr2_mod.qualify_r2_sqlite_v1(root=tmp_path / "r2-qual-strict", db_mib=2, upload_pool_mib=4)

    qual_res = qr2_mod.qualify_r2_sqlite_v1(
        root=tmp_path / "r2-qual-sim",
        db_mib=2,
        upload_pool_mib=4,
        allow_simulation=True,
    )
    assert qual_res["status"] == "simulated_pass"
    assert qual_res["qualification_mode"] == "unmounted_simulation"
    assert qual_res["project_quota_verified"] is False
    assert qual_res["profile_ref"] == R2_SQLITE_V1_PROFILE_REF
    assert qual_res["recovery_deferred"] is False
    assert qual_res["measured_db_bytes"] >= 2 * MIB
    assert qual_res["upload_pool_occupied_bytes"] >= 4 * MIB
    assert qual_res["peaks"]["scratch"]["bytes"] >= 4 * MIB
    assert qual_res["peaks"]["workspace"]["bytes"] <= R2_SQLITE_V1_WORKSPACE_BYTES
    assert qual_res["peaks"]["scratch"]["bytes"] <= R2_SQLITE_V1_SCRATCH_BYTES


def test_exact_budget_thresholds_production_alert_delivery_and_gc_timer(tmp_path):
    """Findings #9 & #10: unrounded threshold math (1 cent below/at 80% & 100%) + H07AlertTracker."""
    # Finding #10: Exact boundary checks for BOTH envelopes (one cent below & at 80% and 100%).
    # Growth 100 ($300 combined, $275 GCP sub-budget): 80% = $240.00 / $220.00.
    for combined_target, expected_badge in (
        (Decimal("239.99"), "ok"),
        (Decimal("240.00"), "warning_80"),
        (Decimal("299.99"), "warning_80"),  # Must NOT round up to 100.00% exceeded!
        (Decimal("300.00"), "exceeded_100"),
    ):
        ev = evaluate_combined_gross_budget(
            GROWTH_100_BUDGET_ENVELOPE,
            CombinedGrossSpendInput(
                gcp_gross_usd=combined_target - Decimal("5.00"),
                cloudflare_workers_usd=Decimal("5.00"),
                explicit_r2_storage_usd=Decimal("0.00"),
            ),
        )
        assert ev.badge == expected_badge, (combined_target, ev)

    # Pilot 0 ($250 combined, $240 GCP sub-budget): 80% = $200.00 / $192.00.
    for gcp_target, expected_gcp_badge in (
        (Decimal("191.99"), "ok"),
        (Decimal("192.00"), "warning_80"),
        (Decimal("239.99"), "warning_80"),
        (Decimal("240.00"), "exceeded_100"),
    ):
        ev = evaluate_combined_gross_budget(
            PILOT_0_BUDGET_ENVELOPE,
            CombinedGrossSpendInput(
                gcp_gross_usd=gcp_target,
                cloudflare_workers_usd=Decimal("5.00"),
                explicit_r2_storage_usd=Decimal("0.00"),
            ),
        )
        assert ev.gcp_sub_budget_badge == expected_gcp_badge

    # Finding #10 (calculated R2 precision): $294.98 GCP + $5 Workers + 11 GB R2 ($0.0185) = $299.9985 -> warning_80!
    calc_under = evaluate_combined_gross_budget(
        GROWTH_100_BUDGET_ENVELOPE,
        CombinedGrossSpendInput(
            gcp_gross_usd=Decimal("294.98"),
            cloudflare_workers_usd=Decimal("5.00"),
            r2_total_stored_gb=Decimal("11"),
        ),
    )
    assert calc_under.badge == "warning_80"
    calc_over = evaluate_combined_gross_budget(
        GROWTH_100_BUDGET_ENVELOPE,
        CombinedGrossSpendInput(
            gcp_gross_usd=Decimal("294.99"),
            cloudflare_workers_usd=Decimal("5.00"),
            r2_total_stored_gb=Decimal("11"),
        ),
    )
    assert calc_over.badge == "exceeded_100"

    # Finding #9: Scheduled production caller run_scheduled_storage_alerts (NO injected test publisher)!
    admin_db = tmp_path / "admin-alerts.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=application_root())
    metrics_db = tmp_path / "transfer-metrics.sqlite"
    metrics = TransferMetricsStore(metrics_db)
    op_id = str(uuid4())
    metrics.record_heartbeat("epm-blob-proxy", now_ms=10_000_000)
    metrics.record_transfer(
        operator_id=op_id,
        transfer_leg="gce_out_tunnel_download_bytes",
        byte_count=300 * GIB,
        utc_day="2026-12-21",
    )
    metrics_dir = tmp_path / "metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    usage_json = metrics_dir / "operator-r2-usage.json"
    billing_json = metrics_dir / "gross-billing.json"
    badge_file = tmp_path / "notices" / "storage-budget-alerts.json"
    state_file = metrics_dir / "storage-alert-state.json"
    notify_log = metrics_dir / "storage-alert-notifications.jsonl"
    dep_id = str(uuid4())
    base_argv = [
        "--admin-db",
        str(admin_db),
        "--deployment-id",
        dep_id,
        "--profile-ref",
        R2_SQLITE_V1_PROFILE_REF,
        "--metrics-db",
        str(metrics_db),
        "--operator-usage",
        str(usage_json),
        "--billing-spend",
        str(billing_json),
        "--badge-output",
        str(badge_file),
        "--state-file",
        str(state_file),
        "--notify-log",
        str(notify_log),
        "--envelope",
        "growth_100",
        "--as-of-utc-date",
        "2026-12-21",
    ]
    # Tick 0 (clean scheduled run with NO prewritten snapshots & NO billing config): must publish "unavailable"!
    inv_usage_db = tmp_path / "usage-inv" / "inventory.sqlite"
    ws_id_usage = str(uuid4())
    _seed_migrated_inventory(inv_usage_db, dep_id=dep_id, op_id=op_id, ws_id=ws_id_usage)
    usage_data_root = tmp_path / "usage-data"
    billing_cfg = tmp_path / "billing-collector.json"
    collector_base_argv = [
        "--inventory",
        str(inv_usage_db),
        "--data-root",
        str(usage_data_root),
        "--metrics-dir",
        str(metrics_dir),
        "--billing-config",
        str(billing_cfg),
    ]
    # Unreadable operator DB (missing recovery.sqlite & business DB) -> collector writes complete=False -> unavailable!
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10000500"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10000500"]) == 0
    unavail_badge = load_storage_budget_badge(badge_file)
    assert unavail_badge is not None
    assert unavail_badge["badge"] == "unavailable"
    assert unavail_badge["inputsStatus"] == "unavailable"
    assert "operator_usage:unreadable" in unavail_badge["missingOrStaleInputs"]

    # Place active business DB in an incarnation OUTSIDE live/ (`incarnation-7`) via recovery.sqlite!
    ctrl_rec_db = usage_data_root / "control" / op_id / "recovery.sqlite"
    ctrl_rec_db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(ctrl_rec_db)) as conn:
        conn.execute(
            "CREATE TABLE recovery_meta (id INTEGER PRIMARY KEY, active_business_ref TEXT)"
        )
        conn.execute("INSERT INTO recovery_meta VALUES (1, 'incarnation-7')")
        conn.commit()
    op_biz_db = (
        usage_data_root
        / "workspace"
        / op_id
        / "incarnation-7"
        / "database"
        / "property-management.sqlite"
    )
    op_biz_db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(op_biz_db)) as conn:
        conn.execute(
            "CREATE TABLE file_records (id TEXT PRIMARY KEY, content_sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE file_content_locations (file_id TEXT PRIMARY KEY, storage_provider TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO file_records VALUES ('f1', ?, ?)", (_sha("big-r2"), 120 * GB))
        conn.execute("INSERT INTO file_content_locations VALUES ('f1', 'r2')")
        conn.commit()
    # Configure a real billing producer command returning live spend JSON (no prewritten snapshot)!
    spend_state_file = tmp_path / "live-spend-source.json"
    spend_state_file.write_text(
        json.dumps(
            {
                "gcp_gross_usd": "280.00",
                "cloudflare_workers_usd": "5.00",
                "explicit_r2_storage_usd": "19.68",
                "source": "live-billing-cmd",
            }
        ),
        encoding="utf-8",
    )
    billing_cfg.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-c",
                    f"from pathlib import Path; print(Path({str(spend_state_file)!r}).read_text())",
                ]
            }
        ),
        encoding="utf-8",
    )
    # Remove any prior snapshots to prove a clean scheduled run works without prewritten files!
    usage_json.unlink(missing_ok=True)
    billing_json.unlink(missing_ok=True)

    # 9c: Seed a RETIRED binding (removed tree) alongside the current active binding for the SAME operator!
    with closing(sqlite3.connect(inv_usage_db)) as conn:
        conn.execute(
            "INSERT INTO resource_bindings ("
            "binding_id, operator_id, workspace_id, resource_generation, role, "
            "workspace_relative_ref, access_relative_ref, scratch_relative_ref, "
            "container_ref, image_digest, "
            "workspace_byte_ceiling, workspace_inode_ceiling, "
            "control_byte_ceiling, control_inode_ceiling, "
            "scratch_byte_ceiling, scratch_inode_ceiling, "
            "state, provision_operation_id, last_verified_at, revision"
            ") VALUES (?, ?, ?, 2, 'active', ?, ?, ?, NULL, ?, 1, 1, 1, 1, 1, 1, 'retired', ?, 900, 1)",
            (
                str(uuid4()),
                op_id,
                ws_id_usage,
                "workspace:retired-removed-tree",
                "control:retired-removed-tree",
                "scratch:retired-removed-tree",
                "a" * 64,
                str(uuid4()),
            ),
        )
        conn.commit()

    # Tick 1: scheduled ExecStartPre collector + ExecStart evaluator resolves incarnation-7 & crosses threshold!
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10001000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10001000"]) == 0
    tick1_events = [
        json.loads(line) for line in notify_log.read_text(encoding="utf-8").splitlines()
    ]
    assert {e["kind"] for e in tick1_events if e["event"] == "alert"} >= {
        "storage_alert_inputs_unavailable",
        "budget_exceeded_growth_100",
        "r2_storage_soft_100gb",
        "egress_30d_soft_250gib",
    }
    assert any(
        e["event"] == "recovered" and e["kind"] == "storage_alert_inputs_unavailable"
        for e in tick1_events
    )
    badge_json = load_storage_budget_badge(badge_file)
    assert badge_json is not None
    assert badge_json["badge"] == "exceeded_100"
    assert badge_json["combinedTotalUsd"] == "304.68"

    # Tick 2 (still above threshold): persisted dedup produces 0 additional notifications!
    count_after_tick1 = len(tick1_events)
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10061000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10061000"]) == 0
    tick2_events = [
        json.loads(line) for line in notify_log.read_text(encoding="utf-8").splitlines()
    ]
    assert len(tick2_events) == count_after_tick1

    # Admin HTTP GET /api/admin/storage-budget reads the published badge snapshot!
    admin_http_eng = create_sqlite_engine(admin_db)
    with immediate_transaction(admin_http_eng) as conn:
        conn.execute(
            text(
                "INSERT INTO control_meta "
                "(id, deployment_id, public_base_domain, login_origin, registry_generation, created_at) "
                "VALUES (1, :dep, 'demo.example.invalid', 'https://login.example.invalid', 1, 1000)"
            ),
            {"dep": dep_id},
        )

    class _FakeAdminControl:
        engine = admin_http_eng

    class _FakeAdminSession:
        principal_id = str(uuid4())
        managed_session_id = str(uuid4())
        mfa_verified_at = 10_000_000

    class _FakeAdminSessions:
        def authenticate(self, cookie: str, *, sensitive: bool):
            assert cookie == "valid-admin-session"
            return _FakeAdminSession()

    app = FastAPI()
    app.include_router(
        build_admin_lite_router(
            _FakeAdminControl(),  # type: ignore[arg-type]
            _FakeAdminSessions(),  # type: ignore[arg-type]
            read_cookie=lambda _req, _name: "valid-admin-session",
            read_body=lambda _req: None,  # type: ignore[arg-type,return-value]
            storage_budget_badge_path=badge_file,
        )
    )
    client = TestClient(app)
    resp = client.get("/api/admin/storage-budget")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["badge"] == "exceeded_100"
    assert body["combinedTotalUsd"] == "304.68"

    # Tick 3a (9a + 9b): Billing feed missing gcp_gross_usd AND missing command executable both exit 0
    # with complete=false so evaluator replaces badge with "unavailable" WITHOUT clearing active breach keys!
    bad_feed = tmp_path / "bad-feed.json"
    bad_feed.write_text(json.dumps({"collected_at_ms": 10_070_000}), encoding="utf-8")
    saved_billing_cfg = billing_cfg.read_text(encoding="utf-8")
    billing_cfg.write_text(json.dumps({"feed_path": str(bad_feed)}), encoding="utf-8")
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10071000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10071000"]) == 0
    assert client.get("/api/admin/storage-budget").json()["badge"] == "unavailable"

    billing_cfg.write_text(
        json.dumps({"command": ["/nonexistent/epm-missing-billing-cmd"]}), encoding="utf-8"
    )
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10081000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10081000"]) == 0
    assert client.get("/api/admin/storage-budget").json()["badge"] == "unavailable"

    # 9a-1: Non-UTF-8 byte 0xff on stdout or stderr must NEVER crash ExecStartPre!
    billing_cfg.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-c",
                    "import sys; sys.stdout.buffer.write(b'\\xff'); sys.stderr.buffer.write(b'\\xff')",
                ]
            }
        ),
        encoding="utf-8",
    )
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10082000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10082000"]) == 0
    assert client.get("/api/admin/storage-budget").json()["badge"] == "unavailable"

    # 9a-2: Stale low command reading (collected_at_ms=1000 at now_ms=100_000_000) -> unavailable, 0 recovery!
    billing_cfg.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-c",
                    'print(\'{"collected_at_ms": 1000, "gcp_gross_usd": "1.00"}\')',
                ]
            }
        ),
        encoding="utf-8",
    )
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "100000000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "100000000"]) == 0
    assert client.get("/api/admin/storage-budget").json()["badge"] == "unavailable"

    # 9a-3: Command emitting invalid UTF-8 on stderr + valid fresh JSON on stdout preserves source collected_at_ms!
    billing_cfg.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-c",
                    'import sys; sys.stderr.buffer.write(b"\\xff"); '
                    'print(\'{"collected_at_ms": 10089000, "gcp_gross_usd": "280.00", '
                    '"cloudflare_workers_usd": "5.00", "explicit_r2_storage_usd": "19.68"}\')',
                ]
            }
        ),
        encoding="utf-8",
    )
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10090000"]) == 0
    assert json.loads(billing_json.read_text(encoding="utf-8"))["collected_at_ms"] == 10089000

    # 9a-4: Live wall-clock command (no --now-ms) timestamping itself during execution
    # (start < measurement <= completion) MUST pass and preserve its source timestamp,
    # while genuinely future-dated timestamps remain rejected!
    billing_cfg.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-c",
                    "import json, time; time.sleep(0.015); "
                    "print(json.dumps({'collected_at_ms': int(time.time()*1000), 'gcp_gross_usd': '42.00'}))",
                ]
            }
        ),
        encoding="utf-8",
    )
    assert run_collectors_cli(collector_base_argv) == 0
    live_snap = json.loads(billing_json.read_text(encoding="utf-8"))
    assert live_snap["complete"] is True
    assert live_snap["gcp_gross_usd"] == "42.00"

    billing_cfg.write_text(
        json.dumps(
            {
                "command": [
                    sys.executable,
                    "-c",
                    'print(\'{"collected_at_ms": 10150000, "gcp_gross_usd": "1.00"}\')',
                ]
            }
        ),
        encoding="utf-8",
    )
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10090000"]) == 0
    future_snap = json.loads(billing_json.read_text(encoding="utf-8"))
    assert future_snap["complete"] is False
    assert future_snap["error"] == "billing_command:stale"

    events_during_outage = [
        json.loads(line) for line in notify_log.read_text(encoding="utf-8").splitlines()
    ]
    assert not any(
        e["event"] == "recovered"
        and e["kind"] in {"budget_exceeded_growth_100", "r2_storage_soft_100gb"}
        for e in events_during_outage
    )

    # Tick 3b (9b): Billing returns STILL EXCEEDED -> only inputs_unavailable recovers, 0 duplicate breaches!
    billing_cfg.write_text(saved_billing_cfg, encoding="utf-8")
    events_before_restore = len(events_during_outage)
    assert run_collectors_cli([*collector_base_argv, "--now-ms", "10091000"]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", "10091000"]) == 0
    assert client.get("/api/admin/storage-budget").json()["badge"] == "exceeded_100"
    events_after_restore = [
        json.loads(line) for line in notify_log.read_text(encoding="utf-8").splitlines()
    ]
    delta_restore = events_after_restore[events_before_restore:]
    assert [e["kind"] for e in delta_restore if e["event"] == "recovered"] == [
        "storage_alert_inputs_unavailable"
    ]
    assert [e for e in delta_restore if e["event"] == "alert"] == []

    # Tick 4 (past the 24h freshness window): without collector refresh, evaluator reports "unavailable";
    # then scheduled collector + evaluator refreshes inputs below threshold -> ONLY now do breaches clear!
    after_window_ms = 10_091_000 + 25 * 3600 * 1000
    assert run_storage_alerts_cli([*base_argv, "--now-ms", str(after_window_ms)]) == 0
    assert client.get("/api/admin/storage-budget").json()["badge"] == "unavailable"

    with closing(sqlite3.connect(op_biz_db)) as conn:
        conn.execute("UPDATE file_records SET size_bytes = ? WHERE id = 'f1'", (10 * GB,))
        conn.commit()
    spend_state_file.write_text(
        json.dumps(
            {
                "gcp_gross_usd": "100.00",
                "cloudflare_workers_usd": "5.00",
                "explicit_r2_storage_usd": "0.00",
                "source": "live-billing-cmd",
            }
        ),
        encoding="utf-8",
    )
    metrics.record_heartbeat("epm-blob-proxy", now_ms=after_window_ms)
    assert run_collectors_cli([*collector_base_argv, "--now-ms", str(after_window_ms)]) == 0
    assert run_storage_alerts_cli([*base_argv, "--now-ms", str(after_window_ms)]) == 0
    resp_ok = client.get("/api/admin/storage-budget")
    assert resp_ok.status_code == 200
    assert resp_ok.json()["badge"] == "ok"
    final_events = [
        json.loads(line) for line in notify_log.read_text(encoding="utf-8").splitlines()
    ]
    recovered_kinds = {e["kind"] for e in final_events if e["event"] == "recovered"}
    assert {"budget_exceeded_growth_100", "r2_storage_soft_100gb"} <= recovered_kinds
    admin_http_eng.dispose()

    # Finding #9b: Generated epm-storage-alerts.service schedules ExecStartPre=+ collectors before
    # ExecStart= evaluator, uses LoadCredential=deployment-id, and aligns with Admin endpoint!
    alerts_unit = service_unit("storage_alerts")
    alerts_timer = service_unit("storage_alerts_timer")
    assert "User=epm-blob-proxy" in alerts_unit
    assert "LoadCredential=deployment-id:/etc/epm/deployment-id" in alerts_unit
    assert "ExecStartPre=+" in alerts_unit
    assert "storage_alert_collectors" in alerts_unit
    assert f"--badge-output {DEFAULT_STORAGE_BUDGET_BADGE_PATH}" in alerts_unit
    assert (
        f"ReadWritePaths=/srv/epm/data/host/metrics {DEFAULT_STORAGE_BUDGET_BADGE_PATH.parent}"
        in alerts_unit
    )
    assert "OnCalendar=hourly" in alerts_timer
    assert "Unit=epm-storage-alerts.service" in alerts_timer
    pre_exec = next(line for line in alerts_unit.splitlines() if line.startswith("ExecStartPre=+"))
    pre_tokens = pre_exec.split("storage_alert_collectors ", 1)[1].split()
    parsed_pre_args = build_collectors_cli_parser().parse_args(pre_tokens)
    assert parsed_pre_args.owner_uid == 942
    alerts_exec = next(line for line in alerts_unit.splitlines() if line.startswith("ExecStart="))
    alerts_tokens = alerts_exec.split("storage_alerts ", 1)[1].split()
    parsed_alerts_args = build_storage_alerts_cli_parser().parse_args(alerts_tokens)
    assert parsed_alerts_args.badge_output == DEFAULT_STORAGE_BUDGET_BADGE_PATH
    assert parsed_alerts_args.state_file is not None
    assert parsed_alerts_args.notify_log is not None

    prov_dep_id = tmp_path / "prov-etc" / "deployment-id"
    write_deployment_id_file(prov_dep_id, dep_id)
    assert prov_dep_id.read_text(encoding="utf-8").strip() == dep_id
    assert stat.S_IMODE(prov_dep_id.stat().st_mode) == 0o600

    # Finding #2: Shared group permissions across r2_cred_issuer, blob_proxy, and evidence_gc!
    issuer_unit = service_unit("r2_cred_issuer")
    blob_unit = service_unit("blob_proxy")
    reader_unit = service_unit("evidence_gc_reader")
    unit = service_unit("evidence_gc")
    timer = service_unit("evidence_gc_timer")
    assert "SupplementaryGroups=epm-backup-proxy" in issuer_unit
    assert "SupplementaryGroups=epm-backup-proxy" in blob_unit
    assert "UMask=0007" in blob_unit
    assert "UMask=0007" in unit
    assert "User=epm-evidence-gc" in unit
    assert "SupplementaryGroups=epm-backup-proxy epm-blob-proxy" in unit
    assert f"--cred-issuer-uid {R2_CRED_ISSUER_UID}" in unit
    assert f"--inventory-reader-uid {EVIDENCE_GC_READER_UID}" in unit
    assert "CapabilityBoundingSet=\n" in unit
    assert "AmbientCapabilities=\n" in unit
    assert "InaccessiblePaths=/var/lib/epm/data/workspace /var/lib/epm/data/control" in unit
    # Narrowly scoped host reader holds CAP_DAC_READ_SEARCH with PrivateNetwork=yes and AF_UNIX only.
    assert "User=epm-evidence-gc-reader" in reader_unit
    assert "CapabilityBoundingSet=CAP_DAC_READ_SEARCH" in reader_unit
    assert "AmbientCapabilities=CAP_DAC_READ_SEARCH" in reader_unit
    assert "PrivateNetwork=yes" in reader_unit
    assert "RestrictAddressFamilies=AF_UNIX\n" in reader_unit
    assert f"--gc-uid {EVIDENCE_GC_UID}" in reader_unit
    # Group-writable reservation dir produces 0660 DB + WAL/SHM files.
    shared_dir = tmp_path / "shared-res"
    shared_dir.mkdir(mode=0o770)
    os.chmod(shared_dir, 0o770)
    shared_db = shared_dir / "blob-reservations.sqlite"
    BlobReservationStore(shared_db)
    assert stat.S_IMODE(shared_db.stat().st_mode) == 0o660
    exec_line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    cli_tokens = exec_line.split("evidence_gc ", 1)[1].split()
    parsed_unit_args = build_cli_parser().parse_args(cli_tokens)
    assert parsed_unit_args.cred_issuer_uid == R2_CRED_ISSUER_UID
    assert parsed_unit_args.inventory_reader_uid == EVIDENCE_GC_READER_UID
    with pytest.raises(BlobProxyDenied, match="non-root --cred-issuer-uid"):
        run_gc_cli(
            [
                "--inventory",
                str(tmp_path / "inv.sqlite"),
                "--cred-issuer-socket",
                str(tmp_path / "issuer.sock"),
                "--cred-issuer-uid",
                "0",
                "--reservations-db",
                str(tmp_path / "res.sqlite"),
                "--recovery-public-key",
                str(tmp_path / "pub.pem"),
            ]
        )
    assert "OnCalendar=daily" in timer
    assert "Unit=epm-evidence-gc.service" in timer


def test_evidence_gc_reader_socket_reads_mode_0700_dirs_and_deletes_only_expired_orphan(tmp_path):
    """End-to-end fenced GC via AF_UNIX reader preserves 0700 dirs and deletes only the orphan."""
    import socket
    import time

    env = _setup_gc_env(tmp_path)
    dep_id, op_id, ws_id = env["dep_id"], env["op_id"], env["ws_id"]
    data_root, ws_dir, ctrl_dir = env["data_root"], env["ws_dir"], env["ctrl_dir"]
    now_ms = int(time.time() * 1000)
    old_ms = now_ms - (8 * 86400 * 1000)

    os.chmod(ws_dir, 0o700)
    os.chmod(ctrl_dir, 0o700)

    ref_digest = _sha("referenced-blob")
    orphan_digest = _sha("expired-orphan-blob")
    _init_business_db(ws_dir / "live" / "property-management.sqlite", [ref_digest])
    with immediate_transaction(env["rec_engine"]) as conn:
        env["inv_store"].record_capture_commit(conn, "op-init", "pt-1", [ref_digest], now_ms)
    env["inv_store"].publish_signed_snapshot(now_ms)

    pub_path = tmp_path / "recovery-summary.pub"
    pub_path.write_bytes(
        env["signer"].public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    )
    inv_db = tmp_path / "inventory.sqlite"
    _seed_migrated_inventory(
        inv_db,
        dep_id=dep_id,
        op_id=op_id,
        ws_id=ws_id,
    )

    # Reject unauthorized caller UIDs fail-closed.
    unauthorized_handler = GcInventoryReaderHandler(
        inventory_db=inv_db,
        data_root=data_root,
        recovery_public_key=pub_path,
        allowed_caller_uid=os.getuid() + 999,
    )
    with pytest.raises(BlobProxyDenied, match="not authorized"):
        unauthorized_handler.dispatch(
            os.getuid(),
            {
                "version": 1,
                "op": "read_fenced_inventory",
                "operator_id": op_id,
                "now_ms": now_ms,
                "max_inventory_age_seconds": 3600,
            },
        )

    # Start real AF_UNIX GcInventoryReaderServer for the current UID.
    handler = GcInventoryReaderHandler(
        inventory_db=inv_db,
        data_root=data_root,
        recovery_public_key=pub_path,
        allowed_caller_uid=os.getuid(),
    )
    sock_path = Path("/tmp").resolve() / f"epm-gc-reader-{uuid4().hex[:8]}.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_path))
    listener.listen(4)
    server = GcInventoryReaderServer(listener, handler)
    server.start()
    try:
        prefix = evidence_prefix(dep_id, op_id)
        storage = _FakeGcStorage()
        storage.put(f"{prefix}{ref_digest}", old_ms)
        storage.put(f"{prefix}{orphan_digest}", old_ms)
        rc = run_gc_cli(
            [
                "--inventory",
                str(inv_db),
                "--cred-issuer-socket",
                str(tmp_path / "unused-issuer.sock"),
                "--cred-issuer-uid",
                str(R2_CRED_ISSUER_UID),
                "--inventory-reader-socket",
                str(sock_path),
                "--inventory-reader-uid",
                str(os.getuid()),
                "--reservations-db",
                str(tmp_path / "res.sqlite"),
                "--data-root",
                str(data_root),
                "--recovery-public-key",
                str(pub_path),
                "--now-ms",
                str(now_ms),
            ],
            cred_port=_FakeGcCredPort(dep_id),
            storage=storage,
        )
        assert rc == 0
        # Private 0700 directory permissions remain strictly preserved.
        assert stat.S_IMODE(ws_dir.stat().st_mode) == 0o700
        assert stat.S_IMODE(ctrl_dir.stat().st_mode) == 0o700
        # Referenced object stays; ONLY expired orphan is deleted.
        assert storage.deleted == [f"{prefix}{orphan_digest}"]
        assert f"{prefix}{ref_digest}" in storage.objects
    finally:
        server.stop()
        listener.close()
        sock_path.unlink(missing_ok=True)
