"""Host OS/Docker/systemd/SQLite operations seam and safety primitives for epm-ctl-host."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import fcntl
import grp
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
from typing import Protocol
import uuid

from app.modules.host_agent.infrastructure.host_services import ONBOARDING_SERVICE_ROLES
from app.modules.host_agent.infrastructure.reconciler_contracts import (
    AuditHistoryEvent,
    BackupFreshnessStatus,
)
from app.modules.host_agent.infrastructure.release_manifest import (
    ReleaseManifest,
    TargetHostSpec,
    assert_not_symlinked,
    fsync_directory,
    normalize_sha256_digest,
)

FORBIDDEN_WITH_ACTIVE_IDENTITY = frozenset({"epm-ingress-projection.service"})
DEFAULT_LOCK_PATH = Path("/run/epm/reconcile.lock")
DEFAULT_HISTORY_PATH = Path("/var/lib/epm/release-history.jsonl")
DEFAULT_SHARED_SERVICES_CONFIG = Path("/run/epm-h0312-identity/host/services.json")
DEFAULT_SHARED_REGISTRATION = Path("/run/epm-h0312-identity/host/registration.json")
DEFAULT_PILOT0_REGISTRY = Path("/etc/epm/pilot0-operators/registry.json")
DEFAULT_ONBOARDING_PYTHON = Path("/opt/epm/host-agent-onboarding/bin/python")
CENTRAL_UID = 65532
EXPORT_SPOOL_GROUP = "epm-export-spool"
OPERATOR_ENTRY_CMD = (
    "rm -f /run/epm-identity-sockets/*.sock; "
    "mkdir -m 700 /tmp/epm-identity-sockets; "
    "exec /opt/epm/venv/bin/python -B "
    "-m app.modules.hosted_access.infrastructure.operator_entry "
    "--configuration /control/deployment.json "
    "--tls-key /control/tls.key "
    "--tls-certificate /control/tls.pem"
)
CONTAINER_HEALTH_PROBE_PY = (
    "import json, sys, urllib.request\n"
    "req = urllib.request.Request('http://127.0.0.1:8081/health/ready')\n"
    "with urllib.request.urlopen(req, timeout=5) as r:\n"
    "    body = r.read().decode('utf-8', errors='replace')\n"
    "    print(json.dumps({'status': r.status, 'body': body}))\n"
)


class ReconcileLockError(RuntimeError):
    """Raised when /run/epm/reconcile.lock is already held by another process."""


class HostOperationError(RuntimeError):
    """Raised when a host-level Docker, systemd, backup, or verification command fails closed."""


@dataclass(frozen=True)
class OperatorRollSpec:
    ctr_name: str
    slug: str
    op_ip: str
    operator_id: str
    image_id: str


@dataclass(frozen=True)
class LiveContainer:
    name: str
    image_id: str
    running: bool
    container_id: str = ""
    role_hint: str | None = None


class HostOperations(Protocol):
    """Dependency-inversion seam for host OS, Docker, systemd, HTTP, and SQLite operations."""

    def read_mount_uuid(self, mount_point: Path) -> str: ...
    def disk_free_bytes(self, path: Path) -> int: ...
    def inspect_docker_image_id(self, ref_or_digest: str) -> str | None: ...
    def pull_docker_image(self, ref: str) -> str: ...
    def tag_docker_image(self, image_digest: str, tag_ref: str) -> None: ...
    def load_docker_archive(self, archive_path: Path) -> None: ...
    def list_containers(self) -> tuple[LiveContainer, ...]: ...
    def systemctl_is_active(self, unit: str) -> bool: ...
    def systemctl_daemon_reload(self) -> None: ...
    def systemctl_restart(self, unit: str) -> None: ...
    def systemctl_stop(self, unit: str) -> None: ...
    def check_container_health_ready(
        self, container_ref: str, *, require_zero_degraded: bool
    ) -> tuple[bool, str]: ...
    def verify_admin_control_backup(
        self, admin_recovery_db: Path, max_age_seconds: int
    ) -> BackupFreshnessStatus: ...
    def run_operator_backup(self, slug: str, releases_current: Path) -> tuple[bool, str]: ...
    def roll_operator_container(
        self, slug: str, image_digest: str, host_spec: TargetHostSpec, releases_current: Path
    ) -> None: ...
    def register_qualified_release(
        self, admin_db: Path, manifest: ReleaseManifest, host_spec: TargetHostSpec
    ) -> tuple[str | None, bool]: ...
    def find_operator_catalog_drift_slugs(
        self,
        admin_db: Path,
        running_in_sync_slugs: tuple[str, ...],
        target_digest: str | None,
    ) -> tuple[str, ...]: ...
    def record_operator_deployment_release(
        self,
        admin_db: Path,
        slug: str,
        release_id: str | None,
        release_tag: str,
        image_digest: str,
    ) -> bool: ...
    def count_live_operators(self, admin_db: Path) -> int: ...
    def verify_service_runtime(self, releases_current: Path) -> tuple[bool, str]: ...
    def run_cleanup(self, *, apply: bool, extra_keep: tuple[str, ...]) -> str: ...
    def ensure_bundle_archive(
        self, manifest: ReleaseManifest, bundle_archive_path: Path | None
    ) -> Path: ...
    def zero_op_reset_and_seed(
        self, host_spec: TargetHostSpec, manifest: ReleaseManifest, releases_current: Path
    ) -> None: ...


def _ensure_dir_0755(directory: Path) -> None:
    assert_not_symlinked(directory)
    missing: list[Path] = []
    cursor = directory
    while not cursor.exists():
        if cursor.is_symlink():
            raise HostOperationError(f"Symlink ancestor forbidden: {cursor}")
        missing.append(cursor)
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    for part in reversed(missing):
        part.mkdir(mode=0o755)
        part.chmod(0o755)
        fsync_directory(part.parent)
    assert_not_symlinked(directory)


class ReconcileLock:
    """Exclusive non-blocking flock guard on /run/epm/reconcile.lock."""

    def __init__(self, lock_path: Path = DEFAULT_LOCK_PATH) -> None:
        self._lock_path = lock_path
        self._fd: int | None = None

    def __enter__(self) -> ReconcileLock:
        assert_not_symlinked(self._lock_path)
        _ensure_dir_0755(self._lock_path.parent)
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self._lock_path, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise ReconcileLockError(
                f"Another epm-ctl reconciliation is active ({self._lock_path})"
            ) from exc
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None


def atomic_write_text_file(path: Path, content: str, *, mode: int = 0o644) -> None:
    """Atomically write a UTF-8 file via temp file + fsync + fchmod + os.replace + dir fsync."""
    assert_not_symlinked(path)
    _ensure_dir_0755(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.tmp.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        fsync_directory(path.parent)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def append_audit_event(history_path: Path, event: AuditHistoryEvent) -> None:
    """Append one structured JSONL audit event with strict 0600 permissions and fsync."""
    assert_not_symlinked(history_path)
    _ensure_dir_0755(history_path.parent)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(history_path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise HostOperationError(f"Audit history path is not a regular file: {history_path}")
        os.fchmod(fd, 0o600)
        line = (json.dumps(event.model_dump(mode="json"), sort_keys=True) + "\n").encode("utf-8")
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    fsync_directory(history_path.parent)


def _run_cmd(
    args: list[str],
    *,
    timeout: int = 180,
    env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd, check=False
    )


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    assert_not_symlinked(db_path)
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)


def _inspect_control_backup_db(
    admin_recovery_db: Path, max_age_seconds: int, *, now_ms: int | None = None
) -> BackupFreshnessStatus:
    """Verify Admin control recovery freshness matching operator_backup_runner.verify_admin_recovery."""
    if not admin_recovery_db.is_file():
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail=f"admin-recovery.sqlite not found at {admin_recovery_db}",
        )
    try:
        conn = _open_readonly_sqlite(admin_recovery_db)
    except (sqlite3.Error, RuntimeError) as exc:
        return BackupFreshnessStatus(
            admin_control_ok=False, admin_control_detail=f"cannot open admin-recovery.sqlite: {exc}"
        )
    try:
        row = conn.execute(
            "SELECT p.verified_at, p.retain_until, b.protection_state, b.dirty_since, "
            "b.last_error_code, b.consecutive_failures "
            "FROM control_backup_state b JOIN control_recovery_points p "
            "ON p.point_id = b.last_point_id "
            "WHERE b.id = 1 AND p.state = 'verified'"
        ).fetchone()
    except sqlite3.Error as exc:
        return BackupFreshnessStatus(
            admin_control_ok=False, admin_control_detail=f"query failed: {exc}"
        )
    finally:
        conn.close()

    return _evaluate_control_backup_row(row, max_age_seconds, now_ms=now_ms)


def _evaluate_control_backup_row(
    row: tuple[object, ...] | None, max_age_seconds: int, *, now_ms: int | None = None
) -> BackupFreshnessStatus:
    if row is None:
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail="no verified active control_backup_state recovery point",
        )
    verified_at, retain_until, state, dirty_since, last_err, failures = row
    current_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    if state not in ("healthy", "unchanged"):
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail=f"control protection_state is {state!r}",
        )
    if dirty_since is not None or last_err is not None or int(str(failures)) != 0:
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail=(
                f"unprotected or degraded control state "
                f"(dirty_since={dirty_since}, last_error_code={last_err}, failures={failures})"
            ),
        )
    if not isinstance(verified_at, int) or not isinstance(retain_until, int):
        return BackupFreshnessStatus(
            admin_control_ok=False, admin_control_detail="non-integer recovery timestamps"
        )
    if retain_until <= current_ms:
        return BackupFreshnessStatus(
            admin_control_ok=False, admin_control_detail="latest control recovery point expired"
        )
    age_ms = current_ms - verified_at
    if age_ms < 0:
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail=f"future-dated verified_at timestamp (skew={age_ms}ms)",
        )
    age_s = age_ms // 1000
    ok = age_ms <= max_age_seconds * 1000
    return BackupFreshnessStatus(
        admin_control_ok=ok,
        admin_control_age_seconds=age_s,
        admin_control_detail=f"latest verified control point age={age_s}s (max={max_age_seconds}s)",
    )


def _read_shared_admin_container_id(registration_path: Path) -> str | None:
    assert_not_symlinked(registration_path)
    if not registration_path.is_file():
        return None
    try:
        payload = json.loads(registration_path.read_text(encoding="utf-8"))
    except OSError, json.JSONDecodeError:
        return None
    shared = payload.get("shared") if isinstance(payload, dict) else None
    cid = shared.get("container_id") if isinstance(shared, dict) else None
    return cid.strip() if isinstance(cid, str) and cid.strip() else None


def _register_qualified_release_sqlite(
    admin_db: Path,
    digest_hex: str,
    artifact_ref: str,
    qualification_ref: str,
) -> tuple[str, bool]:
    """Insert-only operator qualified_releases registration using SQLite BEGIN IMMEDIATE."""
    assert_not_symlinked(admin_db)
    conn = sqlite3.connect(str(admin_db), timeout=10.0, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT release_id FROM qualified_releases "
            "WHERE component = 'operator' AND artifact_digest = ? LIMIT 1",
            (digest_hex,),
        ).fetchone()
        if existing is not None:
            conn.execute("COMMIT")
            return str(existing[0]), False
        cols = [r[1] for r in conn.execute("PRAGMA table_info(qualified_releases)").fetchall()]
        prev = conn.execute(
            "SELECT * FROM qualified_releases "
            "WHERE component = 'operator' ORDER BY qualified_at DESC LIMIT 1"
        ).fetchone()
        if prev is None:
            conn.execute("ROLLBACK")
            raise HostOperationError(
                "No prior qualified operator release in admin.sqlite to inherit schema fields"
            )
        row = dict(zip(cols, prev, strict=True))
        new_id = str(uuid.uuid4())
        row.update(
            release_id=new_id,
            artifact_digest=digest_hex,
            artifact_ref=artifact_ref,
            qualification_ref=qualification_ref,
            state="qualified",
            qualified_at=int(time.time() * 1000),
            revision=1,
        )
        placeholders = ",".join("?" for _ in cols)
        conn.execute(
            f"INSERT INTO qualified_releases ({','.join(cols)}) VALUES ({placeholders})",
            [row[c] for c in cols],
        )
        conn.execute("COMMIT")
        return new_id, True
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _operator_has_active_provisioning_job(conn: sqlite3.Connection, operator_id: str) -> bool:
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'provisioning_jobs'"
    ).fetchone()
    if has_table is None:
        return False
    row = conn.execute(
        "SELECT 1 FROM provisioning_jobs "
        "WHERE operator_id = ? AND state NOT IN ('succeeded', 'failed') LIMIT 1",
        (operator_id,),
    ).fetchone()
    return row is not None


def _find_operator_catalog_drift_sqlite(
    admin_db: Path,
    running_in_sync_slugs: tuple[str, ...],
    target_digest: str | None,
) -> tuple[str, ...]:
    if not admin_db.is_file() or not running_in_sync_slugs or not target_digest:
        return ()
    target_hex = target_digest.removeprefix("sha256:")
    conn = _open_readonly_sqlite(admin_db)
    try:
        drifted: list[str] = []
        for slug in sorted(set(running_in_sync_slugs)):
            op = conn.execute(
                "SELECT operator_id FROM operators "
                "WHERE workspace_slug = ? AND desired_access != 'retired' "
                "  AND setup_state NOT IN ('retired', 'pending', 'preparing') "
                "LIMIT 1",
                (slug,),
            ).fetchone()
            if op is None or _operator_has_active_provisioning_job(conn, str(op[0])):
                continue
            cd = conn.execute(
                "SELECT cd.state, dqr.artifact_digest, oqr.artifact_digest "
                "FROM component_deployments cd "
                "LEFT JOIN qualified_releases dqr ON dqr.release_id = cd.desired_release_id "
                "LEFT JOIN qualified_releases oqr ON oqr.release_id = cd.observed_release_id "
                "WHERE cd.operator_id = ? AND cd.component = 'operator' LIMIT 1",
                (str(op[0]),),
            ).fetchone()
            if cd is None:
                continue
            if cd[0] != "applied" or cd[1] != target_hex or cd[2] != target_hex:
                drifted.append(slug)
        return tuple(drifted)
    finally:
        conn.close()


def _record_operator_deployment_release_sqlite(
    admin_db: Path,
    slug: str,
    release_id: str,
    release_tag: str,
    image_digest: str,
) -> bool:
    assert_not_symlinked(admin_db)
    conn = sqlite3.connect(str(admin_db), timeout=10.0, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        rel = conn.execute(
            "SELECT 1 FROM qualified_releases "
            "WHERE release_id = ? AND component = 'operator' AND state = 'qualified' LIMIT 1",
            (release_id,),
        ).fetchone()
        if rel is None:
            raise HostOperationError(
                f"Operator release {release_id!r} is not qualified in admin.sqlite"
            )
        op = conn.execute(
            "SELECT operator_id FROM operators "
            "WHERE workspace_slug = ? AND desired_access != 'retired' "
            "  AND setup_state NOT IN ('retired', 'pending', 'preparing') "
            "LIMIT 1",
            (slug,),
        ).fetchone()
        if op is None or _operator_has_active_provisioning_job(conn, str(op[0])):
            conn.execute("COMMIT")
            return False
        cd = conn.execute(
            "SELECT component_deployment_id, desired_release_id, observed_release_id, state "
            "FROM component_deployments "
            "WHERE operator_id = ? AND component = 'operator' LIMIT 1",
            (str(op[0]),),
        ).fetchone()
        if cd is None or (cd[1] == release_id and cd[2] == release_id and cd[3] == "applied"):
            conn.execute("COMMIT")
            return False
        digest12 = image_digest.removeprefix("sha256:")[:12]
        obs_ref = f"epm-ctl:{release_tag}:{digest12}"
        now_ms = int(time.time() * 1000)
        conn.execute(
            "UPDATE component_deployments "
            "SET desired_release_id = ?, observed_release_id = ?, state = 'applied', "
            "    observation_ref = ?, observed_at = ?, revision = revision + 1 "
            "WHERE component_deployment_id = ?",
            (release_id, release_id, obs_ref, now_ms, str(cd[0])),
        )
        conn.execute("COMMIT")
        return True
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


@dataclass(frozen=True)
class SystemHostPaths:
    python_bin: Path = Path("/opt/epm/host-agent/bin/python")
    onboarding_python_bin: Path = DEFAULT_ONBOARDING_PYTHON
    cleanup_script: Path = Path("/opt/epm/releases/current/scripts/pilot0_release_cleanup.py")
    operator_registry: Path = Path("/etc/epm/pilot0-operators/registry.json")
    host_services_config: Path = Path("/etc/epm/host-services.json")
    shared_registration: Path = DEFAULT_SHARED_REGISTRATION


class SystemHostOperations:
    """Production Linux host operations used by epm-ctl-host on GCE VMs."""

    def __init__(self, paths: SystemHostPaths = SystemHostPaths()) -> None:
        self._python_bin = paths.python_bin
        self._onboarding_python_bin = paths.onboarding_python_bin
        self._cleanup_script = paths.cleanup_script
        self._operator_registry = paths.operator_registry
        self._host_services_config = paths.host_services_config
        self._shared_registration = paths.shared_registration

    def read_mount_uuid(self, mount_point: Path) -> str:
        proc = _run_cmd(["findmnt", "-no", "UUID", str(mount_point)], timeout=15)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise HostOperationError(
                f"Unable to read filesystem UUID for {mount_point}: {proc.stderr.strip()}"
            )
        return proc.stdout.strip()

    def disk_free_bytes(self, path: Path) -> int:
        return shutil.disk_usage(path).free

    def inspect_docker_image_id(self, ref_or_digest: str) -> str | None:
        proc = _run_cmd(
            ["docker", "image", "inspect", "--format", "{{.Id}}", ref_or_digest], timeout=30
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return normalize_sha256_digest(proc.stdout.strip())

    def pull_docker_image(self, ref: str) -> str:
        proc = _run_cmd(["docker", "pull", ref], timeout=600)
        if proc.returncode != 0:
            raise HostOperationError(f"docker pull {ref} failed: {proc.stderr.strip()}")
        image_id = self.inspect_docker_image_id(ref)
        if image_id is None:
            raise HostOperationError(f"Pulled image {ref} could not be inspected")
        return image_id

    def tag_docker_image(self, image_digest: str, tag_ref: str) -> None:
        proc = _run_cmd(["docker", "tag", image_digest, tag_ref], timeout=30)
        if proc.returncode != 0:
            raise HostOperationError(
                f"docker tag {image_digest} {tag_ref} failed: {proc.stderr.strip()}"
            )

    def load_docker_archive(self, archive_path: Path) -> None:
        assert_not_symlinked(archive_path)
        proc = _run_cmd(["docker", "load", "-i", str(archive_path)], timeout=600)
        if proc.returncode != 0:
            raise HostOperationError(f"docker load {archive_path} failed: {proc.stderr.strip()}")

    def list_containers(self) -> tuple[LiveContainer, ...]:
        """O(1)-subprocess batched container inventory recognizing unnamed Admin containers."""
        admin_cid = _read_shared_admin_container_id(self._shared_registration)
        ids_proc = _run_cmd(["docker", "ps", "-aq", "--no-trunc"], timeout=30)
        if ids_proc.returncode != 0:
            raise HostOperationError(f"docker ps failed: {ids_proc.stderr.strip()}")
        ids = [line.strip() for line in ids_proc.stdout.splitlines() if line.strip()]
        if not ids:
            return ()
        insp = _run_cmd(
            [
                "docker",
                "inspect",
                "--format",
                "{{.Id}}\t{{.Name}}\t{{.Image}}\t{{.State.Running}}",
                *ids,
            ],
            timeout=30,
        )
        if insp.returncode != 0:
            raise HostOperationError(f"docker inspect failed: {insp.stderr.strip()}")
        return _parse_batched_container_inspect(insp.stdout, admin_cid)

    def systemctl_is_active(self, unit: str) -> bool:
        proc = _run_cmd(["systemctl", "is-active", "--quiet", unit], timeout=15)
        return proc.returncode == 0

    def systemctl_daemon_reload(self) -> None:
        proc = _run_cmd(["systemctl", "daemon-reload"], timeout=30)
        if proc.returncode != 0:
            raise HostOperationError(f"systemctl daemon-reload failed: {proc.stderr.strip()}")

    def systemctl_restart(self, unit: str) -> None:
        if unit in FORBIDDEN_WITH_ACTIVE_IDENTITY and self.systemctl_is_active(
            "epm-h03-identity.service"
        ):
            raise HostOperationError(
                f"Refusing to start/restart {unit} while epm-h03-identity.service is active"
            )
        proc = _run_cmd(["systemctl", "restart", unit], timeout=120)
        if proc.returncode != 0:
            raise HostOperationError(f"systemctl restart {unit} failed: {proc.stderr.strip()}")

    def systemctl_stop(self, unit: str) -> None:
        proc = _run_cmd(["systemctl", "stop", unit], timeout=60)
        if proc.returncode != 0:
            raise HostOperationError(f"systemctl stop {unit} failed: {proc.stderr.strip()}")

    def check_container_health_ready(
        self, container_ref: str, *, require_zero_degraded: bool
    ) -> tuple[bool, str]:
        """Probe container loopback http://127.0.0.1:8081/health/ready via docker exec."""
        deadline = time.monotonic() + 60.0
        last_error = "no response"
        while time.monotonic() < deadline:
            proc = _run_cmd(
                [
                    "docker",
                    "exec",
                    container_ref,
                    "/opt/epm/venv/bin/python",
                    "-I",
                    "-c",
                    CONTAINER_HEALTH_PROBE_PY,
                ],
                timeout=15,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                ok, detail = _evaluate_health_probe_output(
                    proc.stdout.strip(), require_zero_degraded=require_zero_degraded
                )
                if ok:
                    return True, detail
                last_error = detail
            else:
                last_error = proc.stderr.strip() or proc.stdout.strip() or "docker exec failed"
            time.sleep(2.0)
        return False, last_error

    def verify_admin_control_backup(
        self, admin_recovery_db: Path, max_age_seconds: int
    ) -> BackupFreshnessStatus:
        return _inspect_control_backup_db(admin_recovery_db, max_age_seconds)

    def run_operator_backup(self, slug: str, releases_current: Path) -> tuple[bool, str]:
        runner = releases_current / "gcp" / "operator_backup_runner.py"
        proc = _run_cmd([str(self._python_bin), "-B", str(runner), "--slug", slug], timeout=300)
        if proc.returncode != 0:
            return False, (proc.stderr.strip() or proc.stdout.strip() or "backup runner failed")
        return True, proc.stdout.strip() or "verified"

    def roll_operator_container(
        self, slug: str, image_digest: str, host_spec: TargetHostSpec, releases_current: Path
    ) -> None:
        del host_spec
        entry = _load_operator_registry_entry(self._operator_registry, slug)
        operator_id = str(entry["operator_id"])
        op_ip = str(entry["ip"])
        ctr_name = f"epm-op-{slug}"
        unit = f"epm-pilot0-operator@{slug}.service"
        if self.systemctl_is_active(unit):
            self.systemctl_stop(unit)
        _run_cmd(["docker", "rm", "-f", ctr_name], timeout=60)
        stale_sock = Path(f"/run/epm-operator-sockets/{operator_id}/{operator_id}.sock")
        stale_sock.unlink(missing_ok=True)
        _ensure_dir_0755(Path("/run/epm-notices"))
        create_args = _build_operator_create_cmd(
            OperatorRollSpec(
                ctr_name=ctr_name,
                slug=slug,
                op_ip=op_ip,
                operator_id=operator_id,
                image_id=image_digest,
            ),
            self._host_services_config,
        )
        proc = _run_cmd(create_args, timeout=180)
        if proc.returncode != 0:
            raise HostOperationError(
                f"Failed to recreate operator {slug} ({image_digest}): {proc.stderr.strip()}"
            )
        runner = releases_current / "gcp" / "operator_backup_runner.py"
        reg = _run_cmd(
            [str(self._python_bin), "-B", str(runner), "--slug", slug, "--register-service"],
            timeout=120,
        )
        if reg.returncode != 0:
            _run_cmd(["docker", "rm", "-f", ctr_name], timeout=30)
            raise HostOperationError(
                f"Failed to register/start operator service {slug}: {reg.stderr.strip()}"
            )

    def register_qualified_release(
        self, admin_db: Path, manifest: ReleaseManifest, host_spec: TargetHostSpec
    ) -> tuple[str | None, bool]:
        if manifest.operator_image is None or not admin_db.is_file():
            return None, False
        digest_hex = manifest.operator_image.digest.removeprefix("sha256:")
        artifact_ref = f"{host_spec.host.image_prefix}-operator:{manifest.release_tag}"
        qualification_ref = f"{host_spec.target}:{manifest.release_tag}"
        if os.geteuid() == 0:
            try:
                return _register_qualified_release_sqlite(
                    admin_db, digest_hex, artifact_ref, qualification_ref
                )
            finally:
                _restore_central_sqlite_ownership(admin_db)
        return _register_qualified_release_sqlite(
            admin_db, digest_hex, artifact_ref, qualification_ref
        )

    def find_operator_catalog_drift_slugs(
        self,
        admin_db: Path,
        running_in_sync_slugs: tuple[str, ...],
        target_digest: str | None,
    ) -> tuple[str, ...]:
        return _find_operator_catalog_drift_sqlite(admin_db, running_in_sync_slugs, target_digest)

    def record_operator_deployment_release(
        self,
        admin_db: Path,
        slug: str,
        release_id: str | None,
        release_tag: str,
        image_digest: str,
    ) -> bool:
        if not release_id or not admin_db.is_file():
            return False
        if os.geteuid() == 0:
            try:
                return _record_operator_deployment_release_sqlite(
                    admin_db, slug, release_id, release_tag, image_digest
                )
            finally:
                _restore_central_sqlite_ownership(admin_db)
        return _record_operator_deployment_release_sqlite(
            admin_db, slug, release_id, release_tag, image_digest
        )

    def count_live_operators(self, admin_db: Path) -> int:
        if not admin_db.is_file():
            return 0
        conn = _open_readonly_sqlite(admin_db)
        try:
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "operators" not in tables:
                return 0
            row = conn.execute(
                "SELECT COUNT(*) FROM operators "
                "WHERE desired_access != 'retired' AND setup_state != 'retired'"
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()

    def verify_service_runtime(self, releases_current: Path) -> tuple[bool, str]:
        """Verify active shared runtime via verify-shared without triggering deny-only containment."""
        if not self.systemctl_is_active("epm-h03-identity.service"):
            return False, "epm-h03-identity.service is not active"
        assert_not_symlinked(DEFAULT_SHARED_SERVICES_CONFIG)
        if not DEFAULT_SHARED_SERVICES_CONFIG.is_file():
            return False, f"missing shared runtime config {DEFAULT_SHARED_SERVICES_CONFIG}"
        env = dict(os.environ, PYTHONPATH=str(releases_current))
        proc = _run_cmd(
            [
                str(self._python_bin),
                "-B",
                "-m",
                "app.modules.host_agent.infrastructure.service_runtime",
                "verify-shared",
                "--config",
                str(DEFAULT_SHARED_SERVICES_CONFIG),
            ],
            timeout=60,
            env=env,
        )
        if proc.returncode == 0:
            return True, "ok"
        if DEFAULT_PILOT0_REGISTRY.is_file():
            fallback = _run_cmd(
                [
                    str(self._python_bin),
                    "-B",
                    "-m",
                    "app.modules.host_agent.infrastructure.pilot0_shared_verify",
                    "--config",
                    str(DEFAULT_SHARED_SERVICES_CONFIG),
                    "--registry",
                    str(DEFAULT_PILOT0_REGISTRY),
                ],
                timeout=60,
                env=env,
            )
            if fallback.returncode == 0:
                return True, "ok (pilot0 operator rules verified)"
            return (
                False,
                fallback.stderr.strip() or fallback.stdout.strip() or "verify-shared failed",
            )
        return False, proc.stderr.strip() or proc.stdout.strip() or "verify-shared failed"

    def run_cleanup(self, *, apply: bool, extra_keep: tuple[str, ...]) -> str:
        script = self._cleanup_script
        if not script.is_file():
            raise HostOperationError(f"Cleanup script missing: {script}")
        if not apply:
            cmd = [str(self._python_bin), "-I", str(script), "inspect", "--json"]
            for pin in extra_keep:
                cmd.extend(["--keep", pin])
            proc = _run_cmd(cmd, timeout=120)
            if proc.returncode != 0:
                raise HostOperationError(f"Cleanup inspect failed: {proc.stderr.strip()}")
            return proc.stdout
        outputs: list[str] = []
        for sub in (
            ["remove-containers", "--all-stopped"],
            ["remove-images", "--all-removable"],
            ["remove-releases", "--all-unreferenced"],
            ["remove-venvs", "--all-unreferenced"],
        ):
            cmd = [str(self._python_bin), "-I", str(script), *sub]
            if sub[0] == "remove-images":
                for pin in extra_keep:
                    cmd.extend(["--keep", pin])
            proc = _run_cmd(cmd, timeout=300)
            if proc.returncode != 0:
                raise HostOperationError(f"Cleanup {sub[0]} failed: {proc.stderr.strip()}")
            outputs.append(proc.stdout.strip())
        return "\n".join(line for line in outputs if line)

    def ensure_bundle_archive(
        self,
        manifest: ReleaseManifest,
        bundle_archive_path: Path | None,
        *,
        cache_dir: Path = Path("/var/cache/epm/bundles"),
    ) -> Path:
        if bundle_archive_path is not None:
            assert_not_symlinked(bundle_archive_path)
            if not bundle_archive_path.is_file():
                raise HostOperationError(f"Bundle archive missing: {bundle_archive_path}")
            return bundle_archive_path
        if manifest.host_bundle is None:
            raise HostOperationError("Release manifest has no host_bundle reference")
        expected_sha = manifest.host_bundle.sha256
        location, project, repo, package, version, filename = _parse_generic_artifact_ref(
            manifest.host_bundle.ref,
            default_filename=f"epm-host-bundle-{manifest.release_tag}.tar.gz",
        )
        dest = cache_dir / filename
        assert_not_symlinked(dest)
        if dest.is_file() and sha256(dest.read_bytes()).hexdigest() == expected_sha:
            return dest
        _ensure_dir_0755(dest.parent)
        tmp_dir = Path(tempfile.mkdtemp(prefix=".bundle-dl-", dir=dest.parent))
        try:
            proc = _run_cmd(
                [
                    "gcloud",
                    "artifacts",
                    "generic",
                    "download",
                    f"--project={project}",
                    f"--location={location}",
                    f"--repository={repo}",
                    f"--package={package}",
                    f"--version={version}",
                    f"--name={filename}",
                    f"--destination={tmp_dir}",
                ],
                timeout=300,
            )
            downloaded = tmp_dir / filename
            if proc.returncode != 0 or not downloaded.is_file():
                raise HostOperationError(
                    f"Failed to download host bundle {manifest.host_bundle.ref}: "
                    f"{proc.stderr.strip()}"
                )
            actual_sha = sha256(downloaded.read_bytes()).hexdigest()
            if actual_sha != expected_sha:
                raise HostOperationError(
                    f"Downloaded host bundle SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
                )
            os.chmod(downloaded, 0o644)
            os.replace(downloaded, dest)
            fsync_directory(dest.parent)
            return dest
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def zero_op_reset_and_seed(
        self, host_spec: TargetHostSpec, manifest: ReleaseManifest, releases_current: Path
    ) -> None:
        del manifest
        for role in ONBOARDING_SERVICE_ROLES:
            unit = f"epm-h07-{role}.service"
            if self.systemctl_is_active(unit):
                self.systemctl_stop(unit)
        onboarding_script = releases_current / "gcp" / "candidate_onboarding.py"
        if onboarding_script.is_file() and Path(host_spec.host.onboarding_config).is_file():
            env = dict(os.environ, PYTHONPATH=str(releases_current))
            proc = _run_cmd(
                [
                    str(self._onboarding_python_bin),
                    "-B",
                    str(onboarding_script),
                    "--config",
                    host_spec.host.onboarding_config,
                    "bootstrap",
                ],
                timeout=180,
                env=env,
            )
            if proc.returncode != 0:
                raise HostOperationError(
                    f"Zero-op onboarding bootstrap failed: {proc.stderr.strip()}"
                )


def _restore_central_sqlite_ownership(admin_db: Path) -> None:
    """Keep admin.sqlite and any SQLite sidecar files owned by CENTRAL_UID (65532:65532).

    `/srv/epm/data/host` is `0700 root:root`, so UID 65532 cannot traverse it from the host
    namespace (SQLite's unixFullPathname walks every ancestor). Performing the short
    BEGIN IMMEDIATE write as root and restoring 65532:65532 ownership preserves the
    0700 host/ directory boundary without leaving root-owned WAL/SHM sidecars.
    """
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(f"{admin_db}{suffix}")
        if candidate.exists() and not candidate.is_symlink():
            os.chown(candidate, CENTRAL_UID, CENTRAL_UID)
            os.chmod(candidate, 0o600)


def _parse_batched_container_inspect(
    stdout: str, admin_cid: str | None
) -> tuple[LiveContainer, ...]:
    containers: list[LiveContainer] = []
    for line in stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        cid, raw_name, raw_image, raw_running = parts
        name = raw_name.lstrip("/")
        image_id = normalize_sha256_digest(raw_image) if raw_image.strip() else ""
        is_admin = bool(admin_cid and (cid == admin_cid or cid.startswith(admin_cid)))
        containers.append(
            LiveContainer(
                name=name,
                container_id=cid,
                image_id=image_id,
                running=(raw_running.strip().lower() == "true"),
                role_hint="admin" if is_admin else None,
            )
        )
    return tuple(containers)


def _evaluate_health_probe_output(
    raw_stdout: str, *, require_zero_degraded: bool
) -> tuple[bool, str]:
    try:
        outer = json.loads(raw_stdout)
    except json.JSONDecodeError as exc:
        return False, f"malformed probe JSON: {exc}"
    status = outer.get("status")
    if status != 200:
        return False, f"HTTP {status}"
    if not require_zero_degraded:
        return True, "ok"
    try:
        payload = json.loads(str(outer.get("body", "")))
    except json.JSONDecodeError as exc:
        return False, f"malformed health body: {exc}"
    degraded = payload.get("degradedModules", [])
    if payload.get("status") == "ready" and degraded == []:
        return True, "ready (0 degraded modules)"
    return False, f"status={payload.get('status')!r} degradedModules={degraded!r}"


def _load_operator_registry_entry(registry_path: Path, slug: str) -> dict[str, object]:
    assert_not_symlinked(registry_path)
    if not registry_path.is_file():
        raise HostOperationError(f"Operator registry not found: {registry_path}")
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    operators = data.get("operators") if isinstance(data, dict) else None
    if not isinstance(operators, dict):
        raise HostOperationError(f"Malformed operator registry: {registry_path}")
    for entry in operators.values():
        if isinstance(entry, dict) and entry.get("workspace_slug") == slug:
            return entry
    raise HostOperationError(f"Operator slug {slug!r} not found in {registry_path}")


def _resolve_export_spool(host_services_config: Path) -> tuple[Path, int]:
    spool_path = Path("/srv/epm/export-spool")
    spool_gid: int | None = None
    if host_services_config.is_file() and not host_services_config.is_symlink():
        data = json.loads(host_services_config.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            layout = data.get("layout")
            if isinstance(layout, dict) and isinstance(layout.get("export_spool"), str):
                spool_path = Path(layout["export_spool"])
            gid = data.get("export_spool_gid")
            if isinstance(gid, int) and gid > 0:
                spool_gid = gid
    if spool_gid is None:
        try:
            spool_gid = grp.getgrnam(EXPORT_SPOOL_GROUP).gr_gid
        except KeyError:
            spool_gid = 945
    assert_not_symlinked(spool_path)
    if not spool_path.is_dir():
        raise HostOperationError(f"Required export spool directory missing: {spool_path}")
    return spool_path, spool_gid


def _build_operator_create_cmd(
    spec: OperatorRollSpec,
    host_services_config: Path,
) -> list[str]:
    """Build docker create command matching launch_operator.build_docker_create_args exactly."""
    spool_path, spool_gid = _resolve_export_spool(host_services_config)
    op_dir = f"/etc/epm/pilot0-operators/{spec.operator_id}"
    return [
        "docker",
        "create",
        "--name",
        spec.ctr_name,
        "--restart",
        "no",
        "--pull",
        "never",
        "--user",
        f"{CENTRAL_UID}:{CENTRAL_UID}",
        "--group-add",
        str(spool_gid),
        "--network",
        f"epm-op-{spec.slug}",
        "--ip",
        spec.op_ip,
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,noexec,size=32m",
        "--mount",
        f"type=bind,source={op_dir},target=/control,readonly",
        "--mount",
        f"type=bind,source=/srv/epm/data/workspace/{spec.operator_id},target=/data/workspace",
        "--mount",
        f"type=bind,source=/srv/epm/data/control/{spec.operator_id},target=/data/control",
        "--mount",
        f"type=bind,source=/srv/epm/data/scratch/{spec.operator_id},target=/data/scratch",
        "--mount",
        f"type=bind,source={spool_path},target=/srv/epm/export-spool",
        "--mount",
        "type=bind,source=/run/epm-notices,target=/run/epm,readonly",
        "--mount",
        "type=bind,source=/run/epm-central-identity,target=/run/epm-central-identity",
        "--mount",
        f"type=bind,source=/run/epm-operator-sockets/{spec.operator_id},target=/run/epm-identity-sockets",
        "--entrypoint",
        "/bin/sh",
        spec.image_id,
        "-ec",
        OPERATOR_ENTRY_CMD,
    ]


def _parse_generic_artifact_ref(
    ref: str, *, default_filename: str = ""
) -> tuple[str, str, str, str, str, str]:
    """Parse PR 2 `ar-generic://<loc>/<proj>/<repo>/<pkg>/<ver>/<file>` or legacy generic ref."""
    if ref.startswith("local://"):
        raise HostOperationError(
            f"Local offline bundle ref {ref!r} requires passing --bundle-archive <path>"
        )
    if ref.startswith("ar-generic://"):
        parts = ref.removeprefix("ar-generic://").split("/")
        if len(parts) != 6 or any(not p or p in {".", ".."} for p in parts):
            raise HostOperationError(f"Malformed ar-generic host_bundle ref: {ref!r}")
        return parts[0], parts[1], parts[2], parts[3], parts[4], parts[5]
    parts = ref.split("/")
    if len(parts) != 4 or not parts[0].endswith("-generic.pkg.dev") or ":" not in parts[3]:
        raise HostOperationError(f"Unsupported generic host_bundle ref: {ref!r}")
    location = parts[0].removesuffix("-generic.pkg.dev")
    package, version = parts[3].split(":", 1)
    filename = default_filename or f"{package}-{version}.tar.gz"
    if not all((location, parts[1], parts[2], package, version, filename)):
        raise HostOperationError(f"Incomplete generic host_bundle ref: {ref!r}")
    return location, parts[1], parts[2], package, version, filename


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
