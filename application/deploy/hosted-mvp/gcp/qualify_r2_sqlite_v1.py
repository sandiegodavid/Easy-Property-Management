"""Runnable r2-sqlite-v1 qualification harness (320 MiB DB + 512 MiB uploads + backup/restore).

Exercises the flat STORAGE-001 `r2-sqlite-v1` ceilings (`1,024 MiB / 2,048` workspace,
`64 MiB / 768` control, `1,280 MiB / 1,024` scratch) with `unmetered_fair_use` (`usable_bytes`
NULL), materialized concurrent upload files in scratch, real allocated-block measurement,
backup snapshot, restore headroom preflight, incarnation switch, and `prior-1` rollback
(`recovery_deferred = False`).

A true qualification `"passed"` result requires verified Linux ext4 `prjquota` mount enforcement.
Passing `--allow-simulation` runs the same materialized file/block flow on an unmounted directory
and explicitly labels the output `"status": "simulated_pass"` (`"project_quota_verified": false`).
"""

from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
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
from app.modules.hosted_admin.infrastructure.project_quota import verify_project_filesystem
from app.modules.workspace.infrastructure.r2_recovery import (
    RestoreHeadroomRequest,
    preflight_restore_headroom,
)

MIB = 1024 * 1024
DEFAULT_DB_MIB = 320
DEFAULT_UPLOAD_POOL_MIB = 512
REQUIRED_MOUNT_OPTIONS = {"rw", "prjquota", "nodev", "nosuid", "noexec"}


@dataclass(frozen=True)
class TreeUsage:
    allocated_bytes: int
    logical_bytes: int
    inodes_used: int


def _measure_tree(root: Path) -> TreeUsage:
    allocated_bytes = 0
    logical_bytes = 0
    total_inodes = 0
    if not root.exists():
        return TreeUsage(0, 0, 0)
    for dirpath, dirnames, filenames in os.walk(root):
        total_inodes += 1 + len(dirnames)
        for name in filenames:
            fp = Path(dirpath) / name
            st = fp.stat()
            total_inodes += 1
            logical_bytes += st.st_size
            blocks_bytes = getattr(st, "st_blocks", 0) * 512
            allocated_bytes += blocks_bytes if blocks_bytes > 0 else st.st_size
    return TreeUsage(allocated_bytes, logical_bytes, total_inodes)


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


def _materialize_upload_file(path: Path, size_bytes: int) -> int:
    """Materialize a real non-sparse upload staging file so filesystem blocks are allocated."""
    path.parent.mkdir(parents=True, exist_ok=True)
    chunk = b"\x5a" * (1024 * 1024)
    remaining = size_bytes
    with path.open("wb") as handle:
        while remaining > 0:
            to_write = min(remaining, len(chunk))
            handle.write(chunk[:to_write])
            remaining -= to_write
        handle.flush()
        os.fsync(handle.fileno())
    st = path.stat()
    blocks_bytes = getattr(st, "st_blocks", 0) * 512
    return blocks_bytes if blocks_bytes > 0 else st.st_size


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
        if usage.allocated_bytes > ceiling.byte_ceiling:
            raise AssertionError(
                f"{stage}: {name} allocated bytes {usage.allocated_bytes} exceeds "
                f"r2-sqlite-v1 ceiling {ceiling.byte_ceiling}"
            )
        if usage.inodes_used > ceiling.inode_ceiling:
            raise AssertionError(
                f"{stage}: {name} inodes {usage.inodes_used} exceeds "
                f"r2-sqlite-v1 ceiling {ceiling.inode_ceiling}"
            )


def _verify_ext4_prjquota(
    root: Path,
    *,
    filesystem_uuid: str | None,
    allow_simulation: bool,
) -> bool:
    if platform.system() == "Linux" and filesystem_uuid:
        verify_project_filesystem(
            root,
            filesystem_uuid,
            required_options=REQUIRED_MOUNT_OPTIONS,
        )
        return True
    if not allow_simulation:
        raise RuntimeError(
            "r2-sqlite-v1 qualification requires Linux ext4 prjquota verification "
            "(--filesystem-uuid on a prjquota mount). Pass --allow-simulation for an "
            "unmounted local simulation."
        )
    return False


def _run_qualification_flow(
    root: Path,
    *,
    db_mib: int,
    upload_pool_mib: int,
    project_quota_verified: bool,
) -> dict[str, Any]:
    limits = r2_sqlite_v1_tree_limits()
    ws_root = root / "workspace"
    ctrl_root = root / "control"
    scr_root = root / "scratch"
    for d in (ws_root, ctrl_root, scr_root):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)

    live_db = ws_root / "live" / "database" / "property-management.sqlite"
    db_bytes = _grow_sqlite_db(live_db, db_mib * MIB)
    (ctrl_root / "recovery.sqlite").write_bytes(b"recovery-control-store")

    peaks = {
        "workspace": TreeUsage(0, 0, 0),
        "control": TreeUsage(0, 0, 0),
        "scratch": TreeUsage(0, 0, 0),
    }

    def _record(stage: str) -> None:
        ws_u = _measure_tree(ws_root)
        ctrl_u = _measure_tree(ctrl_root)
        scr_u = _measure_tree(scr_root)
        _assert_within_ceilings(stage=stage, workspace=ws_u, control=ctrl_u, scratch=scr_u)
        for name, cur in (("workspace", ws_u), ("control", ctrl_u), ("scratch", scr_u)):
            prev = peaks[name]
            peaks[name] = TreeUsage(
                max(prev.allocated_bytes, cur.allocated_bytes),
                max(prev.logical_bytes, cur.logical_bytes),
                max(prev.inodes_used, cur.inodes_used),
            )

    _record("after_db_growth")

    # Materialize real concurrent upload staging files inside scratch while reserving pool slots.
    first_half = (upload_pool_mib // 2) * MIB
    second_half = (upload_pool_mib * MIB) - first_half
    pool = UploadScratchPool(
        max_bytes=upload_pool_mib * MIB,
        scratch_free_reader=lambda: max(
            0, limits.scratch.byte_ceiling - _measure_tree(scr_root).allocated_bytes
        ),
    )
    upload_dir = scr_root / "uploads"
    with pool.reserve(first_half), pool.reserve(second_half):
        alloc_1 = _materialize_upload_file(upload_dir / "upload-part-1.bin", first_half)
        alloc_2 = _materialize_upload_file(upload_dir / "upload-part-2.bin", second_half)
        materialized_upload_bytes = alloc_1 + alloc_2
        _record("with_materialized_upload_pool")

        # 1. Backup capture into scratch recovery lane while upload files remain on disk
        backup_snap = scr_root / "backup-stage" / "property-management.sqlite"
        snap_bytes = _snapshot_sqlite(live_db, backup_snap)
        archive_copy = scr_root / "backup-stage" / "archive.epm-backup"
        shutil.copyfile(backup_snap, archive_copy)
        _record("during_backup_with_full_upload_pool")

        # 2. Restore headroom preflight using real measured allocated bytes on scratch & workspace
        scratch_used = _measure_tree(scr_root).allocated_bytes
        scratch_recovery_free = max(0, limits.scratch.byte_ceiling - scratch_used)
        ws_free = max(0, limits.workspace.byte_ceiling - _measure_tree(ws_root).allocated_bytes)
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

        # 4. Rollback to prior-1 and clean up staging
        (ws_root / "live").rename(ws_root / "rolled-back")
        (ws_root / "prior-1").rename(ws_root / "live")
        shutil.rmtree(ws_root / "rolled-back")
        shutil.rmtree(scr_root / "backup-stage")
        shutil.rmtree(upload_dir)
        _record("after_rollback")

    return {
        "status": "passed" if project_quota_verified else "simulated_pass",
        "qualification_mode": (
            "ext4_prjquota_verified" if project_quota_verified else "unmounted_simulation"
        ),
        "project_quota_verified": project_quota_verified,
        "profile_ref": R2_SQLITE_V1_PROFILE_REF,
        "profile_revision": R2_SQLITE_V1_PROFILE_REVISION,
        "quota_mode": "unmetered_fair_use",
        "usable_bytes": None,
        "recovery_deferred": False,
        "measured_db_bytes": db_bytes,
        "upload_pool_occupied_bytes": materialized_upload_bytes,
        "peaks": {
            name: {
                "bytes": usage.allocated_bytes,
                "logical_bytes": usage.logical_bytes,
                "inodes": usage.inodes_used,
            }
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
    filesystem_uuid: str | None = None,
    allow_simulation: bool = False,
) -> dict[str, Any]:
    """Run the r2-sqlite-v1 materialized peak upload + backup + restore + rollback qualification."""
    if root is not None:
        verified = _verify_ext4_prjquota(
            root, filesystem_uuid=filesystem_uuid, allow_simulation=allow_simulation
        )
        return _run_qualification_flow(
            root,
            db_mib=db_mib,
            upload_pool_mib=upload_pool_mib,
            project_quota_verified=verified,
        )
    with tempfile.TemporaryDirectory(prefix="epm-r2-sqlite-v1-") as tmp:
        tmp_path = Path(tmp)
        verified = _verify_ext4_prjquota(
            tmp_path, filesystem_uuid=filesystem_uuid, allow_simulation=allow_simulation
        )
        return _run_qualification_flow(
            tmp_path,
            db_mib=db_mib,
            upload_pool_mib=upload_pool_mib,
            project_quota_verified=verified,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--db-mib", type=int, default=DEFAULT_DB_MIB)
    parser.add_argument("--upload-pool-mib", type=int, default=DEFAULT_UPLOAD_POOL_MIB)
    parser.add_argument("--filesystem-uuid", default=None)
    parser.add_argument(
        "--allow-simulation",
        action="store_true",
        help="Run unmounted local simulation (labels output simulated_pass instead of passed).",
    )
    args = parser.parse_args(argv)
    report = qualify_r2_sqlite_v1(
        root=args.root,
        db_mib=args.db_mib,
        upload_pool_mib=args.upload_pool_mib,
        filesystem_uuid=args.filesystem_uuid,
        allow_simulation=args.allow_simulation,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
