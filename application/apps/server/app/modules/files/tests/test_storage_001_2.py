"""Focused tests for STORAGE-001.2: CSE crypto, evidence_keys, verifier, scratch pool, R2 store & schema."""

from __future__ import annotations

import asyncio
import hashlib
import io
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.bootstrap.r2_evidence import HostedR2EvidenceConfig, build_content_stores
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.application.errors import (
    HOSTED_MAX_FILE_BYTES,
    LOCAL_MAX_FILE_BYTES,
    FileError,
)
from app.modules.files.application.ports import FileLink
from app.modules.files.application.service import FileService
from app.modules.files.application.verification import FileStorageVerificationService
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.application.upload_verifier import (
    CATEGORY_EMAIL,
    verify_upload_file,
)
from app.modules.files.infrastructure.cse_crypto import (
    ENCRYPTION_FORMAT_V1,
    HEADER_BYTES,
    CseContext,
    CseEncryptParams,
    PlaintextRange,
    ciphertext_range_for_plaintext_range,
    decrypt_and_verify_full,
    decrypt_plaintext_range,
    encrypt_stream,
    expected_ciphertext_size,
    verify_cse_header,
)
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import (
    R2ProxyContentStore,
    VerifiedR2Record,
)
from app.modules.files.infrastructure.schema_validation import (
    validate_file_data,
    validate_file_structure,
)
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.files.infrastructure.upload_scratch import (
    StagedUploadSource,
    UploadScratchPool,
    UploadScratchPoolExhausted,
    stage_single_copy,
)
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobAlreadyExists,
    BlobLeaseExpired,
    BlobNotFound,
    BlobObjectMetadata,
    BlobProxyUnavailable,
    BlobRateLimited,
)
from app.modules.host_agent.infrastructure.blob_reservations import LeaseRecord
from app.modules.host_agent.infrastructure.blob_transport import ByteRange
from app.modules.hosted_access.api.request_body import (
    HOSTED_UPLOAD_MAX_BODY_BYTES,
    MAX_BODY_BYTES,
    bounded_body,
)
from app.modules.hosted_access.application.configuration import HostedConfigurationError
from app.modules.hosted_access.domain.models import HostedAccessError
from app.platform.migration_errors import MigrationSchemaError
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig, application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine
from app.workspace_audit import _attachments as audit_attachments
from app.workspace_audit import audit as workspace_audit


class _FakeKmsProxy:
    def __init__(self) -> None:
        self.wrap_calls = 0
        self.unwrap_calls = 0

    def kms_wrap(self, key_ref: str, plaintext_kek: bytes, *, aad: bytes) -> bytes:
        self.wrap_calls += 1
        return key_ref.encode("ascii") + b"|" + aad + b"|" + plaintext_kek

    def kms_unwrap(self, key_ref: str, wrapped_kek: bytes, *, aad: bytes) -> bytes:
        self.unwrap_calls += 1
        prefix = key_ref.encode("ascii") + b"|" + aad + b"|"
        assert wrapped_kek.startswith(prefix)
        return wrapped_kek[len(prefix) :]


class _InMemoryBlobProxy:
    def __init__(self, deployment_id: str, operator_id: str) -> None:
        self.deployment_id = deployment_id
        self.operator_id = operator_id
        self.objects: dict[str, bytes] = {}
        self.leases: dict[str, str] = {}
        self.confirmed: set[str] = set()
        self.offline = False
        self.expire_on_confirm = False

    def _check_online(self) -> None:
        if self.offline:
            raise BlobProxyUnavailable("Proxy offline.")

    def put_blob(self, content_sha256: str, *, content_length: int, chunks) -> BlobObjectMetadata:
        self._check_online()
        data = b"".join(chunks)
        assert len(data) == content_length
        if content_sha256 in self.objects:
            raise BlobAlreadyExists("Already exists.")
        self.objects[content_sha256] = data
        return BlobObjectMetadata(
            exists=True, key=content_sha256, etag=f"etag-{content_sha256[:8]}", size=len(data)
        )

    def head_blob(self, content_sha256: str) -> BlobObjectMetadata:
        self._check_online()
        if content_sha256 not in self.objects:
            return BlobObjectMetadata(exists=False, key=content_sha256)
        data = self.objects[content_sha256]
        return BlobObjectMetadata(
            exists=True, key=content_sha256, etag=f"etag-{content_sha256[:8]}", size=len(data)
        )

    def get_blob_stream(self, content_sha256: str, *, byte_range: ByteRange | None = None):
        self._check_online()
        if content_sha256 not in self.objects:
            raise BlobNotFound("Missing.")
        data = self.objects[content_sha256]
        sliced = data if byte_range is None else data[byte_range.start : byte_range.end + 1]
        meta = BlobObjectMetadata(
            exists=True, key=content_sha256, etag=f"etag-{content_sha256[:8]}", size=len(sliced)
        )
        return meta, iter((sliced,))

    def acquire_lease(
        self, content_sha256: str, *, owner_container_instance_id: str, ttl_seconds: int = 300
    ) -> LeaseRecord:
        self._check_online()
        lid = str(uuid4())
        self.leases[lid] = "active"
        return LeaseRecord(
            lease_id=lid,
            deployment_id=self.deployment_id,
            operator_id=self.operator_id,
            content_sha256=content_sha256,
            state="active",
            owner_container_instance_id=owner_container_instance_id,
            expires_at_ms=9_999_999_999,
        )

    def confirm_lease_for_commit(self, lease_id: str, content_sha256: str) -> LeaseRecord:
        self._check_online()
        if self.expire_on_confirm or lease_id not in self.leases:
            raise BlobLeaseExpired("Expired.")
        self.leases[lease_id] = "committing"
        self.confirmed.add(lease_id)
        return LeaseRecord(
            lease_id=lease_id,
            deployment_id=self.deployment_id,
            operator_id=self.operator_id,
            content_sha256=content_sha256,
            state="committing",
            owner_container_instance_id="ctr-1",
            expires_at_ms=9_999_999_999,
        )

    def release_lease(self, lease_id: str) -> bool:
        return self.leases.pop(lease_id, None) is not None


class _AllowAllValidator:
    entity_types = frozenset({"property"})
    allows_generic_upload = True

    def validate_create(self, _conn, _link: FileLink) -> None:
        return

    def validate_archive(self, _conn, _link: FileLink) -> None:
        return

    def validate_retained(self, _conn, _link: FileLink) -> None:
        return


def test_cse_v1_golden_fixture_zero_byte_partial_chunk_and_range_isolation():
    dep_id = "11111111-1111-4111-8111-111111111111"
    op_id = "22222222-2222-4222-8222-222222222222"
    ws_id = "33333333-3333-4333-8333-333333333333"
    kek_id = "44444444-4444-4444-8444-444444444444"
    ctx = CseContext(deployment_id=dep_id, operator_id=op_id, workspace_id=ws_id)
    assert ctx.binding_bytes() == UUID(dep_id).bytes + UUID(op_id).bytes + UUID(ws_id).bytes
    assert len(ctx.binding_bytes()) == 48

    workspace_kek = bytes(range(32))
    salt = bytes(range(32, 64))

    # 1. Multi-chunk + partial final chunk (chunk_size=1024, total=2500 -> 3 chunks).
    plaintext = bytes((i % 251 for i in range(2500)))
    sha_hex = hashlib.sha256(plaintext).hexdigest()
    ciphertext = b"".join(
        encrypt_stream(
            io.BytesIO(plaintext),
            CseEncryptParams(
                context=ctx,
                kek_id=kek_id,
                workspace_kek=workspace_kek,
                content_sha256_hex=sha_hex,
                total_plaintext_bytes=len(plaintext),
                envelope_salt=salt,
                chunk_plaintext_bytes=1024,
            ),
        )
    )
    assert len(ciphertext) == expected_ciphertext_size(len(plaintext), chunk_plaintext_bytes=1024)
    header = verify_cse_header(
        ciphertext[:HEADER_BYTES],
        context=ctx,
        workspace_kek=workspace_kek,
        expected_sha256_hex=sha_hex,
        expected_plaintext_bytes=len(plaintext),
    )
    assert header.total_chunks == 3

    # Full decrypt on fresh reader matches plaintext byte-for-byte.
    recovered = b"".join(
        decrypt_and_verify_full(
            iter((ciphertext[:200], ciphertext[200:])),
            context=ctx,
            kek_resolver=lambda _k: workspace_kek,
            expected_sha256_hex=sha_hex,
            expected_plaintext_bytes=len(plaintext),
        )
    )
    assert recovered == plaintext

    # Cross-chunk O(1) Range read [900..2100] spans chunks 0, 1, 2.
    _, _, ct_start, ct_end = ciphertext_range_for_plaintext_range(header, start=900, end=2100)
    ranged = b"".join(
        decrypt_plaintext_range(
            iter((ciphertext[ct_start : ct_end + 1],)),
            header=header,
            context=ctx,
            workspace_kek=workspace_kek,
            byte_range=PlaintextRange(start=900, end=2100),
        )
    )
    assert ranged == plaintext[900:2101]

    # 2. Zero-byte file emits 1 empty authenticated chunk (144 + 16 = 160 bytes).
    empty_sha = hashlib.sha256(b"").hexdigest()
    empty_ct = b"".join(
        encrypt_stream(
            io.BytesIO(b""),
            CseEncryptParams(
                context=ctx,
                kek_id=kek_id,
                workspace_kek=workspace_kek,
                content_sha256_hex=empty_sha,
                total_plaintext_bytes=0,
                envelope_salt=salt,
            ),
        )
    )
    assert len(empty_ct) == 160
    assert (
        b"".join(
            decrypt_and_verify_full(
                iter((empty_ct,)),
                context=ctx,
                kek_resolver=lambda _k: workspace_kek,
                expected_sha256_hex=empty_sha,
                expected_plaintext_bytes=0,
            )
        )
        == b""
    )

    # 3. Negative tamper/AAD checks: wrong KEK, swapped context, tampered chunk, non-zero reserved.
    with pytest.raises(FileError) as e1:
        verify_cse_header(ciphertext[:HEADER_BYTES], context=ctx, workspace_kek=b"\xff" * 32)
    assert e1.value.code == "file_integrity_failed"

    wrong_ctx = CseContext(deployment_id=op_id, operator_id=dep_id, workspace_id=ws_id)
    with pytest.raises(FileError):
        verify_cse_header(ciphertext[:HEADER_BYTES], context=wrong_ctx, workspace_kek=workspace_kek)

    bad_reserved = bytearray(ciphertext[:HEADER_BYTES])
    bad_reserved[108] = 1
    with pytest.raises(FileError):
        verify_cse_header(bytes(bad_reserved), context=ctx, workspace_kek=workspace_kek)

    tampered = bytearray(ciphertext)
    tampered[-1] ^= 0xFF
    with pytest.raises(FileError) as e2:
        list(
            decrypt_and_verify_full(
                iter((bytes(tampered),)),
                context=ctx,
                kek_resolver=lambda _k: workspace_kek,
                expected_sha256_hex=sha_hex,
                expected_plaintext_bytes=len(plaintext),
            )
        )
    assert e2.value.code == "file_integrity_failed"


def test_evidence_keys_durable_persistence_and_30min_cache(tmp_path):
    rec_db = (tmp_path / "recovery.sqlite").resolve()
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())
    now = [1_700_000_000.0]
    kms = _FakeKmsProxy()
    store = EvidenceKeyStore(
        rec_db,
        kms_proxy=kms,
        kms_key_ref="projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek",
        cache_ttl_seconds=1800,
        clock=lambda: now[0],
    )
    kek_id, key1 = store.ensure_active_key()
    assert kms.wrap_calls == 1 and kms.unwrap_calls == 0

    # Steady-state calls hit the 30-min cache (zero KMS RPCs).
    now[0] += 1000
    assert store.unwrap_key(kek_id) == key1
    assert kms.unwrap_calls == 0

    # Past 30-min TTL, unwraps from persisted recovery.sqlite row.
    now[0] += 1000
    assert store.unwrap_key(kek_id) == key1
    assert kms.unwrap_calls == 1
    assert len(store.list_keys()) == 1


def test_upload_verifier_allowlist_spoofing_ooxml_zip_bomb_and_category_caps(tmp_path):
    # Valid PDF, PNG, .eml, and OOXML .docx pass.
    pdf = tmp_path / "lease.pdf"
    pdf.write_bytes(b"%PDF-1.7\nhello")
    assert (
        verify_upload_file(
            pdf, original_name="lease.pdf", declared_media_type="application/pdf"
        ).category
        == "document"
    )

    eml = tmp_path / "notice.eml"
    eml.write_bytes(b"From: a@example.com\nSubject: Hi\n\nBody")
    assert (
        verify_upload_file(
            eml, original_name="notice.eml", declared_media_type="message/rfc822"
        ).category
        == CATEGORY_EMAIL
    )

    docx = tmp_path / "doc.docx"
    with zipfile.ZipFile(docx, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    assert (
        verify_upload_file(
            docx,
            original_name="doc.docx",
            declared_media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ).category
        == "document"
    )

    # Forbidden raw archive / SVG / executable rejected (415).
    for name, mime in (
        ("archive.zip", "application/zip"),
        ("vector.svg", "image/svg+xml"),
        ("run.exe", "application/x-msdownload"),
    ):
        p = tmp_path / name
        p.write_bytes(b"data")
        with pytest.raises(FileError) as err:
            verify_upload_file(p, original_name=name, declared_media_type=mime)
        assert err.value.code == "file_type_not_allowed"

    # Spoofed MIME: ZIP renamed to .jpg rejected (422).
    spoof = tmp_path / "photo.jpg"
    with zipfile.ZipFile(spoof, "w") as zf:
        zf.writestr("evil.txt", "hi")
    with pytest.raises(FileError) as err2:
        verify_upload_file(spoof, original_name="photo.jpg", declared_media_type="image/jpeg")
    assert err2.value.code == "file_type_mismatch"

    # OOXML zip-bomb (>100x compression ratio) rejected (422).
    bomb = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", b"A" * 2_000_000)
    with pytest.raises(FileError) as err3:
        verify_upload_file(
            bomb,
            original_name="bomb.docx",
            declared_media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
    assert err3.value.code == "file_type_mismatch"

    # Category limit: exact limit succeeds, 1 byte over fails with file_too_large.
    tiny_limits = {"email": len(eml.read_bytes())}
    assert (
        verify_upload_file(
            eml,
            original_name="notice.eml",
            declared_media_type="message/rfc822",
            category_limits=tiny_limits,
        ).size_bytes
        == tiny_limits["email"]
    )
    with pytest.raises(FileError) as err4:
        verify_upload_file(
            eml,
            original_name="notice.eml",
            declared_media_type="message/rfc822",
            category_limits={"email": tiny_limits["email"] - 1},
        )
    assert err4.value.code == "file_too_large"


def test_upload_scratch_pool_and_aligned_hosted_budget(tmp_path):
    assert HOSTED_UPLOAD_MAX_BODY_BYTES == 100_000_000 + 256 * 1024
    assert MAX_BODY_BYTES == 50 * 1024 * 1024 + 64 * 1024

    pool = UploadScratchPool(
        max_bytes=200_000_000,
        max_concurrent=3,
        max_large_videos=2,
        large_video_threshold_bytes=50_000_000,
    )
    with pool.reserve(60_000_000), pool.reserve(60_000_000):
        # 3rd concurrent large video rejected immediately.
        with pytest.raises(UploadScratchPoolExhausted) as exc:
            with pool.reserve(60_000_000):
                pass
        assert exc.value.code == "file_rate_limited"
        # Small upload fits inside remaining concurrency & byte budget.
        with pool.reserve(10_000_000):
            # 4th concurrent upload rejected.
            with pytest.raises(UploadScratchPoolExhausted):
                with pool.reserve(1_000):
                    pass
    assert pool.snapshot() == {"used_bytes": 0, "active": 0, "active_large": 0}

    staged, sha, size = stage_single_copy(
        io.BytesIO(b"hello-world"), max_bytes=100, scratch_dir=tmp_path
    )
    try:
        assert size == 11 and sha == hashlib.sha256(b"hello-world").hexdigest()
        assert staged.read_bytes() == b"hello-world"
    finally:
        staged.unlink(missing_ok=True)


def test_r2_content_store_end_to_end_412_offline_replay_and_workspace_audit(tmp_path):
    ws_dir = tmp_path / "workspace"
    ws = WorkspaceService(LocalConfig(workspace_path=ws_dir, config_path=tmp_path / "config.json"))
    ws.initialize()
    db_path = ws_dir / "database" / "property-management.sqlite"
    rec_db = (tmp_path / "recovery.sqlite").resolve()
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())

    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    ctx = CseContext(deployment_id=dep_id, operator_id=op_id, workspace_id=ws_id)
    kms = _FakeKmsProxy()
    key_store = EvidenceKeyStore(
        rec_db,
        kms_proxy=kms,
        kms_key_ref="projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek",
    )
    proxy = _InMemoryBlobProxy(dep_id, op_id)
    r2_store = R2ProxyContentStore(
        context=ctx,
        blob_proxy=proxy,
        key_store=key_store,
        owner_container_instance_id="ctr-1",
    )
    uow = SQLiteFileUnitOfWork(db_path, AuditRecorder(SQLiteAuditRepository(db_path)))
    service = FileService(ws, r2_store, uow, link_validators=(_AllowAllValidator(),))

    # 1. Seed a real property row and upload valid PDF -> encrypts, confirms lease inside TX, commits 'r2' row.
    pdf = tmp_path / "lease.pdf"
    pdf.write_bytes(b"%PDF-1.7\nR2 evidence content")
    key1 = str(uuid4())
    prop_id = str(uuid4())
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO properties "
            "(id, display_name, address_line_1, city, country_code, time_zone, status, "
            "created_at, updated_at, property_type, inventory_layout, property_revision) "
            "VALUES (?, 'Oak House', '123 Oak St', 'San Diego', 'US', 'America/Los_Angeles', "
            "'active', '2026-12-21T00:00:00+00:00', '2026-12-21T00:00:00+00:00', "
            "'single_family_home', 'single_space', 1)",
            (prop_id,),
        )
        conn.commit()
    receipt = service.upload(
        pdf,
        "lease.pdf",
        "application/pdf",
        entity_type="property",
        entity_id=prop_id,
        purpose="lease_document",
        idempotency_key=key1,
    )
    assert receipt["storageProvider"] == "r2"
    assert receipt["integrityCheckState"] == "verified"
    assert len(proxy.confirmed) == 1
    assert proxy.leases == {}  # released after commit

    # Full & Range download verify decrypted bytes.
    item = service.get(str(receipt["id"]))
    assert item.r2_object_key is not None and item.encryption_format == ENCRYPTION_FORMAT_V1
    snap = r2_store.download_snapshot(item)
    try:
        assert snap.read_bytes() == pdf.read_bytes()
    finally:
        snap.unlink(missing_ok=True)
    assert b"".join(r2_store.read_range(item, start=0, end=7)) == b"%PDF-1.7"

    # 2. Pre-I/O idempotency with epm-blob-proxy COMPLETELY OFFLINE.
    proxy.offline = True
    replayed = service.upload(
        pdf,
        "lease.pdf",
        "application/pdf",
        entity_type="property",
        entity_id=prop_id,
        purpose="lease_document",
        idempotency_key=key1,
    )
    assert replayed == receipt
    with pytest.raises(FileError) as conflict_err:
        service.upload(
            pdf,
            "different.pdf",
            "application/pdf",
            entity_type="property",
            entity_id=prop_id,
            purpose="lease_document",
            idempotency_key=key1,
        )
    assert conflict_err.value.code == "file_command_conflict"
    proxy.offline = False

    # 3. 412 race with corrupt existing object fails closed with zero SQLite metadata committed.
    pdf2 = tmp_path / "corrupt-race.pdf"
    pdf2.write_bytes(b"%PDF-1.7\nGood upload racing corrupt orphan")
    digest2 = hashlib.sha256(pdf2.read_bytes()).hexdigest()
    proxy.objects[digest2] = b"corrupt-garbage-not-cse"
    with pytest.raises(FileError) as err_corrupt:
        service.upload(
            pdf2,
            "corrupt-race.pdf",
            "application/pdf",
            entity_type="property",
            entity_id=prop_id,
            purpose="lease_document",
            idempotency_key=str(uuid4()),
        )
    assert err_corrupt.value.code == "file_integrity_failed"

    # 4. Expired lease at confirm_lease_for_commit rolls back SQLite cleanly.
    pdf3 = tmp_path / "expired-lease.pdf"
    pdf3.write_bytes(b"%PDF-1.7\nExpired lease upload")
    proxy.expire_on_confirm = True
    with pytest.raises(FileError) as err_exp:
        service.upload(
            pdf3,
            "expired-lease.pdf",
            "application/pdf",
            entity_type="property",
            entity_id=prop_id,
            purpose="lease_document",
            idempotency_key=str(uuid4()),
        )
    assert err_exp.value.code == "file_provider_unavailable"
    proxy.expire_on_confirm = False

    # 5. Schema validation & workspace_audit on hosted-R2 snapshot + CHECK constraint rejection.
    engine = create_sqlite_engine(db_path)
    try:
        with engine.connect() as conn:
            validate_file_structure(conn)
            validate_file_data(conn, {"property": _AllowAllValidator()})
            # Rejects 's3' and mixed locators via SQLite CHECK constraints.
            with pytest.raises(IntegrityError):
                conn.exec_driver_sql(
                    "INSERT INTO file_content_locations "
                    "(file_id, storage_provider, storage_state, local_relative_path, verified_at) "
                    "VALUES (?, 's3', 'available', 'managed/x', '2026-12-21T00:00:00+00:00')",
                    (str(uuid4()),),
                )
    finally:
        engine.dispose()

    # Copy standalone snapshot without WAL sidecars and run workspace_audit.
    snap_db = tmp_path / "standalone.sqlite"
    with sqlite3.connect(db_path) as src, sqlite3.connect(snap_db) as dst:
        src.backup(dst)
    checks = {c.name: (c.status, c.reason) for c in workspace_audit(snap_db)}
    assert checks["schema_and_foreign_keys"] == ("passed", "")
    snap_engine = create_sqlite_engine(snap_db, snapshot=True)
    try:
        with snap_engine.connect() as conn:
            att_checks = {c.name: (c.status, c.reason) for c in audit_attachments(conn, None)}
    finally:
        snap_engine.dispose()
    assert att_checks["local_content"] == ("skipped", "database_only")
    assert att_checks["r2_content"] == ("skipped", "offline_r2_unverified")
    # Also ensure VerifiedR2Record import & unused warnings stay clean.
    assert VerifiedR2Record(digest2, "k", str(uuid4()), "e").content_sha256 == digest2


def test_r2_verification_rate_limit_zero_disk_leaks_and_pending_promotion(tmp_path):
    """Findings #1, #2, #3: Full & single-file R2 verification, rate-limit safety & zero temp leaks."""
    ws_dir = tmp_path / "workspace"
    ws = WorkspaceService(LocalConfig(workspace_path=ws_dir, config_path=tmp_path / "config.json"))
    ws.initialize()
    db_path = ws_dir / "database" / "property-management.sqlite"
    rec_db = (tmp_path / "recovery.sqlite").resolve()
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())

    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    ctx = CseContext(deployment_id=dep_id, operator_id=op_id, workspace_id=ws_id)
    key_store = EvidenceKeyStore(
        rec_db,
        kms_proxy=_FakeKmsProxy(),
        kms_key_ref="projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek",
    )
    proxy = _InMemoryBlobProxy(dep_id, op_id)
    r2_store = R2ProxyContentStore(
        context=ctx, blob_proxy=proxy, key_store=key_store, owner_container_instance_id="ctr-1"
    )
    uow = SQLiteFileUnitOfWork(db_path, AuditRecorder(SQLiteAuditRepository(db_path)))
    service = FileService(ws, r2_store, uow, link_validators=(_AllowAllValidator(),))

    p1 = tmp_path / "a.pdf"
    p1.write_bytes(b"%PDF-1.7\nFile A")
    p2 = tmp_path / "b.pdf"
    p2.write_bytes(b"%PDF-1.7\nFile B")
    r1 = service.upload(
        p1,
        "a.pdf",
        "application/pdf",
        entity_type="property",
        entity_id=str(uuid4()),
        purpose="doc",
        idempotency_key=str(uuid4()),
    )
    r2 = service.upload(
        p2,
        "b.pdf",
        "application/pdf",
        entity_type="property",
        entity_id=str(uuid4()),
        purpose="doc",
        idempotency_key=str(uuid4()),
    )

    # Mark file 1 as verification_pending and verify single-file + full scan promote it cleanly.
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE file_content_locations SET integrity_check_state='verification_pending' WHERE file_id=?",
            (r1["id"],),
        )
        conn.commit()

    tmp_root = Path(tempfile.gettempdir())
    before_temps = set(tmp_root.glob("epm-dl-*"))
    verifier = FileStorageVerificationService(uow, service.content_stores)
    res_single = verifier.verify(str(r1["id"]))
    assert res_single["states"] == {"available": 1, "missing": 0, "quarantined": 0}
    assert service.get(str(r1["id"])).integrity_check_state == "verified"

    res_full = verifier.verify()
    assert res_full["states"] == {"available": 2, "missing": 0, "quarantined": 0}
    # Finding #3: zero plaintext snapshot temp files left behind on disk.
    assert set(tmp_root.glob("epm-dl-*")) == before_temps

    # Finding #2: rate limit midway through verification must NOT quarantine healthy evidence.
    calls = [0]
    orig_get = proxy.get_blob_stream

    def _rate_limited_second(sha, *, byte_range=None):
        calls[0] += 1
        if calls[0] == 2:
            raise BlobRateLimited("Throttled", retry_after_seconds=30)
        return orig_get(sha, byte_range=byte_range)

    proxy.get_blob_stream = _rate_limited_second  # type: ignore[method-assign]
    with pytest.raises(FileError) as rl_err:
        verifier.verify()
    assert rl_err.value.code == "file_rate_limited"
    assert service.get(str(r1["id"])).storage_state == "available"
    assert service.get(str(r2["id"])).storage_state == "available"


def test_schema_null_encryption_format_and_malformed_r2_locators_rejected(tmp_path):
    """Findings #4 & #5: SQLite CHECK rejects NULL encryption_format; audit rejects malformed R2 keys."""
    ws_dir = tmp_path / "workspace"
    ws = WorkspaceService(LocalConfig(workspace_path=ws_dir, config_path=tmp_path / "config.json"))
    ws.initialize()
    db_path = ws_dir / "database" / "property-management.sqlite"
    engine = create_sqlite_engine(db_path)
    try:
        with engine.begin() as conn:
            fid = str(uuid4())
            sha = "a" * 64
            conn.exec_driver_sql(
                "INSERT INTO file_records (id, original_name, media_type, size_bytes, content_sha256, created_at) "
                "VALUES (?, 'a.pdf', 'application/pdf', 10, ?, '2026-12-21T00:00:00+00:00')",
                (fid, sha),
            )
            # Finding #4: NULL encryption_format on 'r2' row MUST fail SQLite CHECK at insertion.
            with pytest.raises(IntegrityError):
                conn.exec_driver_sql(
                    "INSERT INTO file_content_locations "
                    "(file_id, storage_provider, storage_state, r2_object_key, encryption_format, kek_id, verified_at) "
                    "VALUES (?, 'r2', 'available', ?, NULL, ?, '2026-12-21T00:00:00+00:00')",
                    (fid, f"deployments/{uuid4()}/operators/{uuid4()}/blobs/{sha}", str(uuid4())),
                )

            # Finding #5: malformed R2 locators (missing operator segment or extra segment) fail validate_file_data.
            for bad_key in (
                f"deployments/invalid/blobs/{sha}",
                f"deployments/{uuid4()}/operators/{uuid4()}/extra/blobs/{sha}",
            ):
                conn.exec_driver_sql("DELETE FROM file_content_locations WHERE file_id=?", (fid,))
                conn.exec_driver_sql(
                    "INSERT INTO file_content_locations "
                    "(file_id, storage_provider, storage_state, r2_object_key, encryption_format, kek_id, verified_at) "
                    "VALUES (?, 'r2', 'available', ?, 'epm-evidence-cse-v1', ?, '2026-12-21T00:00:00+00:00')",
                    (fid, bad_key, str(uuid4())),
                )
                with pytest.raises(MigrationSchemaError):
                    validate_file_data(conn, {"property": _AllowAllValidator()})
    finally:
        engine.dispose()


def test_gated_bootstrap_composition_direct_add_batch_fence_and_mode_limits(tmp_path):
    """Findings #6, #7, #8, #9: Gated bootstrap, streaming body, batch/add fence, and local 50 MiB limit."""
    ws_dir = tmp_path / "workspace"
    cfg_path = tmp_path / "config.json"
    ws = WorkspaceService(LocalConfig(workspace_path=ws_dir, config_path=cfg_path))
    ws.initialize()
    cfg_path.write_text(f'{{"workspacePath": "{ws_dir}"}}', encoding="utf-8")
    rec_db = (tmp_path / "recovery.sqlite").resolve()
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())

    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    proxy = _InMemoryBlobProxy(dep_id, op_id)

    # Finding #6: Gated R2 composition selects R2ProxyContentStore when enabled and fails closed
    # on invalid/missing config (never silently falling back to local filesystem storage).
    primary_store, additional = build_content_stores(
        ws.paths.files,
        HostedR2EvidenceConfig(
            enabled=True,
            deployment_id=dep_id,
            operator_id=op_id,
            workspace_id=ws_id,
            recovery_db_path=rec_db,
            kms_key_ref="projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek",
            owner_container_instance_id="ctr-1",
            blob_proxy_client=proxy,
        ),
    )
    assert primary_store.storage_provider == "r2"
    assert "local" in additional

    # Default (disabled) keeps local store active until qualification.
    default_store, default_additional = build_content_stores(ws.paths.files, None)
    assert default_store.storage_provider == "local" and default_additional == {}

    with pytest.raises(HostedConfigurationError):
        build_content_stores(
            ws.paths.files,
            HostedR2EvidenceConfig(
                enabled=True,
                deployment_id=dep_id,
                operator_id=op_id,
                workspace_id=ws_id,
                recovery_db_path=tmp_path / "missing-recovery.sqlite",
                kms_key_ref="projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek",
                owner_container_instance_id="ctr-1",
                blob_proxy_client=proxy,
            ),
        )

    # Finding #8: Direct FileService.add and FileAttachmentBatch enforce verifier & in-TX lease confirm.
    db_path = ws_dir / "database" / "property-management.sqlite"
    key_store = EvidenceKeyStore(
        rec_db,
        kms_proxy=_FakeKmsProxy(),
        kms_key_ref="projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek",
    )
    r2_store = R2ProxyContentStore(
        context=CseContext(deployment_id=dep_id, operator_id=op_id, workspace_id=ws_id),
        blob_proxy=proxy,
        key_store=key_store,
        owner_container_instance_id="ctr-1",
    )
    uow = SQLiteFileUnitOfWork(db_path, AuditRecorder(SQLiteAuditRepository(db_path)))
    r2_service = FileService(ws, r2_store, uow, link_validators=(_AllowAllValidator(),))

    bad_exe = tmp_path / "malware.exe"
    bad_exe.write_bytes(b"MZevil")
    with pytest.raises(FileError) as exe_err:
        r2_service.add(
            bad_exe,
            "malware.exe",
            "application/x-msdownload",
            entity_type="property",
            entity_id=str(uuid4()),
            purpose="doc",
        )
    assert exe_err.value.code == "file_type_not_allowed"

    good_pdf = tmp_path / "good.pdf"
    good_pdf.write_bytes(b"%PDF-1.7\nok")
    proxy.expire_on_confirm = True
    with pytest.raises(FileError) as exp_err:
        r2_service.add(
            good_pdf,
            "good.pdf",
            "application/pdf",
            entity_type="property",
            entity_id=str(uuid4()),
            purpose="doc",
        )
    assert exp_err.value.code == "file_provider_unavailable"
    proxy.expire_on_confirm = False

    # Finding #9: Local store preserves 50 MiB limit; R2 store uses 100 MB ceiling.
    local_service = FileService(
        ws, FilesystemContentStore(ws.paths.files), uow, link_validators=(_AllowAllValidator(),)
    )
    assert local_service.max_upload_bytes == LOCAL_MAX_FILE_BYTES == 50 * 1024 * 1024
    assert r2_service.max_upload_bytes == HOSTED_MAX_FILE_BYTES == 100_000_000

    # Finding #7: Zero-copy streaming bounded_body(is_upload=True) rejects over-limit and disconnect.
    async def _check_streaming_body():
        chunks = iter(
            [
                {"type": "http.request", "body": b"abcde", "more_body": True},
                {"type": "http.request", "body": b"fghij", "more_body": False},
            ]
        )

        async def _recv():
            return next(chunks)

        async with bounded_body(_recv, max_bytes=8, is_upload=True) as stream_recv:
            assert (await stream_recv())["body"] == b"abcde"
            with pytest.raises(HostedAccessError) as over_err:
                await stream_recv()
            assert over_err.value.status == 413

    asyncio.run(_check_streaming_body())


def test_operator_entry_r2_opt_in_and_zero_second_copy_staged_upload_source(tmp_path, monkeypatch):
    """Findings #6 & #7: operator_entry R2 opt-in with real binding types + launcher startup + StagedUploadSource."""
    from contextlib import nullcontext
    from ipaddress import IPv4Address
    import json
    import os
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
        PublicFormat,
    )
    from sqlalchemy import text
    from app.modules.hosted_access.application.identity_evidence import IdentityBinding
    from app.modules.hosted_access.infrastructure import operator_entry
    from app.modules.hosted_access.infrastructure.operator_entry import (
        OperatorDeployment,
        _r2_evidence_config,
        candidate,
    )
    from app.platform.hosted_contracts.values import WorkspaceScope
    from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

    dep_id, op_id, ws_id = str(uuid4()), str(uuid4()), str(uuid4())
    binding = IdentityBinding(
        deployment_id=dep_id,
        scope=WorkspaceScope(operator_id=op_id, workspace_id=ws_id),
        binding_id=str(uuid4()),
        resource_generation=1,
        access_epoch=1,
        assignment_revision=1,
        registered_origin_id=str(uuid4()),
        target_origin="https://demo-a.example.invalid",
        issuer="identity-epmdemo-v1",
        subject="sub-operator-1",
    )

    control_dir = (tmp_path / "control").resolve()
    control_dir.mkdir(mode=0o700)
    ws_root = (tmp_path / "workspace").resolve()
    ws_root.mkdir(mode=0o700)
    ws_config_path = control_dir / "workspace-config.json"
    ws_config_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    os.chmod(ws_config_path, 0o600)

    ws_service = WorkspaceService.from_local_config(ws_config_path)
    ws_service.initialize()
    ws_manifest = json.loads(ws_service.paths.manifest.read_text(encoding="utf-8"))
    ws_manifest["workspaceId"] = ws_id
    ws_service.paths.manifest.write_text(json.dumps(ws_manifest), encoding="utf-8")
    biz_engine = create_sqlite_engine(ws_service.paths.database)
    with immediate_transaction(biz_engine) as conn:
        conn.execute(text("UPDATE workspace_metadata SET workspace_id = :w"), {"w": ws_id})
    biz_engine.dispose()

    access_db = control_dir / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=application_root())
    os.chmod(access_db, 0o600)
    access_engine = create_sqlite_engine(access_db)
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO access_meta "
                "(id, deployment_id, operator_id, workspace_id, binding_id, resource_generation, "
                "claim_assignment_revision, issuer, subject, email_key, effective_access, "
                "access_epoch, session_generation, not_before, effective_policy_id, "
                "plan_code, policy_version, max_units, max_members, storage_mode, usable_bytes, "
                "subscription_lifecycle, subscription_effective_at, subscription_expires_at, "
                "policy_revision, maintenance_operation_id, restore_generation, revision) "
                "VALUES (1, :d, :o, :w, :b, 1, NULL, :i, NULL, :e, 'disabled', 1, 1, 0, :p, "
                "'pilot', 1, NULL, 1, 'unmetered_fair_use', NULL, 'active', 0, NULL, 1, NULL, 1, 1)"
            ),
            {
                "d": dep_id,
                "o": op_id,
                "w": ws_id,
                "b": binding.binding_id,
                "i": binding.issuer,
                "e": f"{binding.issuer}:demo@example.invalid",
                "p": str(uuid4()),
            },
        )
        from app.modules.hosted_access.infrastructure.schema_store import record_initial_binding

        record_initial_binding(conn)
    access_engine.dispose()

    rec_db = control_dir / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())
    os.chmod(rec_db, 0o600)
    rec_engine = create_sqlite_engine(rec_db)
    with immediate_transaction(rec_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO recovery_meta "
                "(id, workspace_id, deployment_ref, source_generation, restore_generation, "
                "active_business_ref, encryption_key_ref, namespace_prefix, revision) "
                "VALUES (1, :w, :dref, 1, 1, 'live', 'kms-key-1', 'epm/demo', 1)"
            ),
            {"w": ws_id, "dref": f"dep:{dep_id}"},
        )
    rec_engine.dispose()

    signing_key = Ed25519PrivateKey.generate()
    signing_key_path = control_dir / "signing.key"
    signing_key_path.write_bytes(
        signing_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    )
    os.chmod(signing_key_path, 0o600)
    central_pub_hex = (
        Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
    )
    sock_path = control_dir / "blob-proxy.sock"
    kms_ref = "projects/epm/locations/us-west1/keyRings/epm/cryptoKeys/op-kek"

    base_kwargs = dict(
        binding=binding,
        workspace_configuration=ws_config_path,
        writer_lock=control_dir / "writer.lock",
        access_database=access_db,
        signing_key=signing_key_path,
        signing_key_id="op-key-1",
        central_origin="https://auth.example.invalid",
        central_key=central_pub_hex,
        central_key_id="central-key-1",
        central_relay=control_dir / "relay.sock",
        relay_uid=1000,
        socket_directory=control_dir,
        gateway_address=IPv4Address("127.0.0.1"),
        listen_address=IPv4Address("127.0.0.1"),
        scratch_directory=control_dir,
        recovery_database=rec_db,
    )

    # Default local mode stays off.
    local_cfg = OperatorDeployment(**base_kwargs, evidence_storage_provider="local")
    assert _r2_evidence_config(local_cfg, binding) is None

    # Opt-in R2 mode builds a valid HostedR2EvidenceConfig using binding.deployment_id.
    r2_cfg = OperatorDeployment(
        **base_kwargs,
        evidence_storage_provider="r2",
        evidence_kms_key_ref=kms_ref,
        container_instance_id="ctr-live-1",
        blob_proxy_socket=sock_path,
        blob_proxy_uid=1001,
    )
    built = _r2_evidence_config(r2_cfg, binding)
    assert built is not None and built.enabled is True
    assert built.deployment_id == dep_id
    assert built.operator_id == op_id
    assert built.workspace_id == ws_id

    # Invalid enabled R2 config (missing socket) stops startup fail-closed.
    bad_r2_cfg = OperatorDeployment(
        **base_kwargs,
        evidence_storage_provider="r2",
        evidence_kms_key_ref=kms_ref,
        container_instance_id="ctr-live-1",
        blob_proxy_socket=None,
        blob_proxy_uid=None,
    )
    with pytest.raises(HostedConfigurationError):
        build_content_stores(tmp_path / "files", _r2_evidence_config(bad_r2_cfg, binding))

    # Full enabled startup through the normal operator_entry.candidate() launcher with a proxy substitute.
    class _LauncherProxySubstitute(_InMemoryBlobProxy, _FakeKmsProxy):
        def __init__(self) -> None:
            _InMemoryBlobProxy.__init__(self, dep_id, op_id)
            _FakeKmsProxy.__init__(self)

    proxy_substitute = _LauncherProxySubstitute()
    captured_proxy_args: list[tuple[Path, int]] = []

    def _fake_unix_proxy(socket_path: Path, *, expected_proxy_uid: int):
        captured_proxy_args.append((socket_path, expected_proxy_uid))
        return proxy_substitute

    import socket
    from types import SimpleNamespace

    fake_listener = SimpleNamespace(
        family=socket.AF_UNIX,
        getsockname=lambda: str(control_dir / "identity.sock"),
        listen=lambda _backlog: None,
        setblocking=lambda _flag: None,
    )
    monkeypatch.setattr("app.bootstrap.r2_evidence.UnixBlobProxyClient", _fake_unix_proxy)
    monkeypatch.setattr(
        operator_entry, "owned_identity_socket", lambda _dir, _op: nullcontext(fake_listener)
    )
    with candidate(r2_cfg) as wrapped_app:
        inner_app = wrapped_app.app
        booted_files = inner_app.state.file_service
        assert captured_proxy_args == [(sock_path, 1001)]
        assert booted_files.content_store.storage_provider == "r2"
        assert "local" in booted_files.content_stores
        assert booted_files.max_upload_bytes == HOSTED_MAX_FILE_BYTES
        assert booted_files.content_store.context == CseContext(
            deployment_id=dep_id, operator_id=op_id, workspace_id=ws_id
        )
        # Prove the booted R2 store round-trips encrypted evidence through the proxy substitute.
        sample_bytes = b"%PDF-1.7\nlauncher-ok"
        sample = tmp_path / "launcher-proof.pdf"
        sample.write_bytes(sample_bytes)
        stored = booted_files.content_store.store(sample)
        stored.confirm_for_commit()
        assert stored.r2_object_key == (
            f"deployments/{dep_id}/operators/{op_id}/blobs/{stored.content_sha256}"
        )
        assert stored.content_sha256 in proxy_substitute.objects
        recovered = b"".join(
            decrypt_and_verify_full(
                iter((proxy_substitute.objects[stored.content_sha256],)),
                context=booted_files.content_store.context,
                kek_resolver=booted_files.content_store.key_store.unwrap_key,
                expected_sha256_hex=stored.content_sha256,
                expected_plaintext_bytes=len(sample_bytes),
            )
        )
        assert recovered == sample_bytes

    # Finding #7: StagedUploadSource wraps a rolled SpooledTemporaryFile (>1 MiB) with ZERO second copy.
    tmp_dir = Path(tempfile.gettempdir())
    payload = b"%PDF-1.7\n" + (b"X" * (1_200_000))
    spool = tempfile.SpooledTemporaryFile(max_size=1024 * 1024)
    spool.write(payload)
    assert spool._rolled is True
    before_files = set(tmp_dir.iterdir())
    fake_upload = SimpleNamespace(file=spool)
    staged = StagedUploadSource.from_upload_file(fake_upload, max_bytes=2_000_000)
    try:
        assert set(tmp_dir.iterdir()) == before_files  # zero extra temp files created!
        assert staged.stat().st_size == len(payload)
        assert staged.content_sha256 == hashlib.sha256(payload).hexdigest()
        verified = verify_upload_file(
            staged, original_name="big.pdf", declared_media_type="application/pdf"
        )
        assert verified.category == "document" and verified.size_bytes == len(payload)
    finally:
        staged.close()
    assert spool.closed is True
