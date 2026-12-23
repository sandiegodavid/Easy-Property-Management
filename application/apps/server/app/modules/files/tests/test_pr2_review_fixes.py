"""Focused regression tests for PR #2 review findings:
- Authenticated corruption quarantine on full and range downloads (first & later chunks)
- Interrupted proxy download error normalization & temp snapshot cleanup
- Multi-megabyte throttled upload preserving 429 Retry-After over real AF_UNIX socket
- Maintenance / finance evidence projections preserving integrityCheckState
"""

from __future__ import annotations

import hashlib
import os
import socket
import sqlite3
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.api.router import build_router
from app.modules.files.application.service import FileService
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.infrastructure.cse_crypto import (
    DEFAULT_CHUNK_PLAINTEXT_BYTES,
    CseContext,
)
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import R2ProxyContentStore
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.files.infrastructure.upload_scratch import UploadScratchPool
from app.modules.finance.application.deposit_service import _evidence_view
from app.modules.finance.infrastructure.expense_unit_of_work import _expense_evidence_view
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobAlreadyExists,
    BlobNotFound,
    BlobObjectMetadata,
    BlobRateLimited,
)
from app.modules.host_agent.infrastructure.blob_proxy import (
    BlobCallerPrincipal,
    BlobProxyDependencies,
    BlobProxyHandler,
    BlobProxyServer,
    UnixBlobProxyClient,
    _recv_stream_header,
    _send_stream_header,
)
from app.modules.host_agent.infrastructure.blob_metrics import (
    BlobRateLimiter,
    TransferMetricsStore,
)
from app.modules.host_agent.infrastructure.blob_reservations import (
    BlobReservationStore,
    LeaseRecord,
    LeaseTarget,
)
from app.modules.host_agent.infrastructure.blob_transport import ByteRange
from app.modules.maintenance.application.service import MaintenanceService
from app.modules.maintenance.application.work_journal_service import _file_view
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig, application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore

DEP_ID = "11111111-1111-4111-8111-111111111111"
OP_ID = "22222222-2222-4222-8222-222222222222"
WS_ID = "33333333-3333-4333-8333-333333333333"
KMS_REF = "projects/test/locations/us-west1/keyRings/r/cryptoKeys/k"


class _AllowAllValidator:
    entity_types = frozenset({"maintenance_issue"})
    allows_generic_upload = True

    def allowed_purposes(self, _entity_type: str) -> frozenset[str]:
        return frozenset({"supporting_document"})

    def validate_create(self, _conn, _link):
        pass

    def validate_archive(self, _conn, _link):
        pass

    def validate_retained(self, _conn, _link):
        pass


class _InMemoryBlobProxy:
    """In-memory proxy supporting ciphertext tampering for corruption tests."""

    def __init__(self, reservations: BlobReservationStore):
        self.reservations = reservations
        self.objects: dict[str, bytearray] = {}
        self.get_calls = 0

    def kms_wrap(self, key_ref: str, plaintext: bytes, *, aad: bytes) -> bytes:
        assert key_ref == KMS_REF
        return b"wrapped:" + plaintext

    def kms_unwrap(self, key_ref: str, ciphertext: bytes, *, aad: bytes) -> bytes:
        assert key_ref == KMS_REF
        assert ciphertext.startswith(b"wrapped:")
        return ciphertext.removeprefix(b"wrapped:")

    def put_blob(self, content_sha256: str, *, content_length: int, chunks) -> BlobObjectMetadata:
        data = b"".join(chunks)
        assert len(data) == content_length
        if content_sha256 in self.objects:
            raise BlobAlreadyExists("already exists")
        self.objects[content_sha256] = bytearray(data)
        return BlobObjectMetadata(
            exists=True,
            size=len(data),
            etag=hashlib.sha256(data).hexdigest()[:16],
        )

    def head_blob(self, content_sha256: str) -> BlobObjectMetadata:
        raw = self.objects.get(content_sha256)
        if raw is None:
            return BlobObjectMetadata(exists=False)
        return BlobObjectMetadata(
            exists=True,
            size=len(raw),
            etag=hashlib.sha256(raw).hexdigest()[:16],
        )

    def get_blob_stream(
        self, content_sha256: str, *, byte_range: ByteRange | None = None
    ) -> tuple[BlobObjectMetadata, Iterator[bytes]]:
        self.get_calls += 1
        raw = self.objects.get(content_sha256)
        if raw is None:
            raise BlobNotFound("not found")
        data = bytes(raw)
        if byte_range is not None:
            data = data[byte_range.start : byte_range.end + 1]
        meta = BlobObjectMetadata(
            exists=True,
            size=len(raw),
            etag=hashlib.sha256(raw).hexdigest()[:16],
        )

        def _gen() -> Iterator[bytes]:
            yield data

        return meta, _gen()

    def acquire_lease(
        self, content_sha256: str, *, owner_container_instance_id: str, ttl_seconds: int = 300
    ) -> LeaseRecord:
        return self.reservations.acquire_lease(
            LeaseTarget(DEP_ID, OP_ID, content_sha256),
            owner_container_instance_id=owner_container_instance_id,
            ttl_seconds=ttl_seconds,
        )

    def confirm_lease_for_commit(self, lease_id: str, content_sha256: str) -> LeaseRecord:
        return self.reservations.confirm_lease_for_commit(
            lease_id=lease_id,
            target=LeaseTarget(DEP_ID, OP_ID, content_sha256),
        )

    def release_lease(self, lease_id: str) -> bool:
        return self.reservations.release_lease(lease_id, deployment_id=DEP_ID, operator_id=OP_ID)


def _build_r2_app(tmp_path: Path, proxy):
    ws_dir = tmp_path / "workspace"
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir(parents=True)
    rec_db = tmp_path / "recovery.sqlite"
    initialize_store(HostedStore.RECOVERY, rec_db, application_directory=application_root())

    ws = WorkspaceService(
        LocalConfig(config_path=tmp_path / "workspace.json", workspace_path=ws_dir)
    )
    ws.initialize()
    ws.open()
    recorder = AuditRecorder(SQLiteAuditRepository(ws.paths.database))
    uow = SQLiteFileUnitOfWork(ws.paths.database, recorder)
    key_store = EvidenceKeyStore(rec_db, kms_proxy=proxy, kms_key_ref=KMS_REF)
    r2_store = R2ProxyContentStore(
        context=CseContext(DEP_ID, OP_ID, WS_ID),
        blob_proxy=proxy,
        key_store=key_store,
        owner_container_instance_id="ctr-test",
    )
    r2_store.scratch_dir = scratch_dir
    service = FileService(
        ws,
        r2_store,
        uow,
        additional_stores={"local": FilesystemContentStore(ws.paths.files)},
        link_validators=(_AllowAllValidator(),),
    )
    service.upload_scratch_pool = UploadScratchPool(max_bytes=16 * 1024 * 1024)
    runtime = SimpleNamespace(ready=True, can_write=True, error=None)
    app = FastAPI()
    app.include_router(build_router(service, runtime))  # type: ignore[arg-type]
    return app, service, ws, scratch_dir


def _upload_file(client: TestClient, data: bytes, *, filename: str = "report.txt") -> dict:
    resp = client.post(
        "/api/files",
        files={"file": (filename, data, "text/plain")},
        data={
            "entity_type": "maintenance_issue",
            "entity_id": str(uuid4()),
            "purpose": "supporting_document",
            "idempotency_key": str(uuid4()),
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _audit_actions(db_path: Path, file_id: str) -> list[str]:
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT action FROM audit_events WHERE entity_type='file' AND entity_id=? ORDER BY id",
            (file_id,),
        ).fetchall()
    return [row[0] for row in rows]


def test_full_download_corruption_quarantines_audits_and_blocks_subsequent_reads(tmp_path):
    reservations = BlobReservationStore(tmp_path / "res.sqlite")
    proxy = _InMemoryBlobProxy(reservations)
    app, service, ws, scratch_dir = _build_r2_app(tmp_path, proxy)

    with TestClient(app) as client:
        uploaded = _upload_file(client, b"authentic full payload")
        file_id = uploaded["id"]
        digest = uploaded["contentSha256"]

        # Corrupt a ciphertext byte after the 144-byte header.
        proxy.objects[digest][150] ^= 0xFF

        res = client.get(f"/api/files/{file_id}/content")
        assert res.status_code == 409, res.text
        assert res.json()["detail"]["code"] == "file_integrity_failed"

        assert service.get(file_id).storage_state == "quarantined"
        assert "storage_quarantined" in _audit_actions(ws.paths.database, file_id)
        assert list(scratch_dir.iterdir()) == []

        calls_before = proxy.get_calls
        again = client.get(f"/api/files/{file_id}/content")
        assert again.status_code == 409, again.text
        assert again.json()["detail"]["code"] == "file_content_unavailable"
        assert proxy.get_calls == calls_before


def test_range_download_first_and_later_chunk_corruption_quarantines_before_206(tmp_path):
    reservations = BlobReservationStore(tmp_path / "res.sqlite")
    proxy = _InMemoryBlobProxy(reservations)
    app, service, ws, scratch_dir = _build_r2_app(tmp_path, proxy)

    # Create a 2-chunk payload (> DEFAULT_CHUNK_PLAINTEXT_BYTES = 1 MiB) so we can corrupt chunk 0 & chunk 1.
    payload_a = b"A" * (DEFAULT_CHUNK_PLAINTEXT_BYTES + 4096)
    payload_b = b"B" * (DEFAULT_CHUNK_PLAINTEXT_BYTES + 4096)

    with TestClient(app) as client:
        # 1. Corrupt first chunk -> Range on chunk 0 must return 409 (never 206) and quarantine.
        up_a = _upload_file(client, payload_a, filename="chunk0.txt")
        file_a = up_a["id"]
        proxy.objects[up_a["contentSha256"]][160] ^= 0xFF

        res_a = client.get(
            f"/api/files/{file_a}/content",
            headers={"Range": "bytes=0-1023"},
        )
        assert res_a.status_code == 409, res_a.text
        assert res_a.json()["detail"]["code"] == "file_integrity_failed"
        assert service.get(file_a).storage_state == "quarantined"
        assert "storage_quarantined" in _audit_actions(ws.paths.database, file_a)
        assert list(scratch_dir.iterdir()) == []

        # Subsequent range read is rejected immediately as unavailable without hitting proxy.
        calls_before = proxy.get_calls
        again_a = client.get(
            f"/api/files/{file_a}/content",
            headers={"Range": "bytes=0-1023"},
        )
        assert again_a.status_code == 409
        assert again_a.json()["detail"]["code"] == "file_content_unavailable"
        assert proxy.get_calls == calls_before

        # 2. Corrupt second chunk -> Range spanning chunk 0 into chunk 1 must return 409 (never 206).
        up_b = _upload_file(client, payload_b, filename="chunk1.txt")
        file_b = up_b["id"]
        # First chunk is healthy; valid range on chunk 0 succeeds with 206.
        ok_b = client.get(
            f"/api/files/{file_b}/content",
            headers={"Range": "bytes=0-15"},
        )
        assert ok_b.status_code == 206, ok_b.text
        assert ok_b.content == b"B" * 16
        assert list(scratch_dir.iterdir()) == []

        # Corrupt a byte inside chunk 1 (offset = 144 + DEFAULT_CHUNK_PLAINTEXT_BYTES + 16 + 100).
        proxy.objects[up_b["contentSha256"]][144 + DEFAULT_CHUNK_PLAINTEXT_BYTES + 16 + 100] ^= 0xFF
        res_b = client.get(
            f"/api/files/{file_b}/content",
            headers={
                "Range": (
                    f"bytes={DEFAULT_CHUNK_PLAINTEXT_BYTES - 10}-"
                    f"{DEFAULT_CHUNK_PLAINTEXT_BYTES + 500}"
                )
            },
        )
        assert res_b.status_code == 409, res_b.text
        assert res_b.json()["detail"]["code"] == "file_integrity_failed"
        assert service.get(file_b).storage_state == "quarantined"
        assert "storage_quarantined" in _audit_actions(ws.paths.database, file_b)
        assert list(scratch_dir.iterdir()) == []


def test_interrupted_proxy_download_returns_503_without_quarantine_and_cleans_temp(tmp_path):
    """Real AF_UNIX socket drops mid-body after sending response header -> 503 + clean scratch."""
    reservations = BlobReservationStore(tmp_path / "res.sqlite")
    mem_proxy = _InMemoryBlobProxy(reservations)
    app, service, _ws, scratch_dir = _build_r2_app(tmp_path, mem_proxy)

    with TestClient(app) as client:
        uploaded = _upload_file(client, b"Z" * 16384, filename="drop.txt")
        file_id = uploaded["id"]
        digest = uploaded["contentSha256"]
        ciphertext = bytes(mem_proxy.objects[digest])

    sock_path = Path("/tmp").resolve() / f"epm-drop-{uuid4().hex[:8]}.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_path))
    listener.listen(4)
    stop = threading.Event()

    def _serve_dropping_get():
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                _ = _recv_stream_header(conn, deadline=time.monotonic() + 5.0)
                _send_stream_header(
                    conn,
                    {
                        "ok": True,
                        "meta": {"exists": True, "size": len(ciphertext), "etag": "e1"},
                        "body_len": len(ciphertext),
                    },
                )
                # Send partial body (first 512 bytes) then abruptly close socket!
                conn.sendall(ciphertext[:512])

    thread = threading.Thread(target=_serve_dropping_get, daemon=True)
    thread.start()
    try:
        unix_client = UnixBlobProxyClient(sock_path, expected_proxy_uid=os.getuid())
        # Swap only the store's blob_proxy to the dropping Unix client.
        r2_store = service.content_stores["r2"]
        r2_store.blob_proxy = unix_client

        with TestClient(app) as client:
            res = client.get(f"/api/files/{file_id}/content")
            assert res.status_code == 503, res.text
            assert res.json()["detail"]["code"] == "file_provider_unavailable"

        # File must NOT be quarantined, and scratch must have zero leftover temp files.
        assert service.get(file_id).storage_state == "available"
        assert list(scratch_dir.iterdir()) == []
    finally:
        stop.set()
        listener.close()
        thread.join(timeout=3.0)
        sock_path.unlink(missing_ok=True)


def test_throttled_multimegabyte_upload_preserves_429_retry_after_over_unix_socket(tmp_path):
    """A 4 MiB upload rejected by rate limiter over AF_UNIX must return 429 + Retry-After."""

    class _AlwaysThrottleLimiter(BlobRateLimiter):
        def __init__(self) -> None:
            pass

        def acquire_upload(self, operator_id: str, *, payload_bytes: int, now_s=None) -> bool:
            raise BlobRateLimited("Upload rate limit exceeded.", retry_after_seconds=42)

    class _DummyCredIssuer:
        def get_worker_write_token(self, operator_id: str) -> str:
            raise AssertionError("Should not mint write token when throttled")

    class _DummyTransport:
        def put_create_only(self, **_kwargs):
            raise AssertionError("Should not write when throttled")

    class _DummyKms:
        def wrap_dek(self, key_ref: str, plaintext: bytes, *, aad: bytes) -> bytes:
            return plaintext

        def unwrap_dek(self, key_ref: str, ciphertext: bytes, *, aad: bytes) -> bytes:
            return ciphertext

    principal = BlobCallerPrincipal(
        uid=os.getuid(),
        deployment_id=DEP_ID,
        operator_id=OP_ID,
        workspace_id=WS_ID,
        namespace_prefix=f"deployments/{DEP_ID}/operators/{OP_ID}/blobs/",
        allowed_key_refs=frozenset({KMS_REF}),
    )
    handler = BlobProxyHandler(
        BlobProxyDependencies(
            peer_resolver=lambda _uid: principal,
            cred_issuer=_DummyCredIssuer(),  # type: ignore[arg-type]
            write_transport=_DummyTransport(),  # type: ignore[arg-type]
            read_transport=_DummyTransport(),  # type: ignore[arg-type]
            kms=_DummyKms(),  # type: ignore[arg-type]
            reservations=BlobReservationStore(tmp_path / "res.sqlite"),
            metrics=TransferMetricsStore(tmp_path / "metrics.sqlite"),
            rate_limiter=_AlwaysThrottleLimiter(),
        )
    )
    sock_path = Path("/tmp").resolve() / f"epm-throttle-{uuid4().hex[:8]}.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(sock_path))
    listener.listen(4)
    server = BlobProxyServer(listener, handler)
    server.start()
    try:
        client = UnixBlobProxyClient(sock_path, expected_proxy_uid=os.getuid())
        # 4 MiB body — far larger than OS AF_UNIX socket send/recv buffers.
        big_body = b"x" * (4 * 1024 * 1024)
        digest = hashlib.sha256(big_body).hexdigest()

        try:
            client.put_blob(
                digest,
                content_length=len(big_body),
                chunks=[big_body[i : i + 65536] for i in range(0, len(big_body), 65536)],
            )
            raise AssertionError("Expected BlobRateLimited")
        except BlobRateLimited as exc:
            assert exc.retry_after_seconds == 42
    finally:
        server.stop()
        listener.close()
        sock_path.unlink(missing_ok=True)


def test_maintenance_and_finance_evidence_projections_preserve_integrity_check_state():
    now = datetime.now(UTC).isoformat()
    sample = SimpleNamespace(
        id=str(uuid4()),
        entity_type="maintenance_issue",
        entity_id=str(uuid4()),
        purpose="supporting_document",
        file_id=str(uuid4()),
        created_at=now,
        archived_at=None,
        archive_reason=None,
        original_name="restored.pdf",
        media_type="application/pdf",
        size_bytes=123,
        content_sha256="a" * 64,
        storage_state="available",
        integrity_check_state="verification_pending",
        verified_at=now,
    )
    maint_service = object.__new__(MaintenanceService)
    assert maint_service._file(sample)["integrityCheckState"] == "verification_pending"
    assert _file_view(sample)["integrityCheckState"] == "verification_pending"
    assert _expense_evidence_view(sample)["integrityCheckState"] == "verification_pending"  # type: ignore[arg-type]
    assert (
        _evidence_view(
            {
                "id": sample.id,
                "file_id": sample.file_id,
                "purpose": sample.purpose,
                "created_at": now,
                "archived_at": None,
                "archive_reason": None,
                "original_name": sample.original_name,
                "media_type": sample.media_type,
                "size_bytes": 123,
                "content_sha256": sample.content_sha256,
                "storage_state": "available",
                "integrity_check_state": "verification_pending",
                "verified_at": now,
            }
        )["integrityCheckState"]
        == "verification_pending"
    )
