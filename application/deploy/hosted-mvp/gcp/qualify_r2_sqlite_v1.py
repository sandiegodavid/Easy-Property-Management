"""Runnable r2-sqlite-v1 qualification harness (320 MiB DB + 512 MiB uploads + backup/restore).

Exercises the flat STORAGE-001 `r2-sqlite-v1` ceilings (`1,024 MiB / 2,048` workspace,
`64 MiB / 768` control, `1,280 MiB / 1,024` scratch) with `unmetered_fair_use` (`usable_bytes`
NULL), concurrent upload pool occupancy, backup snapshot, restore headroom preflight, incarnation
switch, and `prior-1` rollback (with `recovery_deferred = False`).
"""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Any

from app.modules.files.infrastructure.upload_scratch import UploadScratchPool
from app.modules.hosted_admin.infrastructure.capacity_store import (
    R2_SQLITE_V1_PROFILE_REF,
    R2_SQLITE_V1_PROFILE_REVISION,
    r2_sqlite_v1_tree_limits,
)
from app.modules.workspace.infrastructure.r2_recovery import (
    RestoreHeadroomRequest,
    preflight_restore_headroom,
)

MIB = 1024 * 1024
DEFAULT_DB_MIB = 320
DEFAULT_UPLOAD_POOL_MIB = 512


@dataclass(frozen=True)
class TreeUsage:
    bytes_used: int
    inodes_used: int


def _measure_tree(root: Path) -> TreeUsage:
    total_bytes = 0
    total_inodes = 0
    if not root.exists():
        return TreeUsage(0, 0)
    for dirpath, dirnames, filenames in os.walk(root):
        total_inodes += 1 + len(dirnames)
        for name in filenames:
            fp = Path(dirpath) / name
            total_inodes += 1
            total_bytes += fp.stat().st_size
    return TreeUsage(total_bytes, total_inodes)


def _grow_sqlite_db(db_path: Path, target_bytes: int) -> int:
    """Create a real SQLite DB populated to at least target_bytes."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    chunk = b"x" * (256 * 1024)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS sizing_blob (id INTEGER PRIMARY KEY, data BLOB)")
        rows = max(1, (target_bytes + len(chunk) - 1) // len(chunk))
        for _ in range(rows):
            conn.execute("INSERT INTO sizing_blob (data) VALUES (?)", (chunk,))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return db_path.stat().st_size


def _snapshot_sqlite(src: Path, dst: Path) -> int:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(src)) as src_conn, closing(sqlite3.connect(dst)) as dst_conn:
        src_conn.backup(dst_conn)
    return dst.stat().st_size


def _assert_within_ceilings(
    *,
    stage: str,
    workspace: TreeUsage,
    control: TreeUsage,
    scratch: TreeUsage,
) -> None:
    limits = r2_sqlite_v1_tree_limits()
    checks = (
        ("workspace", workspace, limits.workspace),
        ("control", control, limits.control),
        ("scratch", scratch, limits.scratch),
    )
    for name, usage, ceiling in checks:
        if usage.bytes_used > ceiling.byte_ceiling:
            raise AssertionError(
                f"{stage}: {name} bytes {usage.bytes_used} exceeds r2-sqlite-v1 ceiling "
                f"{ceiling.byte_ceiling}"
            )
        if usage.inodes_used > ceiling.inode_ceiling:
            raise AssertionError(
                f"{stage}: {name} inodes {usage.inodes_used} exceeds r2-sqlite-v1 ceiling "
                f"{ceiling.inode_ceiling}"
            )


def _run_qualification_flow(root: Path, *, db_mib: int, upload_pool_mib: int) -> dict[str, Any]:
    limits = r2_sqlite_v1_tree_limits()
    ws_root = root / "workspace"
    ctrl_root = root / "control"
    scr_root = root / "scratch"
    for d in (ws_root, ctrl_root, scr_root):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)

    live_db = ws_root / "live" / "database" / "property-management.sqlite"
    db_bytes = _grow_sqlite_db(live_db, db_mib * MIB)
    (ctrl_root / "recovery.sqlite").write_bytes(b"recovery-control-store")

    peaks = {"workspace": TreeUsage(0, 0), "control": TreeUsage(0, 0), "scratch": TreeUsage(0, 0)}

    def _record(stage: str) -> None:
        ws_u = _measure_tree(ws_root)
        ctrl_u = _measure_tree(ctrl_root)
        scr_u = _measure_tree(scr_root)
        _assert_within_ceilings(stage=stage, workspace=ws_u, control=ctrl_u, scratch=scr_u)
        for name, cur in (("workspace", ws_u), ("control", ctrl_u), ("scratch", scr_u)):
            prev = peaks[name]
            peaks[name] = TreeUsage(
                max(prev.bytes_used, cur.bytes_used),
                max(prev.inodes_used, cur.inodes_used),
            )

    _record("after_db_growth")

    # Exercise backup + restore + rollback while the upload staging pool is fully occupied!
    half_pool = (upload_pool_mib // 2) * MIB
    pool = UploadScratchPool(
        max_bytes=upload_pool_mib * MIB,
        scratch_free_reader=lambda: limits.scratch.byte_ceiling,
    )
    with pool.reserve(half_pool), pool.reserve(half_pool):
        # 1. Backup capture into scratch recovery lane
        backup_snap = scr_root / "backup-stage" / "property-management.sqlite"
        snap_bytes = _snapshot_sqlite(live_db, backup_snap)
        archive_copy = scr_root / "backup-stage" / "archive.epm-backup"
        shutil.copyfile(backup_snap, archive_copy)
        _record("during_backup_with_full_upload_pool")

        # 2. Restore headroom preflight (separate scratch recovery lane + workspace headroom)
        scratch_recovery_free = limits.scratch.byte_ceiling - pool.snapshot()["used_bytes"]
        ws_free = limits.workspace.byte_ceiling - _measure_tree(ws_root).bytes_used
        preflight_restore_headroom(
            RestoreHeadroomRequest(
                scratch_recovery_free_bytes=scratch_recovery_free,
                workspace_free_bytes=ws_free,
                backup_archive_bytes=archive_copy.stat().st_size,
                restored_db_bytes=snap_bytes,
            )
        )

        # 3. Restore unpack into incarnation-2 + atomic switch preserving prior-1
        inc2_db = ws_root / "incarnation-2" / "database" / "property-management.sqlite"
        _snapshot_sqlite(backup_snap, inc2_db)
        _record("during_restore_unpack")
        (ws_root / "live").rename(ws_root / "prior-1")
        (ws_root / "incarnation-2").rename(ws_root / "live")
        _record("after_restore_switch")

        # 4. Rollback to prior-1
        (ws_root / "live").rename(ws_root / "rolled-back")
        (ws_root / "prior-1").rename(ws_root / "live")
        shutil.rmtree(ws_root / "rolled-back")
        shutil.rmtree(scr_root / "backup-stage")
        _record("after_rollback")

    return {
        "status": "passed",
        "profile_ref": R2_SQLITE_V1_PROFILE_REF,
        "profile_revision": R2_SQLITE_V1_PROFILE_REVISION,
        "quota_mode": "unmetered_fair_use",
        "usable_bytes": None,
        "recovery_deferred": False,
        "measured_db_bytes": db_bytes,
        "upload_pool_occupied_bytes": upload_pool_mib * MIB,
        "peaks": {
            name: {"bytes": usage.bytes_used, "inodes": usage.inodes_used}
            for name, usage in peaks.items()
        },
        "ceilings": {
            "workspace": {
                "bytes": limits.workspace.byte_ceiling,
                "inodes": limits.workspace.inode_ceiling,
            },
            "control": {
                "bytes": limits.control.byte_ceiling,
                "inodes": limits.control.inode_ceiling,
            },
            "scratch": {
                "bytes": limits.scratch.byte_ceiling,
                "inodes": limits.scratch.inode_ceiling,
            },
        },
    }


def qualify_r2_sqlite_v1(
    *,
    root: Path | None = None,
    db_mib: int = DEFAULT_DB_MIB,
    upload_pool_mib: int = DEFAULT_UPLOAD_POOL_MIB,
) -> dict[str, Any]:
    """Run the r2-sqlite-v1 peak upload + backup + restore + rollback qualification."""
    if root is not None:
        return _run_qualification_flow(root, db_mib=db_mib, upload_pool_mib=upload_pool_mib)
    with tempfile.TemporaryDirectory(prefix="epm-r2-sqlite-v1-") as tmp:
        return _run_qualification_flow(Path(tmp), db_mib=db_mib, upload_pool_mib=upload_pool_mib)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--db-mib", type=int, default=DEFAULT_DB_MIB)
    parser.add_argument("--upload-pool-mib", type=int, default=DEFAULT_UPLOAD_POOL_MIB)
    args = parser.parse_args(argv)
    report = qualify_r2_sqlite_v1(
        root=args.root, db_mib=args.db_mib, upload_pool_mib=args.upload_pool_mib
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
