"""Application-layer ports for encrypted staging, ZIP sealing, delivery & cleanup."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import BinaryIO, Protocol

from app.modules.exports.application.store_ports import SecurityAuditEventRequest
from app.modules.exports.domain.lifecycle import ExportOperationRecord

MAX_ZIP_PACKAGE_BYTES = 128 * 1024 * 1024
MAX_CONCURRENT_DOWNLOADS_PER_WORKSPACE = 2
ACTIVE_STREAM_GRACE_MS = 5 * 60 * 1000


@dataclass(frozen=True)
class ZipEntryExpectation:
    """Expected ZIP member verified during post-seal integrity validation."""

    archive_path: str
    expected_csv_header: tuple[str, ...] | None = None
    expected_data_rows: int | None = None


@dataclass(frozen=True)
class SealedSpoolArtifact:
    """Verified, encrypted ZIP artifact sealed atomically on the private export spool."""

    artifact_handle: str
    artifact_sha256: str
    package_bytes: int
    encrypted_bytes: int


class EncryptedSpoolPort(Protocol):
    """Private encrypted staging and artifact storage with opaque handles."""

    def create_staging(self, operation_id: str) -> str: ...

    def open_staging_writer(self, staging_token: str, dataset_key: str) -> BinaryIO: ...

    def discard_staged_dataset(self, staging_token: str, dataset_key: str) -> None: ...

    def iter_staged_dataset(self, staging_token: str, dataset_key: str) -> Iterator[bytes]: ...

    def seal_and_verify_zip(
        self,
        operation_id: str,
        entries: Sequence[tuple[str, Iterable[bytes]]],
        *,
        expectations: Sequence[ZipEntryExpectation],
        max_zip_bytes: int = MAX_ZIP_PACKAGE_BYTES,
        check_guard: Callable[[], None] | None = None,
    ) -> SealedSpoolArtifact: ...

    def encrypt_summary(
        self,
        operation_id: str,
        artifact_handle: str,
        summary_payload: Mapping[str, object],
    ) -> tuple[bytes, bytes]: ...

    def decrypt_summary(
        self,
        operation_id: str,
        artifact_handle: str,
        ciphertext: bytes,
        nonce: bytes,
    ) -> Mapping[str, object]: ...

    def artifact_exists(self, artifact_handle: str) -> bool: ...

    def verify_artifact_readable(self, operation_id: str, artifact_handle: str) -> int: ...

    def iter_artifact_chunks(
        self,
        operation_id: str,
        artifact_handle: str,
        *,
        expected_sha256: str | None = None,
    ) -> Iterator[bytes]: ...

    def cleanup_staging(self, staging_token: str | None) -> bool: ...

    def cleanup_artifact(self, artifact_handle: str | None) -> bool: ...

    def list_artifact_handles(self) -> tuple[str, ...]: ...


class DeliveryStorePort(Protocol):
    """Operational store surface needed by authorized streaming delivery and cleanup."""

    def get_operation(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord | None: ...

    def get_transient_result(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> tuple[str, str, bytes | None, bytes | None] | None: ...

    def mark_artifact_unavailable(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        reason_code: str = "artifact_missing",
        now_ms: int,
    ) -> ExportOperationRecord: ...

    def mark_artifact_cleaned(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        now_ms: int,
    ) -> None: ...

    def record_security_event(self, event: SecurityAuditEventRequest, *, now_ms: int) -> str: ...
