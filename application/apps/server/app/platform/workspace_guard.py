"""Shared crash-released cross-process workspace guard for policy and capacity writers.

Lock order (shared with SUB-003):
1. Maintenance coordination
2. Shared workspace guard (this module)
3. Owning SQLite write transaction

Never falls back to a no-op lock when OS-level file locking is unavailable.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import threading
import time
from typing import Protocol

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None  # type: ignore[assignment]

PRIVATE_LOCK_MODE = 0o600
_POLL_INTERVAL_SECONDS = 0.01


class WorkspaceGuardUnavailableError(RuntimeError):
    """Raised when crash-released cross-process guard support is unavailable or unsafe."""

    code = "workspace_guard_unavailable"


class WorkspaceGuardContentionError(RuntimeError):
    """Raised when a non-blocking or timed guard acquisition cannot proceed immediately."""

    code = "workspace_guard_busy"


class WorkspaceGuard(Protocol):
    """Cross-process mutual exclusion guard shared by policy changes and SUB-003 writers."""

    @contextmanager
    def acquire(
        self, *, blocking: bool = True, timeout_seconds: float | None = None
    ) -> Iterator[None]: ...


def _ensure_lock_support() -> None:
    if os.name != "posix" or fcntl is None:
        raise WorkspaceGuardUnavailableError(
            "Crash-released cross-process workspace guard is unavailable on this platform."
        )


def _open_verified_lock_fd(lock_path: Path) -> int:
    if not lock_path.is_absolute():
        raise WorkspaceGuardUnavailableError("Workspace guard path must be absolute.")
    parent = lock_path.parent
    if not parent.exists() or parent.is_symlink() or parent.resolve() != parent:
        raise WorkspaceGuardUnavailableError("Workspace guard parent directory is unavailable.")
    try:
        fd = os.open(
            lock_path,
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
            PRIVATE_LOCK_MODE,
        )
    except OSError as error:
        raise WorkspaceGuardUnavailableError(
            f"Unable to open workspace guard file: {error}"
        ) from error
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or (stat.S_IMODE(info.st_mode) & 0o077) != 0
        ):
            raise WorkspaceGuardUnavailableError(
                "Workspace guard file must be a private owner-only regular file."
            )
    except BaseException:
        os.close(fd)
        raise
    return fd


class FileWorkspaceGuard:
    """POSIX flock-backed, kernel crash-released workspace guard with recursion protection."""

    def __init__(self, lock_path: Path) -> None:
        _ensure_lock_support()
        self.lock_path = lock_path
        self._thread_state = threading.local()

    def _acquire_flock(self, fd: int, *, blocking: bool, timeout_seconds: float | None) -> None:
        if not blocking:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise WorkspaceGuardContentionError(
                    "Workspace guard is currently held by another operation."
                ) from error
            return

        if timeout_seconds is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return

        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError as error:
                if time.monotonic() >= deadline:
                    raise WorkspaceGuardContentionError(
                        "Timed out waiting for the workspace guard."
                    ) from error
                time.sleep(_POLL_INTERVAL_SECONDS)

    @contextmanager
    def acquire(
        self, *, blocking: bool = True, timeout_seconds: float | None = None
    ) -> Iterator[None]:
        _ensure_lock_support()
        if getattr(self._thread_state, "held", False):
            raise RuntimeError("Recursive workspace guard acquisition is forbidden.")
        fd = _open_verified_lock_fd(self.lock_path)
        try:
            try:
                self._acquire_flock(fd, blocking=blocking, timeout_seconds=timeout_seconds)
            except OSError as error:
                raise WorkspaceGuardUnavailableError(
                    f"Workspace guard locking failed: {error}"
                ) from error
            self._thread_state.held = True
            try:
                yield
            finally:
                self._thread_state.held = False
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            os.close(fd)
