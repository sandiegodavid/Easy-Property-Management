from __future__ import annotations

import errno
import hashlib
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.modules.files.application.errors import (
    MAX_FILE_BYTES,
    FileError,
)
from app.modules.files.domain.models import StoredFile
from app.platform.locking import WorkspaceOperationInProgressError, WorkspaceOperationLock


@dataclass
class _Lease:
    store: "FilesystemContentStore"
    relative_path: str
    size_bytes: int
    content_sha256: str
    published: bool
    lock: WorkspaceOperationLock | None
    storage_provider: str = "local"
    storage_state: str = "available"
    provider_etag: str | None = None

    @property
    def publication_id(self) -> str:
        # Local managed objects are immutable and digest-addressed.
        return self.content_sha256

    @property
    def local_relative_path(self) -> str:
        return self.relative_path

    def commit(self) -> None:
        self._release()

    def rollback(self) -> None:
        try:
            if self.published:
                (self.store.files_root / self.relative_path).unlink(missing_ok=True)
        finally:
            self._release()

    def _release(self) -> None:
        if self.lock is not None:
            lock, self.lock = self.lock, None
            lock.__exit__(None, None, None)


class FilesystemContentStore:
    storage_provider = "local"

    def __init__(self, files_root: Path) -> None:
        self.files_root = files_root

    def _managed_directory(self, *, create: bool = False) -> Path:
        managed = self.files_root / "managed"
        for folder in (self.files_root, managed):
            if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                raise FileError("Managed file directory is unsafe.", "file_integrity_failed")
        if create:
            self.files_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            managed.mkdir(mode=0o700, exist_ok=True)
        return managed

    def store(self, source: Path) -> _Lease:
        managed = self._managed_directory(create=True)
        temporary = managed / f".{uuid4().hex}.uploading"
        digest = hashlib.sha256()
        size = 0
        try:
            with source.open("rb") as input_file, temporary.open("xb") as output:
                while chunk := input_file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_FILE_BYTES:
                        raise FileError(
                            "File exceeds the 50 MiB local upload limit.", "file_too_large"
                        )
                    digest.update(chunk)
                    output.write(chunk)
            content_hash = digest.hexdigest()
            relative = f"managed/{content_hash}"
            target = self.files_root / relative
            lock = self._acquire_digest_lock(content_hash)
            try:
                if target.exists():
                    if hash_regular_file(target) != (content_hash, size):
                        raise FileError("Stored file content failed its integrity check.")
                    temporary.unlink()
                    return _Lease(self, relative, size, content_hash, False, lock)
                temporary.chmod(0o600)
                temporary.replace(target)
                return _Lease(self, relative, size, content_hash, True, lock)
            except Exception:
                lock.__exit__(None, None, None)
                raise
        except FileError:
            raise
        except OSError as error:
            raise FileError(
                "Local file storage is unavailable.", "file_provider_unavailable"
            ) from error
        finally:
            temporary.unlink(missing_ok=True)

    def _acquire_digest_lock(self, digest: str) -> WorkspaceOperationLock:
        lock = WorkspaceOperationLock(
            self.files_root.parent / ".file-content-locks" / f"{digest}.lock"
        )
        deadline = time.monotonic() + 10
        while True:
            try:
                return lock.__enter__()
            except WorkspaceOperationInProgressError as error:
                if time.monotonic() >= deadline:
                    raise FileError(
                        "Another upload of the same content did not finish in time."
                    ) from error
                time.sleep(0.05)

    def path_for(self, item: StoredFile) -> Path:
        return self._verified(item)

    def download_snapshot(self, item):
        try:
            with tempfile.NamedTemporaryFile(delete=False) as output:
                try:
                    self._verified(item, output)
                    output.flush()
                    return Path(output.name)
                except BaseException:
                    Path(output.name).unlink(missing_ok=True)
                    raise
        except OSError as error:
            raise FileError("Local storage is unavailable.", "file_provider_unavailable") from error

    def _verified(self, item, output=None):
        if item.storage_provider != "local" or item.local_relative_path is None:
            raise FileError(
                "The file does not have a local content location.", "file_content_unavailable"
            )
        if item.local_relative_path != f"managed/{item.content_sha256}":
            raise FileError(
                "Stored file content has an invalid managed locator.", "file_integrity_failed"
            )
        path = self.files_root / item.local_relative_path
        try:
            self._managed_directory()
            digest, actual = hash_regular_file(path, output)
        except FileNotFoundError as error:
            raise FileError(
                "Stored file content is unavailable.", "file_content_unavailable"
            ) from error
        except OSError as error:
            raise FileError("Local storage is unavailable.", "file_provider_unavailable") from error
        if actual != item.size_bytes or digest != item.content_sha256:
            raise FileError(
                "Stored file content failed its integrity check.", "file_integrity_failed"
            )
        return path

    def reconcile(self, retained_locations: set[str]) -> dict[str, tuple[str, ...]]:
        """Read-only comparison of the managed directory and retained locators."""
        managed = self._managed_directory()
        found: set[str] = set()
        unverifiable: set[str] = set()
        try:
            for candidate in managed.iterdir() if managed.exists() else ():
                if candidate.is_symlink() or not candidate.is_file():
                    unverifiable.add(candidate.name)
                    continue
                # Only immutable digest object names participate in FILE-001.
                if len(candidate.name) == 64 and all(
                    char in "0123456789abcdef" for char in candidate.name
                ):
                    found.add(f"managed/{candidate.name}")
        except OSError as error:
            raise FileError(
                "Unable to reconcile local file storage.", "file_provider_unavailable"
            ) from error
        return {
            "referenced": tuple(sorted(found & retained_locations)),
            "orphaned": tuple(sorted(found - retained_locations)),
            "missing": tuple(sorted(retained_locations - found)),
            "unverifiable": tuple(sorted(unverifiable)),
        }


def hash_regular_file(path: Path, output=None) -> tuple[str, int]:
    """Read a managed object through one no-follow descriptor."""
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        raise
    except OSError as error:
        raise FileError(
            "Stored file content is unsafe or unavailable.",
            "file_integrity_failed"
            if error.errno in {errno.ELOOP, errno.EISDIR, errno.ENXIO}
            else "file_provider_unavailable",
        ) from error
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise FileError("Stored file content is not a regular file.", "file_integrity_failed")
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(descriptor, "rb", closefd=False) as source:
            while chunk := source.read(1024 * 1024):
                size += len(chunk)
                digest.update(chunk)
                if output is not None:
                    output.write(chunk)
        return digest.hexdigest(), size
    except OSError as error:
        raise FileError("Local storage is unavailable.", "file_provider_unavailable") from error
    finally:
        os.close(descriptor)
