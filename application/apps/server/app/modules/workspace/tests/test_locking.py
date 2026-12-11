from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.platform.locking import WorkspaceOperationInProgressError, WorkspaceOperationLock


class WorkspaceOperationLockTests(unittest.TestCase):
    def test_failed_acquisition_does_not_release_an_unowned_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            lock = WorkspaceOperationLock(Path(temporary_directory) / "workspace.lock")
            lock._handle = lock.lock_path.open("a+", encoding="utf-8")
            self.addCleanup(lock._handle.close)

            with patch.object(lock, "_release_file_lock") as release:
                lock._close()

            release.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "POSIX workspace lock")
    def test_lock_is_private_and_requires_regular_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            lock = root / "workspace.lock"
            with WorkspaceOperationLock(lock):
                self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)
            lock.unlink()
            lock.mkdir()
            with self.assertRaises(WorkspaceOperationInProgressError), WorkspaceOperationLock(lock):
                self.fail("A directory is not a lock file")
