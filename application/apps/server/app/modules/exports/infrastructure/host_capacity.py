"""Host-coordinated crash-released generation slots and durable disk reservations."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import fcntl
import json
import os
from pathlib import Path
import stat

from app.modules.exports.application.worker_ports import (
    DEFAULT_HOST_MAX_CONCURRENT_GENERATIONS,
    DEFAULT_HOST_SPOOL_BUDGET_BYTES,
    DEFAULT_MIN_FREE_DISK_BYTES,
    ActiveSlotLease,
    ExportCapacityExhaustedError,
    ExportPrePinTransientError,
)

_CAPACITY_LOCK_FILE = ".spool-capacity.lock"
_SLOT_LOCK_PREFIX = ".slot-"
_SLOT_LOCK_SUFFIX = ".lock"
_RES_PREFIX = ".res-"
_RES_SUFFIX = ".json"


@dataclass(frozen=True)
class HostCapacityConfig:
    """Bounded host spool and concurrency policy."""

    spool_dir: Path
    max_concurrent_generations: int = DEFAULT_HOST_MAX_CONCURRENT_GENERATIONS
    spool_budget_bytes: int = DEFAULT_HOST_SPOOL_BUDGET_BYTES
    min_free_disk_bytes: int = DEFAULT_MIN_FREE_DISK_BYTES
    free_disk_probe: Callable[[Path], int] | None = None


def _default_free_disk_bytes(path: Path) -> int:
    vfs = os.statvfs(path)
    return int(vfs.f_bavail * vfs.f_frsize)


def _validate_spool_dir(spool_dir: Path) -> None:
    if not spool_dir.is_absolute() or spool_dir.resolve() != spool_dir:
        raise ExportCapacityExhaustedError(
            "invalid_spool_directory",
            "Export spool directory must be an absolute canonical path.",
        )
    if not spool_dir.exists() or spool_dir.is_symlink() or not spool_dir.is_dir():
        raise ExportCapacityExhaustedError(
            "spool_unavailable",
            "Export spool directory is missing or not a directory.",
        )
    mode = stat.S_IMODE(spool_dir.stat().st_mode)
    if mode & 0o007:
        raise ExportCapacityExhaustedError(
            "unsafe_spool_permissions",
            "Export spool directory must not be world-accessible.",
        )


def _read_reservation_file(path: Path) -> int:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        reserved = payload["bytes"]
    except Exception as exc:
        raise ExportCapacityExhaustedError(
            "corrupt_spool_reservation",
            "Host export reservation metadata is unreadable.",
        ) from exc
    if not isinstance(reserved, int) or isinstance(reserved, bool) or reserved <= 0:
        raise ExportCapacityExhaustedError(
            "corrupt_spool_reservation",
            "Host export reservation metadata has invalid byte count.",
        )
    return reserved


def _atomic_write_json(target: Path, payload: dict[str, object]) -> None:
    tmp_path = target.with_name(f".tmp-{target.name}-{os.getpid()}")
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        try:
            os.write(fd, raw)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class FileHostCapacityManager:
    """Crash-released flock concurrency slots + durable reconciled byte reservations."""

    def __init__(self, config: HostCapacityConfig) -> None:
        if config.max_concurrent_generations < 1:
            raise ValueError("max_concurrent_generations must be >= 1.")
        if config.spool_budget_bytes < 1:
            raise ValueError("spool_budget_bytes must be >= 1.")
        if config.min_free_disk_bytes < 0:
            raise ValueError("min_free_disk_bytes must be >= 0.")
        _validate_spool_dir(config.spool_dir)
        self._config = config
        self._probe = config.free_disk_probe or _default_free_disk_bytes

    @contextmanager
    def _capacity_mutex(self):
        lock_path = self._config.spool_dir / _CAPACITY_LOCK_FILE
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def _reservation_path(self, operation_id: str) -> Path:
        if "/" in operation_id or "\\" in operation_id or ".." in operation_id or not operation_id:
            raise ValueError("Invalid operation_id for spool reservation.")
        return self._config.spool_dir / f"{_RES_PREFIX}{operation_id}{_RES_SUFFIX}"

    def _scan_committed_unlocked(self, *, exclude_operation_id: str | None = None) -> int:
        total = 0
        exclude_name = (
            f"{_RES_PREFIX}{exclude_operation_id}{_RES_SUFFIX}" if exclude_operation_id else None
        )
        for entry in sorted(self._config.spool_dir.iterdir()):
            if not (entry.name.startswith(_RES_PREFIX) and entry.name.endswith(_RES_SUFFIX)):
                continue
            if entry.is_symlink() or not entry.is_file():
                raise ExportCapacityExhaustedError(
                    "corrupt_spool_reservation",
                    "Unexpected non-regular reservation entry in export spool.",
                )
            if entry.name == exclude_name:
                continue
            total += _read_reservation_file(entry)
        return total

    def committed_bytes(self) -> int:
        with self._capacity_mutex():
            return self._scan_committed_unlocked()

    def check_headroom(self) -> None:
        free_bytes = self._probe(self._config.spool_dir)
        if free_bytes < self._config.min_free_disk_bytes:
            raise ExportCapacityExhaustedError(
                "disk_headroom_exhausted",
                "Protected export spool disk headroom is exhausted.",
            )

    def acquire_generation_slot(self) -> ActiveSlotLease:
        """Acquire one non-blocking kernel-flock slot (crash-released by OS on process exit)."""
        for slot_idx in range(self._config.max_concurrent_generations):
            slot_path = self._config.spool_dir / f"{_SLOT_LOCK_PREFIX}{slot_idx}{_SLOT_LOCK_SUFFIX}"
            try:
                fd = os.open(slot_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            except OSError as exc:
                raise ExportPrePinTransientError(
                    "staging_open_failed",
                    "Could not open host export slot lock file.",
                ) from exc
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                os.close(fd)
                if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    continue
                raise ExportPrePinTransientError(
                    "staging_open_failed",
                    "Could not acquire host export slot lock.",
                ) from exc

            released = False

            def _release(locked_fd: int = fd) -> None:
                nonlocal released
                if not released:
                    released = True
                    try:
                        fcntl.flock(locked_fd, fcntl.LOCK_UN)
                    finally:
                        os.close(locked_fd)

            return ActiveSlotLease(slot_index=slot_idx, release=_release)

        raise ExportCapacityExhaustedError(
            "host_concurrency_limit_reached",
            "Host concurrent export generation slots are currently full.",
        )

    def reserve_bytes(self, operation_id: str, byte_count: int) -> None:
        """Persist a durable byte reservation checked against both spool budget and free disk."""
        if byte_count <= 0:
            raise ValueError("byte_count must be positive.")
        res_path = self._reservation_path(operation_id)
        with self._capacity_mutex():
            committed = self._scan_committed_unlocked(exclude_operation_id=operation_id)
            if committed + byte_count > self._config.spool_budget_bytes:
                raise ExportCapacityExhaustedError(
                    "spool_budget_exhausted",
                    "Host export spool budget is exhausted.",
                )
            free_bytes = self._probe(self._config.spool_dir)
            if free_bytes - byte_count < self._config.min_free_disk_bytes:
                raise ExportCapacityExhaustedError(
                    "disk_headroom_exhausted",
                    "Insufficient free disk headroom for export spool reservation.",
                )
            _atomic_write_json(res_path, {"operation_id": operation_id, "bytes": byte_count})

    def reduce_reservation(self, operation_id: str, actual_bytes: int) -> None:
        """Update reservation to exact retained artifact size after verified staging cleanup."""
        if actual_bytes <= 0:
            raise ValueError("actual_bytes must be positive; use release_reservation to free.")
        res_path = self._reservation_path(operation_id)
        with self._capacity_mutex():
            if not res_path.exists():
                return
            current = _read_reservation_file(res_path)
            if actual_bytes > current:
                other_committed = self._scan_committed_unlocked(exclude_operation_id=operation_id)
                if other_committed + actual_bytes > self._config.spool_budget_bytes:
                    raise ExportCapacityExhaustedError(
                        "spool_budget_exhausted",
                        "Retained export artifact exceeds host spool budget.",
                    )
            _atomic_write_json(res_path, {"operation_id": operation_id, "bytes": actual_bytes})

    def release_reservation(self, operation_id: str) -> None:
        """Remove durable reservation ONLY after verified physical cleanup."""
        res_path = self._reservation_path(operation_id)
        with self._capacity_mutex():
            if res_path.exists():
                res_path.unlink()

    def list_reservation_operation_ids(self) -> tuple[str, ...]:
        """List all operation IDs with durable reservations on disk for startup reconciliation."""
        with self._capacity_mutex():
            found: list[str] = []
            for entry in sorted(self._config.spool_dir.iterdir()):
                if entry.name.startswith(_RES_PREFIX) and entry.name.endswith(_RES_SUFFIX):
                    op_id = entry.name[len(_RES_PREFIX) : -len(_RES_SUFFIX)]
                    found.append(op_id)
            return tuple(found)
