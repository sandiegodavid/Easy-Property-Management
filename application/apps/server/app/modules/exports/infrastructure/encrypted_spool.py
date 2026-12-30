"""Private encrypted staging and sealed ZIP artifact spool for DATA-004."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import threading
from uuid import uuid4
import zipfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.modules.exports.application.spool_ports import (
    MAX_ZIP_PACKAGE_BYTES,
    SealedSpoolArtifact,
    ZipEntryExpectation,
)
from app.modules.exports.application.worker_ports import ExportExecutionError
from app.modules.exports.domain.csv_serializer import UTF8_BOM

_MAGIC = b"EPMEXP01"
_HEADER_FMT = ">8s8sIQ"
_HEADER_SIZE = struct.calcsize(_HEADER_FMT)
_GCM_TAG_SIZE = 16
_DEFAULT_CHUNK_SIZE = 65_536
_MIN_CHUNK_SIZE = 4_096
_MAX_CHUNK_SIZE = 1_048_576
_OPAQUE_HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{7,63}$")
_FIXED_ZIP_DATE = (2026, 1, 1, 0, 0, 0)


def _derive_subkey(master_key: bytes, info: bytes) -> bytes:
    """HKDF-SHA256 single-block 32-byte key derivation using stdlib HMAC."""
    prk = hmac.new(b"epm-export-spool-v1", master_key, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


def _validate_spool_root(root: Path) -> None:
    if not root.is_absolute() or root.resolve() != root:
        raise ExportExecutionError("invalid_spool_dir", "Spool directory must be canonical.")
    if not root.exists() or root.is_symlink() or not root.is_dir():
        raise ExportExecutionError("spool_unavailable", "Export spool directory is missing.")
    if stat.S_IMODE(root.stat().st_mode) & 0o007:
        raise ExportExecutionError(
            "unsafe_spool_permissions", "Export spool directory must not be world-accessible."
        )


def _validate_opaque_handle(handle: str, *, prefix: str) -> str:
    if not handle.startswith(prefix) or not _OPAQUE_HANDLE_RE.match(handle):
        raise ExportExecutionError("invalid_spool_handle", "Invalid opaque spool handle.")
    return handle


def _chunk_aad(handle_bytes: bytes, chunk_index: int, *, is_final: bool, total_size: int) -> bytes:
    return (
        _MAGIC
        + handle_bytes
        + struct.pack(">IBQ", chunk_index, 1 if is_final else 0, total_size if is_final else 0)
    )


class _EncryptedChunkedWriter(io.RawIOBase):
    """Streaming fixed-stride AES-256-GCM writer writing zero plaintext bytes to disk."""

    def __init__(
        self,
        path: Path,
        key: bytes,
        handle_id: str,
        *,
        chunk_size: int = _DEFAULT_CHUNK_SIZE,
        max_plaintext_bytes: int | None = None,
    ) -> None:
        self._path = path
        self._aead = AESGCM(key)
        self._handle_bytes = handle_id.encode("utf-8")
        self._chunk_size = chunk_size
        self._max_plaintext_bytes = max_plaintext_bytes
        self._nonce_prefix = os.urandom(8)
        self._hasher = hashlib.sha256()
        self._buf = bytearray()
        self._chunk_index = 0
        self._plaintext_bytes = 0
        self._encrypted_bytes = _HEADER_SIZE
        self._finalized = False
        self._fd = -1
        self._fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.write(self._fd, struct.pack(_HEADER_FMT, _MAGIC, self._nonce_prefix, chunk_size, 0))
        except Exception:
            self._close_fd()
            super().close()
            raise

    def _close_fd(self) -> None:
        fd = self._fd
        if fd >= 0:
            self._fd = -1
            os.close(fd)

    @property
    def plaintext_bytes(self) -> int:
        return self._plaintext_bytes

    @property
    def encrypted_bytes(self) -> int:
        return self._encrypted_bytes

    @property
    def sha256_hex(self) -> str:
        return self._hasher.hexdigest()

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def _emit_chunk(self, chunk: bytes, *, is_final: bool) -> None:
        nonce = self._nonce_prefix + struct.pack(">I", self._chunk_index)
        aad = _chunk_aad(
            self._handle_bytes,
            self._chunk_index,
            is_final=is_final,
            total_size=self._plaintext_bytes,
        )
        ct = self._aead.encrypt(nonce, chunk, aad)
        os.write(self._fd, ct)
        self._encrypted_bytes += len(ct)
        self._chunk_index += 1

    def write(self, data: bytes | bytearray | memoryview) -> int:
        if self._finalized:
            raise ExportExecutionError("spool_writer_closed", "Encrypted writer is closed.")
        raw = bytes(data)
        if not raw:
            return 0
        if (
            self._max_plaintext_bytes is not None
            and self._plaintext_bytes + len(raw) > self._max_plaintext_bytes
        ):
            raise ExportExecutionError(
                "zip_size_limit_exceeded",
                "Export ZIP exceeded maximum permitted archive byte size.",
            )
        self._plaintext_bytes += len(raw)
        self._hasher.update(raw)
        self._buf.extend(raw)
        # Keep the last full chunk buffered until more bytes arrive or close(), so is_final=1
        # always marks the exact trailing chunk.
        while len(self._buf) > self._chunk_size:
            chunk = bytes(self._buf[: self._chunk_size])
            del self._buf[: self._chunk_size]
            self._emit_chunk(chunk, is_final=False)
        return len(raw)

    def finalize(self) -> None:
        if self._finalized:
            return
        self._finalized = True
        try:
            self._emit_chunk(bytes(self._buf), is_final=True)
            self._buf.clear()
            os.lseek(self._fd, 0, os.SEEK_SET)
            header = struct.pack(
                _HEADER_FMT, _MAGIC, self._nonce_prefix, self._chunk_size, self._plaintext_bytes
            )
            os.write(self._fd, header)
            os.fsync(self._fd)
        finally:
            self._close_fd()

    def abort(self) -> None:
        self._finalized = True
        try:
            self._close_fd()
        except OSError:
            pass
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            pass
        if not self.closed:
            super().close()

    def close(self) -> None:
        if not self._finalized:
            self.finalize()
        self._close_fd()
        if not self.closed:
            super().close()


class _EncryptedSeekableReader(io.RawIOBase):
    """O(1)-memory seekable AES-256-GCM reader enabling zipfile verification off disk."""

    def __init__(self, path: Path, key: bytes, handle_id: str) -> None:
        self._aead = AESGCM(key)
        self._handle_bytes = handle_id.encode("utf-8")
        self._fd = -1
        self._fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            file_size = os.fstat(self._fd).st_size
            if file_size < _HEADER_SIZE + _GCM_TAG_SIZE:
                raise ExportExecutionError("corrupt_artifact", "Encrypted export file truncated.")
            header = os.pread(self._fd, _HEADER_SIZE, 0)
            magic, nonce_prefix, chunk_size, plaintext_size = struct.unpack(_HEADER_FMT, header)
            if magic != _MAGIC or not (_MIN_CHUNK_SIZE <= chunk_size <= _MAX_CHUNK_SIZE):
                raise ExportExecutionError("corrupt_artifact", "Invalid encrypted export header.")
            num_chunks = max(1, (plaintext_size + chunk_size - 1) // chunk_size)
            expected_size = _HEADER_SIZE + plaintext_size + num_chunks * _GCM_TAG_SIZE
            if file_size != expected_size:
                raise ExportExecutionError(
                    "corrupt_artifact", "Encrypted export file size mismatch."
                )
            self._nonce_prefix = nonce_prefix
            self._chunk_size = chunk_size
            self._plaintext_size = plaintext_size
            self._num_chunks = num_chunks
            self._pos = 0
            self._cached_index: int | None = None
            self._cached_chunk = b""
            # Authenticate final chunk upfront so header size tampering fails immediately on open.
            self._read_chunk(self._num_chunks - 1)
        except Exception:
            self._close_fd()
            super().close()
            raise

    def _close_fd(self) -> None:
        fd = self._fd
        if fd >= 0:
            self._fd = -1
            os.close(fd)

    @property
    def plaintext_size(self) -> int:
        return self._plaintext_size

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def _read_chunk(self, index: int) -> bytes:
        if self._cached_index == index:
            return self._cached_chunk
        is_final = index == self._num_chunks - 1
        if self._plaintext_size == 0:
            pt_len = 0
        elif is_final:
            pt_len = self._plaintext_size - index * self._chunk_size
        else:
            pt_len = self._chunk_size
        ct_len = pt_len + _GCM_TAG_SIZE
        offset = _HEADER_SIZE + index * (self._chunk_size + _GCM_TAG_SIZE)
        ct = os.pread(self._fd, ct_len, offset)
        nonce = self._nonce_prefix + struct.pack(">I", index)
        aad = _chunk_aad(
            self._handle_bytes, index, is_final=is_final, total_size=self._plaintext_size
        )
        try:
            pt = self._aead.decrypt(nonce, ct, aad)
        except InvalidTag as exc:
            raise ExportExecutionError(
                "artifact_integrity_failed", "Encrypted export authentication check failed."
            ) from exc
        self._cached_index = index
        self._cached_chunk = pt
        return pt

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            target = offset
        elif whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = self._plaintext_size + offset
        else:
            raise ValueError("Invalid seek whence.")
        if target < 0:
            raise ValueError("Negative seek position.")
        self._pos = min(target, self._plaintext_size)
        return self._pos

    def tell(self) -> int:
        return self._pos

    def readinto(self, b: bytearray | memoryview) -> int:
        if self._pos >= self._plaintext_size:
            return 0
        chunk_idx = self._pos // self._chunk_size
        in_chunk_offset = self._pos % self._chunk_size
        chunk = self._read_chunk(chunk_idx)
        available = chunk[in_chunk_offset:]
        count = min(len(b), len(available))
        b[:count] = available[:count]
        self._pos += count
        return count

    def close(self) -> None:
        try:
            self._close_fd()
        finally:
            if not self.closed:
                super().close()


class _CsvHeaderRowCounter:
    """O(1)-memory streaming RFC 4180 verifier with zero per-field size cap."""

    def __init__(self, expected_header: tuple[str, ...]) -> None:
        self._expected_header = list(expected_header)
        self._header_verified = False
        self._header_buf: list[str] = []
        self._cur_header: list[str] = []
        self._in_quotes = False
        self._pending_quote = False
        self._saw_cr = False
        self._has_record_chars = False
        self.data_rows = 0

    def _finish_record(self) -> None:
        if not self._header_verified:
            self._cur_header.append("".join(self._header_buf))
            self._header_buf.clear()
            if self._cur_header != self._expected_header:
                raise ExportExecutionError(
                    "zip_csv_header_invalid",
                    "Sealed CSV header does not match frozen v1.0 contract.",
                )
            self._header_verified = True
        else:
            self.data_rows += 1
        self._has_record_chars = False

    def _feed_unquoted(self, ch: str) -> None:
        if self._saw_cr:
            if ch != "\n":
                raise ExportExecutionError(
                    "zip_csv_header_invalid", "CSV contains bare CR outside quoted field."
                )
            self._saw_cr = False
            self._finish_record()
            return
        if ch == '"':
            self._in_quotes = True
            self._has_record_chars = True
        elif ch == ",":
            self._has_record_chars = True
            if not self._header_verified:
                self._cur_header.append("".join(self._header_buf))
                self._header_buf.clear()
        elif ch == "\r":
            self._saw_cr = True
        elif ch == "\n":
            raise ExportExecutionError(
                "zip_csv_header_invalid", "CSV contains bare LF outside quoted field."
            )
        else:
            self._has_record_chars = True
            if not self._header_verified:
                self._header_buf.append(ch)

    def feed_char(self, ch: str) -> None:
        if self._pending_quote:
            if ch == '"':
                if not self._header_verified:
                    self._header_buf.append('"')
                self._pending_quote = False
                return
            self._in_quotes = False
            self._pending_quote = False
        if self._in_quotes:
            if ch == '"':
                self._pending_quote = True
            elif not self._header_verified:
                self._header_buf.append(ch)
            return
        self._feed_unquoted(ch)

    def finalize(self) -> int:
        if self._pending_quote:
            self._in_quotes = False
        if self._in_quotes or self._saw_cr or self._has_record_chars or not self._header_verified:
            raise ExportExecutionError(
                "zip_csv_header_invalid",
                "Sealed CSV is missing header, closing quote, or CRLF.",
            )
        return self.data_rows


def _consume_csv_header_and_count_rows(
    text_stream: io.TextIOBase,
    expected_header: tuple[str, ...],
) -> int:
    counter = _CsvHeaderRowCounter(expected_header)
    while True:
        chunk = text_stream.read(_DEFAULT_CHUNK_SIZE)
        if not chunk:
            break
        for ch in chunk:
            counter.feed_char(ch)
    return counter.finalize()


def _verify_sealed_zip(
    reader: _EncryptedSeekableReader,
    expectations: Sequence[ZipEntryExpectation],
) -> None:
    expected_paths = [exp.archive_path for exp in expectations]
    try:
        with zipfile.ZipFile(io.BufferedReader(reader), "r") as zf:
            actual_paths = zf.namelist()
            if actual_paths != expected_paths:
                raise ExportExecutionError(
                    "zip_inventory_mismatch",
                    "Sealed ZIP inventory does not match expected dataset files.",
                )
            if zf.testzip() is not None:
                raise ExportExecutionError(
                    "zip_integrity_failed", "Sealed ZIP failed CRC integrity verification."
                )
            for exp in expectations:
                if exp.expected_csv_header is None:
                    continue
                with zf.open(exp.archive_path, "r") as member:
                    bom = member.read(len(UTF8_BOM))
                    if bom != UTF8_BOM:
                        raise ExportExecutionError(
                            "zip_csv_header_invalid",
                            "Sealed CSV file is missing UTF-8 BOM.",
                        )
                    text_stream = io.TextIOWrapper(member, encoding="utf-8", newline="")
                    actual_rows = _consume_csv_header_and_count_rows(
                        text_stream, exp.expected_csv_header
                    )
                    if exp.expected_data_rows is not None and actual_rows != exp.expected_data_rows:
                        raise ExportExecutionError(
                            "zip_csv_row_count_mismatch",
                            "Sealed CSV row count disagrees with staged count.",
                        )
    except (zipfile.BadZipFile, UnicodeDecodeError) as exc:
        raise ExportExecutionError("zip_integrity_failed", "Sealed ZIP is unreadable.") from exc


@dataclass
class _StagingSession:
    token: str
    operation_id: str
    key: bytes
    directory: Path
    dataset_handles: dict[str, str]


@dataclass(frozen=True)
class EncryptedSpoolConfig:
    spool_dir: Path
    workspace_id: str
    master_key: bytes
    chunk_size: int = _DEFAULT_CHUNK_SIZE


class EncryptedExportSpool:
    """Private AES-256-GCM export staging and sealed ZIP store using opaque filenames."""

    def __init__(self, config: EncryptedSpoolConfig) -> None:
        if len(config.master_key) < 32:
            raise ValueError("master_key must be at least 32 bytes.")
        _validate_spool_root(config.spool_dir)
        self._root = config.spool_dir
        self._workspace_id = config.workspace_id
        self._master_key = config.master_key
        self._chunk_size = config.chunk_size
        self._staging_dir = self._root / "staging"
        self._artifacts_dir = self._root / "artifacts"
        for sub in (self._staging_dir, self._artifacts_dir):
            sub.mkdir(mode=0o700, exist_ok=True)
            os.chmod(sub, 0o700)
        self._lock = threading.Lock()
        self._sessions: dict[str, _StagingSession] = {}

    def _artifact_key(self, operation_id: str, artifact_handle: str) -> bytes:
        info = f"artifact|{self._workspace_id}|{operation_id}|{artifact_handle}".encode()
        return _derive_subkey(self._master_key, info)

    def _summary_key(self, operation_id: str, artifact_handle: str) -> bytes:
        info = f"summary|{self._workspace_id}|{operation_id}|{artifact_handle}".encode()
        return _derive_subkey(self._master_key, info)

    def create_staging(self, operation_id: str) -> str:
        token = f"stg-{uuid4().hex}"
        session_dir = self._staging_dir / token
        session_dir.mkdir(mode=0o700)
        os.chmod(session_dir, 0o700)
        session = _StagingSession(
            token=token,
            operation_id=operation_id,
            key=os.urandom(32),
            directory=session_dir,
            dataset_handles={},
        )
        with self._lock:
            self._sessions[token] = session
        return token

    def _get_session(self, staging_token: str) -> _StagingSession:
        _validate_opaque_handle(staging_token, prefix="stg-")
        with self._lock:
            session = self._sessions.get(staging_token)
        if session is None:
            raise ExportExecutionError(
                "staging_session_missing", "Encrypted staging session is unavailable."
            )
        return session

    def open_staging_writer(self, staging_token: str, dataset_key: str) -> _EncryptedChunkedWriter:
        session = self._get_session(staging_token)
        file_handle = f"ds-{uuid4().hex}"
        session.dataset_handles[dataset_key] = file_handle
        path = session.directory / f"{file_handle}.enc"
        return _EncryptedChunkedWriter(path, session.key, file_handle, chunk_size=self._chunk_size)

    def discard_staged_dataset(self, staging_token: str, dataset_key: str) -> None:
        session = self._get_session(staging_token)
        file_handle = session.dataset_handles.pop(dataset_key, None)
        if file_handle is None:
            return
        path = session.directory / f"{file_handle}.enc"
        path.unlink(missing_ok=True)

    def iter_staged_dataset(self, staging_token: str, dataset_key: str) -> Iterator[bytes]:
        session = self._get_session(staging_token)
        file_handle = session.dataset_handles.get(dataset_key)
        if file_handle is None:
            raise ExportExecutionError("staged_dataset_missing", "Staged dataset file not found.")
        path = session.directory / f"{file_handle}.enc"
        with _EncryptedSeekableReader(path, session.key, file_handle) as reader:
            while True:
                chunk = reader.read(self._chunk_size)
                if not chunk:
                    break
                yield chunk

    def seal_and_verify_zip(
        self,
        operation_id: str,
        entries: Sequence[tuple[str, Iterable[bytes]]],
        *,
        expectations: Sequence[ZipEntryExpectation],
        max_zip_bytes: int = MAX_ZIP_PACKAGE_BYTES,
        check_guard: Callable[[], None] | None = None,
    ) -> SealedSpoolArtifact:
        artifact_handle = f"art-{uuid4().hex}"
        key = self._artifact_key(operation_id, artifact_handle)
        tmp_path = self._artifacts_dir / f".tmp-{artifact_handle}.enc"
        final_path = self._artifacts_dir / f"{artifact_handle}.enc"
        writer = _EncryptedChunkedWriter(
            tmp_path,
            key,
            artifact_handle,
            chunk_size=self._chunk_size,
            max_plaintext_bytes=max_zip_bytes,
        )
        try:
            with zipfile.ZipFile(writer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                for archive_path, chunks in entries:
                    if check_guard is not None:
                        check_guard()
                    if archive_path.startswith("/") or ".." in archive_path.split("/"):
                        raise ExportExecutionError(
                            "invalid_archive_path", "Unsafe relative archive entry path."
                        )
                    info = zipfile.ZipInfo(filename=archive_path, date_time=_FIXED_ZIP_DATE)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with zf.open(info, mode="w") as member:
                        for chunk in chunks:
                            if check_guard is not None:
                                check_guard()
                            member.write(chunk)
            writer.finalize()
            if check_guard is not None:
                check_guard()
            with _EncryptedSeekableReader(tmp_path, key, artifact_handle) as verify_reader:
                _verify_sealed_zip(verify_reader, expectations)
            os.replace(tmp_path, final_path)
            return SealedSpoolArtifact(
                artifact_handle=artifact_handle,
                artifact_sha256=writer.sha256_hex,
                package_bytes=writer.plaintext_bytes,
                encrypted_bytes=writer.encrypted_bytes,
            )
        except Exception:
            writer.abort()
            final_path.unlink(missing_ok=True)
            raise

    def encrypt_summary(
        self,
        operation_id: str,
        artifact_handle: str,
        summary_payload: Mapping[str, object],
    ) -> tuple[bytes, bytes]:
        _validate_opaque_handle(artifact_handle, prefix="art-")
        key = self._summary_key(operation_id, artifact_handle)
        nonce = os.urandom(12)
        aad = f"{self._workspace_id}|{operation_id}|{artifact_handle}".encode()
        raw = json.dumps(summary_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return AESGCM(key).encrypt(nonce, raw, aad), nonce

    def decrypt_summary(
        self,
        operation_id: str,
        artifact_handle: str,
        ciphertext: bytes,
        nonce: bytes,
    ) -> Mapping[str, object]:
        _validate_opaque_handle(artifact_handle, prefix="art-")
        key = self._summary_key(operation_id, artifact_handle)
        aad = f"{self._workspace_id}|{operation_id}|{artifact_handle}".encode()
        try:
            raw = AESGCM(key).decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise ExportExecutionError(
                "summary_integrity_failed", "Encrypted export summary failed authentication."
            ) from exc
        return json.loads(raw.decode("utf-8"))

    def artifact_exists(self, artifact_handle: str) -> bool:
        try:
            _validate_opaque_handle(artifact_handle, prefix="art-")
        except ExportExecutionError:
            return False
        path = self._artifacts_dir / f"{artifact_handle}.enc"
        return path.exists() and not path.is_symlink() and path.is_file()

    def verify_artifact_readable(self, operation_id: str, artifact_handle: str) -> int:
        """O(1) pre-stream verification of magic header, exact file size and final GCM tag."""
        _validate_opaque_handle(artifact_handle, prefix="art-")
        path = self._artifacts_dir / f"{artifact_handle}.enc"
        if not path.exists() or path.is_symlink():
            raise ExportExecutionError("artifact_missing", "Export artifact file is missing.")
        key = self._artifact_key(operation_id, artifact_handle)
        with _EncryptedSeekableReader(path, key, artifact_handle) as reader:
            return reader.plaintext_size

    def iter_artifact_chunks(
        self,
        operation_id: str,
        artifact_handle: str,
        *,
        expected_sha256: str | None = None,
    ) -> Iterator[bytes]:
        _validate_opaque_handle(artifact_handle, prefix="art-")
        path = self._artifacts_dir / f"{artifact_handle}.enc"
        if not path.exists() or path.is_symlink():
            raise ExportExecutionError("artifact_missing", "Export artifact file is missing.")
        key = self._artifact_key(operation_id, artifact_handle)
        hasher = hashlib.sha256()
        with _EncryptedSeekableReader(path, key, artifact_handle) as reader:
            while True:
                chunk = reader.read(self._chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
                yield chunk
        if expected_sha256 is not None and hasher.hexdigest() != expected_sha256:
            raise ExportExecutionError(
                "artifact_integrity_failed", "Export artifact digest mismatch."
            )

    def cleanup_staging(self, staging_token: str | None) -> bool:
        if staging_token is None:
            return True
        try:
            _validate_opaque_handle(staging_token, prefix="stg-")
        except ExportExecutionError:
            return False
        with self._lock:
            self._sessions.pop(staging_token, None)
        path = self._staging_dir / staging_token
        try:
            if path.exists():
                shutil.rmtree(path)
            return not path.exists()
        except OSError:
            return False

    def cleanup_artifact(self, artifact_handle: str | None) -> bool:
        if artifact_handle is None:
            return True
        try:
            _validate_opaque_handle(artifact_handle, prefix="art-")
        except ExportExecutionError:
            return False
        path = self._artifacts_dir / f"{artifact_handle}.enc"
        try:
            path.unlink(missing_ok=True)
            return not path.exists()
        except OSError:
            return False

    def list_artifact_handles(self) -> tuple[str, ...]:
        handles: list[str] = []
        for entry in sorted(self._artifacts_dir.iterdir()):
            if entry.name.startswith("art-") and entry.name.endswith(".enc") and entry.is_file():
                handles.append(entry.name[:-4])
        return tuple(handles)
