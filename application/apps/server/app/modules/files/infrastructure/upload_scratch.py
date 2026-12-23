"""Single-copy upload scratch streaming & 512 MiB upload reservation pool (STORAGE-001.2).

Implements Decision 6.2 of STORAGE-001:
- Reserves bytes and concurrency inside a dedicated 512 MiB upload staging pool BEFORE
  accepting upload body bytes (max 4 concurrent uploads, max 2 concurrent >50 MB videos),
  leaving the separate 768 MiB recovery lane in `scratch` untouched.
- Streams upload bytes into a single temporary file in `scratch` while computing SHA-256
  and enforcing the hard byte ceiling in one pass (at most 1x payload on disk).
"""

from __future__ import annotations

import contextvars
import hashlib
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.modules.files.application.errors import FileError

UPLOAD_POOL_MAX_BYTES = 512 * 1024 * 1024  # 512 MiB
UPLOAD_MAX_CONCURRENT = 4
UPLOAD_MAX_CONCURRENT_LARGE_VIDEOS = 2
LARGE_VIDEO_THRESHOLD_BYTES = 50_000_000

_CURRENT_SCRATCH_RESERVATION: contextvars.ContextVar[tuple[int, ScratchReservation] | None] = (
    contextvars.ContextVar("epm_current_scratch_reservation", default=None)
)


class UploadScratchPoolExhausted(FileError):
    """Upload scratch pool capacity or concurrency cap reached (429 / 503 Retry-After)."""

    def __init__(self, message: str, *, retry_after_seconds: int = 10) -> None:
        super().__init__(message, "file_rate_limited")
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class ScratchReservation:
    """Active upload scratch pool reservation."""

    reserved_bytes: int
    is_large_video: bool


class UploadScratchPool:
    """Thread-safe admission controller for the 512 MiB upload staging pool in `scratch`."""

    def __init__(
        self,
        *,
        max_bytes: int = UPLOAD_POOL_MAX_BYTES,
        max_concurrent: int = UPLOAD_MAX_CONCURRENT,
        max_large_videos: int = UPLOAD_MAX_CONCURRENT_LARGE_VIDEOS,
        large_video_threshold_bytes: int = LARGE_VIDEO_THRESHOLD_BYTES,
        scratch_free_reader: Callable[[], int] | None = None,
    ) -> None:
        self.max_bytes = max_bytes
        self.max_concurrent = max_concurrent
        self.max_large_videos = max_large_videos
        self.large_video_threshold_bytes = large_video_threshold_bytes
        self._scratch_free_reader = scratch_free_reader
        self._lock = threading.Lock()
        self._used_bytes = 0
        self._recovery_reserved_bytes = 0
        self._active = 0
        self._active_large = 0

    def acquire(self, declared_bytes: int) -> ScratchReservation:
        size = max(0, int(declared_bytes))
        is_large = size > self.large_video_threshold_bytes
        with self._lock:
            if self._active >= self.max_concurrent:
                raise UploadScratchPoolExhausted(
                    "Too many concurrent uploads in progress; retry shortly.",
                    retry_after_seconds=5,
                )
            if is_large and self._active_large >= self.max_large_videos:
                raise UploadScratchPoolExhausted(
                    "Too many concurrent large video uploads in progress; retry shortly.",
                    retry_after_seconds=15,
                )
            if self._used_bytes + size > self.max_bytes:
                raise UploadScratchPoolExhausted(
                    "Upload staging pool is temporarily full; retry shortly.",
                    retry_after_seconds=10,
                )
            if self._scratch_free_reader is not None:
                raw_free = int(self._scratch_free_reader())
                if self._used_bytes + self._recovery_reserved_bytes + size > raw_free:
                    raise UploadScratchPoolExhausted(
                        "Scratch space is temporarily reserved by active operations; retry shortly.",
                        retry_after_seconds=10,
                    )
            self._used_bytes += size
            self._active += 1
            if is_large:
                self._active_large += 1
        return ScratchReservation(reserved_bytes=size, is_large_video=is_large)

    def release(self, reservation: ScratchReservation) -> None:
        with self._lock:
            self._used_bytes = max(0, self._used_bytes - reservation.reserved_bytes)
            self._active = max(0, self._active - 1)
            if reservation.is_large_video:
                self._active_large = max(0, self._active_large - 1)

    @contextmanager
    def reserve(self, declared_bytes: int) -> Iterator[ScratchReservation]:
        reservation = self.acquire(declared_bytes)
        token = _CURRENT_SCRATCH_RESERVATION.set((id(self), reservation))
        try:
            yield reservation
        finally:
            _CURRENT_SCRATCH_RESERVATION.reset(token)
            self.release(reservation)

    @contextmanager
    def reserve_if_needed(self, declared_bytes: int) -> Iterator[ScratchReservation]:
        """Reuse the active request-scoped reservation from middleware, or reserve once."""
        active = _CURRENT_SCRATCH_RESERVATION.get()
        if active is not None and active[0] == id(self):
            yield active[1]
            return
        with self.reserve(declared_bytes) as reservation:
            yield reservation

    def committed_upload_bytes(self) -> int:
        with self._lock:
            return self._used_bytes

    def available_recovery_bytes(self, raw_scratch_free_bytes: int | None = None) -> int:
        """Return scratch free bytes net of outstanding upload and recovery reservations."""
        with self._lock:
            raw_free = (
                int(self._scratch_free_reader())
                if raw_scratch_free_bytes is None and self._scratch_free_reader is not None
                else int(raw_scratch_free_bytes or 0)
            )
            return max(
                0,
                raw_free - self._used_bytes - self._recovery_reserved_bytes,
            )

    @contextmanager
    def reserve_recovery(
        self, required_bytes: int, *, raw_scratch_free_bytes: int | None = None
    ) -> Iterator[int]:
        needed = max(0, int(required_bytes))
        with self._lock:
            raw_free = (
                int(self._scratch_free_reader())
                if self._scratch_free_reader is not None
                else int(raw_scratch_free_bytes or 0)
            )
            available = raw_free - self._used_bytes - self._recovery_reserved_bytes
            if available < needed:
                raise ValueError(
                    f"Insufficient scratch recovery-lane headroom after reservations: "
                    f"need {needed} bytes, have {max(0, available)} bytes."
                )
            self._recovery_reserved_bytes += needed
        try:
            yield needed
        finally:
            with self._lock:
                self._recovery_reserved_bytes = max(0, self._recovery_reserved_bytes - needed)

    def recovery_reserved_bytes(self) -> int:
        with self._lock:
            return self._recovery_reserved_bytes

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "used_bytes": self._used_bytes,
                "active": self._active,
                "active_large": self._active_large,
            }


def stage_single_copy(
    source_stream,
    *,
    max_bytes: int,
    scratch_dir: Path | None = None,
    chunk_size: int = 256 * 1024,
) -> tuple[Path, str, int]:
    """Stream incoming bytes to one scratch file while hashing and enforcing max_bytes."""
    if scratch_dir is not None:
        scratch_dir.mkdir(parents=True, exist_ok=True)
    staged_path: Path | None = None
    digest = hashlib.sha256()
    size = 0
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, dir=str(scratch_dir) if scratch_dir else None, prefix="epm-up-"
        ) as staged:
            staged_path = Path(staged.name)
            while chunk := source_stream.read(chunk_size):
                size += len(chunk)
                if size > max_bytes:
                    raise FileError(
                        f"File exceeds the {max_bytes // 1_000_000} MB upload limit.",
                        "file_too_large",
                    )
                digest.update(chunk)
                staged.write(chunk)
        return staged_path, digest.hexdigest(), size
    except BaseException:
        if staged_path is not None:
            staged_path.unlink(missing_ok=True)
        raise


class _NonClosingBinaryView:
    """Seek-to-0 non-closing context manager view over an UploadFile spool."""

    def __init__(self, file_obj) -> None:
        self._file = file_obj

    def __enter__(self):
        self._file.seek(0)
        return self._file

    def __exit__(self, *_exc) -> None:
        return None


@dataclass(frozen=True)
class _StagedStat:
    st_size: int


class StagedUploadSource:
    """Zero-copy seekable source adapter over FastAPI's UploadFile spool.

    Avoids copying large multipart payloads into a second temporary file on disk:
    the single UploadFile spool is hashed and size-checked in place, then reused
    for verification and publication before being closed on exit.
    """

    def __init__(self, file_obj, *, size_bytes: int, content_sha256: str) -> None:
        self._file = file_obj
        self.size_bytes = size_bytes
        self.content_sha256 = content_sha256

    @classmethod
    def from_upload_file(cls, upload_file, *, max_bytes: int) -> StagedUploadSource:
        file_obj = upload_file.file
        file_obj.seek(0)
        digest = hashlib.sha256()
        size = 0
        while chunk := file_obj.read(256 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise FileError(
                    f"File exceeds the {max_bytes // 1_000_000} MB upload limit.",
                    "file_too_large",
                )
            digest.update(chunk)
        file_obj.seek(0)
        return cls(file_obj, size_bytes=size, content_sha256=digest.hexdigest())

    def open(self, mode: str = "rb") -> _NonClosingBinaryView:
        if mode != "rb":
            raise ValueError("StagedUploadSource only supports binary read mode.")
        return _NonClosingBinaryView(self._file)

    def stat(self) -> _StagedStat:
        return _StagedStat(st_size=self.size_bytes)

    def close(self) -> None:
        try:
            self._file.close()
        except OSError:
            pass


def stage_upload_file_single_copy(
    upload_file,
    *,
    max_bytes: int,
    scratch_dir: Path | None = None,
) -> tuple[StagedUploadSource, str, int]:
    """Validate and expose FastAPI's UploadFile spool in place with zero second disk copy."""
    del scratch_dir
    staged = StagedUploadSource.from_upload_file(upload_file, max_bytes=max_bytes)
    return staged, staged.content_sha256, staged.size_bytes
