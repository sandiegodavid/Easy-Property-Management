"""Linux root qualification for cross-UID shared export spool admission."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time

from app.modules.workspace.infrastructure.portable_export import (
    SHARED_SPOOL_DIR_MODE,
    SHARED_SPOOL_MUTEX_MODE,
    PortableExportConfig,
    PortableExportError,
    _reserve_export_spool,
    _RetainedBlobRow,
    provision_shared_export_spool,
    validate_shared_export_spool,
)

SPOOL_GID = 945
UID_A = 20001
GID_A = 20001
UID_B = 20002
GID_B = 20002
UID_UNAUTH = 20003
GID_UNAUTH = 20003
MIB = 1024 * 1024
RC_PERMISSION_ERROR = 10
RC_PORTABLE_EXPORT_ERROR = 11


@dataclass(frozen=True)
class ChildRunSpec:
    spool_dir: Path
    mode: str
    uid: int
    gid: int
    extra_groups: tuple[int, ...]
    budget_bytes: int
    blob_bytes: int
    ready_file: Path | None = None
    release_file: Path | None = None


def _run_child(args: argparse.Namespace) -> int:
    spool_dir = Path(args.spool_dir)
    cfg = PortableExportConfig(
        workspace_root=Path("/tmp"),
        scratch_dir=Path("/tmp"),
        export_spool_dir=spool_dir,
        blob_proxy=None,  # type: ignore[arg-type]
        key_store=None,  # type: ignore[arg-type]
        cse_context=None,  # type: ignore[arg-type]
        spool_budget_bytes=args.budget_bytes,
    )
    blobs = [_RetainedBlobRow("r2", "0" * 64, args.blob_bytes)]
    try:
        validate_shared_export_spool(spool_dir)
        with _reserve_export_spool(
            cfg,
            export_id=f"{args.mode}-{os.geteuid()}",
            db_size_bytes=4096,
            distinct_blobs=blobs,
        ) as reserved:
            if args.ready_file:
                Path(args.ready_file).write_text(str(reserved), encoding="utf-8")
            if args.mode == "hold":
                release_path = Path(args.release_file)
                while not release_path.exists():
                    time.sleep(0.05)
            payload = {
                "ok": True,
                "uid": os.geteuid(),
                "gid": os.getegid(),
                "groups": sorted(os.getgroups()),
                "reserved": reserved,
            }
            print(json.dumps(payload))
            return 0
    except PermissionError as exc:
        print(json.dumps({"ok": False, "error_type": "PermissionError", "detail": str(exc)}))
        return RC_PERMISSION_ERROR
    except PortableExportError as exc:
        print(json.dumps({"ok": False, "error_type": "PortableExportError", "detail": str(exc)}))
        return RC_PORTABLE_EXPORT_ERROR


def _spawn_child(spec: ChildRunSpec) -> subprocess.Popen[str]:
    cmd = [
        sys.executable,
        "-B",
        str(Path(__file__).resolve()),
        "--child",
        "--spool-dir",
        str(spec.spool_dir),
        "--mode",
        spec.mode,
        "--budget-bytes",
        str(spec.budget_bytes),
        "--blob-bytes",
        str(spec.blob_bytes),
    ]
    if spec.ready_file is not None:
        cmd.extend(["--ready-file", str(spec.ready_file)])
    if spec.release_file is not None:
        cmd.extend(["--release-file", str(spec.release_file)])
    return subprocess.Popen(
        cmd,
        user=spec.uid,
        group=spec.gid,
        extra_groups=list(spec.extra_groups),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _wait_ready(path: Path, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.02)
    raise TimeoutError(f"Timed out waiting for readiness file: {path}")


def _verify_spool_permissions(spool_dir: Path, spool_gid: int) -> None:
    provision_shared_export_spool(spool_dir, gid=spool_gid)
    dir_stat = spool_dir.stat()
    if stat.S_IMODE(dir_stat.st_mode) != SHARED_SPOOL_DIR_MODE or dir_stat.st_gid != spool_gid:
        raise AssertionError("Spool directory must be 0o1770 owned by spool GID.")
    mutex_stat = (spool_dir / ".spool-admission.lock").stat()
    if (
        stat.S_IMODE(mutex_stat.st_mode) != SHARED_SPOOL_MUTEX_MODE
        or mutex_stat.st_gid != spool_gid
    ):
        raise AssertionError("Spool admission mutex must be 0o660 owned by spool GID.")


def _verify_unauthorized_denied(spool_dir: Path) -> dict[str, object]:
    proc = _spawn_child(
        ChildRunSpec(
            spool_dir=spool_dir,
            mode="oneshot",
            uid=UID_UNAUTH,
            gid=GID_UNAUTH,
            extra_groups=(),
            budget_bytes=32 * MIB,
            blob_bytes=1 * MIB,
        )
    )
    stdout, stderr = proc.communicate(timeout=10)
    if proc.returncode != RC_PERMISSION_ERROR:
        raise AssertionError(
            f"Expected PermissionError rc={RC_PERMISSION_ERROR}, got {proc.returncode}: {stderr}"
        )
    payload = json.loads(stdout)
    if payload.get("error_type") != "PermissionError":
        raise AssertionError(f"Unexpected unauthorized result: {payload}")
    return payload


def _verify_within_budget(spool_dir: Path, sync_dir: Path, spool_gid: int) -> dict[str, object]:
    ready = sync_dir / "fit-a.ready"
    release = sync_dir / "fit-a.release"
    proc_a = _spawn_child(
        ChildRunSpec(
            spool_dir=spool_dir,
            mode="hold",
            uid=UID_A,
            gid=GID_A,
            extra_groups=(spool_gid,),
            budget_bytes=32 * MIB,
            blob_bytes=4 * MIB,
            ready_file=ready,
            release_file=release,
        )
    )
    try:
        _wait_ready(ready)
        proc_b = _spawn_child(
            ChildRunSpec(
                spool_dir=spool_dir,
                mode="oneshot",
                uid=UID_B,
                gid=GID_B,
                extra_groups=(spool_gid,),
                budget_bytes=32 * MIB,
                blob_bytes=4 * MIB,
            )
        )
        out_b, err_b = proc_b.communicate(timeout=10)
        if proc_b.returncode != 0:
            raise AssertionError(f"Within-budget UID_B failed: rc={proc_b.returncode} {err_b}")
    finally:
        release.write_text("release", encoding="utf-8")
        out_a, err_a = proc_a.communicate(timeout=10)
    if proc_a.returncode != 0:
        raise AssertionError(f"Within-budget UID_A failed: rc={proc_a.returncode} {err_a}")
    res_a = json.loads(out_a)
    res_b = json.loads(out_b)
    if res_a["uid"] != UID_A or res_a["gid"] != GID_A or spool_gid not in res_a["groups"]:
        raise AssertionError(f"Unexpected UID_A credentials: {res_a}")
    if res_b["uid"] != UID_B or res_b["gid"] != GID_B or spool_gid not in res_b["groups"]:
        raise AssertionError(f"Unexpected UID_B credentials: {res_b}")
    return {"uid_a": res_a, "uid_b": res_b}


def _verify_over_budget_and_release(
    spool_dir: Path, sync_dir: Path, spool_gid: int
) -> dict[str, object]:
    ready = sync_dir / "over-a.ready"
    release = sync_dir / "over-a.release"
    proc_a = _spawn_child(
        ChildRunSpec(
            spool_dir=spool_dir,
            mode="hold",
            uid=UID_A,
            gid=GID_A,
            extra_groups=(spool_gid,),
            budget_bytes=10 * MIB,
            blob_bytes=5 * MIB,
            ready_file=ready,
            release_file=release,
        )
    )
    try:
        _wait_ready(ready)
        proc_b_refused = _spawn_child(
            ChildRunSpec(
                spool_dir=spool_dir,
                mode="oneshot",
                uid=UID_B,
                gid=GID_B,
                extra_groups=(spool_gid,),
                budget_bytes=10 * MIB,
                blob_bytes=5 * MIB,
            )
        )
        out_refused, err_refused = proc_b_refused.communicate(timeout=10)
        if proc_b_refused.returncode != RC_PORTABLE_EXPORT_ERROR:
            raise AssertionError(
                f"Expected over-budget rc={RC_PORTABLE_EXPORT_ERROR}, "
                f"got {proc_b_refused.returncode}: {err_refused}"
            )
        refused_payload = json.loads(out_refused)
        if refused_payload.get(
            "error_type"
        ) != "PortableExportError" or "already reserved" not in str(
            refused_payload.get("detail", "")
        ):
            raise AssertionError(f"Expected capacity refusal, got: {refused_payload}")
    finally:
        release.write_text("release", encoding="utf-8")
        out_a, err_a = proc_a.communicate(timeout=10)
    if proc_a.returncode != 0:
        raise AssertionError(f"Over-budget holder UID_A failed: rc={proc_a.returncode} {err_a}")

    proc_b_after = _spawn_child(
        ChildRunSpec(
            spool_dir=spool_dir,
            mode="oneshot",
            uid=UID_B,
            gid=GID_B,
            extra_groups=(spool_gid,),
            budget_bytes=10 * MIB,
            blob_bytes=5 * MIB,
        )
    )
    out_after, err_after = proc_b_after.communicate(timeout=10)
    if proc_b_after.returncode != 0:
        raise AssertionError(
            f"UID_B after release failed: rc={proc_b_after.returncode} {err_after}"
        )
    return {"refused": refused_payload, "after_release": json.loads(out_after)}


def _verify_sigkill_recovery(spool_dir: Path, sync_dir: Path, spool_gid: int) -> dict[str, object]:
    ready = sync_dir / "kill-a.ready"
    release = sync_dir / "kill-a.release"
    proc_a = _spawn_child(
        ChildRunSpec(
            spool_dir=spool_dir,
            mode="hold",
            uid=UID_A,
            gid=GID_A,
            extra_groups=(spool_gid,),
            budget_bytes=10 * MIB,
            blob_bytes=5 * MIB,
            ready_file=ready,
            release_file=release,
        )
    )
    _wait_ready(ready)
    os.kill(proc_a.pid, signal.SIGKILL)
    proc_a.wait(timeout=10)

    proc_b = _spawn_child(
        ChildRunSpec(
            spool_dir=spool_dir,
            mode="oneshot",
            uid=UID_B,
            gid=GID_B,
            extra_groups=(spool_gid,),
            budget_bytes=10 * MIB,
            blob_bytes=5 * MIB,
        )
    )
    out_b, err_b = proc_b.communicate(timeout=10)
    if proc_b.returncode != 0:
        raise AssertionError(f"UID_B after SIGKILL failed: rc={proc_b.returncode} {err_b}")
    return json.loads(out_b)


def qualify_cross_uid_export_spool(*, spool_gid: int = SPOOL_GID) -> dict[str, object]:
    """Run the full Linux cross-UID export spool qualification suite as root."""
    if sys.platform != "linux" or os.geteuid() != 0:
        raise RuntimeError("Linux root privileges are required for cross-UID spool qualification.")
    with tempfile.TemporaryDirectory(prefix="epm-spool-qual-") as root_str:
        root = Path(root_str)
        os.chmod(root, 0o755)
        spool_dir = root / "export-spool"
        sync_dir = root / "sync"
        sync_dir.mkdir(mode=0o777)
        os.chmod(sync_dir, 0o777)

        _verify_spool_permissions(spool_dir, spool_gid)
        unauth = _verify_unauthorized_denied(spool_dir)
        within = _verify_within_budget(spool_dir, sync_dir, spool_gid)
        over = _verify_over_budget_and_release(spool_dir, sync_dir, spool_gid)
        crash = _verify_sigkill_recovery(spool_dir, sync_dir, spool_gid)
        return {
            "status": "passed",
            "spool_gid": spool_gid,
            "unauthorized": unauth,
            "within_budget": within,
            "over_budget_and_release": over,
            "sigkill_recovery": crash,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--spool-dir")
    parser.add_argument("--mode", choices=("hold", "oneshot"), default="oneshot")
    parser.add_argument("--budget-bytes", type=int, default=32 * MIB)
    parser.add_argument("--blob-bytes", type=int, default=1 * MIB)
    parser.add_argument("--ready-file")
    parser.add_argument("--release-file")
    args = parser.parse_args()
    if args.child:
        return _run_child(args)
    report = qualify_cross_uid_export_spool()
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
