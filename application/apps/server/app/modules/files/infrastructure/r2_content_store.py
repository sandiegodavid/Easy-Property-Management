"""Hosted R2 evidence FileContentStore backed by epm-blob-proxy & epm-evidence-cse-v1.

Implements Decisions 3, 5, 7, 8, and 9 of STORAGE-001:
- Encrypts plaintext inside the Operator container (`epm-evidence-cse-v1`), ensuring
  `evidence_keys` is durably persisted in `recovery.sqlite` before first publication.
- Coordinates durable two-phase leases (`acquire_lease` -> in-TX `confirm_lease_for_commit`
  -> post-commit `release_lease`) with `epm-blob-proxy`.
- Supports cryptographically verified workspace-scoped deduplication and `412` concurrent
  conditional-write loser recovery (full-object authenticated decrypt + SHA-256 verification).
- Supports `O(1)` authenticated HTTP `Range` decryption and full-object verified downloads.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.modules.files.application.errors import FileError
from app.modules.files.domain.models import StoredFile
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
    parse_unverified_header,
    verify_cse_header,
)
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobAlreadyExists,
    BlobLeaseExpired,
    BlobNotFound,
    BlobObjectMetadata,
    BlobProxyError,
    BlobRateLimited,
    evidence_object_key,
)
from app.modules.host_agent.infrastructure.blob_reservations import LeaseRecord
from app.modules.host_agent.infrastructure.blob_transport import ByteRange


@dataclass(frozen=True)
class VerifiedR2Record:
    """Committed `available` + `verified` R2 row eligible for HEAD-confirmed dedup reuse."""

    content_sha256: str
    r2_object_key: str
    kek_id: str
    provider_etag: str


class BlobProxyClientPort(Protocol):
    """Port matching UnixBlobProxyClient for R2ProxyContentStore."""

    def put_blob(
        self, content_sha256: str, *, content_length: int, chunks
    ) -> BlobObjectMetadata: ...

    def head_blob(self, content_sha256: str) -> BlobObjectMetadata: ...

    def get_blob_stream(
        self, content_sha256: str, *, byte_range: ByteRange | None = None
    ) -> tuple[BlobObjectMetadata, Iterator[bytes]]: ...

    def acquire_lease(
        self, content_sha256: str, *, owner_container_instance_id: str, ttl_seconds: int = 300
    ) -> LeaseRecord: ...

    def confirm_lease_for_commit(self, lease_id: str, content_sha256: str) -> LeaseRecord: ...

    def release_lease(self, lease_id: str) -> bool: ...


@dataclass
class _R2Lease:
    """Two-phase publication lease for a hosted R2 evidence blob."""

    blob_proxy: BlobProxyClientPort
    lease_id: str
    content_sha256: str
    size_bytes: int
    r2_object_key: str
    kek_id: str
    provider_etag: str | None
    storage_provider: str = "r2"
    storage_state: str = "available"
    local_relative_path: str | None = None
    encryption_format: str = ENCRYPTION_FORMAT_V1
    integrity_check_state: str = "verified"
    _released: bool = False

    @property
    def publication_id(self) -> str:
        return self.content_sha256

    def confirm_for_commit(self) -> None:
        """Called inside SQLite IMMEDIATE TX before COMMIT (Decision 5 two-phase fence)."""
        try:
            self.blob_proxy.confirm_lease_for_commit(self.lease_id, self.content_sha256)
        except BlobLeaseExpired as error:
            raise FileError(
                "Upload reservation expired before commit; retry the upload.",
                "file_provider_unavailable",
            ) from error
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error

    def commit(self) -> None:
        self._release()

    def rollback(self) -> None:
        # Never delete an R2 object on rollback; uncommitted orphans are swept by fenced GC.
        self._release()

    def _release(self) -> None:
        if self._released:
            return
        self._released = True
        try:
            self.blob_proxy.release_lease(self.lease_id)
        except BlobProxyError:
            pass


def _map_proxy_error(error: BlobProxyError) -> FileError:
    if isinstance(error, BlobRateLimited):
        exc = FileError("Upload/download rate limit exceeded; retry later.", "file_rate_limited")
        exc.retry_after_seconds = error.retry_after_seconds  # type: ignore[attr-defined]
        return exc
    if isinstance(error, BlobNotFound):
        return FileError("Stored file content is unavailable.", "file_content_unavailable")
    return FileError("Evidence storage is temporarily unavailable.", "file_provider_unavailable")


def _hash_and_size(source: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as handle:
        while chunk := handle.read(256 * 1024):
            size += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), size


class R2ProxyContentStore:
    """Hosted FileContentStore encrypting in-container and proxying via epm-blob-proxy."""

    storage_provider = "r2"

    def __init__(
        self,
        *,
        context: CseContext,
        blob_proxy: BlobProxyClientPort,
        key_store: EvidenceKeyStore,
        owner_container_instance_id: str,
        verified_r2_lookup: Callable[[str], VerifiedR2Record | None] | None = None,
    ) -> None:
        self.context = context
        self.blob_proxy = blob_proxy
        self.key_store = key_store
        self.owner_container_instance_id = owner_container_instance_id
        self._verified_r2_lookup = verified_r2_lookup
        self.scratch_dir: Path | None = None

    def store(self, source: Path) -> _R2Lease:
        sha256_hex, size_bytes = _hash_and_size(source)
        kek_id, workspace_kek = self.key_store.ensure_active_key()
        try:
            lease = self.blob_proxy.acquire_lease(
                sha256_hex, owner_container_instance_id=self.owner_container_instance_id
            )
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error

        object_key = evidence_object_key(
            self.context.deployment_id, self.context.operator_id, sha256_hex
        )
        try:
            reused = self._try_verified_dedup(sha256_hex, size_bytes, lease.lease_id)
            if reused is not None:
                return reused
            return self._upload_or_verify_412(
                source,
                params=CseEncryptParams(
                    context=self.context,
                    kek_id=kek_id,
                    workspace_kek=workspace_kek,
                    content_sha256_hex=sha256_hex,
                    total_plaintext_bytes=size_bytes,
                ),
                object_key=object_key,
                lease_id=lease.lease_id,
            )
        except BaseException:
            try:
                self.blob_proxy.release_lease(lease.lease_id)
            except BlobProxyError:
                pass
            raise

    def _try_verified_dedup(
        self, sha256_hex: str, size_bytes: int, lease_id: str
    ) -> _R2Lease | None:
        if self._verified_r2_lookup is None:
            return None
        existing = self._verified_r2_lookup(sha256_hex)
        if existing is None or not existing.provider_etag:
            return None
        try:
            head = self.blob_proxy.head_blob(sha256_hex)
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error
        if head.exists and head.etag == existing.provider_etag:
            return _R2Lease(
                blob_proxy=self.blob_proxy,
                lease_id=lease_id,
                content_sha256=sha256_hex,
                size_bytes=size_bytes,
                r2_object_key=existing.r2_object_key,
                kek_id=existing.kek_id,
                provider_etag=head.etag,
            )
        return None

    def _upload_or_verify_412(
        self,
        source: Path,
        *,
        params: CseEncryptParams,
        object_key: str,
        lease_id: str,
    ) -> _R2Lease:
        ct_length = expected_ciphertext_size(params.total_plaintext_bytes)
        try:
            with source.open("rb") as plain_stream:
                chunks = encrypt_stream(plain_stream, params)
                meta = self.blob_proxy.put_blob(
                    params.content_sha256_hex, content_length=ct_length, chunks=chunks
                )
            return _R2Lease(
                blob_proxy=self.blob_proxy,
                lease_id=lease_id,
                content_sha256=params.content_sha256_hex,
                size_bytes=params.total_plaintext_bytes,
                r2_object_key=object_key,
                kek_id=params.kek_id,
                provider_etag=meta.etag,
            )
        except BlobAlreadyExists:
            return self._verify_winning_object(
                sha256_hex=params.content_sha256_hex,
                size_bytes=params.total_plaintext_bytes,
                object_key=object_key,
                lease_id=lease_id,
            )
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error

    def _verify_winning_object(
        self, *, sha256_hex: str, size_bytes: int, object_key: str, lease_id: str
    ) -> _R2Lease:
        """Decision 3.1(4) & Decision 9: full-object cryptographic verification on 412."""
        try:
            meta, stream = self.blob_proxy.get_blob_stream(sha256_hex)
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error
        winner_kek_id: list[str] = []

        def _resolve_and_capture(kid: str) -> bytes:
            winner_kek_id.append(kid)
            return self.key_store.unwrap_key(kid)

        try:
            for _ in decrypt_and_verify_full(
                stream,
                context=self.context,
                kek_resolver=_resolve_and_capture,
                expected_sha256_hex=sha256_hex,
                expected_plaintext_bytes=size_bytes,
            ):
                pass
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error
        if not winner_kek_id:
            raise FileError("Existing R2 object missing KEK metadata.", "file_integrity_failed")
        return _R2Lease(
            blob_proxy=self.blob_proxy,
            lease_id=lease_id,
            content_sha256=sha256_hex,
            size_bytes=size_bytes,
            r2_object_key=object_key,
            kek_id=winner_kek_id[0],
            provider_etag=meta.etag,
        )

    def verify_content(self, item: StoredFile) -> None:
        """Stream-verify all chunks in memory without writing plaintext snapshots to disk."""
        self._assert_r2_item(item)
        try:
            _, stream = self.blob_proxy.get_blob_stream(item.content_sha256)
            for _ in decrypt_and_verify_full(
                stream,
                context=self.context,
                kek_resolver=self.key_store.unwrap_key,
                expected_sha256_hex=item.content_sha256,
                expected_plaintext_bytes=item.size_bytes,
            ):
                pass
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error

    def path_for(self, item: StoredFile) -> Path:
        return self.download_snapshot(item)

    def download_snapshot(self, item: StoredFile) -> Path:
        """Full-object authenticated decrypt into a temporary file."""
        self._assert_r2_item(item)
        try:
            _, stream = self.blob_proxy.get_blob_stream(item.content_sha256)
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error
        with tempfile.NamedTemporaryFile(
            delete=False, prefix="epm-dl-", dir=self.scratch_dir
        ) as output:
            out_path = Path(output.name)
            try:
                for plaintext in decrypt_and_verify_full(
                    stream,
                    context=self.context,
                    kek_resolver=self.key_store.unwrap_key,
                    expected_sha256_hex=item.content_sha256,
                    expected_plaintext_bytes=item.size_bytes,
                ):
                    output.write(plaintext)
                output.flush()
                return out_path
            except BlobProxyError as error:
                out_path.unlink(missing_ok=True)
                raise _map_proxy_error(error) from error
            except BaseException:
                out_path.unlink(missing_ok=True)
                raise

    def download_range_snapshot(self, item: StoredFile, *, start: int, end: int) -> Path:
        """Authenticate and stage requested plaintext range before sending HTTP 206."""
        chunks = self.read_range(item, start=start, end=end)
        with tempfile.NamedTemporaryFile(
            delete=False, prefix="epm-rng-", dir=self.scratch_dir
        ) as output:
            out_path = Path(output.name)
            try:
                for plaintext in chunks:
                    output.write(plaintext)
                output.flush()
                return out_path
            except BlobProxyError as error:
                out_path.unlink(missing_ok=True)
                raise _map_proxy_error(error) from error
            except BaseException:
                out_path.unlink(missing_ok=True)
                raise

    def read_range(self, item: StoredFile, *, start: int, end: int) -> Iterator[bytes]:
        """O(1) authenticated HTTP Range decryption (never promotes verification_pending)."""
        self._assert_r2_item(item)
        try:
            _, hdr_stream = self.blob_proxy.get_blob_stream(
                item.content_sha256, byte_range=ByteRange(0, HEADER_BYTES - 1)
            )
            header_bytes = b"".join(hdr_stream)
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error
        unverified = parse_unverified_header(header_bytes)
        workspace_kek = self.key_store.unwrap_key(unverified.kek_id)
        header = verify_cse_header(
            header_bytes,
            context=self.context,
            workspace_kek=workspace_kek,
            expected_sha256_hex=item.content_sha256,
            expected_plaintext_bytes=item.size_bytes,
        )
        _, _, ct_start, ct_end = ciphertext_range_for_plaintext_range(header, start=start, end=end)
        try:
            _, ct_stream = self.blob_proxy.get_blob_stream(
                item.content_sha256, byte_range=ByteRange(ct_start, ct_end)
            )
        except BlobProxyError as error:
            raise _map_proxy_error(error) from error

        def _verified_chunks() -> Iterator[bytes]:
            try:
                yield from decrypt_plaintext_range(
                    ct_stream,
                    header=header,
                    context=self.context,
                    workspace_kek=workspace_kek,
                    byte_range=PlaintextRange(start=start, end=end),
                )
            except BlobProxyError as error:
                raise _map_proxy_error(error) from error

        return _verified_chunks()

    @staticmethod
    def _assert_r2_item(item: StoredFile) -> None:
        if item.storage_provider != "r2" or not item.r2_object_key:
            raise FileError(
                "The file does not have an R2 content location.", "file_content_unavailable"
            )
