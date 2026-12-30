"""Focused verification tests for STORAGE-001.3:
- Complete-R2 backup gate (refuses local-only rows or files/managed leftovers)
- Reference-only nightly backups (epm-hosted-recovery-v2-r2-refs) + signed evidence-refs.json
- Restore incremental headroom preflight + 4-state R2 evidence verification
- Streamed detached portable export (O(1) scratch inodes, >1,200 files, offline restore, late-failure cleanup)
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text

from app.modules.portfolio.infrastructure.directory_reader import active_unit_count
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.infrastructure.cse_crypto import (
    CseContext,
    CseEncryptParams,
    encrypt_stream,
)
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobNotFound,
    BlobObjectMetadata,
    BlobProxyDenied,
    BlobProxyUnavailable,
    BlobRateLimited,
)
from app.modules.host_agent.infrastructure.blob_transport import ByteRange
from app.modules.hosted_recovery.domain.models import (
    MANIFEST_FORMAT_VERSION_R2_REFS,
    ObjectMetadata,
)
from app.modules.hosted_recovery.infrastructure.engine import ChunkedAeadBackupEngine
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.application.recovery_contracts import (
    Capture,
    WorkspaceRecoveryCommand,
)
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.infrastructure.hosted_recovery import (
    HostedWorkspaceRecoveryService,
    kms_ref_to_db_ref,
)
from app.modules.workspace.infrastructure.portable_export import (
    PortableExportConfig,
    PortableExportError,
    ScratchHeadroom,
    StreamedPortableExporter,
    provision_shared_export_spool,
)
from app.modules.workspace.infrastructure.r2_recovery import (
    EVIDENCE_REFS_FILENAME,
    CompleteR2GateError,
    EvidenceRefInventoryStore,
    EvidenceRefsVerificationError,
    InventoryScope,
    RestoreHeadroomError,
    RestoreHeadroomRequest,
    RestoreReconcileInputs,
    enforce_complete_r2_gate,
    preflight_restore_headroom,
    reconcile_restored_r2_evidence,
    verify_signed_evidence_refs,
)
from app.platform.config import LocalConfig, application_root
from app.platform.hosted_contracts.authority import (
    OperatorAuthority,
    OperatorRestoreAuthority,
    ServiceAuthority,
)
from app.platform.hosted_contracts.operations import CommandIntent, OperationState
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

KMS_KEY_REF = "projects/epm-test/locations/us-west1/keyRings/epm/cryptoKeys/operator-kek"
PASSPHRASE = "correct-horse-battery-staple"


class _AllowPropertyValidator:
    def validate_retained(self, _conn, _link: object) -> None:
        return None


class _FakeBackupTransport:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, key: str, data: bytes) -> ObjectMetadata:
        self.objects[key] = data
        return ObjectMetadata(exists=True, sha256=hashlib.sha256(data).hexdigest(), size=len(data))

    def get_object(self, key: str) -> tuple[bytes, ObjectMetadata]:
        data = self.objects[key]
        return data, ObjectMetadata(
            exists=True, sha256=hashlib.sha256(data).hexdigest(), size=len(data)
        )

    def head_object(self, key: str) -> ObjectMetadata:
        data = self.objects.get(key)
        if data is None:
            return ObjectMetadata(exists=False)
        return ObjectMetadata(exists=True, sha256=hashlib.sha256(data).hexdigest(), size=len(data))

    def list_objects(self, prefix: str) -> list[str]:
        return sorted(k for k in self.objects if k.startswith(prefix))

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    def kms_wrap(self, key_ref: str, plaintext: bytes, *, aad: bytes) -> bytes:
        return key_ref.encode("ascii") + b"|" + aad + b"|" + plaintext

    def kms_unwrap(self, key_ref: str, ciphertext: bytes, *, aad: bytes) -> bytes:
        prefix = key_ref.encode("ascii") + b"|" + aad + b"|"
        assert ciphertext.startswith(prefix)
        return ciphertext[len(prefix) :]


class _FakeBlobAndKmsProxy:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.error_by_digest: dict[str, Exception] = {}

    def kms_wrap(self, key_ref: str, plaintext_kek: bytes, *, aad: bytes) -> bytes:
        return key_ref.encode("ascii") + b"|" + aad + b"|" + plaintext_kek

    def kms_unwrap(self, key_ref: str, wrapped_kek: bytes, *, aad: bytes) -> bytes:
        prefix = key_ref.encode("ascii") + b"|" + aad + b"|"
        assert wrapped_kek.startswith(prefix)
        return wrapped_kek[len(prefix) :]

    def head_blob(self, content_sha256: str) -> BlobObjectMetadata:
        if content_sha256 in self.error_by_digest:
            raise self.error_by_digest[content_sha256]
        data = self.objects.get(content_sha256)
        if data is None:
            return BlobObjectMetadata(exists=False, key=content_sha256)
        return BlobObjectMetadata(
            exists=True, key=content_sha256, etag=f"etag-{content_sha256[:8]}", size=len(data)
        )

    def get_blob_stream(self, content_sha256: str, *, byte_range: ByteRange | None = None):
        if content_sha256 in self.error_by_digest:
            raise self.error_by_digest[content_sha256]
        data = self.objects.get(content_sha256)
        if data is None:
            raise BlobNotFound("Missing.")
        sliced = data if byte_range is None else data[byte_range.start : byte_range.end + 1]
        meta = BlobObjectMetadata(
            exists=True, key=content_sha256, etag=f"etag-{content_sha256[:8]}", size=len(sliced)
        )
        return meta, iter((sliced,))


def _insert_file_row(
    db_path: Path,
    *,
    dep_id: str,
    op_id: str,
    sha256_hex: str,
    size_bytes: int,
    provider: str = "r2",
    state: str = "available",
    kek_id: str | None = None,
) -> str:
    fid = str(uuid4())
    now_iso = datetime.now(UTC).isoformat()
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO file_records "
            "(id, original_name, media_type, size_bytes, content_sha256, created_at) "
            "VALUES (?, ?, 'application/pdf', ?, ?, ?)",
            (fid, f"{sha256_hex[:8]}.pdf", size_bytes, sha256_hex, now_iso),
        )
        if provider == "r2":
            conn.execute(
                "INSERT INTO file_content_locations ("
                "file_id, storage_provider, local_relative_path, r2_object_key, "
                "encryption_format, kek_id, storage_state, integrity_check_state, verified_at"
                ") VALUES (?, 'r2', NULL, ?, 'epm-evidence-cse-v1', ?, ?, 'verified', ?)",
                (
                    fid,
                    f"deployments/{dep_id}/operators/{op_id}/blobs/{sha256_hex}",
                    kek_id or str(uuid4()),
                    state,
                    now_iso,
                ),
            )
        else:
            conn.execute(
                "INSERT INTO file_content_locations ("
                "file_id, storage_provider, local_relative_path, r2_object_key, "
                "encryption_format, kek_id, storage_state, integrity_check_state, verified_at"
                ") VALUES (?, 'local', ?, NULL, NULL, NULL, ?, 'verified', ?)",
                (fid, f"managed/{sha256_hex}", state, now_iso),
            )
        conn.execute(
            "INSERT INTO file_links ("
            "id, file_id, entity_type, entity_id, purpose, created_at, archived_at, archive_reason"
            ") VALUES (?, ?, 'property', ?, 'doc', ?, NULL, NULL)",
            (str(uuid4()), fid, str(uuid4()), now_iso),
        )
        conn.commit()
    return fid


def _init_hosted_recovery_env(tmp_path: Path):
    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    ws_root = (tmp_path / "workspace").resolve()
    live_dir = ws_root / "live"
    live_dir.mkdir(mode=0o700, parents=True)
    scratch = (tmp_path / "scratch").resolve()
    scratch.mkdir(mode=0o700)
    control = (tmp_path / "control").resolve()
    control.mkdir(mode=0o700)

    ws_service = WorkspaceService(
        LocalConfig(config_path=control / "ws.json", workspace_path=live_dir)
    )
    ws_service.initialize()
    manifest = json.loads(ws_service.paths.manifest.read_text(encoding="utf-8"))
    manifest["workspaceId"] = ws_id
    ws_service.paths.manifest.write_text(json.dumps(manifest), encoding="utf-8")
    biz_engine = create_sqlite_engine(ws_service.paths.database)
    with immediate_transaction(biz_engine) as conn:
        conn.execute(text("UPDATE workspace_metadata SET workspace_id = :w"), {"w": ws_id})
    biz_engine.dispose()

    rec_db = control / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())
    rec_engine = create_sqlite_engine(rec_db)
    with immediate_transaction(rec_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta ("
                "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                ") VALUES (1, :w, :dref, 1, 1, 'live', :kref, 'epm/demo', 1)"
            ),
            {"w": ws_id, "dref": f"dep:{dep_id}", "kref": kms_ref_to_db_ref(KMS_KEY_REF)},
        )
        conn.execute(
            text(
                "INSERT INTO backup_state ("
                "id, last_point_id, protected_business_revision, protected_files_generation, "
                "protected_source_generation, protection_state, dirty_since, last_checked_at, "
                "last_backup_attempt_at, consecutive_failures, last_error_code, revision"
                ") VALUES (1, NULL, NULL, NULL, NULL, 'unavailable', NULL, 1000, NULL, 0, NULL, 1)"
            )
        )

    access_db = control / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=application_root())
    access_engine = create_sqlite_engine(access_db)
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO access_meta ("
                "id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                "claim_assignment_revision, issuer, subject, email_key, effective_access, "
                "access_epoch, session_generation, not_before, effective_policy_id, usable_bytes, "
                "plan_code,policy_version,max_units,max_members,storage_mode,subscription_lifecycle,subscription_effective_at,subscription_expires_at,policy_revision, maintenance_operation_id, restore_generation, revision"
                ") VALUES (1, :d, :o, :w, :b, 1, NULL, 'iss', NULL, 'iss:a@b.invalid', 'disabled', "
                "1, 1, 0, :p, NULL, 'pilot',1,NULL,1,'unmetered_fair_use','active',0,NULL,1, NULL, 1, 1)"
            ),
            {"d": dep_id, "o": op_id, "w": ws_id, "b": str(uuid4()), "p": str(uuid4())},
        )
        from app.modules.hosted_access.infrastructure.schema_store import record_initial_binding

        record_initial_binding(conn)

    from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore

    business = create_sqlite_engine(ws_service.paths.database)
    try:
        UsageAccountingStore(access_engine, business, clock=lambda: 1).refresh_usage_state()
    finally:
        business.dispose()

    return {
        "dep_id": dep_id,
        "op_id": op_id,
        "ws_id": ws_id,
        "ws_root": ws_root,
        "live_dir": live_dir,
        "ws_service": ws_service,
        "scratch": scratch,
        "control": control,
        "rec_db": rec_db,
        "rec_engine": rec_engine,
        "access_engine": access_engine,
    }


def _encrypt_blob(payload: bytes, ctx: CseContext, kek_id: str, kek: bytes) -> tuple[str, bytes]:
    sha = hashlib.sha256(payload).hexdigest()
    ct = b"".join(
        encrypt_stream(
            io.BytesIO(payload),
            CseEncryptParams(
                context=ctx,
                kek_id=kek_id,
                workspace_kek=kek,
                content_sha256_hex=sha,
                total_plaintext_bytes=len(payload),
            ),
        )
    )
    return sha, ct


def _make_capture_cmd(dep_id: str, op_id: str, ws_id: str, key: str) -> WorkspaceRecoveryCommand:
    intent = CommandIntent(
        deployment_id=dep_id,
        scope=WorkspaceScope(operator_id=op_id, workspace_id=ws_id),
        kind="capture",
        expected_revision=1,
        access_epoch=1,
        payload=Capture(expected_checkpoint_revision=1, capture_policy_ref="policy:fresh-offsite"),
    )
    return WorkspaceRecoveryCommand(
        operation_id=str(uuid4()),
        idempotency_key=key,
        intent=intent,
        request_hash=semantic_hash(intent),
    )


def test_complete_r2_gate_and_reference_only_backup_with_signed_inventory(tmp_path):
    """Decisions 4.1 & 4.2: Complete-R2 gate refuses local files; R2 backup writes v2 refs + signed inventory."""
    env = _init_hosted_recovery_env(tmp_path)
    now = [10_000]
    signer_key = Ed25519PrivateKey.generate()
    transport = _FakeBackupTransport()
    backup_engine = ChunkedAeadBackupEngine(transport)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    active_kek_id, active_kek = key_store.ensure_active_key()

    # Seed one valid R2 blob + one local file to prove gate fails closed.
    r2_bytes = b"%PDF-1.7\nr2-evidence-1"
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )
    r2_sha, proxy.objects[hashlib.sha256(r2_bytes).hexdigest()] = _encrypt_blob(
        r2_bytes, ctx, active_kek_id, active_kek
    )
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=r2_sha,
        size_bytes=len(r2_bytes),
        provider="r2",
        kek_id=active_kek_id,
    )
    local_bytes = b"%PDF-1.7\nlocal-only"
    local_sha = hashlib.sha256(local_bytes).hexdigest()
    local_fid = _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=local_sha,
        size_bytes=len(local_bytes),
        provider="local",
    )

    refs_path = env["control"] / EVIDENCE_REFS_FILENAME
    service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=env["rec_engine"],
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        summary_key_id="host-key-1",
        evidence_storage_provider="r2",
        evidence_refs_path=refs_path,
        blob_proxy=proxy,
        evidence_key_store=key_store,
    )
    actor = ServiceAuthority(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        service="operator_backup",
        authenticated_channel_ref="channel:local-test",
    )

    # 1. Refused when even a single 'local' DB row exists.
    outcome = service.execute(
        actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-local-row")
    )
    assert outcome.state == OperationState.FAILED
    assert outcome.error_code == "complete_r2_gate_failed"
    assert transport.objects == {}

    # Remove local DB row, leave stray file under files/managed/ -> still refused.
    with closing(sqlite3.connect(env["ws_service"].paths.database)) as conn:
        conn.execute("DELETE FROM file_links WHERE file_id = ?", (local_fid,))
        conn.execute("DELETE FROM file_content_locations WHERE file_id = ?", (local_fid,))
        conn.execute("DELETE FROM file_records WHERE id = ?", (local_fid,))
        conn.commit()
    managed_dir = env["live_dir"] / "files" / "managed"
    managed_dir.mkdir(parents=True, exist_ok=True)
    stray = managed_dir / local_sha
    stray.write_bytes(local_bytes)
    with closing(sqlite3.connect(env["ws_service"].paths.database)) as conn:
        with pytest.raises(CompleteR2GateError):
            enforce_complete_r2_gate(conn, env["live_dir"])
    stray.unlink()

    # 2. Now clean R2-only workspace captures epm-hosted-recovery-v2-r2-refs with embedded evidence_keys.
    now[0] += 1000
    ok = service.execute(
        actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-r2-clean")
    )
    assert ok.state == OperationState.SUCCEEDED
    point_id = ok.result.point_id
    manifest, _, _, _ = backup_engine.load_manifest(
        manifest_ref=f"manifests/{point_id}.json.enc",
        expected_deployment_id=env["dep_id"],
        expected_scope_kind="operator",
        expected_operator_id=env["op_id"],
        expected_workspace_id=env["ws_id"],
        expected_point_id=point_id,
    )
    assert manifest.format_version == MANIFEST_FORMAT_VERSION_R2_REFS
    assert manifest.files == []
    assert [(b.content_sha256, b.size_bytes) for b in manifest.blob_refs] == [
        (r2_sha, len(r2_bytes))
    ]
    assert [k.kek_id for k in manifest.evidence_keys] == [active_kek_id]

    # 3. Signed evidence-refs.json matches recovery.sqlite committed == published generation.
    scope = InventoryScope(env["dep_id"], env["op_id"], env["ws_id"])
    verified_refs = verify_signed_evidence_refs(refs_path, signer_key.public_key(), scope)
    assert verified_refs["retained_point_refs"] == {point_id: [r2_sha]}
    assert verified_refs["pending_capture_refs"] == {}
    with env["rec_engine"].connect() as conn:
        pub = (
            conn.execute(
                text(
                    "SELECT committed_generation, published_generation, reconciliation_required "
                    "FROM evidence_ref_publication_state WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
        assert (
            pub["committed_generation"]
            == pub["published_generation"]
            == verified_refs["inventory_generation"]
        )
        assert pub["reconciliation_required"] == 0

    # Wrong scope or tampered JSON fails closed.
    with pytest.raises(EvidenceRefsVerificationError):
        verify_signed_evidence_refs(
            refs_path,
            signer_key.public_key(),
            InventoryScope(str(uuid4()), env["op_id"], env["ws_id"]),
        )

    # Reconciliation required flag blocks GC until reconciled & republished.
    inv_store = EvidenceRefInventoryStore(
        env["rec_engine"], scope, output_path=refs_path, signer_key=signer_key
    )
    inv_store.mark_reconciliation_required(now[0] + 100)
    with env["rec_engine"].connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT committed_generation, published_generation, reconciliation_required "
                    "FROM evidence_ref_publication_state WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
        assert row["reconciliation_required"] == 1
        assert row["published_generation"] < row["committed_generation"]
    reconciled_gen = inv_store.reconcile_and_publish(
        retained_point_refs={point_id: [r2_sha]},
        prior_incarnation_refs={"prior-1": [r2_sha]},
        now=now[0] + 200,
    )
    reverified = verify_signed_evidence_refs(refs_path, signer_key.public_key(), scope)
    assert reverified["inventory_generation"] == reconciled_gen
    assert reverified["prior_incarnation_refs"] == {"prior-1": [r2_sha]}

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_restore_headroom_preflight_and_4_state_r2_reconciliation(tmp_path):
    """Decisions 4.3 & 6.2: incremental headroom preflight + 4-state R2 restore verification."""
    # 1. Near-cap 320 MiB DB restoring 320 MiB backup with 704 MiB workspace free & 768 MiB scratch lane passes.
    mib = 1024 * 1024
    preflight_restore_headroom(
        RestoreHeadroomRequest(
            scratch_recovery_free_bytes=768 * mib,
            workspace_free_bytes=704 * mib,
            backup_archive_bytes=320 * mib,
            restored_db_bytes=320 * mib,
        )
    )
    # Insufficient scratch recovery lane fails closed.
    with pytest.raises(RestoreHeadroomError):
        preflight_restore_headroom(
            RestoreHeadroomRequest(
                scratch_recovery_free_bytes=700 * mib,
                workspace_free_bytes=704 * mib,
                backup_archive_bytes=320 * mib,
                restored_db_bytes=320 * mib,
            )
        )
    # Insufficient workspace headroom (e.g., unpurged 320 MiB prior-N leaves only 384 MiB free) fails closed.
    with pytest.raises(RestoreHeadroomError):
        preflight_restore_headroom(
            RestoreHeadroomRequest(
                scratch_recovery_free_bytes=768 * mib,
                workspace_free_bytes=384 * mib,
                backup_archive_bytes=320 * mib,
                restored_db_bytes=320 * mib,
            )
        )

    # 2. 4-state R2 reconciliation on a restored SQLite DB.
    env = _init_hosted_recovery_env(tmp_path)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )

    def _encrypt(payload: bytes) -> tuple[str, bytes]:
        return _encrypt_blob(payload, ctx, kek_id, kek)

    good_bytes = b"%PDF-1.7\ngood-evidence"
    good_sha, good_ct = _encrypt(good_bytes)
    proxy.objects[good_sha] = good_ct

    corrupt_bytes = b"%PDF-1.7\ncorrupt-evidence"
    corrupt_sha, corrupt_ct = _encrypt(corrupt_bytes)
    bad_ct = bytearray(corrupt_ct)
    bad_ct[-1] ^= 0xFF
    proxy.objects[corrupt_sha] = bytes(bad_ct)

    missing_bytes = b"%PDF-1.7\nmissing-evidence"
    missing_sha = hashlib.sha256(missing_bytes).hexdigest()

    outage_bytes = b"%PDF-1.7\noutage-evidence"
    outage_sha, outage_ct = _encrypt(outage_bytes)
    proxy.objects[outage_sha] = outage_ct
    proxy.error_by_digest[outage_sha] = BlobRateLimited("429 throttled")

    db_path = env["ws_service"].paths.database
    fid_good = _insert_file_row(
        db_path,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=good_sha,
        size_bytes=len(good_bytes),
        kek_id=kek_id,
    )
    fid_corrupt = _insert_file_row(
        db_path,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=corrupt_sha,
        size_bytes=len(corrupt_bytes),
        kek_id=kek_id,
    )
    fid_missing = _insert_file_row(
        db_path,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=missing_sha,
        size_bytes=len(missing_bytes),
        kek_id=kek_id,
    )
    fid_outage = _insert_file_row(
        db_path,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=outage_sha,
        size_bytes=len(outage_bytes),
        kek_id=kek_id,
    )

    # Pass A: HEAD existence pass -> never promotes to 'verified'; outage never marks 'missing'.
    head_report = reconcile_restored_r2_evidence(
        RestoreReconcileInputs(
            restored_db_path=db_path,
            blob_proxy=proxy,
            key_store=key_store,
            context=ctx,
            full_verify=False,
        )
    )
    assert head_report.missing_digests == (missing_sha,)
    assert set(head_report.pending_digests) == {good_sha, corrupt_sha}
    assert head_report.verified_digests == ()
    assert head_report.deferred_digests == (outage_sha,)
    assert head_report.transient_outage is True

    with closing(sqlite3.connect(db_path)) as conn:
        states = dict(
            conn.execute(
                "SELECT file_id, storage_state || ':' || integrity_check_state "
                "FROM file_content_locations"
            ).fetchall()
        )
    assert states[fid_good] == "available:verification_pending"
    assert states[fid_corrupt] == "available:verification_pending"
    assert states[fid_missing] == "missing:verification_pending"
    assert states[fid_outage] == "available:verification_pending"

    # Pass B: Full verification pass (still with 403/503 outage on outage_sha) ->
    # good -> verified, corrupt -> quarantined, missing -> missing, outage -> unchanged available/pending.
    proxy.error_by_digest[outage_sha] = BlobProxyUnavailable("503 down")
    full_report = reconcile_restored_r2_evidence(
        RestoreReconcileInputs(
            restored_db_path=db_path,
            blob_proxy=proxy,
            key_store=key_store,
            context=ctx,
            full_verify=True,
        )
    )
    assert full_report.verified_digests == (good_sha,)
    assert full_report.quarantined_digests == (corrupt_sha,)
    assert full_report.missing_digests == (missing_sha,)
    assert full_report.deferred_digests == (outage_sha,)
    assert full_report.transient_outage is True

    with closing(sqlite3.connect(db_path)) as conn:
        states = dict(
            conn.execute(
                "SELECT file_id, storage_state || ':' || integrity_check_state "
                "FROM file_content_locations"
            ).fetchall()
        )
        audit_types = {row[0] for row in conn.execute("SELECT action FROM audit_events").fetchall()}
    assert states[fid_good] == "available:verified"
    assert states[fid_corrupt] == "quarantined:verification_pending"
    assert states[fid_missing] == "missing:verification_pending"
    assert states[fid_outage] == "available:verification_pending"
    assert {"restore_missing_evidence", "restore_quarantined_evidence"} <= audit_types

    # Transient 403 denied also never marks missing.
    proxy.error_by_digest[outage_sha] = BlobProxyDenied("403 temporary")
    denied_report = reconcile_restored_r2_evidence(
        RestoreReconcileInputs(
            restored_db_path=db_path,
            blob_proxy=proxy,
            key_store=key_store,
            context=ctx,
            full_verify=False,
        )
    )
    assert denied_report.deferred_digests == (outage_sha,)
    assert denied_report.transient_outage is True

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_streamed_detached_portable_export_offline_restore_and_late_failure_cleanup(
    tmp_path, monkeypatch
):
    """Decision 4.4: >1,200 distinct blobs, O(1) scratch inodes, offline restore, late-failure cleanup."""
    env = _init_hosted_recovery_env(tmp_path)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )

    # Seed 1,205 distinct small R2 blobs (> 1,024 scratch inode ceiling!) in a single fast batch.
    db_path = env["ws_service"].paths.database
    now_iso = datetime.now(UTC).isoformat()
    blob_count = 1205
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for idx in range(blob_count):
            payload = f"%PDF-1.7\nrecord-{idx}".encode("ascii")
            sha, ct = _encrypt_blob(payload, ctx, kek_id, kek)
            proxy.objects[sha] = ct
            fid = str(uuid4())
            conn.execute(
                "INSERT INTO file_records "
                "(id, original_name, media_type, size_bytes, content_sha256, created_at) "
                "VALUES (?, ?, 'application/pdf', ?, ?, ?)",
                (fid, f"doc-{idx}.pdf", len(payload), sha, now_iso),
            )
            conn.execute(
                "INSERT INTO file_content_locations ("
                "file_id, storage_provider, local_relative_path, r2_object_key, "
                "encryption_format, kek_id, storage_state, integrity_check_state, verified_at"
                ") VALUES (?, 'r2', NULL, ?, 'epm-evidence-cse-v1', ?, 'available', 'verified', ?)",
                (
                    fid,
                    f"deployments/{env['dep_id']}/operators/{env['op_id']}/blobs/{sha}",
                    kek_id,
                    now_iso,
                ),
            )
            conn.execute(
                "INSERT INTO file_links ("
                "id, file_id, entity_type, entity_id, purpose, created_at, archived_at, archive_reason"
                ") VALUES (?, ?, 'property', ?, 'doc', ?, NULL, NULL)",
                (str(uuid4()), fid, str(uuid4()), now_iso),
            )
        conn.commit()

    spool_dir = provision_shared_export_spool((tmp_path / "export-spool").resolve())
    exporter = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            headroom_probe=lambda _p: ScratchHeadroom(
                available_bytes=200 * 1024 * 1024, available_inodes=10
            ),
        )
    )

    # 1. Late injected failure midway through streaming cleans up all spool & scratch artifacts.
    failed_out = tmp_path / "exports" / "failed.epm-export"
    streamed_so_far = [0]

    def _inject_late_failure(_sha: str) -> None:
        streamed_so_far[0] += 1
        if streamed_so_far[0] == 50:
            raise RuntimeError("Injected late disk/proxy failure")

    with pytest.raises(PortableExportError):
        exporter.export(PASSPHRASE, failed_out, on_blob_streamed=_inject_late_failure)
    assert not failed_out.exists()
    assert [p for p in spool_dir.iterdir() if not p.name.startswith(".")] == []
    assert not (spool_dir / ".spool-reservations.json").exists()
    assert list(env["scratch"].iterdir()) == []

    # 2. Full export of 1,205 blobs succeeds with O(1) scratch files (only 1 detached SQLite snapshot!).
    max_scratch_files = [0]

    def _observe_scratch(_sha: str) -> None:
        count = sum(1 for p in env["scratch"].rglob("*") if p.is_file())
        max_scratch_files[0] = max(max_scratch_files[0], count)

    export_out = tmp_path / "exports" / "portable.epm-export"
    result = exporter.export(PASSPHRASE, export_out, on_blob_streamed=_observe_scratch)
    assert result.archive_path == export_out
    assert result.rewritten_r2_records == blob_count
    assert result.exported_blobs == blob_count
    assert max_scratch_files[0] == 1  # Strictly O(1) scratch inode usage!
    assert [p for p in spool_dir.iterdir() if not p.name.startswith(".")] == []
    assert not (spool_dir / ".spool-reservations.json").exists()
    assert list(env["scratch"].iterdir()) == []

    # Live hosted DB remains completely untouched ('r2').
    with closing(sqlite3.connect(db_path)) as conn:
        providers = {
            row[0]
            for row in conn.execute("SELECT DISTINCT storage_provider FROM file_content_locations")
        }
    assert providers == {"r2"}

    # 3. Restore exported archive COMPLETELY OFFLINE (zero R2 proxy, zero KMS) via BackupService.
    class _RegistryStub:
        def as_mapping(self):
            return {"property": _AllowPropertyValidator()}

    monkeypatch.setattr(
        "app.platform.product_migrations.build_file_link_policy_registry",
        lambda: _RegistryStub(),
    )
    monkeypatch.setattr(
        "app.modules.workspace.infrastructure.portable_export.build_file_link_policy_registry",
        lambda: _RegistryStub(),
    )
    offline_dest = tmp_path / "offline-restored"
    backup_service = BackupService(
        env["ws_service"],
        AuditRecorder(SQLiteAuditRepository(db_path)),
        lambda db: AuditRecorder(SQLiteAuditRepository(db)),
    )
    restored = backup_service.restore(export_out, PASSPHRASE, offline_dest)
    restored_db = restored.workspace_path / "database" / "property-management.sqlite"
    with closing(sqlite3.connect(restored_db)) as conn:
        restored_providers = {
            row[0]
            for row in conn.execute("SELECT DISTINCT storage_provider FROM file_content_locations")
        }
        restored_count = conn.execute("SELECT COUNT(*) FROM file_content_locations").fetchone()[0]
    assert restored_providers == {"local"}
    assert restored_count == blob_count
    assert len(list((restored.workspace_path / "files" / "managed").iterdir())) == blob_count

    # 4. Unavailable retained file fails export closed immediately.
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute(
            "UPDATE file_content_locations SET storage_state = 'missing' "
            "WHERE rowid = (SELECT MIN(rowid) FROM file_content_locations)"
        )
        conn.commit()
    with pytest.raises(PortableExportError, match="storage_state='missing'"):
        exporter.export(PASSPHRASE, tmp_path / "exports" / "should-fail.epm-export")

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_end_to_end_r2_hosted_restore_restores_keys_and_tracks_prior_incarnation(tmp_path):
    """End-to-end R2 capture -> mutate live -> restore -> evidence_keys & prior_incarnation_refs preserved."""
    env = _init_hosted_recovery_env(tmp_path)
    now = [20_000]
    signer_key = Ed25519PrivateKey.generate()
    transport = _FakeBackupTransport()
    backup_engine = ChunkedAeadBackupEngine(transport)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )

    blob1 = b"%PDF-1.7\nblob-before-restore"
    sha1, ct1 = _encrypt_blob(blob1, ctx, kek_id, kek)
    proxy.objects[sha1] = ct1
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha1,
        size_bytes=len(blob1),
        kek_id=kek_id,
    )

    refs_path = env["control"] / EVIDENCE_REFS_FILENAME
    mib = 1024 * 1024
    service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=env["rec_engine"],
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        summary_key_id="host-key-1",
        evidence_storage_provider="r2",
        evidence_refs_path=refs_path,
        blob_proxy=proxy,
        evidence_key_store=key_store,
        restore_headroom_reader=lambda: (768 * mib, 704 * mib),
    )

    cap = service.execute(
        ServiceAuthority(
            deployment_id=env["dep_id"],
            scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
            service="operator_backup",
            authenticated_channel_ref="channel:local-test",
        ),
        _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-initial"),
    )
    assert cap.state == OperationState.SUCCEEDED
    point_id = cap.result.point_id

    # Add a unique blob to live DB after capture -> becomes part of displaced prior incarnation!
    blob2 = b"%PDF-1.7\nblob-only-in-prior"
    sha2, ct2 = _encrypt_blob(blob2, ctx, kek_id, kek)
    proxy.objects[sha2] = ct2
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha2,
        size_bytes=len(blob2),
        kek_id=kek_id,
    )

    now[0] += 5_000
    ws_scope = WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"])
    preview_actor = OperatorAuthority(
        deployment_id=env["dep_id"],
        scope=ws_scope,
        identity_proof_ref="sess:1",
    )
    preview = service.preview_restore(preview_actor, point_id=point_id)
    op_actor = OperatorRestoreAuthority(
        deployment_id=env["dep_id"],
        scope=ws_scope,
        identity_proof_ref="sess:1",
        step_up_ref="stepup:1",
        step_up_at=now[0],
        confirmed_request_hash=preview.exact_request_hash,
    )
    res = service.confirm_restore(
        op_actor,
        point_id=point_id,
        preview_id=preview.preview_id,
        idempotency_key="restore-r2-1",
        authorized_subject="sub-op-1",
    )
    assert res.state == OperationState.SUCCEEDED, f"restore failed: {res.error_code}"
    assert service.last_restore_evidence_report is not None
    assert service.last_restore_evidence_report.pending_digests == (sha1,)
    assert service.last_restore_evidence_report.missing_digests == ()

    scope = InventoryScope(env["dep_id"], env["op_id"], env["ws_id"])
    refs = verify_signed_evidence_refs(refs_path, signer_key.public_key(), scope)
    assert refs["in_flight_restore_refs"] == {}
    assert set(refs["prior_incarnation_refs"]["live"]) == {sha1, sha2}

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_review_findings_1_and_2_launcher_parity_restart_and_dirty_detection(tmp_path):
    """Findings #1 & #2: local-only refuses R2 rows; pilot0_backup launcher works with R2 + fresh control restore; restart stays healthy."""
    from ipaddress import IPv4Address
    import os
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )
    from app.bootstrap.pilot0_backup import build_recovery_service, run_backup
    from app.modules.hosted_access.application.identity_evidence import IdentityBinding
    from app.modules.hosted_access.infrastructure.operator_entry import OperatorDeployment

    env = _init_hosted_recovery_env(tmp_path)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )
    payload1 = b"%PDF-1.7\nnightly-r2-blob-1"
    sha1, ct1 = _encrypt_blob(payload1, ctx, kek_id, kek)
    proxy.objects[sha1] = ct1
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha1,
        size_bytes=len(payload1),
        kek_id=kek_id,
    )

    # Finding #1a: Local-only capture refuses a workspace containing R2 rows.
    transport = _FakeBackupTransport()
    local_service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: 30_000,
        recovery_engine=env["rec_engine"],
        access_engine=env["access_engine"],
        backup_engine=ChunkedAeadBackupEngine(transport),
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        evidence_storage_provider="local",
    )
    actor = ServiceAuthority(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        service="operator_backup",
        authenticated_channel_ref="channel:local",
    )
    refused = local_service.execute(
        actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-local-refuse")
    )
    assert refused.state == OperationState.FAILED
    assert refused.error_code == "r2_provider_required"
    assert transport.objects == {}

    # Finding #1b: Actual pilot0_backup nightly launcher with R2 provider + proxy substitute.
    ws_cfg_path = env["control"] / "workspace-config.json"
    ws_cfg_path.write_text(
        json.dumps({"localWorkspacePath": str(env["ws_root"])}), encoding="utf-8"
    )
    os.chmod(ws_cfg_path, 0o600)
    signing_key = Ed25519PrivateKey.generate()
    signing_key_path = env["control"] / "signing.key"
    signing_key_path.write_bytes(
        signing_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    )
    os.chmod(signing_key_path, 0o600)
    central_pub = (
        Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    )
    binding = IdentityBinding(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        binding_id=str(uuid4()),
        resource_generation=1,
        access_epoch=1,
        assignment_revision=1,
        registered_origin_id=str(uuid4()),
        target_origin="https://demo-a.example.invalid",
        issuer="iss",
        subject="sub-1",
    )
    writer_lock_path = env["control"] / "writer.lock"
    writer_lock_path.touch(mode=0o600)
    cfg = OperatorDeployment(
        binding=binding,
        workspace_configuration=ws_cfg_path,
        writer_lock=writer_lock_path,
        access_database=env["control"] / "access.sqlite",
        recovery_database=env["rec_db"],
        signing_key=signing_key_path,
        signing_key_id="op-key-1",
        central_origin="https://auth.example.invalid",
        central_key=central_pub,
        central_key_id="central-key-1",
        central_relay=env["control"] / "relay.sock",
        relay_uid=1000,
        socket_directory=env["control"],
        gateway_address=IPv4Address("127.0.0.1"),
        listen_address=IPv4Address("127.0.0.1"),
        scratch_directory=env["scratch"],
        backup_proxy_socket=env["control"] / "backup.sock",
        backup_proxy_uid=1000,
        evidence_storage_provider="r2",
    )
    launcher_service = build_recovery_service(
        cfg, env["access_engine"], env["rec_engine"], env["ws_root"], backup_transport=transport
    )
    run_backup(launcher_service, cfg, nightly=False)
    refs_path = env["control"] / EVIDENCE_REFS_FILENAME
    scope = InventoryScope(env["dep_id"], env["op_id"], env["ws_id"])
    refs = verify_signed_evidence_refs(refs_path, signing_key.public_key(), scope)
    captured_point_id = launcher_service.read_protection_status().last_point_id
    assert captured_point_id is not None
    assert refs["retained_point_refs"][captured_point_id] == [sha1]

    # Restore from that nightly backup using a FRESH control store (zero pre-existing evidence_keys).
    fresh_control = (tmp_path / "fresh-control").resolve()
    fresh_control.mkdir(mode=0o700)
    fresh_rec_db = fresh_control / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, fresh_rec_db, application_directory=application_root())
    fresh_rec_engine = create_sqlite_engine(fresh_rec_db)
    restore_dir = (tmp_path / "fresh-restore").resolve()
    restore_dir.mkdir(mode=0o700)
    restore_res = ChunkedAeadBackupEngine(transport).restore_point(
        manifest_ref=f"manifests/{captured_point_id}.json.enc",
        expected_deployment_id=env["dep_id"],
        expected_scope_kind="operator",
        expected_operator_id=env["op_id"],
        expected_workspace_id=env["ws_id"],
        expected_point_id=captured_point_id,
        destination_dir=restore_dir,
    )
    assert [k.kek_id for k in restore_res.evidence_keys] == [kek_id]
    from app.modules.workspace.infrastructure.r2_recovery import restore_evidence_keys_snapshot

    assert restore_evidence_keys_snapshot(fresh_rec_engine, restore_res.evidence_keys) == 1
    fresh_key_store = EvidenceKeyStore(fresh_rec_db, kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    assert fresh_key_store.unwrap_key(kek_id) == kek
    fresh_rec_engine.dispose()

    # Finding #2: Restart (reconcile_startup) keeps unchanged R2 workspace healthy; adding a file marks dirty.
    snap_after_restart = launcher_service.reconcile_startup()
    assert snap_after_restart.protection_state == "healthy"
    assert snap_after_restart.dirty_since is None

    launcher_service.mark_dirty_if_diverged()
    assert launcher_service.read_protection_status().dirty_since is None

    payload2 = b"%PDF-1.7\nnightly-r2-blob-2"
    sha2, ct2 = _encrypt_blob(payload2, ctx, kek_id, kek)
    proxy.objects[sha2] = ct2
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha2,
        size_bytes=len(payload2),
        kek_id=kek_id,
    )
    launcher_service.mark_dirty_if_diverged()
    assert launcher_service.read_protection_status().dirty_since is not None

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_review_findings_3_4_and_5_reconstruct_post_switch_and_missing_deps(tmp_path):
    """Findings #3, #4 & #5: reconstruct pins older unique digests; post-switch errors preserve GC block & run cleanup; missing headroom/proxy fail safely."""
    env = _init_hosted_recovery_env(tmp_path)
    now = [50_000]
    signer_key = Ed25519PrivateKey.generate()
    transport = _FakeBackupTransport()
    backup_engine = ChunkedAeadBackupEngine(transport)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )
    refs_path = env["control"] / EVIDENCE_REFS_FILENAME
    mib = 1024 * 1024

    # Seed unique digest sha_old in point 1.
    old_bytes = b"%PDF-1.7\nunique-old-digest"
    sha_old, ct_old = _encrypt_blob(old_bytes, ctx, kek_id, kek)
    proxy.objects[sha_old] = ct_old
    old_fid = _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha_old,
        size_bytes=len(old_bytes),
        kek_id=kek_id,
    )

    service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=env["rec_engine"],
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        summary_key_id="host-key-1",
        evidence_storage_provider="r2",
        evidence_refs_path=refs_path,
        blob_proxy=proxy,
        evidence_key_store=key_store,
        restore_headroom_reader=lambda: (768 * mib, 704 * mib),
    )
    svc_actor = ServiceAuthority(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        service="operator_backup",
        authenticated_channel_ref="channel:local",
    )
    cap1 = service.execute(
        svc_actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-old")
    )
    assert cap1.state == OperationState.SUCCEEDED
    pt1 = cap1.result.point_id

    # Replace old file with new file, simulate lost catalog & inventory, then reconstruct_catalog().
    with closing(sqlite3.connect(env["ws_service"].paths.database)) as conn:
        conn.execute("DELETE FROM file_links WHERE file_id = ?", (old_fid,))
        conn.execute("DELETE FROM file_content_locations WHERE file_id = ?", (old_fid,))
        conn.execute("DELETE FROM file_records WHERE id = ?", (old_fid,))
        conn.commit()
    new_bytes = b"%PDF-1.7\nnew-digest"
    sha_new, ct_new = _encrypt_blob(new_bytes, ctx, kek_id, kek)
    proxy.objects[sha_new] = ct_new
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha_new,
        size_bytes=len(new_bytes),
        kek_id=kek_id,
    )

    # Fresh recovery.sqlite simulating control-store rebuild, then reconstruct_catalog + later capture.
    fresh_ctrl = (tmp_path / "recon-control").resolve()
    fresh_ctrl.mkdir(mode=0o700)
    fresh_rec_db = fresh_ctrl / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, fresh_rec_db, application_directory=application_root())
    fresh_rec_engine = create_sqlite_engine(fresh_rec_db)
    with immediate_transaction(fresh_rec_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta ("
                "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                ") VALUES (1, :w, :dref, 1, 1, 'live', :kref, 'epm/demo', 1)"
            ),
            {
                "w": env["ws_id"],
                "dref": f"dep:{env['dep_id']}",
                "kref": kms_ref_to_db_ref(KMS_KEY_REF),
            },
        )
        conn.execute(
            text(
                "INSERT INTO backup_state ("
                "id, last_point_id, protected_business_revision, protected_files_generation, "
                "protected_source_generation, protection_state, dirty_since, last_checked_at, "
                "last_backup_attempt_at, consecutive_failures, last_error_code, revision"
                ") VALUES (1, NULL, NULL, NULL, NULL, 'unavailable', NULL, 1000, NULL, 0, NULL, 1)"
            )
        )
    recon_refs = fresh_ctrl / EVIDENCE_REFS_FILENAME
    recon_service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=fresh_rec_engine,
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        summary_key_id="host-key-1",
        evidence_storage_provider="r2",
        evidence_refs_path=recon_refs,
        blob_proxy=proxy,
        evidence_key_store=EvidenceKeyStore(fresh_rec_db, kms_proxy=proxy, kms_key_ref=KMS_KEY_REF),
        restore_headroom_reader=lambda: (768 * mib, 704 * mib),
    )
    ws_scope = WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"])
    op_auth = OperatorAuthority(
        deployment_id=env["dep_id"], scope=ws_scope, identity_proof_ref="sess:1"
    )
    recon = recon_service.reconstruct_catalog(op_auth)
    assert pt1 in recon.imported_points
    # Subsequent capture publishes fresh inventory; sha_old from pt1 MUST remain pinned!
    now[0] += 1000
    cap2 = recon_service.execute(
        svc_actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-after-recon")
    )
    assert cap2.state == OperationState.SUCCEEDED
    scope = InventoryScope(env["dep_id"], env["op_id"], env["ws_id"])
    after_refs = verify_signed_evidence_refs(recon_refs, signer_key.public_key(), scope)
    assert after_refs["retained_point_refs"][pt1] == [sha_old]
    assert after_refs["retained_point_refs"][cap2.result.point_id] == [sha_new]

    # Finding #5a: Missing restore_headroom_reader fails closed BEFORE staging.
    no_headroom_service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=fresh_rec_engine,
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        evidence_storage_provider="r2",
        evidence_refs_path=recon_refs,
        blob_proxy=proxy,
        restore_headroom_reader=None,
    )
    prev_nh = no_headroom_service.preview_restore(op_auth, point_id=pt1)
    restore_auth_nh = OperatorRestoreAuthority(
        deployment_id=env["dep_id"],
        scope=ws_scope,
        identity_proof_ref="sess:1",
        step_up_ref="stepup:nh",
        step_up_at=now[0],
        confirmed_request_hash=prev_nh.exact_request_hash,
    )
    res_nh = no_headroom_service.confirm_restore(
        restore_auth_nh,
        point_id=pt1,
        preview_id=prev_nh.preview_id,
        idempotency_key="restore-no-headroom",
        authorized_subject="sub-op",
    )
    assert res_nh.state == OperationState.FAILED
    assert res_nh.error_code == "restore_insufficient_headroom"

    # Finding #5b: Missing blob_proxy marks restored files verification_pending (never leaves them verified).
    no_proxy_service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=fresh_rec_engine,
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        evidence_storage_provider="r2",
        evidence_refs_path=recon_refs,
        blob_proxy=None,
        restore_headroom_reader=lambda: (768 * mib, 704 * mib),
    )
    prev_np = no_proxy_service.preview_restore(op_auth, point_id=pt1)
    restore_auth_np = OperatorRestoreAuthority(
        deployment_id=env["dep_id"],
        scope=ws_scope,
        identity_proof_ref="sess:1",
        step_up_ref="stepup:np",
        step_up_at=now[0],
        confirmed_request_hash=prev_np.exact_request_hash,
    )
    res_np = no_proxy_service.confirm_restore(
        restore_auth_np,
        point_id=pt1,
        preview_id=prev_np.preview_id,
        idempotency_key="restore-no-proxy",
        authorized_subject="sub-op",
    )
    assert res_np.state == OperationState.SUCCEEDED
    assert no_proxy_service.last_restore_evidence_report is not None
    assert no_proxy_service.last_restore_evidence_report.transient_outage is True
    assert no_proxy_service.last_restore_evidence_report.deferred_digests == (sha_old,)
    active_dir, _ = no_proxy_service.active_business_source()
    with closing(sqlite3.connect(active_dir / "database" / "property-management.sqlite")) as conn:
        st = conn.execute(
            "SELECT storage_state, integrity_check_state FROM file_content_locations"
        ).fetchall()
    assert st == [("available", "verification_pending")]

    # Finding #4: Post-switch prior-read + persistent publication failure keeps GC blocked & runs restore failure handler.
    now[0] += 1000
    prev_f4 = recon_service.preview_restore(op_auth, point_id=cap2.result.point_id)
    restore_auth_f4 = OperatorRestoreAuthority(
        deployment_id=env["dep_id"],
        scope=ws_scope,
        identity_proof_ref="sess:1",
        step_up_ref="stepup:f4",
        step_up_at=now[0],
        confirmed_request_hash=prev_f4.exact_request_hash,
    )
    orig_read = recon_service._r2_read_incarnation_digests
    orig_pub = recon_service.evidence_inventory.publish_signed_snapshot

    def _boom_prior(_ref: str):
        raise RuntimeError("Injected post-switch prior DB read failure")

    def _boom_pub(_now: int):
        raise OSError("Injected persistent publication error")

    recon_service._r2_read_incarnation_digests = _boom_prior  # type: ignore[method-assign]
    res_f4 = recon_service.confirm_restore(
        restore_auth_f4,
        point_id=cap2.result.point_id,
        preview_id=prev_f4.preview_id,
        idempotency_key="restore-post-switch-fail",
        authorized_subject="sub-op",
    )
    assert res_f4.state == OperationState.NEEDS_ATTENTION
    assert recon_service.evidence_inventory.needs_reconciliation() is True
    with fresh_rec_engine.connect() as conn:
        pub_row = (
            conn.execute(
                text(
                    "SELECT reconciliation_required, inventory_json "
                    "FROM evidence_ref_publication_state WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
        assert pub_row["reconciliation_required"] == 1
        inv_buckets = json.loads(str(pub_row["inventory_json"]))
        assert len(inv_buckets["in_flight_restore_refs"]) == 1  # In-flight pin preserved!

    # Resume reconciliation once prior read & publication recover.
    recon_service._r2_read_incarnation_digests = orig_read  # type: ignore[method-assign]
    recon_service.evidence_inventory.publish_signed_snapshot = _boom_pub  # type: ignore[method-assign]
    with pytest.raises(OSError):
        recon_service.reconcile_evidence_inventory()
    recon_service.evidence_inventory.publish_signed_snapshot = orig_pub  # type: ignore[method-assign]
    recon_service.reconcile_evidence_inventory()
    assert recon_service.evidence_inventory.needs_reconciliation() is False

    resumed = recon_service.resume_switched_restore()
    assert resumed is not None and resumed.state == OperationState.SUCCEEDED
    assert resumed.operation == res_f4.operation

    fresh_rec_engine.dispose()
    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_review_findings_6_and_7_public_export_command_zero_plaintext_and_spool_admission(
    tmp_path, monkeypatch
):
    """Findings #6 & #7: BackupService.create_backup(package_type='export') routes to R2 exporter, enforces spool budget, writes zero plaintext ZIPs."""
    import os

    env = _init_hosted_recovery_env(tmp_path)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )
    # Incompressible 512 KiB random payload.
    incompressible = os.urandom(512 * 1024)
    sha, ct = _encrypt_blob(incompressible, ctx, kek_id, kek)
    proxy.objects[sha] = ct
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha,
        size_bytes=len(incompressible),
        kek_id=kek_id,
    )

    spool_dir = provision_shared_export_spool((tmp_path / "export-spool").resolve())

    # Finding #7a: Spool budget admission rejects incompressible payload exceeding spool budget BEFORE writing.
    tight_exporter = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            spool_budget_bytes=256 * 1024,
        )
    )
    with pytest.raises(PortableExportError, match="spool budget"):
        tight_exporter.export(PASSPHRASE, tmp_path / "too-big.epm-export")
    assert [p for p in spool_dir.iterdir() if not p.name.startswith(".")] == []
    assert not (spool_dir / ".spool-reservations.json").exists()

    # Finding #6 & #7b: Public BackupService.create_backup(package_type='export') invokes R2 exporter
    # and NEVER writes a plaintext .zip file on disk during streaming or validation.
    observed_zip_files: list[str] = []

    class _RegistryStub:
        def as_mapping(self):
            return {"property": _AllowPropertyValidator()}

    monkeypatch.setattr(
        "app.platform.product_migrations.build_file_link_policy_registry",
        lambda: _RegistryStub(),
    )
    monkeypatch.setattr(
        "app.modules.workspace.infrastructure.portable_export.build_file_link_policy_registry",
        lambda: _RegistryStub(),
    )

    exporter = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            spool_budget_bytes=16 * 1024 * 1024,
        )
    )
    orig_export = exporter.export

    def _wrapped_export(passphrase: str, output_path: Path, **kw):
        def _check_no_plaintext_zip(_sha: str) -> None:
            for p in list(spool_dir.rglob("*")) + list(env["scratch"].rglob("*")):
                if p.name.endswith(".zip") or ".zip." in p.name:
                    observed_zip_files.append(str(p))

        return orig_export(passphrase, output_path, on_blob_streamed=_check_no_plaintext_zip, **kw)

    exporter.export = _wrapped_export  # type: ignore[method-assign]

    backup_service = BackupService(
        env["ws_service"],
        AuditRecorder(SQLiteAuditRepository(env["ws_service"].paths.database)),
        lambda db: AuditRecorder(SQLiteAuditRepository(db)),
        portable_exporter=exporter,
    )
    public_out = tmp_path / "public-export.epm-backup"
    backup_res = backup_service.create_backup(
        PASSPHRASE, package_type="export", output_path=public_out
    )
    assert backup_res.archive_path == public_out
    assert observed_zip_files == []
    assert [p for p in spool_dir.iterdir() if not p.name.startswith(".")] == []
    assert not (spool_dir / ".spool-reservations.json").exists()
    assert list(env["scratch"].iterdir()) == []

    # Restore completely offline without proxy or KMS and verify exact incompressible bytes.
    offline_dest = tmp_path / "offline-from-public-export"
    restored = backup_service.restore(public_out, PASSPHRASE, offline_dest)
    restored_blob = restored.workspace_path / "files" / "managed" / sha
    assert restored_blob.read_bytes() == incompressible

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_rereview_finding_3_incomplete_reconstruction_keeps_gc_blocked_across_restart(tmp_path):
    """Re-review #3: transient manifest read failure keeps GC blocked across restart until complete scan succeeds."""
    env = _init_hosted_recovery_env(tmp_path)
    now = [60_000]
    signer_key = Ed25519PrivateKey.generate()
    transport = _FakeBackupTransport()
    backup_engine = ChunkedAeadBackupEngine(transport)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )
    refs_path = env["control"] / EVIDENCE_REFS_FILENAME

    b1 = b"%PDF-1.7\nunique-point-1"
    sha1, ct1 = _encrypt_blob(b1, ctx, kek_id, kek)
    proxy.objects[sha1] = ct1
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha1,
        size_bytes=len(b1),
        kek_id=kek_id,
    )
    svc = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=env["rec_engine"],
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        evidence_storage_provider="r2",
        evidence_refs_path=refs_path,
        blob_proxy=proxy,
    )
    svc_actor = ServiceAuthority(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        service="operator_backup",
        authenticated_channel_ref="channel:local",
    )
    pt1 = svc.execute(
        svc_actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-p1")
    ).result.point_id

    # Capture a second point so one manifest succeeds while pt1 transiently fails.
    now[0] += 1000
    b2 = b"%PDF-1.7\nunique-point-2"
    sha2, ct2 = _encrypt_blob(b2, ctx, kek_id, kek)
    proxy.objects[sha2] = ct2
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha2,
        size_bytes=len(b2),
        kek_id=kek_id,
    )
    pt2 = svc.execute(
        svc_actor, _make_capture_cmd(env["dep_id"], env["op_id"], env["ws_id"], "cap-p2")
    ).result.point_id

    # Fresh control store simulating rebuild, with transient error on pt1 manifest.
    fresh_ctrl = (tmp_path / "fresh-f3").resolve()
    fresh_ctrl.mkdir(mode=0o700)
    fresh_rec_db = fresh_ctrl / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, fresh_rec_db, application_directory=application_root())
    fresh_eng = create_sqlite_engine(fresh_rec_db)
    with immediate_transaction(fresh_eng) as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta ("
                "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                ") VALUES (1, :w, :dref, 1, 1, 'live', :kref, 'epm/demo', 1)"
            ),
            {
                "w": env["ws_id"],
                "dref": f"dep:{env['dep_id']}",
                "kref": kms_ref_to_db_ref(KMS_KEY_REF),
            },
        )
        conn.execute(
            text(
                "INSERT INTO backup_state ("
                "id, last_point_id, protected_business_revision, protected_files_generation, "
                "protected_source_generation, protection_state, dirty_since, last_checked_at, "
                "last_backup_attempt_at, consecutive_failures, last_error_code, revision"
                ") VALUES (1, NULL, NULL, NULL, NULL, 'unavailable', NULL, 1000, NULL, 0, NULL, 1)"
            )
        )

    orig_get = transport.get_object
    fail_key = f"manifests/{pt1}.json.enc"
    transient_fail = [True]

    def _flaky_get(key: str):
        if transient_fail[0] and key == fail_key:
            from app.modules.hosted_recovery.domain.models import BackupProxyUnavailable

            raise BackupProxyUnavailable("Transient R2 error on pt1 manifest")
        return orig_get(key)

    transport.get_object = _flaky_get  # type: ignore[method-assign]
    fresh_refs = fresh_ctrl / EVIDENCE_REFS_FILENAME
    recon_svc = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        deployment_id=env["dep_id"],
        clock=lambda: now[0],
        recovery_engine=fresh_eng,
        access_engine=env["access_engine"],
        backup_engine=backup_engine,
        operator_id=env["op_id"],
        workspace_id=env["ws_id"],
        workspace_root=env["ws_root"],
        scratch_root=env["scratch"],
        release_ref="rel-1",
        business_schema_revision="20260401_0001",
        access_schema_revision="access_0001_initial",
        summary_signer_key=signer_key,
        evidence_storage_provider="r2",
        evidence_refs_path=fresh_refs,
        blob_proxy=proxy,
    )
    op_auth = OperatorAuthority(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        identity_proof_ref="sess:1",
    )
    partial = recon_svc.reconstruct_catalog(op_auth)
    assert pt2 in partial.imported_points
    assert partial.unresolved_manifests == [fail_key]
    assert recon_svc.evidence_inventory.needs_reconciliation() is True

    # Restart (reconcile_startup) while pt1 is still failing MUST keep GC blocked!
    recon_svc.reconcile_startup()
    assert recon_svc.evidence_inventory.needs_reconciliation() is True

    # Once transient error clears, retry reconstruct_catalog -> clears block & pins pt1's unique sha1.
    transient_fail[0] = False
    completed = recon_svc.reconstruct_catalog(op_auth)
    assert pt1 in completed.imported_points
    assert completed.unresolved_manifests == []
    assert recon_svc.evidence_inventory.needs_reconciliation() is False
    scope = InventoryScope(env["dep_id"], env["op_id"], env["ws_id"])
    refs = verify_signed_evidence_refs(fresh_refs, signer_key.public_key(), scope)
    assert refs["retained_point_refs"][pt1] == [sha1]
    assert set(refs["retained_point_refs"][pt2]) == {sha1, sha2}

    fresh_eng.dispose()
    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def test_rereview_finding_5_reservation_aware_production_headroom_reader(tmp_path, monkeypatch):
    """Re-review #5: single shared bidirectional scratch admission pool across uploads and recovery."""
    from types import SimpleNamespace
    from app.modules.files.infrastructure.upload_scratch import (
        UploadScratchPool,
        UploadScratchPoolExhausted,
    )
    from app.modules.hosted_access.infrastructure import operator_entry

    mib = 1024 * 1024
    scratch = tmp_path / "scratch"
    ws = tmp_path / "ws"
    scratch.mkdir()
    ws.mkdir()

    raw_scratch_mib = [900]

    def _fake_statvfs(path):
        p = Path(path)
        if p == scratch:
            return SimpleNamespace(f_bavail=raw_scratch_mib[0], f_frsize=mib)
        return SimpleNamespace(f_bavail=800, f_frsize=mib)

    monkeypatch.setattr(operator_entry.os, "statvfs", _fake_statvfs)
    pool = UploadScratchPool(scratch_free_reader=lambda: operator_entry._raw_free_bytes(scratch))

    # 1. In-progress upload at preflight: 900 MiB raw free - 512 MiB committed = 388 MiB -> 704 MiB fails.
    with pool.reserve(512 * mib):
        scratch_free, ws_free = operator_entry._read_restore_headroom(scratch, ws, pool)
        assert scratch_free == 388 * mib
        assert ws_free == 800 * mib
        with pytest.raises(RestoreHeadroomError):
            preflight_restore_headroom(
                RestoreHeadroomRequest(
                    scratch_recovery_free_bytes=scratch_free,
                    workspace_free_bytes=ws_free,
                    backup_archive_bytes=320 * mib,
                    restored_db_bytes=320 * mib,
                )
            )

    # 2. Upload arriving AFTER preflight BEFORE reserve_recovery acquisition -> reserve_recovery rejects!
    raw_scratch_mib[0] = 800
    assert operator_entry._read_restore_headroom(scratch, ws, pool)[0] == 800 * mib
    with pool.reserve(150 * mib):
        with pytest.raises(ValueError, match="Insufficient scratch recovery-lane headroom"):
            with pool.reserve_recovery(704 * mib):
                pass

    # 3. Exact reviewer probe: 800 MiB free + 704 MiB recovery held during staging ->
    #    1st 95 MiB upload (799 <= 800) fits; 2nd 95 MiB upload (894 > 800) is REJECTED!
    with pool.reserve_recovery(704 * mib):
        assert pool.recovery_reserved_bytes() == 704 * mib
        assert operator_entry._read_restore_headroom(scratch, ws, pool)[0] == 96 * mib
        with pool.reserve(95 * mib):
            with pytest.raises(UploadScratchPoolExhausted):
                with pool.reserve(95 * mib):
                    pass
    assert pool.recovery_reserved_bytes() == 0

    # 4. Overlapping middleware + route requests across BOTH upload routes consume strictly 1 slot/request!
    import contextvars
    import threading
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient
    from app.modules.files.api.router import _register_upload
    from app.modules.inspections.api.router import _register_evidence

    raw_scratch_mib[0] = 1280
    shared_pool = UploadScratchPool(
        scratch_free_reader=lambda: operator_entry._raw_free_bytes(scratch)
    )
    both_in_handler = threading.Barrier(2, timeout=5.0)
    peak_snapshots: list[dict[str, int]] = []

    class _StubFilesService:
        max_upload_bytes = 100_000_000
        upload_scratch_pool = shared_pool

        def upload(self, *_args, **_kwargs):
            peak_snapshots.append(shared_pool.snapshot())
            both_in_handler.wait()
            now_s = datetime.now(UTC).isoformat()
            return {
                "id": str(uuid4()),
                "originalName": "a.mp4",
                "mediaType": "video/mp4",
                "sizeBytes": 10,
                "contentSha256": "0" * 64,
                "storageProvider": "r2",
                "storageState": "available",
                "integrityCheckState": "verified",
                "available": True,
                "verifiedAt": now_s,
                "createdAt": now_s,
                "links": [],
                "operationId": str(uuid4()),
                "idempotencyKey": str(uuid4()),
                "replayed": False,
            }

    class _StubInspectionsService:
        files = _StubFilesService()

        def attach_evidence(self, *_args, **_kwargs):
            peak_snapshots.append(shared_pool.snapshot())
            both_in_handler.wait()
            now_s = datetime.now(UTC).isoformat()
            return {
                "id": str(uuid4()),
                "originalName": "b.mp4",
                "mediaType": "video/mp4",
                "sizeBytes": 10,
                "contentSha256": "0" * 64,
                "storageProvider": "local",
                "storageState": "available",
                "available": True,
                "verifiedAt": now_s,
                "createdAt": now_s,
                "links": [],
                "revision": 2,
                "operationId": str(uuid4()),
            }

    api = FastAPI()
    files_router = APIRouter()
    _register_upload(files_router, _StubFilesService(), lambda *, write=False: None)
    inspections_router = APIRouter()
    _register_evidence(inspections_router, _StubInspectionsService(), lambda: None)
    api.include_router(files_router)
    api.include_router(inspections_router)

    # Wrap with ASGI middleware reserving 95 MiB per request (matching ManagedBusinessMiddleware).
    class _SimUploadMiddleware:
        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope["type"] == "http" and scope["method"] == "POST":
                with shared_pool.reserve(95 * mib):
                    await self.inner(scope, receive, send)
            else:
                await self.inner(scope, receive, send)

    client = TestClient(_SimUploadMiddleware(api))
    results: list[int] = []

    def _post_file():
        resp = client.post(
            "/api/files",
            files={"file": ("v1.mp4", b"0123456789", "video/mp4")},
            data={
                "entity_type": "lease",
                "entity_id": str(uuid4()),
                "purpose": "lease_document",
                "idempotency_key": str(uuid4()),
            },
        )
        results.append(resp.status_code)

    def _post_inspection():
        resp = client.post(
            f"/api/condition-observations/{uuid4()}/evidence",
            files={"file": ("v2.mp4", b"0123456789", "video/mp4")},
            data={
                "purpose": "condition_photo",
                "expected_revision": "1",
                "idempotency_key": str(uuid4()),
            },
        )
        results.append(resp.status_code)

    t_a = threading.Thread(target=lambda: contextvars.copy_context().run(_post_file))
    t_b = threading.Thread(target=lambda: contextvars.copy_context().run(_post_inspection))
    t_a.start()
    t_b.start()
    t_a.join(timeout=10.0)
    t_b.join(timeout=10.0)

    assert sorted(results) == [201, 201]
    assert len(peak_snapshots) == 2
    # Both 95 MiB handlers ran concurrently with strictly 1 slot per request (never 4 slots)!
    for snap in peak_snapshots:
        assert snap["active"] <= 2
        assert snap["active_large"] <= 2
    assert shared_pool.snapshot() == {"used_bytes": 0, "active": 0, "active_large": 0}


def test_rereview_findings_6_and_7_cli_export_and_concurrent_shared_spool(tmp_path, monkeypatch):
    """Re-review #6 & #7: CLI `export` refuses R2 without deployment, succeeds with deployment + restores offline; concurrent shared spool admission."""
    from ipaddress import IPv4Address
    import os
    import sys
    import threading
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )
    import app.__main__ as cli_main
    from app.bootstrap.r2_evidence import HostedR2EvidenceConfig, build_portable_exporter
    from app.modules.files.infrastructure.r2_content_store import R2ProxyContentStore
    from app.modules.hosted_access.application.identity_evidence import IdentityBinding
    from app.modules.hosted_access.infrastructure.operator_entry import OperatorDeployment
    from app.modules.workspace.application.backup_models import BackupError
    from app.modules.workspace.infrastructure.portable_export import (
        DEFAULT_HOST_EXPORT_SPOOL_DIR,
        _required_spool_bytes,
        _RetainedBlobRow,
    )

    env = _init_hosted_recovery_env(tmp_path)
    proxy = _FakeBlobAndKmsProxy()
    key_store = EvidenceKeyStore(env["rec_db"], kms_proxy=proxy, kms_key_ref=KMS_KEY_REF)
    kek_id, kek = key_store.ensure_active_key()
    ctx = CseContext(
        deployment_id=env["dep_id"], operator_id=env["op_id"], workspace_id=env["ws_id"]
    )
    payload = os.urandom(384 * 1024)
    sha, ct = _encrypt_blob(payload, ctx, kek_id, kek)
    proxy.objects[sha] = ct
    _insert_file_row(
        env["ws_service"].paths.database,
        dep_id=env["dep_id"],
        op_id=env["op_id"],
        sha256_hex=sha,
        size_bytes=len(payload),
        kek_id=kek_id,
    )

    # Verify default export_spool_dir is dedicated host spool, never under workspace parent.
    r2_store = R2ProxyContentStore(
        context=ctx, blob_proxy=proxy, key_store=key_store, owner_container_instance_id="ctr-1"
    )
    default_exp = build_portable_exporter(
        env["live_dir"],
        r2_store,
        HostedR2EvidenceConfig(enabled=True, scratch_dir=env["scratch"]),
    )
    assert default_exp is not None
    assert default_exp.config.export_spool_dir == DEFAULT_HOST_EXPORT_SPOOL_DIR

    class _RegistryStub:
        def as_mapping(self):
            return {"property": _AllowPropertyValidator()}

    monkeypatch.setattr(
        "app.platform.product_migrations.build_file_link_policy_registry",
        lambda: _RegistryStub(),
    )
    monkeypatch.setattr(
        "app.modules.workspace.infrastructure.portable_export.build_file_link_policy_registry",
        lambda: _RegistryStub(),
    )

    # Finding #6a: CLI `export` without --deployment refuses generic archive path for R2 rows.
    ws_cfg_path = env["control"] / "workspace-config.json"
    ws_cfg_path.write_text(
        json.dumps({"localWorkspacePath": str(env["live_dir"])}), encoding="utf-8"
    )
    os.chmod(ws_cfg_path, 0o600)
    monkeypatch.setattr(cli_main, "getpass", lambda _prompt="": PASSPHRASE)
    monkeypatch.setattr(
        sys,
        "argv",
        ["epm", "--config", str(ws_cfg_path), "export", str(tmp_path / "cli-no-dep.epm-backup")],
    )
    with pytest.raises(BackupError, match="R2 evidence records"):
        cli_main.main()

    # Finding #6b: CLI `export --deployment <deployment.json>` runs StreamedPortableExporter and restores offline.
    spool_dir = provision_shared_export_spool((tmp_path / "host-export-spool").resolve())
    signing_key = Ed25519PrivateKey.generate()
    signing_key_path = env["control"] / "signing.key"
    signing_key_path.write_bytes(
        signing_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    )
    os.chmod(signing_key_path, 0o600)
    central_pub = (
        Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    )
    binding = IdentityBinding(
        deployment_id=env["dep_id"],
        scope=WorkspaceScope(operator_id=env["op_id"], workspace_id=env["ws_id"]),
        binding_id=str(uuid4()),
        resource_generation=1,
        access_epoch=1,
        assignment_revision=1,
        registered_origin_id=str(uuid4()),
        target_origin="https://demo-a.example.invalid",
        issuer="iss",
        subject="sub-1",
    )
    dep_cfg = OperatorDeployment(
        binding=binding,
        workspace_configuration=ws_cfg_path,
        writer_lock=env["control"] / "writer.lock",
        access_database=env["control"] / "access.sqlite",
        recovery_database=env["rec_db"],
        signing_key=signing_key_path,
        signing_key_id="op-key-1",
        central_origin="https://auth.example.invalid",
        central_key=central_pub,
        central_key_id="central-key-1",
        central_relay=env["control"] / "relay.sock",
        relay_uid=1000,
        socket_directory=env["control"],
        gateway_address=IPv4Address("127.0.0.1"),
        listen_address=IPv4Address("127.0.0.1"),
        scratch_directory=env["scratch"],
        evidence_storage_provider="r2",
        blob_proxy_socket=env["control"] / "blob.sock",
        blob_proxy_uid=1001,
        evidence_kms_key_ref=KMS_KEY_REF,
        container_instance_id="ctr-cli-1",
        export_spool_directory=spool_dir,
        export_spool_budget_bytes=32 * 1024 * 1024,
    )
    dep_path = env["control"] / "deployment.json"
    dep_path.write_text(dep_cfg.model_dump_json(), encoding="utf-8")
    os.chmod(dep_path, 0o600)

    monkeypatch.setattr(
        "app.bootstrap.r2_evidence.UnixBlobProxyClient",
        lambda _sock, *, expected_proxy_uid: proxy,
    )
    cli_out = tmp_path / "cli-r2-export.epm-backup"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "epm",
            "--config",
            str(ws_cfg_path),
            "export",
            str(cli_out),
            "--deployment",
            str(dep_path),
        ],
    )
    cli_main.main()
    assert cli_out.is_file()

    # Restore CLI output completely offline (zero proxy/KMS).
    bs = BackupService(
        env["ws_service"],
        AuditRecorder(SQLiteAuditRepository(env["ws_service"].paths.database)),
        lambda db: AuditRecorder(SQLiteAuditRepository(db)),
    )
    restored = bs.restore(cli_out, PASSPHRASE, tmp_path / "cli-offline-restored")
    assert (restored.workspace_path / "files" / "managed" / sha).read_bytes() == payload

    # Verify unprovisioned or 0700 spool directory fails closed (never auto-created as 0700).
    unprovisioned_spool = tmp_path / "unprovisioned-spool"
    bad_exp = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=unprovisioned_spool,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
        )
    )
    with pytest.raises(PortableExportError, match="host-provisioned"):
        bad_exp.export(PASSPHRASE, tmp_path / "unprov.epm-backup")
    assert not unprovisioned_spool.exists()

    private_spool = tmp_path / "private-0700-spool"
    private_spool.mkdir(mode=0o700)
    private_exp = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=private_spool,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
        )
    )
    with pytest.raises(PortableExportError, match="sticky bit"):
        private_exp.export(PASSPHRASE, tmp_path / "priv.epm-backup")

    # Verify container_policy mounts the same host-provisioned /srv/epm/export-spool and grants export_spool_gid
    # to two distinct operator container UIDs (20001 & 20002) while keeping world access disabled (0o1770).
    from types import SimpleNamespace
    from app.modules.host_agent.infrastructure.container_policy import (
        RuntimeProfile,
        container_spec,
    )

    profile = RuntimeProfile(
        architecture="amd64",
        apparmor_sha256="a" * 64,
        memory_bytes=256 * 1024 * 1024,
        cpu_millicores=500,
        pids=64,
        file_descriptors=256,
        log_bytes=2 * 1024 * 1024,
        log_files=2,
    )
    export_gid = 980
    for op_uid, op_gid in ((20001, 20001), (20002, 20002)):
        alloc = SimpleNamespace(
            limits=object(),
            image_digest="b" * 64,
            host_uid=op_uid,
            host_gid=op_gid,
            binding_id=str(uuid4()),
            resource_generation=1,
        )
        targets = SimpleNamespace(
            bindings=lambda _a: (
                SimpleNamespace(directory=tmp_path / f"ws-{op_uid}"),
                SimpleNamespace(directory=tmp_path / f"ctrl-{op_uid}"),
                SimpleNamespace(directory=tmp_path / f"scr-{op_uid}"),
            )
        )
        cmd = SimpleNamespace(effect=SimpleNamespace(child_id=lambda: "child-1"))
        spec = container_spec(
            cmd,
            alloc,
            targets,
            profile,
            export_spool_runtime=spool_dir,
            export_spool_gid=export_gid,
        )
        assert spec["User"] == f"{op_uid}:{op_gid}"
        assert spec["HostConfig"]["GroupAdd"] == [str(export_gid)]
        spool_mounts = [
            m for m in spec["HostConfig"]["Mounts"] if m["Target"] == "/srv/epm/export-spool"
        ]
        assert len(spool_mounts) == 1
        assert spool_mounts[0]["Source"] == str(spool_dir)
        assert spool_mounts[0]["ReadOnly"] is False

    # Verify sticky-bit + controlled group permissions (0o1770 dir, 0o660 mutex, 0 world access).
    import stat as stat_mod

    spool_mode = stat_mod.S_IMODE(spool_dir.stat().st_mode)
    assert spool_mode == 0o1770
    mutex_mode = stat_mod.S_IMODE((spool_dir / ".spool-admission.lock").stat().st_mode)
    assert mutex_mode == 0o660

    # Verify GCP installer ServiceInputs + GCP launch_operator Docker args wire the same export spool & GID.
    import importlib.util
    from app.modules.host_agent.infrastructure.schema_store import HostMetadata
    from app.modules.host_agent.infrastructure.service_config import ServiceLayout

    gcp_dir = application_root() / "deploy" / "hosted-mvp" / "gcp"
    inst_spec = importlib.util.spec_from_file_location(
        "gcp_install_services", gcp_dir / "install_services.py"
    )
    assert inst_spec is not None and inst_spec.loader is not None
    inst_mod = importlib.util.module_from_spec(inst_spec)
    inst_spec.loader.exec_module(inst_mod)

    launch_spec = importlib.util.spec_from_file_location(
        "gcp_launch_operator", gcp_dir / "launch_operator.py"
    )
    assert launch_spec is not None and launch_spec.loader is not None
    launch_mod = importlib.util.module_from_spec(launch_spec)
    launch_spec.loader.exec_module(launch_mod)

    installed_cfg = inst_mod.build_service_inputs(
        inst_mod.HostServiceInputsSpec(
            layout=ServiceLayout(
                inventory="/srv/epm/data/host/inventory.sqlite",
                application="/opt/epm/app",
                stops="/srv/epm/data/host/stops",
                data="/srv/epm/data",
            ),
            metadata=HostMetadata(
                host_id=str(uuid4()),
                deployment_id=env["dep_id"],
                filesystem_identity="gcp-data:test-uuid",
                agent_contract_version="host-agent-v1",
                created_at=1_700_000_000_000,
            ),
            domain="demo.example.invalid",
            tunnel_id=str(uuid4()),
            service_uids=(950, 951, 952),
            export_spool_gid=inst_mod.EXPORT_SPOOL_GID,
        )
    )
    assert installed_cfg.export_spool_gid == inst_mod.EXPORT_SPOOL_GID == 945
    assert installed_cfg.layout.export_spool == "/srv/epm/export-spool"

    host_services_json = tmp_path / "host-services.json"
    host_services_json.write_text(installed_cfg.model_dump_json(), encoding="utf-8")
    resolved_path, resolved_gid = launch_mod.resolve_export_spool_config(host_services_json)
    assert resolved_path == Path("/srv/epm/export-spool")
    assert resolved_gid == 945

    docker_args = launch_mod.build_docker_create_args(
        launch_mod.OperatorContainerSpec(
            ctr_name="epm-op-demo",
            net_name="epm-net-demo",
            op_ip="10.248.1.2",
            op_dir=Path("/etc/epm/pilot0-operators/demo"),
            operator_id=env["op_id"],
            image_id="sha256:" + "c" * 64,
        ),
        export_spool_path=resolved_path,
        export_spool_gid=resolved_gid,
    )
    group_add_idx = docker_args.index("--group-add")
    assert docker_args[group_add_idx + 1] == "945"
    assert "type=bind,source=/srv/epm/export-spool,target=/srv/epm/export-spool" in docker_args

    # Finding #7: Two concurrent exports that fit individually AND fit together in generous budget succeed,
    # while two concurrent exports exceeding shared spool budget reject the second!
    db_size = env["ws_service"].paths.database.stat().st_size
    single_need = _required_spool_bytes(db_size, [_RetainedBlobRow("r2", sha, len(payload))])
    generous_budget = single_need * 3
    fit_entered = threading.Event()
    fit_release = threading.Event()
    fit_exp1 = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            spool_budget_bytes=generous_budget,
        )
    )
    fit_exp2 = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            spool_budget_bytes=generous_budget,
        )
    )
    fit_res1: list[object] = []

    def _run_fit1():
        def _pause(_s: str) -> None:
            fit_entered.set()
            fit_release.wait(timeout=5.0)

        fit_res1.append(
            fit_exp1.export(PASSPHRASE, tmp_path / "fit-1.epm-backup", on_blob_streamed=_pause)
        )

    tf = threading.Thread(target=_run_fit1)
    tf.start()
    assert fit_entered.wait(timeout=5.0)
    try:
        fit_res2 = fit_exp2.export(PASSPHRASE, tmp_path / "fit-2.epm-backup", acquire_lock=False)
        assert fit_res2.archive_path.is_file()
    finally:
        fit_release.set()
        tf.join(timeout=5.0)
    assert len(fit_res1) == 1

    shared_budget = int(single_need * 1.5)  # Fits 1 export, NOT 2 concurrent exports!

    entered = threading.Event()
    release = threading.Event()
    first_result: list[object] = []

    exp1 = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            spool_budget_bytes=shared_budget,
        )
    )
    exp2 = StreamedPortableExporter(
        PortableExportConfig(
            workspace_root=env["live_dir"],
            scratch_dir=env["scratch"],
            export_spool_dir=spool_dir,
            blob_proxy=proxy,
            key_store=key_store,
            cse_context=ctx,
            policy_registry={"property": _AllowPropertyValidator()},
            spool_budget_bytes=shared_budget,
        )
    )

    def _run_first():
        def _pause(_sha: str) -> None:
            entered.set()
            release.wait(timeout=5.0)

        first_result.append(
            exp1.export(PASSPHRASE, tmp_path / "conc-1.epm-backup", on_blob_streamed=_pause)
        )

    t1 = threading.Thread(target=_run_first)
    t1.start()
    assert entered.wait(timeout=5.0)
    try:
        with pytest.raises(PortableExportError, match="already reserved"):
            exp2.export(PASSPHRASE, tmp_path / "conc-2.epm-backup", acquire_lock=False)
    finally:
        release.set()
        t1.join(timeout=5.0)
    assert len(first_result) == 1
    # After first export releases its reservation, second export succeeds!
    res2 = exp2.export(PASSPHRASE, tmp_path / "conc-2.epm-backup")
    assert res2.archive_path.is_file()
    assert [p for p in spool_dir.iterdir() if p.name.startswith(".res-")] == []

    # Finding #7b: Separate-process kernel lifetime lock (PID-namespace & UID independent) + fail-closed on corrupt/unreadable reservation.
    import subprocess

    holder_ready = spool_dir / "holder.ready"
    holder_script = (
        "import fcntl, json, os, sys, time\n"
        "p = sys.argv[1]; sz = int(sys.argv[2]); ready = sys.argv[3]\n"
        "fd = os.open(p, os.O_CREAT | os.O_RDWR, 0o644)\n"
        "os.chmod(p, 0o644)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "os.write(fd, json.dumps({'bytes': sz}).encode('utf-8'))\n"
        "os.fsync(fd)\n"
        "open(ready, 'w').write('ok')\n"
        "time.sleep(30)\n"
    )
    other_res = spool_dir / ".res-other-operator.lock"
    proc = subprocess.Popen(
        [sys.executable, "-c", holder_script, str(other_res), str(single_need), str(holder_ready)]
    )
    try:
        for _ in range(100):
            if holder_ready.exists():
                break
            import time

            time.sleep(0.05)
        assert holder_ready.exists()
        with pytest.raises(PortableExportError, match="already reserved"):
            exp2.export(PASSPHRASE, tmp_path / "conc-cross-proc.epm-backup")
    finally:
        proc.kill()
        proc.wait(timeout=5.0)
        holder_ready.unlink(missing_ok=True)

    # Once the other process crashed/exited without unlinking, kernel released flock -> stale file pruned & export succeeds!
    res3 = exp2.export(PASSPHRASE, tmp_path / "conc-after-crash.epm-backup")
    assert res3.archive_path.is_file()
    assert not other_res.exists()

    # Corrupt live reservation file fails closed (never treated as empty).
    corrupt_ready = spool_dir / "corrupt.ready"
    corrupt_script = (
        "import fcntl, os, sys, time\n"
        "p = sys.argv[1]; ready = sys.argv[2]\n"
        "fd = os.open(p, os.O_CREAT | os.O_RDWR, 0o644)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "os.write(fd, b'not-valid-json')\n"
        "os.fsync(fd)\n"
        "open(ready, 'w').write('ok')\n"
        "time.sleep(30)\n"
    )
    corrupt_res = spool_dir / ".res-corrupt.lock"
    proc2 = subprocess.Popen(
        [sys.executable, "-c", corrupt_script, str(corrupt_res), str(corrupt_ready)]
    )
    try:
        for _ in range(100):
            if corrupt_ready.exists():
                break
            import time

            time.sleep(0.05)
        assert corrupt_ready.exists()
        with pytest.raises(PortableExportError, match="unreadable or invalid"):
            exp2.export(PASSPHRASE, tmp_path / "conc-corrupt.epm-backup")
    finally:
        proc2.kill()
        proc2.wait(timeout=5.0)
        corrupt_ready.unlink(missing_ok=True)
        corrupt_res.unlink(missing_ok=True)

    env["rec_engine"].dispose()
    env["access_engine"].dispose()


def _load_gcp_module(name: str, filename: str, monkeypatch):
    import importlib.util

    gcp_dir = application_root() / "deploy" / "hosted-mvp" / "gcp"
    spec = importlib.util.spec_from_file_location(name, gcp_dir / filename)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)
    return mod


def test_qualify_export_spool_module_loads_cleanly(monkeypatch):
    """Ensure qualify_export_spool.py (with postponed annotations + @dataclass) loads cleanly."""
    qual_mod = _load_gcp_module("gcp_qualify_export_spool", "qualify_export_spool.py", monkeypatch)
    assert qual_mod.SPOOL_GID == 945
    assert hasattr(qual_mod, "ChildRunSpec")
    assert callable(qual_mod.qualify_cross_uid_export_spool)


@pytest.mark.skipif(
    sys.platform != "linux" or os.geteuid() != 0,
    reason="Linux root qualification required to drop to distinct unprivileged UIDs.",
)
def test_linux_cross_uid_shared_export_spool_qualification(monkeypatch):
    """Linux qualification: two distinct unprivileged UIDs & primary GIDs sharing spool GID."""
    qual_mod = _load_gcp_module("gcp_qualify_export_spool", "qualify_export_spool.py", monkeypatch)

    report = qual_mod.qualify_cross_uid_export_spool()
    assert report["status"] == "passed"
    assert report["unauthorized"]["error_type"] == "PermissionError"
    assert report["within_budget"]["uid_a"]["uid"] == qual_mod.UID_A
    assert report["within_budget"]["uid_b"]["uid"] == qual_mod.UID_B
    assert "already reserved" in report["over_budget_and_release"]["refused"]["detail"]
    assert report["over_budget_and_release"]["after_release"]["ok"] is True
    assert report["sigkill_recovery"]["ok"] is True
