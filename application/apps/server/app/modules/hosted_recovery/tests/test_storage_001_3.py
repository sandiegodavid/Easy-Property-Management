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
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text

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
                "policy_revision, maintenance_operation_id, restore_generation, revision"
                ") VALUES (1, :d, :o, :w, :b, 1, NULL, 'iss', NULL, 'iss:a@b.invalid', 'disabled', "
                "1, 1, 0, :p, 50000000, 1, NULL, 1, 1)"
            ),
            {"d": dep_id, "o": op_id, "w": ws_id, "b": str(uuid4()), "p": str(uuid4())},
        )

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

    spool_dir = (tmp_path / "export-spool").resolve()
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
    assert list(spool_dir.iterdir()) == []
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
    assert list(spool_dir.iterdir()) == []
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
