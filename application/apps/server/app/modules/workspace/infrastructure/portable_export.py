"""STORAGE-001.3: Streamed detached portable operator export (Decision 4.4).

Produces a self-contained, locally restorable EPMB encrypted archive with zero R2/KMS
dependencies while leaving the live hosted workspace untouched, enforcing independent
export spool budget admission, never writing plaintext ZIP archives to disk, and keeping
scratch usage bounded to the SQLite snapshot only (O(1) inodes, <= 4 MiB RAM per blob).
"""

from __future__ import annotations

import fcntl
import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat as stat_mod
import struct
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.modules.files.infrastructure.cse_crypto import CseContext, decrypt_and_verify_full
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import BlobProxyClientPort
from app.modules.files.infrastructure.schema_validation import (
    validate_file_data,
    validate_file_structure,
)
from app.modules.operator.infrastructure.schema_validation import (
    validate_workspace_member_profiles_data,
)
from app.modules.workspace.application.backup_models import BackupError
from app.modules.workspace.application.backup_policy import WorkspaceLockCoordinator
from app.modules.workspace.application.service import WorkspacePaths
from app.modules.workspace.domain.models import WORKSPACE_FORMAT_VERSION
from app.modules.workspace.infrastructure.encrypted_archive import (
    APPLICATION_VERSION,
    ARCHIVE_FORMAT_VERSION,
    ARCHIVE_MAGIC,
    CHUNK_SIZE,
    ArchiveContents,
    ArchiveError,
    _decode_nonce,
    _derive_key,
    _read_archive_layout,
    _serialize_header,
    inspect_payload_zip,
    make_header,
    require_passphrase,
)
from app.platform.product_migrations import build_file_link_policy_registry, current_revision
from app.platform.sqlite_engine import create_sqlite_engine

SQLITE_SNAPSHOT_MAX_BYTES = 320 * 1024 * 1024
SQLITE_SNAPSHOT_MIN_INODES = 3
DEFAULT_HOST_EXPORT_SPOOL_DIR = Path("/srv/epm/export-spool")
DEFAULT_EXPORT_SPOOL_BUDGET_BYTES = 2 * 1024 * 1024 * 1024
_EXPORT_OVERHEAD_BASE_BYTES = 256 * 1024
_EXPORT_OVERHEAD_PER_ENTRY_BYTES = 512
_AES_BLOCK_BYTES = 16
_SPOOL_ADMISSION_LOCK = ".spool-admission.lock"
_SPOOL_RES_PREFIX = ".res-"
_SPOOL_RES_SUFFIX = ".lock"
SHARED_SPOOL_DIR_MODE = 0o1770
SHARED_SPOOL_MUTEX_MODE = 0o660
_FORBIDDEN_EXPORT_TABLES = frozenset(
    {
        "access_meta",
        "workspace_members",
        "workspace_member_invites",
        "access_sessions",
        "primary_transfer_requests",
        "access_break_glass_notices",
        "source_login_attempts",
        "source_recent_challenges",
        "export_admission_receipts",
        "export_download_grants",
        "access_receipts",
        "access_audit",
        "recovery_meta",
        "recovery_points",
        "recovery_operations",
        "export_meta",
        "export_operations",
        "export_datasets",
        "export_events",
        "export_transient_results",
    }
)
_FORBIDDEN_ARCHIVE_FILENAMES = (
    "access.sqlite",
    "recovery.sqlite",
    "admin.sqlite",
    "exports.sqlite",
    "spool.key",
)


def provision_shared_export_spool(
    spool_dir: Path,
    *,
    gid: int | None = None,
    mode: int = SHARED_SPOOL_DIR_MODE,
) -> Path:
    """Host-provision a sticky-bit, group-accessible shared export spool directory."""
    if not (mode & stat_mod.S_ISVTX) or (mode & 0o070) != 0o070:
        raise PortableExportError(
            "Shared export spool mode must include sticky bit (01000) and group rwx (0070)."
        )
    spool_dir.mkdir(parents=True, exist_ok=True)
    if spool_dir.is_symlink():
        raise PortableExportError("Shared export spool directory must not be a symlink.")
    os.chmod(spool_dir, mode)
    mutex_path = spool_dir / _SPOOL_ADMISSION_LOCK
    mutex_mode = 0o666 if (mode & 0o007) == 0o007 else SHARED_SPOOL_MUTEX_MODE
    fd = os.open(mutex_path, os.O_CREAT | os.O_RDWR, mutex_mode)
    os.close(fd)
    os.chmod(mutex_path, mutex_mode)
    if gid is not None:
        os.chown(spool_dir, -1, gid)
        os.chown(mutex_path, -1, gid)
    return spool_dir


def validate_shared_export_spool(spool_dir: Path) -> None:
    """Fail closed unless the shared export spool is a real sticky-bit group-accessible dir."""
    if not spool_dir.exists() or spool_dir.is_symlink() or not spool_dir.is_dir():
        raise PortableExportError(
            "Shared export spool directory must be host-provisioned before export."
        )
    st = spool_dir.stat()
    mode = stat_mod.S_IMODE(st.st_mode)
    if not (mode & stat_mod.S_ISVTX) or (mode & 0o070) != 0o070:
        raise PortableExportError(
            f"Shared export spool directory has unsafe permissions ({oct(mode)}); "
            "expected sticky bit and group rwx (e.g. 0o1770)."
        )


class PortableExportError(BackupError):
    """Raised when a streamed detached portable export cannot complete safely."""


@dataclass(frozen=True)
class ScratchHeadroom:
    available_bytes: int
    available_inodes: int


@dataclass(frozen=True)
class PortableExportConfig:
    workspace_root: Path
    scratch_dir: Path
    export_spool_dir: Path
    blob_proxy: BlobProxyClientPort | None = None
    key_store: EvidenceKeyStore | None = None
    cse_context: CseContext | None = None
    policy_registry: Mapping[str, object] | None = None
    headroom_probe: Callable[[Path], ScratchHeadroom] | None = None
    spool_budget_bytes: int = DEFAULT_EXPORT_SPOOL_BUDGET_BYTES
    spool_headroom_probe: Callable[[Path], int] | None = None


@dataclass(frozen=True)
class PortableExportResult:
    export_id: str
    archive_path: Path
    archive_contents: ArchiveContents
    rewritten_r2_records: int
    exported_blobs: int


@dataclass(frozen=True)
class _RetainedBlobRow:
    storage_provider: str
    content_sha256: str
    size_bytes: int


@dataclass(frozen=True)
class _EncryptedExportStreamJob:
    spool_archive_path: Path
    header: dict[str, Any]
    passphrase: str
    detached_db: Path
    distinct_blobs: list[_RetainedBlobRow]
    workspace_id: str
    on_blob_streamed: Callable[[str], None] | None = None


class _EncryptingArchiveStream(io.RawIOBase):
    """Forward-only writable stream encrypting ZIP bytes directly into an EPMB file."""

    def __init__(self, path: Path, header: dict[str, Any], passphrase: str) -> None:
        passphrase_bytes = require_passphrase(passphrase)
        header_bytes = _serialize_header(header)
        key = _derive_key(passphrase_bytes, header)
        nonce = _decode_nonce(header)
        self._encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
        self._encryptor.authenticate_additional_data(header_bytes)
        self._file = path.open("wb")
        os.chmod(path, 0o600)
        self._file.write(ARCHIVE_MAGIC)
        self._file.write(struct.pack(">I", len(header_bytes)))
        self._file.write(header_bytes)
        self._plaintext_pos = 0
        self._finalized = False

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def tell(self) -> int:
        return self._plaintext_pos

    def write(self, b: bytes | bytearray | memoryview) -> int:
        raw = bytes(b)
        if not raw:
            return 0
        self._file.write(self._encryptor.update(raw))
        self._plaintext_pos += len(raw)
        return len(raw)

    def flush(self) -> None:
        if not self._file.closed:
            self._file.flush()

    def finalize_and_close(self) -> None:
        if self._finalized:
            return
        self._finalized = True
        try:
            self._file.write(self._encryptor.finalize())
            self._file.write(self._encryptor.tag)
            self._file.flush()
            os.fsync(self._file.fileno())
        finally:
            self._file.close()
            super().close()

    def abort_and_close(self) -> None:
        if not self._file.closed:
            self._file.close()
        super().close()


class _AuthenticatedCtrReader(io.RawIOBase):
    """Seekable in-memory AES-256-CTR view over an already GCM-authenticated EPMB payload."""

    def __init__(
        self,
        archive_path: Path,
        *,
        key: bytes,
        nonce: bytes,
        ciphertext_offset: int,
        ciphertext_length: int,
    ) -> None:
        self._file = archive_path.open("rb")
        self._key = key
        self._nonce = nonce
        self._offset = ciphertext_offset
        self._length = ciphertext_length
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self._length + offset
        else:
            raise ValueError("Unsupported whence.")
        if target < 0:
            raise ValueError("Negative seek position.")
        self._pos = min(target, self._length)
        return self._pos

    def readinto(self, buffer: bytearray | memoryview) -> int:
        remaining = self._length - self._pos
        if remaining <= 0:
            return 0
        count = min(len(buffer), remaining)
        block_index = self._pos // _AES_BLOCK_BYTES
        block_offset = self._pos % _AES_BLOCK_BYTES
        # NIST SP 800-38D: J0 = nonce || 0x00000001; first payload block counter is 2 + block_index.
        counter = (2 + block_index) & 0xFFFFFFFF
        iv = self._nonce + struct.pack(">I", counter)
        self._file.seek(self._offset + block_index * _AES_BLOCK_BYTES)
        encrypted = self._file.read(block_offset + count)
        decryptor = Cipher(algorithms.AES(self._key), modes.CTR(iv)).decryptor()
        plaintext = decryptor.update(encrypted) + decryptor.finalize()
        sliced = plaintext[block_offset : block_offset + count]
        buffer[: len(sliced)] = sliced
        self._pos += len(sliced)
        return len(sliced)

    def close(self) -> None:
        if not self._file.closed:
            self._file.close()
        super().close()


def _default_headroom_probe(path: Path) -> ScratchHeadroom:
    stat = os.statvfs(path)
    return ScratchHeadroom(
        available_bytes=int(stat.f_bavail * stat.f_frsize),
        available_inodes=int(stat.f_favail),
    )


def _default_spool_headroom_probe(path: Path) -> int:
    stat = os.statvfs(path)
    return int(stat.f_bavail * stat.f_frsize)


def _check_scratch_headroom(config: PortableExportConfig, db_size_bytes: int) -> None:
    probe = config.headroom_probe or _default_headroom_probe
    headroom = probe(config.scratch_dir)
    required_bytes = min(
        max(db_size_bytes + 4 * 1024 * 1024, 1024 * 1024), SQLITE_SNAPSHOT_MAX_BYTES
    )
    if db_size_bytes > SQLITE_SNAPSHOT_MAX_BYTES:
        raise PortableExportError(
            "Workspace SQLite database exceeds the 320 MiB scratch snapshot ceiling."
        )
    if (
        headroom.available_bytes < required_bytes
        or headroom.available_inodes < SQLITE_SNAPSHOT_MIN_INODES
    ):
        raise PortableExportError(
            "Insufficient scratch recovery-lane headroom for detached SQLite export snapshot."
        )


def _read_live_reservation_bytes(res_path: Path) -> int:
    """Read reservation bytes from a kernel-locked file; fail closed on any read/parse error."""
    try:
        payload = json.loads(res_path.read_text(encoding="utf-8"))
        reserved = payload["bytes"]
    except Exception as error:
        raise PortableExportError(
            f"Export spool reservation state is unreadable or invalid: {res_path.name}"
        ) from error
    if not isinstance(reserved, int) or isinstance(reserved, bool) or reserved <= 0:
        raise PortableExportError(
            f"Export spool reservation state has invalid byte count: {res_path.name}"
        )
    return reserved


def _scan_live_spool_commitments(spool_dir: Path) -> int:
    """Sum bytes across all kernel-flock-held reservation files (PID-namespace & UID safe)."""
    committed = 0
    for entry in sorted(spool_dir.iterdir()):
        if not (
            entry.name.startswith(_SPOOL_RES_PREFIX)
            and entry.name.endswith(_SPOOL_RES_SUFFIX)
            and entry.is_file()
        ):
            continue
        try:
            fd = os.open(entry, os.O_RDONLY)
        except OSError as error:
            raise PortableExportError(
                f"Export spool reservation file is unreadable: {entry.name}"
            ) from error
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                # Kernel confirms holding process is alive regardless of UID or PID namespace.
                committed += _read_live_reservation_bytes(entry)
            else:
                # Lock acquired immediately -> previous holder exited/crashed; prune stale file.
                try:
                    entry.unlink(missing_ok=True)
                except PermissionError:
                    pass
                finally:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    return committed


def _open_admission_mutex(spool_dir: Path) -> int:
    lock_path = spool_dir / _SPOOL_ADMISSION_LOCK
    dir_mode = stat_mod.S_IMODE(spool_dir.stat().st_mode)
    mutex_mode = 0o666 if (dir_mode & 0o007) == 0o007 else SHARED_SPOOL_MUTEX_MODE
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, mutex_mode)
        try:
            os.chmod(lock_path, mutex_mode)
        except PermissionError:
            pass
        return fd
    except PermissionError:
        return os.open(lock_path, os.O_RDONLY)


def _create_lifetime_reservation_file(
    spool_dir: Path, export_id: str, required_bytes: int
) -> tuple[Path, int]:
    res_path = spool_dir / f"{_SPOOL_RES_PREFIX}{export_id}{_SPOOL_RES_SUFFIX}"
    fd = os.open(res_path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644)
    try:
        os.chmod(res_path, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = json.dumps({"bytes": required_bytes}, sort_keys=True).encode("utf-8")
        os.write(fd, data)
        os.fsync(fd)
    except Exception:
        os.close(fd)
        res_path.unlink(missing_ok=True)
        raise
    return res_path, fd


def _required_spool_bytes(db_size_bytes: int, distinct_blobs: list[_RetainedBlobRow]) -> int:
    """Peak spool footprint: encrypted archive + coexisting extracted validation SQLite DB."""
    total_blob_bytes = sum(blob.size_bytes for blob in distinct_blobs)
    return (
        (2 * db_size_bytes)
        + total_blob_bytes
        + _EXPORT_OVERHEAD_BASE_BYTES
        + (len(distinct_blobs) + 3) * _EXPORT_OVERHEAD_PER_ENTRY_BYTES
    )


@contextmanager
def _reserve_export_spool(
    config: PortableExportConfig,
    *,
    export_id: str,
    db_size_bytes: int,
    distinct_blobs: list[_RetainedBlobRow],
) -> Iterator[int]:
    """Atomically reserve full peak spool footprint via kernel lifetime locks across operators."""
    required_bytes = _required_spool_bytes(db_size_bytes, distinct_blobs)
    spool_probe = config.spool_headroom_probe or _default_spool_headroom_probe
    res_path: Path | None = None
    res_fd: int | None = None

    mutex_fd = _open_admission_mutex(config.export_spool_dir)
    try:
        fcntl.flock(mutex_fd, fcntl.LOCK_EX)
        try:
            committed = _scan_live_spool_commitments(config.export_spool_dir)
            if committed + required_bytes > config.spool_budget_bytes:
                raise PortableExportError(
                    f"Portable export requires {required_bytes} bytes "
                    f"({committed} already reserved), exceeding the "
                    f"{config.spool_budget_bytes}-byte export spool budget."
                )
            available_disk = spool_probe(config.export_spool_dir)
            if available_disk - committed < required_bytes:
                raise PortableExportError(
                    f"Insufficient export spool headroom: need {required_bytes} bytes, "
                    f"have {max(0, available_disk - committed)} bytes after reservations."
                )
            res_path, res_fd = _create_lifetime_reservation_file(
                config.export_spool_dir, export_id, required_bytes
            )
        finally:
            fcntl.flock(mutex_fd, fcntl.LOCK_UN)
    finally:
        os.close(mutex_fd)
    try:
        yield required_bytes
    finally:
        if res_path is not None:
            res_path.unlink(missing_ok=True)
        if res_fd is not None:
            try:
                fcntl.flock(res_fd, fcntl.LOCK_UN)
            finally:
                os.close(res_fd)


def _snapshot_sqlite(source_db: Path, detached_db: Path) -> None:
    detached_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(source_db.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(detached_db)) as dst,
    ):
        src.backup(dst)
        dst.commit()
    os.chmod(detached_db, 0o600)


def _rewrite_detached_db_to_local(
    detached_db: Path,
    *,
    verified_at_iso: str,
    policy_registry: Mapping[str, object],
) -> tuple[int, list[_RetainedBlobRow]]:
    """Fail closed if any retained file is unavailable; rewrite 'r2' rows to 'local'."""
    with closing(sqlite3.connect(detached_db)) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM main.sqlite_master "
                "WHERE type='table' AND name IN ('file_records', 'file_content_locations')"
            ).fetchall()
        }
        if tables != {"file_records", "file_content_locations"}:
            return 0, []
        rows = conn.execute(
            "SELECT r.id, l.storage_provider, l.storage_state, r.content_sha256, r.size_bytes "
            "FROM main.file_records r "
            "JOIN main.file_content_locations l ON l.file_id = r.id "
            "ORDER BY r.content_sha256, r.id"
        ).fetchall()
        distinct_blobs: dict[str, _RetainedBlobRow] = {}
        r2_ids: list[tuple[str, str]] = []
        for fid, provider, state, sha, size in rows:
            if state != "available":
                raise PortableExportError(
                    f"Portable export refused: retained file {fid} has storage_state={state!r}."
                )
            if provider == "r2":
                r2_ids.append((str(fid), str(sha)))
            if str(sha) not in distinct_blobs:
                distinct_blobs[str(sha)] = _RetainedBlobRow(
                    storage_provider=str(provider),
                    content_sha256=str(sha),
                    size_bytes=int(size),
                )
        if r2_ids:
            conn.execute("BEGIN IMMEDIATE")
            for fid, sha in r2_ids:
                conn.execute(
                    "UPDATE file_content_locations SET "
                    "storage_provider = 'local', "
                    "local_relative_path = ?, "
                    "r2_object_key = NULL, "
                    "encryption_format = NULL, "
                    "kek_id = NULL, "
                    "storage_state = 'available', "
                    "integrity_check_state = 'verified', "
                    "verified_at = ? "
                    "WHERE file_id = ?",
                    (f"managed/{sha}", verified_at_iso, fid),
                )
            conn.commit()
    _validate_detached_file_schema(detached_db, policy_registry)
    return len(r2_ids), [distinct_blobs[sha] for sha in sorted(distinct_blobs)]


def _validate_detached_file_schema(
    detached_db: Path, policy_registry: Mapping[str, object]
) -> None:
    engine = create_sqlite_engine(detached_db)
    try:
        with engine.connect() as conn:
            present_tables = {
                str(row[0])
                for row in conn.exec_driver_sql(
                    "SELECT name FROM main.sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            forbidden = sorted(_FORBIDDEN_EXPORT_TABLES & present_tables)
            if forbidden:
                raise PortableExportError(
                    f"Export database must not contain hosted control tables: {', '.join(forbidden)}"
                )
            validate_file_structure(conn)
            validate_file_data(conn, policy_registry)
            if "workspace_member_profiles" in present_tables:
                validate_workspace_member_profiles_data(conn)
    except PortableExportError:
        raise
    except Exception as error:
        raise PortableExportError(
            f"Rewritten export database failed validation: {error}"
        ) from error
    finally:
        engine.dispose()


def _stream_file_into_zip(
    package: zipfile.ZipFile, source_path: Path, archive_path: str
) -> dict[str, Any]:
    hasher = hashlib.sha256()
    byte_size = 0
    info = zipfile.ZipInfo(archive_path)
    info.compress_type = zipfile.ZIP_DEFLATED
    with source_path.open("rb") as src, package.open(info, "w") as dst:
        while chunk := src.read(CHUNK_SIZE):
            dst.write(chunk)
            hasher.update(chunk)
            byte_size += len(chunk)
    return {"path": archive_path, "sha256": hasher.hexdigest(), "bytes": byte_size}


def _stream_blob_into_zip(
    package: zipfile.ZipFile,
    blob: _RetainedBlobRow,
    config: PortableExportConfig,
    workspace_paths: WorkspacePaths,
) -> dict[str, Any]:
    archive_path = f"workspace/files/managed/{blob.content_sha256}"
    info = zipfile.ZipInfo(archive_path)
    info.compress_type = zipfile.ZIP_DEFLATED
    hasher = hashlib.sha256()
    written = 0
    if blob.storage_provider == "r2":
        if config.blob_proxy is None or config.key_store is None or config.cse_context is None:
            raise PortableExportError(
                "R2 portable export requires blob proxy, key store, and context."
            )
        _, encrypted_stream = config.blob_proxy.get_blob_stream(blob.content_sha256)
        with package.open(info, "w") as dst:
            for plaintext_chunk in decrypt_and_verify_full(
                encrypted_stream,
                context=config.cse_context,
                kek_resolver=config.key_store.unwrap_key,
                expected_sha256_hex=blob.content_sha256,
                expected_plaintext_bytes=blob.size_bytes,
            ):
                dst.write(plaintext_chunk)
                hasher.update(plaintext_chunk)
                written += len(plaintext_chunk)
    else:
        local_path = workspace_paths.files / "managed" / blob.content_sha256
        if local_path.is_symlink() or not local_path.is_file():
            raise PortableExportError(f"Local retained blob missing: {blob.content_sha256}")
        with local_path.open("rb") as src, package.open(info, "w") as dst:
            while chunk := src.read(CHUNK_SIZE):
                dst.write(chunk)
                hasher.update(chunk)
                written += len(chunk)
    if written != blob.size_bytes or hasher.hexdigest() != blob.content_sha256:
        raise PortableExportError(f"Exported blob integrity mismatch: {blob.content_sha256}")
    return {"path": archive_path, "sha256": blob.content_sha256, "bytes": written}


def _authenticate_gcm_stream(
    archive_path: Path,
    passphrase: str,
) -> tuple[dict[str, Any], bytes, bytes, int, int]:
    """Authenticate the entire EPMB archive in O(1) RAM and 0 disk bytes."""
    passphrase_bytes = require_passphrase(passphrase)
    header, offset, length, tag = _read_archive_layout(archive_path)
    key = _derive_key(passphrase_bytes, header)
    nonce = _decode_nonce(header)
    decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
    decryptor.authenticate_additional_data(_serialize_header(header))
    try:
        with archive_path.open("rb") as src:
            src.seek(offset)
            remaining = length
            while remaining:
                chunk = src.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise ArchiveError("Archive ended before encrypted payload completed.")
                decryptor.update(chunk)
                remaining -= len(chunk)
            decryptor.finalize()
    except InvalidTag as error:
        raise ArchiveError("Archive GCM authentication failed.") from error
    return header, key, nonce, offset, length


def _stream_validate_export_archive(
    spool_archive_path: Path,
    passphrase: str,
    validation_dir: Path,
    policy_registry: Mapping[str, object],
) -> ArchiveContents:
    """Validate encrypted archive with zero plaintext ZIP on disk and O(1) scratch inodes."""
    header, key, nonce, offset, length = _authenticate_gcm_stream(spool_archive_path, passphrase)
    val_db = validation_dir / "validate-db.sqlite"
    try:
        with _AuthenticatedCtrReader(
            spool_archive_path,
            key=key,
            nonce=nonce,
            ciphertext_offset=offset,
            ciphertext_length=length,
        ) as raw_reader:
            buffered = io.BufferedReader(raw_reader, buffer_size=CHUNK_SIZE)
            contents = inspect_payload_zip(buffered, header)
            buffered.seek(0)
            with zipfile.ZipFile(buffered) as package:
                for entry_name in package.namelist():
                    lowered = entry_name.lower()
                    if any(bad in lowered for bad in _FORBIDDEN_ARCHIVE_FILENAMES):
                        raise PortableExportError(
                            f"Export archive must not contain hosted store file: {entry_name}"
                        )
                with (
                    package.open("workspace/database/property-management.sqlite") as src,
                    val_db.open("wb") as dst,
                ):
                    while chunk := src.read(CHUNK_SIZE):
                        dst.write(chunk)
        os.chmod(val_db, 0o600)
        with closing(sqlite3.connect(val_db.as_uri() + "?mode=ro", uri=True)) as conn:
            check = conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise PortableExportError("Validated export SQLite failed integrity_check.")
        _validate_detached_file_schema(val_db, policy_registry)
        return contents
    finally:
        val_db.unlink(missing_ok=True)


def _publish_archive(spool_archive_path: Path, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        raise PortableExportError("Refusing to overwrite an existing export archive.")
    try:
        os.link(spool_archive_path, output_path)
        spool_archive_path.unlink(missing_ok=True)
    except OSError:
        hidden = output_path.parent / f".{output_path.name}.{uuid4().hex}.tmp"
        try:
            shutil.copy2(spool_archive_path, hidden)
            os.chmod(hidden, 0o600)
            os.link(hidden, output_path)
            hidden.unlink(missing_ok=True)
            spool_archive_path.unlink(missing_ok=True)
        except Exception:
            hidden.unlink(missing_ok=True)
            raise


class StreamedPortableExporter:
    """Executes Decision 4.4 streamed detached portable exports with zero R2/KMS restore deps."""

    def __init__(self, config: PortableExportConfig) -> None:
        self.config = config
        self.paths = WorkspacePaths(root=config.workspace_root)
        self.locks = WorkspaceLockCoordinator(self.paths)

    def export(
        self,
        passphrase: str,
        output_path: Path,
        *,
        on_blob_streamed: Callable[[str], None] | None = None,
        acquire_lock: bool = True,
    ) -> PortableExportResult:
        require_passphrase(passphrase)
        export_id = str(uuid4())
        policy_registry = (
            self.config.policy_registry
            if self.config.policy_registry is not None
            else build_file_link_policy_registry().as_mapping()
        )
        scratch_job_dir = self.config.scratch_dir / f"export-{export_id}"
        spool_archive_path = self.config.export_spool_dir / f"{export_id}.epm-export.tmp"
        validation_dir = self.config.export_spool_dir / f".validate-{export_id}"

        lock_ctx = self.locks.operation() if acquire_lock else nullcontext()
        with lock_ctx:
            try:
                validate_shared_export_spool(self.config.export_spool_dir)
                manifest_data = json.loads(self.paths.manifest.read_text(encoding="utf-8"))
                workspace_id = str(manifest_data["workspaceId"])
                db_size = self.paths.database.stat().st_size
                _check_scratch_headroom(self.config, db_size)

                detached_db = scratch_job_dir / "property-management.sqlite"
                _snapshot_sqlite(self.paths.database, detached_db)
                verified_at_iso = datetime.now(UTC).isoformat()
                rewritten_count, distinct_blobs = _rewrite_detached_db_to_local(
                    detached_db,
                    verified_at_iso=verified_at_iso,
                    policy_registry=policy_registry,
                )
                with _reserve_export_spool(
                    self.config,
                    export_id=export_id,
                    db_size_bytes=detached_db.stat().st_size,
                    distinct_blobs=distinct_blobs,
                ):
                    header = make_header(workspace_id=workspace_id, package_type="export")
                    self._stream_encrypted_archive(
                        _EncryptedExportStreamJob(
                            spool_archive_path=spool_archive_path,
                            header=header,
                            passphrase=passphrase,
                            detached_db=detached_db,
                            distinct_blobs=distinct_blobs,
                            workspace_id=workspace_id,
                            on_blob_streamed=on_blob_streamed,
                        )
                    )

                    validation_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                    contents = _stream_validate_export_archive(
                        spool_archive_path, passphrase, validation_dir, policy_registry
                    )
                    _publish_archive(spool_archive_path, output_path)
                    return PortableExportResult(
                        export_id=export_id,
                        archive_path=output_path,
                        archive_contents=contents,
                        rewritten_r2_records=rewritten_count,
                        exported_blobs=len(distinct_blobs),
                    )
            except PortableExportError:
                raise
            except Exception as error:
                raise PortableExportError(f"Portable export failed: {error}") from error
            finally:
                spool_archive_path.unlink(missing_ok=True)
                shutil.rmtree(validation_dir, ignore_errors=True)
                shutil.rmtree(scratch_job_dir, ignore_errors=True)

    def _stream_encrypted_archive(self, job: _EncryptedExportStreamJob) -> None:
        stream = _EncryptingArchiveStream(job.spool_archive_path, job.header, job.passphrase)
        try:
            entries: list[dict[str, Any]] = []
            with zipfile.ZipFile(
                stream, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
            ) as package:
                entries.append(
                    _stream_file_into_zip(package, self.paths.manifest, "workspace/workspace.json")
                )
                entries.append(
                    _stream_file_into_zip(
                        package, job.detached_db, "workspace/database/property-management.sqlite"
                    )
                )
                for blob in job.distinct_blobs:
                    entries.append(_stream_blob_into_zip(package, blob, self.config, self.paths))
                    if job.on_blob_streamed is not None:
                        job.on_blob_streamed(blob.content_sha256)
                entries.sort(key=lambda item: item["path"])
                package_manifest = {
                    "applicationVersion": APPLICATION_VERSION,
                    "credentialsExcluded": True,
                    "createdAt": datetime.now(UTC).isoformat(),
                    "databaseSchemaRevision": current_revision(),
                    "files": entries,
                    "liveJournalFilesExcluded": True,
                    "packageFormatVersion": ARCHIVE_FORMAT_VERSION,
                    "packageType": "export",
                    "sourceWorkspaceId": job.workspace_id,
                    "workspaceFormatVersion": WORKSPACE_FORMAT_VERSION,
                }
                manifest_bytes = (
                    json.dumps(package_manifest, indent=2, sort_keys=True) + "\n"
                ).encode("utf-8")
                package.writestr("backup-manifest.json", manifest_bytes)
            stream.finalize_and_close()
        except Exception:
            stream.abort_and_close()
            raise
