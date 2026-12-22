"""Focused verification tests for STORAGE-001.4:
- Fenced epm-evidence-gc (7-day grace, two-phase committing fence, authoritative inventory, prior-N)
- Verified deployment-scoped true erasure (epm-evidence + epm-backups, neighboring deployment safe)
- AdmittedWorkspacePolicy (unmetered_fair_use, usable_bytes IS NULL) across schemas, admission & >50 MB
- Flat r2-sqlite-v1 ext4 prjquota profile (1 GiB / 64 MiB / 1.25 GiB) + near-cap 320 MiB restore
- Internal ops alerts (100/500 GB storage, 250/1000 GiB 30d egress, telemetry_stale, combined budget)
"""

from __future__ import annotations

from contextlib import closing
from decimal import Decimal
import hashlib
from pathlib import Path
import sqlite3
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.files.infrastructure.upload_scratch import UploadScratchPool
from app.modules.host_agent.application.capacity import CandidateCapacityProfile, Resources
from app.modules.host_agent.infrastructure.blob_contracts import (
    ERASURE_ACTIONS,
    GC_ACTIONS,
    BlobLeaseExpired,
    BlobProxyPolicy,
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
    ErasureHostTrees,
    ErasureReceipt,
    EvidenceErasureRunner,
    resolve_erasure_namespaces_from_inventory,
)
from app.modules.host_agent.infrastructure.evidence_gc import (
    EvidenceGcRunner,
    GcObjectEntry,
    GcPolicyConfig,
    OperatorGcTarget,
)
from app.modules.host_agent.infrastructure.host_services import service_unit
from app.modules.hosted_access.application.source_contracts import AdmittedWorkspacePolicy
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
    FREE_UNMETERED_QUOTA_MODE,
    bootstrap_free_unmetered_policy,
)
from app.modules.hosted_admin.infrastructure.storage_alerts import (
    GROWTH_100_BUDGET_ENVELOPE,
    PILOT_0_BUDGET_ENVELOPE,
    CombinedGrossSpendInput,
    OperatorStorageAlertRequest,
    evaluate_combined_gross_budget,
    evaluate_operator_storage_alerts,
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


def _init_business_db(db_path: Path, digests: list[str]) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "CREATE TABLE file_records (id TEXT PRIMARY KEY, content_sha256 TEXT NOT NULL)"
        )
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


def _setup_gc_env(tmp_path: Path):
    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    ws_dir = tmp_path / "workspace"
    ctrl_dir = tmp_path / "control"
    ws_dir.mkdir(mode=0o700)
    ctrl_dir.mkdir(mode=0o700)
    rec_db = ctrl_dir / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())
    rec_engine = create_sqlite_engine(rec_db)
    with immediate_transaction(rec_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta ("
                "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                ") VALUES (1, :ws, :dep, 1, 1, 'live', 'kms:test', 'epm/demo', 1)"
            ),
            {"ws": ws_id, "dep": f"dep:{dep_id}"},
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
        "ws_dir": ws_dir,
        "ctrl_dir": ctrl_dir,
        "rec_engine": rec_engine,
        "inv_store": inv_store,
        "res_store": res_store,
        "signer": signer,
    }


def test_fenced_gc_races_authoritative_inventory_and_prior_incarnation(tmp_path):
    """Decision 5: GC race safety, committing-lease persistence, generation guard, and prior-N survival."""
    env = _setup_gc_env(tmp_path)
    dep_id, op_id, ws_id = env["dep_id"], env["op_id"], env["ws_id"]
    now_ms = 20 * 86400 * 1000
    old_ts = now_ms - (8 * 86400 * 1000)  # 8 days old (> 7d grace)
    fresh_ts = now_ms - (2 * 86400 * 1000)  # 2 days old (< 7d grace)

    sha_live = _sha("live-committed")
    sha_prior = _sha("prior-incarnation-unique")
    sha_orphan_old = _sha("uncommitted-old-orphan")
    sha_orphan_fresh = _sha("uncommitted-fresh-orphan")
    sha_paused_expired = _sha("paused-past-expiry")
    sha_committing_live = _sha("committing-live-container")
    sha_committing_dead = _sha("committing-crashed-container")

    _init_business_db(
        env["ws_dir"] / "live" / "database" / "property-management.sqlite", [sha_live]
    )
    _init_business_db(
        env["ws_dir"] / "prior-1" / "database" / "property-management.sqlite", [sha_prior]
    )
    with immediate_transaction(env["rec_engine"]) as conn:
        env["inv_store"].record_capture_commit(conn, "op-init", "pt-init", [sha_live], now_ms)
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

    # (a) Publisher commits sha_live under confirm_lease_for_commit (already in live DB) -> released.
    l_live = env["res_store"].acquire_lease(
        LeaseTarget(dep_id, op_id, sha_live),
        owner_container_instance_id="ctr-live",
        now_ms=now_ms - 1000,
    )
    env["res_store"].confirm_lease_for_commit(
        l_live.lease_id, LeaseTarget(dep_id, op_id, sha_live), now_ms=now_ms - 500
    )
    env["res_store"].release_lease(l_live.lease_id, deployment_id=dep_id, operator_id=op_id)

    # (b) Publisher pauses past lease expiry -> GC deletes sha_paused_expired; resumed publisher fails closed!
    l_expired = env["res_store"].acquire_lease(
        LeaseTarget(dep_id, op_id, sha_paused_expired),
        owner_container_instance_id="ctr-live",
        ttl_seconds=10,
        now_ms=now_ms - 60_000,
    )

    # (c) Publisher paused in `committing` state on live container vs dead container (survives proxy restart).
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

    # Simulate epm-blob-proxy restart by opening a fresh BlobReservationStore handle on the same DB.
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
    assert (prefix + sha_live) in storage.objects
    assert (prefix + sha_prior) in storage.objects  # prior-1 unique blob survived!
    assert (prefix + sha_orphan_fresh) in storage.objects  # < 7d grace survived!
    assert (prefix + sha_committing_live) in storage.objects  # live committing lease protected!

    # Resumed publisher that paused past expiry MUST fail confirm_lease_for_commit!
    with pytest.raises(BlobLeaseExpired):
        restarted_res_store.confirm_lease_for_commit(
            l_expired.lease_id, LeaseTarget(dep_id, op_id, sha_paused_expired), now_ms=now_ms + 1000
        )

    # (e) Authoritative inventory guard: newer committed_generation or reconciliation_required blocks GC!
    sha_should_not_delete = _sha("blocked-by-generation-mismatch")
    storage.put(prefix + sha_should_not_delete, old_ts)
    # Bump committed_generation without republishing evidence-refs.json (valid older JSON still on disk).
    with immediate_transaction(env["rec_engine"]) as conn:
        conn.execute(
            text(
                "UPDATE evidence_ref_publication_state "
                "SET committed_generation = committed_generation + 1 WHERE id = 1"
            )
        )
    blocked_gen = runner.sweep_operator(target, now_ms=now_ms)
    assert blocked_gen.aborted_reason is not None
    assert "published_generation trails committed_generation" in blocked_gen.aborted_reason
    assert (prefix + sha_should_not_delete) in storage.objects

    # Publish fresh snapshot, then set reconciliation_required = 1 -> still blocks GC!
    env["inv_store"].mark_reconciliation_required(now_ms)
    blocked_recon = runner.sweep_operator(target, now_ms=now_ms)
    assert blocked_recon.aborted_reason is not None
    assert "reconciliation_required == 1" in blocked_recon.aborted_reason
    assert (prefix + sha_should_not_delete) in storage.objects

    env["rec_engine"].dispose()


def test_verified_deployment_scoped_true_erasure_and_neighboring_deployment_isolation(tmp_path):
    """Decision 5: true erasure clears both buckets + host trees, leaves other deployments untouched."""
    dep_id, other_dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    inv_db = tmp_path / "inventory.sqlite"
    with closing(sqlite3.connect(inv_db)) as conn:
        conn.execute(
            "CREATE TABLE host_identity (id INTEGER PRIMARY KEY, deployment_id TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE operator_assignments (operator_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO host_identity VALUES (1, ?)", (dep_id,))
        conn.execute("INSERT INTO operator_assignments VALUES (?, ?)", (op_id, ws_id))
        conn.commit()

    namespaces = resolve_erasure_namespaces_from_inventory(inv_db, op_id)
    assert namespaces.evidence_prefix == evidence_prefix(dep_id, op_id)
    assert namespaces.backup_prefix == backup_prefix(dep_id, op_id)

    # Populate both target deployment AND neighboring deployment with the SAME operator_id!
    ev_target = namespaces.evidence_prefix + _sha("target-ev")
    bk_target = namespaces.backup_prefix + "manifests/pt1.json.enc"
    ev_neighbor = evidence_prefix(other_dep_id, op_id) + _sha("neighbor-ev")
    bk_neighbor = backup_prefix(other_dep_id, op_id) + "manifests/pt1.json.enc"

    buckets = {
        "epm-evidence": {ev_target, ev_neighbor},
        "epm-backups": {bk_target, bk_neighbor},
    }

    class _FakeErasureStorage:
        def list_keys(self, creds: R2ScopedCredentials, prefix: str) -> list[str]:
            return sorted(k for k in buckets[creds.bucket] if k.startswith(prefix))

        def delete_keys(self, creds: R2ScopedCredentials, keys: list[str]) -> int:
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

    trees = ErasureHostTrees(
        workspace_dir=tmp_path / "op-workspace",
        control_dir=tmp_path / "op-control",
        scratch_dir=tmp_path / "op-scratch",
    )
    (trees.workspace_dir / "prior-1").mkdir(parents=True)
    (trees.workspace_dir / "prior-1" / "db.sqlite").write_bytes(b"prior")
    trees.control_dir.mkdir(parents=True)
    (trees.control_dir / "recovery.sqlite").write_bytes(b"rec")
    trees.scratch_dir.mkdir(parents=True)

    fenced: list[str] = []
    receipts: list[ErasureReceipt] = []
    runner = EvidenceErasureRunner(
        cred_port=_FakeErasureCreds(),
        storage=_FakeErasureStorage(),
        fence_and_drain=lambda ns: fenced.append(ns.operator_id),
        record_receipt=receipts.append,
    )
    receipt = runner.erase_operator(
        namespaces=namespaces, host_trees=trees, now_ms=1_700_000_000_000
    )

    assert fenced == [op_id]
    assert receipt.deleted_evidence_objects == 1
    assert receipt.deleted_backup_objects == 1
    assert receipt.remaining_evidence_objects == 0
    assert receipt.remaining_backup_objects == 0
    assert receipt.host_trees_removed is True
    assert receipts == [receipt]
    assert not trees.workspace_dir.exists()
    assert not trees.control_dir.exists()
    assert not trees.scratch_dir.exists()
    # Neighboring deployment untouched!
    assert buckets["epm-evidence"] == {ev_neighbor}
    assert buckets["epm-backups"] == {bk_neighbor}

    # Unresolved operator fails closed.
    with pytest.raises(ErasureFailed):
        resolve_erasure_namespaces_from_inventory(inv_db, str(uuid4()))


def test_admitted_workspace_policy_schema_checks_and_above_50mb_workspace(tmp_path):
    """Decision 6.1: unmetered_fair_use + usable_bytes IS NULL enforced in schemas & allows >50 MB writes."""
    # Pydantic contract rejects legacy 50_000_000 usable_bytes under unmetered_fair_use.
    with pytest.raises(ValidationError):
        AdmittedWorkspacePolicy(
            policy_id=str(uuid4()),
            policy_revision=1,
            quota_mode="unmetered_fair_use",
            usable_bytes=50_000_000,
            admission_hash="a" * 64,
        )
    valid_policy = AdmittedWorkspacePolicy(
        policy_id=str(uuid4()),
        policy_revision=1,
        quota_mode="unmetered_fair_use",
        usable_bytes=None,
        admission_hash="a" * 64,
    )
    assert valid_policy.usable_bytes is None

    # admin.sqlite storage_policies CHECK rejects usable_bytes=50_000_000 & bootstrap_free_unmetered_policy succeeds.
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
        policy, inserted = bootstrap_free_unmetered_policy(
            conn, created_at=1000, application_directory=application_root()
        )
        assert inserted is True
        assert policy.quota_mode == FREE_UNMETERED_QUOTA_MODE
        assert policy.usable_bytes is None
        policy_again, inserted_again = bootstrap_free_unmetered_policy(
            conn, created_at=2000, application_directory=application_root()
        )
        assert inserted_again is False
        assert policy_again.policy_id == policy.policy_id

    with pytest.raises(IntegrityError):
        with immediate_transaction(admin_eng) as conn:
            conn.execute(
                text(
                    "INSERT INTO storage_policies "
                    "(policy_id, plan_code, policy_version, quota_mode, usable_bytes, "
                    "backup_interval_seconds, retained_nightly_points, keep_warm, created_at) "
                    "VALUES (:pid, 'free', 2, 'unmetered_fair_use', 50000000, 86400, 7, 1, 1000)"
                ),
                {"pid": str(uuid4())},
            )
    admin_eng.dispose()

    # access.sqlite access_meta CHECK rejects zombie 50_000_000 & UsageAccountingStore allows > 50 MB!
    access_db = tmp_path / "access.sqlite"
    biz_db = tmp_path / "business.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=application_root())
    _init_business_db(biz_db, [])
    access_eng = create_sqlite_engine(access_db)
    biz_eng = create_sqlite_engine(biz_db)

    with pytest.raises(IntegrityError):
        with immediate_transaction(access_eng) as conn:
            conn.execute(
                text(
                    "INSERT INTO access_meta ("
                    "id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                    "issuer, subject, email_key, effective_access, access_epoch, session_generation, "
                    "not_before, effective_policy_id, quota_mode, usable_bytes, policy_revision, "
                    "maintenance_operation_id, restore_generation, revision"
                    ") VALUES ("
                    "1, :d, :o, :w, :b, 1, 'iss', NULL, 'iss:a@b.test', 'disabled', 1, 1, 1000, "
                    ":p, 'unmetered_fair_use', 50000000, 1, NULL, 1, 1)"
                ),
                {
                    "d": dep_id,
                    "o": str(uuid4()),
                    "w": str(uuid4()),
                    "b": str(uuid4()),
                    "p": str(uuid4()),
                },
            )

    with immediate_transaction(access_eng) as conn:
        conn.execute(
            text(
                "INSERT INTO access_meta ("
                "id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                "issuer, subject, email_key, effective_access, access_epoch, session_generation, "
                "not_before, effective_policy_id, quota_mode, usable_bytes, policy_revision, "
                "maintenance_operation_id, restore_generation, revision"
                ") VALUES ("
                "1, :d, :o, :w, :b, 1, 'iss', NULL, 'iss:a@b.test', 'disabled', 1, 1, 1000, "
                ":p, 'unmetered_fair_use', NULL, 1, NULL, 1, 1)"
            ),
            {
                "d": dep_id,
                "o": str(uuid4()),
                "w": str(uuid4()),
                "b": str(uuid4()),
                "p": str(uuid4()),
            },
        )
        # Seed usage_state above 50 MB (80 MB) and prove a 60 MB reservation still succeeds!
        conn.execute(
            text(
                "INSERT INTO usage_state "
                "(id, business_revision, committed_db_bytes, retained_file_bytes, "
                "observed_at, measurement_version, revision) "
                "VALUES (1, 'rev:1', 80000000, 0, 1000, 'logical-v1', 1)"
            )
        )

    accounting = UsageAccountingStore(access_eng, biz_eng, clock=lambda: 2000)
    snap = accounting.read_usage()
    assert snap is not None
    assert snap.quota_mode == "unmetered_fair_use"
    assert snap.usable_bytes is None
    assert snap.remaining_bytes is None
    res = accounting.reserve(
        str(uuid4()), "b" * 64, reserved_bytes=60_000_000, purpose="upload", source_epoch=1
    )
    assert res.state == "held"
    assert res.reserved_bytes == 60_000_000
    access_eng.dispose()
    biz_eng.dispose()


def test_r2_sqlite_v1_capacity_profile_and_near_cap_restore_headroom(tmp_path):
    """Decision 6.2: flat r2-sqlite-v1 profile + near-cap 320 MiB restore with 512 MiB upload pool full."""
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
        budget, inserted = bootstrap_r2_sqlite_v1_capacity_profile(
            conn, profile=profile, created_at=1000
        )
        assert inserted is True
        assert budget.trees.workspace.byte_ceiling == R2_SQLITE_V1_WORKSPACE_BYTES == 1024 * MIB
        assert budget.trees.workspace.inode_ceiling == R2_SQLITE_V1_WORKSPACE_INODES == 2048
        assert budget.trees.control.byte_ceiling == R2_SQLITE_V1_CONTROL_BYTES == 64 * MIB
        assert budget.trees.control.inode_ceiling == R2_SQLITE_V1_CONTROL_INODES == 768
        assert budget.trees.scratch.byte_ceiling == R2_SQLITE_V1_SCRATCH_BYTES == 1280 * MIB
        assert budget.trees.scratch.inode_ceiling == R2_SQLITE_V1_SCRATCH_INODES == 1024
        res = budget.reservation()
        assert res.data_bytes == R2_SQLITE_V1_TOTAL_BYTES == 2368 * MIB
        assert res.data_inodes == R2_SQLITE_V1_TOTAL_INODES == 3840
        # Idempotent repeat returns inserted=False.
        _, inserted2 = bootstrap_r2_sqlite_v1_capacity_profile(
            conn, profile=profile, created_at=2000
        )
        assert inserted2 is False
    admin_eng.dispose()

    # Qualify near-cap 320 MiB live DB restoring a 320 MiB backup while 512 MiB upload pool is full!
    # scratch ceiling = 1,280 MiB; upload pool occupies 512 MiB -> 768 MiB recovery lane remains free.
    # workspace ceiling = 1,024 MiB; live DB occupies 320 MiB -> 704 MiB free (>= 320 + 128 = 448 MiB).
    pool = UploadScratchPool(scratch_free_reader=lambda: R2_SQLITE_V1_SCRATCH_BYTES)
    with pool.reserve(256 * MIB), pool.reserve(256 * MIB):
        assert pool.snapshot()["used_bytes"] == 512 * MIB
        scratch_recovery_free = R2_SQLITE_V1_SCRATCH_BYTES - pool.snapshot()["used_bytes"]
        assert scratch_recovery_free == 768 * MIB
        preflight_restore_headroom(
            RestoreHeadroomRequest(
                scratch_recovery_free_bytes=scratch_recovery_free,
                workspace_free_bytes=R2_SQLITE_V1_WORKSPACE_BYTES - 320 * MIB,
                backup_archive_bytes=320 * MIB,
                restored_db_bytes=320 * MIB,
            )
        )


def test_internal_ops_alerts_combined_gross_budget_and_gc_systemd_unit(tmp_path):
    """Decision 6.3: 4-leg metering, 100/500 GB + 250/1000 GiB alerts, telemetry_stale, combined budget."""
    metrics = TransferMetricsStore(tmp_path / "transfer-metrics.sqlite")
    op_id = str(uuid4())
    policy = BlobProxyPolicy()

    # 1. Full restore verification scan (r2_inbound_read_bytes only) triggers ZERO outbound alerts.
    metrics.record_transfer(
        operator_id=op_id,
        transfer_leg="r2_inbound_read_bytes",
        byte_count=2000 * GIB,
        utc_day="2026-12-21",
    )
    metrics.record_heartbeat("epm-blob-proxy", now_ms=10_000_000)
    summary_scan = evaluate_operator_storage_alerts(
        metrics,
        OperatorStorageAlertRequest(
            operator_id=op_id,
            dedup_bytes=10 * GB,
            policy=policy,
            as_of_utc_date="2026-12-21",
            now_ms=10_001_000,
        ),
    )
    assert summary_scan.fair_use.rolling_30d_outbound_bytes == 0
    assert summary_scan.fair_use.egress_30d_alert is None
    assert summary_scan.fair_use.storage_alert is None
    assert summary_scan.telemetry_stale is False

    # 2. Storage 100 GB / 500 GB + 30d outbound 250 GiB / 1000 GiB fire & auto-clear as old day ages out.
    metrics.record_transfer(
        operator_id=op_id,
        transfer_leg="gce_out_tunnel_download_bytes",
        byte_count=300 * GIB,
        utc_day="2026-11-22",
    )
    s_soft = evaluate_operator_storage_alerts(
        metrics,
        OperatorStorageAlertRequest(
            operator_id=op_id,
            dedup_bytes=120 * GB,
            policy=policy,
            as_of_utc_date="2026-12-21",
            now_ms=10_001_000,
        ),
    )
    assert s_soft.fair_use.storage_alert == "soft_100gb"
    assert s_soft.fair_use.egress_30d_alert == "soft_250gib"

    metrics.record_transfer(
        operator_id=op_id,
        transfer_leg="gce_out_worker_upload_bytes",
        byte_count=800 * GIB,
        utc_day="2026-11-22",
    )
    s_high = evaluate_operator_storage_alerts(
        metrics,
        OperatorStorageAlertRequest(
            operator_id=op_id,
            dedup_bytes=550 * GB,
            policy=policy,
            as_of_utc_date="2026-12-21",
            now_ms=10_001_000 + 4_000_000,  # > 1 hour silence -> telemetry_stale!
        ),
    )
    assert s_high.fair_use.storage_alert == "high_500gb"
    assert s_high.fair_use.egress_30d_alert == "high_1000gib"
    assert s_high.telemetry_stale is True
    assert s_high.stale_emitters == ("epm-blob-proxy",)

    # Advance one UTC day so 2026-11-22 falls outside the trailing 30-day window -> auto-clears!
    s_cleared = evaluate_operator_storage_alerts(
        metrics,
        OperatorStorageAlertRequest(
            operator_id=op_id,
            dedup_bytes=10 * GB,
            policy=policy,
            as_of_utc_date="2026-12-22",
            now_ms=10_001_000,
        ),
    )
    assert s_cleared.fair_use.rolling_30d_outbound_bytes == 0
    assert s_cleared.fair_use.egress_30d_alert is None

    # 3. Combined Admin gross budget check (GCP gross before credits + Cloudflare Workers + R2).
    assert PILOT_0_BUDGET_ENVELOPE.gcp_sub_budget_usd == Decimal("240.00")
    assert GROWTH_100_BUDGET_ENVELOPE.gcp_sub_budget_usd == Decimal("275.00")
    eval_over = evaluate_combined_gross_budget(
        GROWTH_100_BUDGET_ENVELOPE,
        CombinedGrossSpendInput(
            gcp_gross_usd=Decimal("280.00"),
            cloudflare_workers_usd=Decimal("5.00"),
            explicit_r2_storage_usd=Decimal("19.68"),
        ),
    )
    assert eval_over.combined_total_usd == Decimal("304.68")
    assert eval_over.badge == "exceeded_100"
    assert eval_over.gcp_sub_budget_badge == "exceeded_100"

    # 4. Hardened epm-evidence-gc systemd unit isolates parent R2 secret.
    unit = service_unit("evidence_gc")
    assert "User=epm-evidence-gc" in unit
    assert "ProtectSystem=strict" in unit
    assert "-/run/credentials/epm-r2-cred-issuer.service" in unit
