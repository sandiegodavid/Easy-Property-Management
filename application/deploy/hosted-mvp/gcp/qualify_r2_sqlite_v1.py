"""Runnable r2-sqlite-v1 qualification harness (320 MiB DB + 512 MiB uploads + backup/restore).

Exercises the flat STORAGE-001 `r2-sqlite-v1` ceilings (`1,024 MiB / 2,048` workspace,
`64 MiB / 768` control, `1,280 MiB / 1,024` scratch) with `unmetered_fair_use` (`usable_bytes`
NULL), materialized concurrent upload files in scratch, real allocated-block measurement,
externalized backup capture with staging cleanup, restore headroom preflight, re-staged restore
unpack, incarnation switch, and `prior-1` rollback (`recovery_deferred = False`).

A true qualification `"passed"` result requires verified Linux ext4 `prjquota` mount enforcement
AND per-tree `ProjectQuota.observe()` verification of project ID, inheritance, and exact hard
byte/inode limits for all three trees (`workspace`, `control`, `scratch`). Passing
`--allow-simulation` runs the same materialized file/block flow on an unmounted directory and
explicitly labels the output `"status": "simulated_pass"` (`"project_quota_verified": false`).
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
from app.modules.hosted_admin.infrastructure.project_quota import (
    ProjectBinding,
    ProjectQuota,
    verify_project_filesystem,
)
from app.modules.workspace.infrastructure.r2_recovery import (
    RestoreHeadroomRequest,
    preflight_restore_headroom,
)

MIB = 1024 * 1024
DEFAULT_DB_MIB = 320
DEFAULT_UPLOAD_POOL_MIB = 512
REQUIRED_TREE_COUNT = 3
REQUIRED_MOUNT_OPTIONS = {"rw", "prjquota", "nodev", "nosuid", "noexec"}


@dataclass(frozen=True)
class TreeUsage:
    allocated_bytes: int
    logical_bytes: int
    inodes_used: int


@dataclass(frozen=True)
class ProjectQuotaVerificationSpec:
    """Ext4 mount + per-tree project IDs required for verified qualification."""

    mount: Path
    filesystem_uuid: str
    workspace_project_id: int
    control_project_id: int
    scratch_project_id: int
    uid: int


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


def _verify_per_tree_ext4_quotas(
    root: Path,
    *,
    spec: ProjectQuotaVerificationSpec | None,
    allow_simulation: bool,
) -> bool:
    if platform.system() == "Linux" and spec is not None:
        verify_project_filesystem(
            spec.mount,
            spec.filesystem_uuid,
            required_options=REQUIRED_MOUNT_OPTIONS,
        )
        limits = r2_sqlite_v1_tree_limits()
        trees = (
            ("workspace", root / "workspace", spec.workspace_project_id, limits.workspace),
            ("control", root / "control", spec.control_project_id, limits.control),
            ("scratch", root / "scratch", spec.scratch_project_id, limits.scratch),
        )
        for name, tree_dir, project_id, ceiling in trees:
            binding = ProjectBinding(
                mount=spec.mount,
                directory=tree_dir,
                filesystem_uuid=spec.filesystem_uuid,
                project_id=project_id,
                uid=spec.uid,
            )
            obs = ProjectQuota(binding).observe()
            if (
                obs["project_id"] != project_id
                or obs["hard_bytes"] != ceiling.byte_ceiling
                or obs["hard_inodes"] != ceiling.inode_ceiling
            ):
                raise RuntimeError(
                    f"{name} project quota mismatch: observed={obs}, "
                    f"expected=({ceiling.byte_ceiling} bytes, {ceiling.inode_ceiling} inodes)"
                )
        return True
    if not allow_simulation:
        raise RuntimeError(
            "r2-sqlite-v1 qualification requires Linux ext4 prjquota verification with per-tree "
            "project IDs, inheritance, and exact r2-sqlite-v1 hard limits (--mount, "
            "--filesystem-uuid, --project-ids, --uid). Pass --allow-simulation for an unmounted "
            "local simulation."
        )
    return False


def _build_qualification_report(
    *,
    project_quota_verified: bool,
    db_bytes: int,
    materialized_upload_bytes: int,
    peaks: dict[str, TreeUsage],
) -> dict[str, Any]:
    limits = r2_sqlite_v1_tree_limits()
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


def _exercise_backup_restore_rollback(
    *,
    ws_root: Path,
    scr_root: Path,
    ext_backup_root: Path,
    live_db: Path,
    record: Any,
) -> None:
    limits = r2_sqlite_v1_tree_limits()
    backup_stage = scr_root / "backup-stage"
    backup_snap = backup_stage / "property-management.sqlite"
    snap_bytes = _snapshot_sqlite(live_db, backup_snap)
    record("during_backup_with_full_upload_pool")
    external_archive = ext_backup_root / "archive.epm-backup"
    shutil.copyfile(backup_snap, external_archive)
    archive_bytes = external_archive.stat().st_size
    shutil.rmtree(backup_stage)
    record("after_backup_stage_released")

    scratch_used = _measure_tree(scr_root).allocated_bytes
    preflight_restore_headroom(
        RestoreHeadroomRequest(
            scratch_recovery_free_bytes=max(0, limits.scratch.byte_ceiling - scratch_used),
            workspace_free_bytes=max(
                0, limits.workspace.byte_ceiling - _measure_tree(ws_root).allocated_bytes
            ),
            backup_archive_bytes=archive_bytes,
            restored_db_bytes=snap_bytes,
        )
    )

    restore_stage = scr_root / "restore-stage"
    restore_stage.mkdir(parents=True, exist_ok=True)
    staged_archive = restore_stage / "archive.epm-backup"
    shutil.copyfile(external_archive, staged_archive)
    inc2_db = ws_root / "incarnation-2" / "database" / "property-management.sqlite"
    _snapshot_sqlite(staged_archive, inc2_db)
    record("during_restore_unpack")
    (ws_root / "live").rename(ws_root / "prior-1")
    (ws_root / "incarnation-2").rename(ws_root / "live")
    shutil.rmtree(restore_stage)
    record("after_restore_switch")

    (ws_root / "live").rename(ws_root / "rolled-back")
    (ws_root / "prior-1").rename(ws_root / "live")
    shutil.rmtree(ws_root / "rolled-back")


def _run_qualification_flow(
    root: Path,
    *,
    db_mib: int,
    upload_pool_mib: int,
    project_quota_verified: bool,
) -> dict[str, Any]:
    limits = r2_sqlite_v1_tree_limits()
    ws_root, ctrl_root, scr_root = root / "workspace", root / "control", root / "scratch"
    ext_backup_root = root / "external-r2-backup"
    for d in (ws_root, ctrl_root, scr_root, ext_backup_root):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)

    live_db = ws_root / "live" / "database" / "property-management.sqlite"
    db_bytes = _grow_sqlite_db(live_db, db_mib * MIB)
    (ctrl_root / "recovery.sqlite").write_bytes(b"recovery-control-store")

    peaks = {k: TreeUsage(0, 0, 0) for k in ("workspace", "control", "scratch")}

    def _record(stage: str) -> None:
        ws_u, ctrl_u, scr_u = (
            _measure_tree(ws_root),
            _measure_tree(ctrl_root),
            _measure_tree(scr_root),
        )
        _assert_within_ceilings(stage=stage, workspace=ws_u, control=ctrl_u, scratch=scr_u)
        for name, cur in (("workspace", ws_u), ("control", ctrl_u), ("scratch", scr_u)):
            prev = peaks[name]
            peaks[name] = TreeUsage(
                max(prev.allocated_bytes, cur.allocated_bytes),
                max(prev.logical_bytes, cur.logical_bytes),
                max(prev.inodes_used, cur.inodes_used),
            )

    _record("after_db_growth")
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
        _exercise_backup_restore_rollback(
            ws_root=ws_root,
            scr_root=scr_root,
            ext_backup_root=ext_backup_root,
            live_db=live_db,
            record=_record,
        )
        shutil.rmtree(upload_dir)
        _record("after_rollback")

    shutil.rmtree(ext_backup_root, ignore_errors=True)
    return _build_qualification_report(
        project_quota_verified=project_quota_verified,
        db_bytes=db_bytes,
        materialized_upload_bytes=materialized_upload_bytes,
        peaks=peaks,
    )


def qualify_r2_sqlite_v1(
    *,
    root: Path | None = None,
    db_mib: int = DEFAULT_DB_MIB,
    upload_pool_mib: int = DEFAULT_UPLOAD_POOL_MIB,
    quota_spec: ProjectQuotaVerificationSpec | None = None,
    allow_simulation: bool = False,
) -> dict[str, Any]:
    """Run the r2-sqlite-v1 materialized peak upload + backup + restore + rollback qualification."""
    if root is not None:
        verified = _verify_per_tree_ext4_quotas(
            root, spec=quota_spec, allow_simulation=allow_simulation
        )
        return _run_qualification_flow(
            root,
            db_mib=db_mib,
            upload_pool_mib=upload_pool_mib,
            project_quota_verified=verified,
        )
    with tempfile.TemporaryDirectory(prefix="epm-r2-sqlite-v1-") as tmp:
        tmp_path = Path(tmp)
        verified = _verify_per_tree_ext4_quotas(
            tmp_path, spec=quota_spec, allow_simulation=allow_simulation
        )
        return _run_qualification_flow(
            tmp_path,
            db_mib=db_mib,
            upload_pool_mib=upload_pool_mib,
            project_quota_verified=verified,
        )


def _parse_project_ids(raw: str | None) -> tuple[int, int, int] | None:
    if not raw:
        return None
    parts = [int(item.strip()) for item in raw.split(",")]
    if len(parts) != REQUIRED_TREE_COUNT or any(p <= 0 for p in parts):
        raise ValueError("--project-ids must be three positive integers: workspace,control,scratch")
    return parts[0], parts[1], parts[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--db-mib", type=int, default=DEFAULT_DB_MIB)
    parser.add_argument("--upload-pool-mib", type=int, default=DEFAULT_UPLOAD_POOL_MIB)
    parser.add_argument("--mount", type=Path, default=None)
    parser.add_argument("--filesystem-uuid", default=None)
    parser.add_argument("--project-ids", default=None, help="workspace,control,scratch project IDs")
    parser.add_argument("--uid", type=int, default=None)
    parser.add_argument(
        "--allow-simulation",
        action="store_true",
        help="Run unmounted local simulation (labels output simulated_pass instead of passed).",
    )
    args = parser.parse_args(argv)
    spec: ProjectQuotaVerificationSpec | None = None
    pids = _parse_project_ids(args.project_ids)
    if args.mount and args.filesystem_uuid and pids and args.uid:
        spec = ProjectQuotaVerificationSpec(
            mount=args.mount,
            filesystem_uuid=args.filesystem_uuid,
            workspace_project_id=pids[0],
            control_project_id=pids[1],
            scratch_project_id=pids[2],
            uid=args.uid,
        )
    report = qualify_r2_sqlite_v1(
        root=args.root,
        db_mib=args.db_mib,
        upload_pool_mib=args.upload_pool_mib,
        quota_spec=spec,
        allow_simulation=args.allow_simulation,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
