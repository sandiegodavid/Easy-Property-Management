"""Host-side scheduled Pilot 0 Operator backup runner (per-HOST_UID R2 + Cloud KMS).

Pilot 0 Operator web containers run as shared UID 65532:65532 without mounting
/run/epm-backup-proxy, while epm-backup-proxy.service authenticates callers by
SO_PEERCRED against per-operator HOST_UIDs in inventory.sqlite.

This runner iterates active registered Pilot 0 operators and, for any operator
whose recovery.sqlite shows uncommitted changes (dirty_since), degraded/overdue
protection state, or a prior backup error (or when --force is passed):
  1. Stops epm-op-<slug> briefly.
  2. Temporarily chowns the operator directories to HOST_UID:HOST_UID.
  3. Runs a short-lived --network none container on the operator's current
     pinned image with /run/epm-backup-proxy mounted to capture and verify an
     R2 + Cloud KMS recovery point.
  4. Always restores 65532:65532 ownership and rechecks permission to restart epm-op-<slug> in a
     finally block, then waits for Docker health so the container's
     UnixSummaryPublisher relays the healthy state to Admin.

Interim checks skip unchanged, healthy workspaces. The explicit nightly run
also opens clean workspaces so eligibility can advance with the calendar.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import fcntl
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

REGISTRY_PATH = Path("/etc/epm/pilot0-operators/registry.json")
BACKUP_PROXY_CONFIG = Path("/etc/epm/backup-proxy.json")
INVENTORY_DB = Path("/srv/epm/data/host/backup-proxy/inventory.sqlite")
FALLBACK_INVENTORY_DB = Path("/srv/epm/data/host/inventory/inventory.sqlite")
LOCK_PATH = Path("/run/epm/operator-backup.lock")
CENTRAL_UID = 65532
HEALTH_TIMEOUT_SECONDS = 90.0
ADMIN_RECOVERY = Path("/srv/epm/data/host/admin-recovery/admin-recovery.sqlite")


def resolve_inventory_db(
    inventory_db: Path | None = None,
    *,
    proxy_config: Path = BACKUP_PROXY_CONFIG,
    fallback: Path = FALLBACK_INVENTORY_DB,
) -> Path:
    if inventory_db is not None and inventory_db.is_file():
        return inventory_db
    if proxy_config.is_file():
        configured = json.loads(proxy_config.read_text(encoding="utf-8")).get("inventory")
        if configured:
            configured_path = Path(configured)
            if configured_path.is_file():
                return configured_path
    if INVENTORY_DB.is_file():
        return INVENTORY_DB
    if fallback.is_file():
        return fallback
    return inventory_db or INVENTORY_DB


@dataclass(frozen=True)
class OperatorTarget:
    operator_id: str
    workspace_slug: str
    host_uid: int
    workspace_id: str = ""

    @property
    def container_name(self) -> str:
        return f"epm-op-{self.workspace_slug}"

    def host_directories(self) -> list[str]:
        return [
            f"/srv/epm/data/workspace/{self.operator_id}",
            f"/srv/epm/data/control/{self.operator_id}",
            f"/srv/epm/data/scratch/{self.operator_id}",
            f"/etc/epm/pilot0-operators/{self.operator_id}",
        ]


def log_event(event: str, **fields: object) -> None:
    record = {
        "component": "epm_operator_backup",
        "event": event,
        "timestamp_ms": time.time_ns() // 1_000_000,
        **fields,
    }
    print(json.dumps(record, sort_keys=True), flush=True)


def load_targets(
    registry_path: Path = REGISTRY_PATH,
    inventory_db: Path | None = None,
    *,
    operator_filter: str | None = None,
    slug_filter: str | None = None,
) -> list[OperatorTarget]:
    reg = json.loads(registry_path.read_text(encoding="utf-8"))
    resolved_inventory = resolve_inventory_db(inventory_db)
    conn = sqlite3.connect(resolved_inventory.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        principals = {
            row[0]: (int(row[1]), row[2])
            for row in conn.execute(
                "SELECT operator_id, host_uid,workspace_id FROM operator_principals "
                "WHERE retired_at IS NULL"
            ).fetchall()
        }
    finally:
        conn.close()

    targets: list[OperatorTarget] = []
    if (
        slug_filter
        and sum(op.get("workspace_slug") == slug_filter for op in reg["operators"].values()) != 1
    ):
        return []
    for op_id, op in sorted(
        reg.get("operators", {}).items(), key=lambda kv: kv[1]["workspace_slug"]
    ):
        slug = op["workspace_slug"]
        if operator_filter and op_id != operator_filter:
            continue
        if slug_filter and slug != slug_filter:
            continue
        if op_id not in principals:
            log_event("operator_missing_host_uid", operator_id=op_id, workspace_slug=slug)
            continue
        uid, workspace = principals[op_id]
        if not workspace or op.get("workspace_id") != workspace:
            raise RuntimeError("Workspace identity mismatch")
        targets.append(
            OperatorTarget(
                operator_id=op_id, workspace_slug=slug, host_uid=uid, workspace_id=workspace
            )
        )
    return targets


def needs_backup(recovery_db: Path, *, force: bool = False) -> tuple[bool, str]:
    if not recovery_db.is_file():
        return False, "recovery_db_missing"
    conn = sqlite3.connect(str(recovery_db))
    try:
        row = conn.execute(
            "SELECT protection_state, dirty_since, last_error_code, consecutive_failures "
            "FROM backup_state WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        raise RuntimeError("Missing backup state")
    if force:
        return True, "forced"
    protection_state, dirty_since, last_error_code, consecutive_failures = row
    reason = f"clean:{protection_state}"
    due = False
    if protection_state not in {"healthy", "unchanged"}:
        due, reason = True, f"protection_state={protection_state}"
    elif dirty_since is not None:
        due, reason = True, "workspace_dirty"
    elif last_error_code is not None or (consecutive_failures or 0) > 0:
        due, reason = True, f"prior_error={last_error_code}"
    return due, reason


def _wait_for_healthy(container_name: str, *, timeout: float = HEALTH_TIMEOUT_SECONDS) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proc = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}",
                container_name,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip() == "running|healthy":
            return
        time.sleep(3)
    raise RuntimeError(f"{container_name} did not report running|healthy within {timeout:.0f}s.")


NOTICE_DIR = Path("/run/epm-notices")
UNIT_TEMPLATE = """[Unit]
Description=Pilot 0 Operator %i
Requires=docker.service
Wants=epm-h03-identity.service
After=docker.service epm-h03-identity.service systemd-tmpfiles-setup.service
PartOf=docker.service
RequiresMountsFor=/srv/epm/data

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py \\
    --slug %i --supervised-start
ExecStop=/usr/bin/docker stop epm-op-%i

[Install]
WantedBy=docker.service
"""


def service_name(target):
    return f"epm-pilot0-operator@{target.workspace_slug}.service"


def access_allowed(target):
    with sqlite3.connect(
        "file:/srv/epm/data/host/h0312-identity/admin.sqlite?mode=ro", uri=True
    ) as db:
        row = db.execute(
            "SELECT desired_access FROM operators WHERE operator_id=? AND workspace_slug=? "
            "AND workspace_id=?",
            (target.operator_id, target.workspace_slug, target.workspace_id),
        ).fetchone()
    if row != ("enabled",) or (NOTICE_DIR / ("stop-" + target.workspace_slug)).exists():
        return False
    notice = NOTICE_DIR / "maintenance-notice.json"
    if notice.is_file():
        doc = json.loads(notice.read_text())
        if (
            doc.get("active")
            and doc.get("state") == "in_progress"
            and doc["window_end_utc"] > int(time.time() * 1000)
        ):
            return False
    return True


def restart_allowed(target: OperatorTarget) -> bool:
    unit = service_name(target)
    # The first supervised rollout may still be backing up a legacy container.
    if (
        Path("/etc/systemd/system/epm-pilot0-operator@.service").exists()
        and subprocess.check_output(
            [
                "docker",
                "inspect",
                "--format",
                "{{.HostConfig.RestartPolicy.Name}}",
                target.container_name,
            ],
            text=True,
        ).strip()
        == "no"
    ):
        if subprocess.run(["systemctl", "is-active", "--quiet", unit], check=False).returncode:
            return False
    return access_allowed(target)


def supervised_start(target):
    if not access_allowed(target):
        raise RuntimeError("Operator start prohibited")
    NOTICE_DIR.mkdir(mode=0o755, exist_ok=True)
    sockets = Path("/run/epm-operator-sockets") / target.operator_id
    sockets.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chown(sockets, CENTRAL_UID, CENTRAL_UID)
    if not Path("/run/epm-central-identity").is_dir():
        raise RuntimeError("Central relay directory unavailable")
    subprocess.run(["docker", "start", target.container_name], check=True)
    _wait_for_healthy(target.container_name)


def register_service(target):
    unit = service_name(target)
    path = Path("/etc/systemd/system/epm-pilot0-operator@.service")
    if not path.exists() or path.read_text() != UNIT_TEMPLATE:
        path.write_text(UNIT_TEMPLATE)
        subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", unit], check=True)
    subprocess.run(["systemctl", "start", unit], check=True)


def run_operator_backup(target: OperatorTarget, *, nightly: bool = False) -> None:
    ctr = target.container_name
    if subprocess.check_output(
        ["docker", "inspect", "--format", "{{.State.Running}}", ctr], text=True
    ).strip() != "true" or not restart_allowed(target):
        raise RuntimeError("Operator is stopped or suspended")
    if target.workspace_id:
        deployment = json.loads(
            (Path("/etc/epm/pilot0-operators") / target.operator_id / "deployment.json").read_text()
        )
        scope = deployment["binding"]["scope"]
        if (scope["operator_id"], scope["workspace_id"]) != (
            target.operator_id,
            target.workspace_id,
        ):
            raise RuntimeError("Offline worker binding mismatch")
    image_ref = subprocess.check_output(
        ["docker", "inspect", "--format", "{{.Image}}", ctr], text=True
    ).strip()
    if not image_ref:
        raise RuntimeError(f"Could not resolve current Docker image ID for {ctr}.")

    NOTICE_DIR.mkdir(exist_ok=True, mode=0o755)
    dirs = target.host_directories()
    log_event(
        "operator_backup_started",
        operator_id=target.operator_id,
        workspace_slug=target.workspace_slug,
        host_uid=target.host_uid,
        image_ref=image_ref,
        nightly=nightly,
    )
    subprocess.run(["docker", "stop", ctr], check=True)
    try:
        subprocess.run(["chown", "-R", f"{target.host_uid}:{target.host_uid}", *dirs], check=True)
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--user",
                f"{target.host_uid}:{target.host_uid}",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,noexec,size=32m",
                "--mount",
                f"type=bind,source=/etc/epm/pilot0-operators/{target.operator_id},"
                "target=/control,readonly",
                "--mount",
                f"type=bind,source=/srv/epm/data/workspace/{target.operator_id},"
                "target=/data/workspace",
                "--mount",
                f"type=bind,source=/srv/epm/data/control/{target.operator_id},target=/data/control",
                "--mount",
                f"type=bind,source=/srv/epm/data/scratch/{target.operator_id},target=/data/scratch",
                "--mount",
                "type=bind,source=/run/epm-backup-proxy,target=/run/epm-backup-proxy",
                "--mount",
                "type=bind,source=/run/epm-notices,target=/run/epm,readonly",
                "--pull",
                "never",
                "--entrypoint",
                "/opt/epm/venv/bin/python",
                image_ref,
                "-B",
                "-m",
                "app.bootstrap.pilot0_backup",
                *(["--nightly"] if nightly else []),
            ],
            check=True,
        )
    finally:
        subprocess.run(["chown", "-R", f"{CENTRAL_UID}:{CENTRAL_UID}", *dirs], check=True)
        if not restart_allowed(target):
            raise RuntimeError("Operator suspended during backup")
        subprocess.run(["docker", "start", ctr], check=True)

    _wait_for_healthy(ctr)
    log_event(
        "operator_backup_succeeded",
        operator_id=target.operator_id,
        workspace_slug=target.workspace_slug,
    )


def systemd_units() -> dict[str, str]:
    """Return the interim and nightly unit pairs."""
    return {
        "epm-operator-backup.service": (
            "[Unit]\n"
            "Description=EPM Pilot 0 Host-Side Operator Verified Backup Runner\n"
            "After=docker.service epm-backup-proxy.service epm-h03-identity.service\n"
            "Requires=docker.service epm-backup-proxy.service\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "ExecStart=/opt/epm/python/bin/python3 -B /opt/epm/pilot0/operator_backup_runner.py\n"
        ),
        "epm-operator-backup.timer": (
            "[Unit]\n"
            "Description=Run EPM Pilot 0 Operator interim verified backup checks\n\n"
            "[Timer]\n"
            "OnCalendar=*-*-* 08,14,20:00:00 UTC\n"
            "RandomizedDelaySec=10m\n"
            "Persistent=true\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        ),
        "epm-operator-nightly-backup.service": (
            "[Unit]\n"
            "Description=EPM Pilot 0 nightly late-fee assessment and verified backup\n"
            "After=docker.service epm-backup-proxy.service epm-h03-identity.service\n"
            "Requires=docker.service epm-backup-proxy.service\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "ExecStart=/opt/epm/python/bin/python3 -B "
            "/opt/epm/pilot0/operator_backup_runner.py --nightly\n"
        ),
        "epm-operator-nightly-backup.timer": (
            "[Unit]\n"
            "Description=Run EPM Pilot 0 Operator nightly assessment and backup\n\n"
            "[Timer]\n"
            "OnCalendar=*-*-* 02:00:00 UTC\n"
            "RandomizedDelaySec=10m\n"
            "Persistent=true\n\n"
            "[Install]\n"
            "WantedBy=timers.target\n"
        ),
    }


ADMIN_FRESHNESS_MS = 900_000


def verify_admin_recovery(path: Path, now_ms: int) -> None:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        row = db.execute(
            "SELECT p.verified_at FROM control_backup_state b JOIN control_recovery_points p "
            "ON p.point_id=b.last_point_id WHERE b.id=1 AND p.state='verified' "
            "AND b.protection_state IN ('healthy','unchanged') AND b.dirty_since IS NULL "
            "AND b.last_error_code IS NULL AND b.consecutive_failures=0 AND p.retain_until>?",
            (now_ms,),
        ).fetchone()
    if not row or not 0 <= now_ms - row[0] <= ADMIN_FRESHNESS_MS:
        raise RuntimeError("Verify a fresh Admin control backup within 15 minutes before restart.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operator", dest="operator_id", default=None)
    parser.add_argument("--slug", dest="slug", default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--nightly", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify-admin", action="store_true")
    lifecycle = parser.add_mutually_exclusive_group()
    lifecycle.add_argument("--supervised-start", action="store_true")
    lifecycle.add_argument("--register-service", action="store_true")
    args = parser.parse_args(argv)
    if args.supervised_start or args.register_service:
        if (
            not re.fullmatch("[a-z0-9][a-z0-9-]*", args.slug or "")
            or args.verify_admin
            or args.force
            or args.nightly
            or args.dry_run
        ):
            parser.error("Expected a single service slug")
        (target,) = load_targets(operator_filter=args.operator_id, slug_filter=args.slug)
        if args.register_service:
            register_service(target)
        else:
            supervised_start(target)
        return 0
    if args.verify_admin:
        if args.operator_id or args.slug or args.force or args.nightly or args.dry_run:
            parser.error("Admin verification must run separately")
        verify_admin_recovery(ADMIN_RECOVERY, int(time.time() * 1000))
        return 0
    if args.slug == "" or args.operator_id == "":
        parser.error("Empty target")

    return run_batch(args)


def run_batch(args):
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX if args.nightly else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log_event("operator_backup_locked_skip")
            return int(bool(args.slug or args.operator_id or args.force))

        targets = load_targets(operator_filter=args.operator_id, slug_filter=args.slug)
        targeted = args.slug is not None or args.operator_id is not None
        if (targeted and len(targets) != 1) or (args.force and not targets):
            return 1
        failures = 0
        for target in targets:
            recovery_db = Path(f"/srv/epm/data/control/{target.operator_id}/recovery.sqlite")
            try:
                due, reason = needs_backup(
                    recovery_db, force=args.force or args.nightly or targeted
                )
                if reason == "recovery_db_missing":
                    raise FileNotFoundError(recovery_db)
                if not due:
                    log_event(
                        "operator_backup_skipped",
                        operator_id=target.operator_id,
                        workspace_slug=target.workspace_slug,
                        reason=reason,
                    )
                    continue
                if args.dry_run:
                    log_event(
                        "operator_backup_dry_run",
                        operator_id=target.operator_id,
                        workspace_slug=target.workspace_slug,
                        reason=reason,
                    )
                    continue
                run_operator_backup(target, nightly=args.nightly)
            except Exception as exc:
                failures += 1
                log_event(
                    "operator_backup_failed",
                    operator_id=target.operator_id,
                    workspace_slug=target.workspace_slug,
                    error=str(exc),
                )
        return 1 if failures else 0
    finally:
        os.close(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
