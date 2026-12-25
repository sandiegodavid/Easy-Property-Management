"""Host OS/Docker/systemd/SQLite operations seam and safety primitives for epm-ctl-host."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import fcntl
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
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import uuid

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


class ReconcileLockError(RuntimeError):
    """Raised when /run/epm/reconcile.lock is already held by another process."""


class HostOperationError(RuntimeError):
    """Raised when a host-level Docker, systemd, backup, or verification command fails closed."""


@dataclass(frozen=True)
class OperatorRollSpec:
    ctr_name: str
    slot: int
    op_ip: str
    operator_id: str
    image_id: str


@dataclass(frozen=True)
class LiveContainer:
    name: str
    image_id: str
    running: bool


class HostOperations(Protocol):
    """Dependency-inversion seam for host OS, Docker, systemd, HTTP, and SQLite operations."""

    def read_mount_uuid(self, mount_point: Path) -> str: ...
    def disk_free_bytes(self, path: Path) -> int: ...
    def inspect_docker_image_id(self, ref_or_digest: str) -> str | None: ...
    def pull_docker_image(self, ref: str) -> str: ...
    def load_docker_archive(self, archive_path: Path) -> None: ...
    def list_containers(self) -> tuple[LiveContainer, ...]: ...
    def systemctl_is_active(self, unit: str) -> bool: ...
    def systemctl_daemon_reload(self) -> None: ...
    def systemctl_restart(self, unit: str) -> None: ...
    def systemctl_stop(self, unit: str) -> None: ...
    def check_health_ready(self, url: str, *, require_zero_degraded: bool) -> tuple[bool, str]: ...
    def verify_admin_control_backup(
        self, admin_recovery_db: Path, max_age_seconds: int
    ) -> BackupFreshnessStatus: ...
    def run_operator_backup(self, slug: str, releases_current: Path) -> tuple[bool, str]: ...
    def roll_operator_container(
        self, slug: str, image_digest: str, host_spec: TargetHostSpec, releases_current: Path
    ) -> None: ...
    def register_qualified_release(
        self, admin_db: Path, manifest: ReleaseManifest, host_spec: TargetHostSpec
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


def _run_cmd(args: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    assert_not_symlinked(db_path)
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)


def _parse_epoch_seconds(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value) / 1000.0 if value > 10_000_000_000 else float(value)
    if isinstance(value, str) and value.strip():
        try:
            return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _select_latest_control_point_sql(cols: set[str]) -> str:
    has_verified = "verified_at" in cols
    if has_verified and "state" in cols:
        return (
            "SELECT verified_at FROM control_recovery_points "
            "WHERE state = 'verified' ORDER BY verified_at DESC LIMIT 1"
        )
    if has_verified:
        return "SELECT verified_at FROM control_recovery_points ORDER BY verified_at DESC LIMIT 1"
    if "state" in cols:
        return (
            "SELECT captured_at FROM control_recovery_points "
            "WHERE state = 'verified' ORDER BY captured_at DESC LIMIT 1"
        )
    return "SELECT captured_at FROM control_recovery_points ORDER BY captured_at DESC LIMIT 1"


def _inspect_control_backup_db(
    admin_recovery_db: Path, max_age_seconds: int
) -> BackupFreshnessStatus:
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
        cols = {
            row[1] for row in conn.execute("PRAGMA table_info(control_recovery_points)").fetchall()
        }
        if not cols:
            return BackupFreshnessStatus(
                admin_control_ok=False,
                admin_control_detail="control_recovery_points table missing",
            )
        query = _select_latest_control_point_sql(cols)
        row = conn.execute(query).fetchone()
    except sqlite3.Error as exc:
        return BackupFreshnessStatus(
            admin_control_ok=False, admin_control_detail=f"query failed: {exc}"
        )
    finally:
        conn.close()

    if row is None or row[0] is None:
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail="no verified control recovery point found",
        )
    point_epoch = _parse_epoch_seconds(row[0])
    if point_epoch is None:
        return BackupFreshnessStatus(
            admin_control_ok=False,
            admin_control_detail=f"unparseable recovery point timestamp: {row[0]!r}",
        )
    age = max(0, int(time.time() - point_epoch))
    ok = age <= max_age_seconds
    detail = f"latest verified control point age={age}s (max={max_age_seconds}s)"
    return BackupFreshnessStatus(
        admin_control_ok=ok, admin_control_age_seconds=age, admin_control_detail=detail
    )


class SystemHostOperations:
    """Production Linux host operations used by epm-ctl-host on GCE VMs."""

    def __init__(
        self,
        *,
        python_bin: Path = Path("/opt/epm/host-agent/bin/python"),
        cleanup_script: Path = Path("/opt/epm/releases/current/scripts/pilot0_release_cleanup.py"),
        operator_registry: Path = Path("/etc/epm/pilot0-operators/registry.json"),
        host_services_config: Path = Path("/etc/epm/host-services.json"),
    ) -> None:
        self._python_bin = python_bin
        self._cleanup_script = cleanup_script
        self._operator_registry = operator_registry
        self._host_services_config = host_services_config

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

    def load_docker_archive(self, archive_path: Path) -> None:
        assert_not_symlinked(archive_path)
        proc = _run_cmd(["docker", "load", "-i", str(archive_path)], timeout=600)
        if proc.returncode != 0:
            raise HostOperationError(f"docker load {archive_path} failed: {proc.stderr.strip()}")

    def list_containers(self) -> tuple[LiveContainer, ...]:
        proc = _run_cmd(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Image}}\t{{.State}}"], timeout=30
        )
        if proc.returncode != 0:
            raise HostOperationError(f"docker ps failed: {proc.stderr.strip()}")
        containers: list[LiveContainer] = []
        for line in proc.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            name, _img, state = parts
            insp = _run_cmd(["docker", "inspect", "--format", "{{.Image}}", name], timeout=15)
            image_id = (
                normalize_sha256_digest(insp.stdout.strip())
                if insp.returncode == 0 and insp.stdout.strip()
                else ""
            )
            containers.append(
                LiveContainer(name=name, image_id=image_id, running=state == "running")
            )
        return tuple(containers)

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
        _run_cmd(["systemctl", "stop", unit], timeout=60)

    def check_health_ready(self, url: str, *, require_zero_degraded: bool) -> tuple[bool, str]:
        deadline = time.monotonic() + 60.0
        last_error = "no response"
        while time.monotonic() < deadline:
            try:
                req = Request(url, headers={"Accept": "application/json"})
                with urlopen(req, timeout=10) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                    if resp.status == 200:
                        if not require_zero_degraded:
                            return True, "ok"
                        payload = json.loads(body)
                        degraded = payload.get("degradedModules", [])
                        if payload.get("status") == "ready" and degraded == []:
                            return True, "ready (0 degraded modules)"
                        last_error = (
                            f"status={payload.get('status')!r} degradedModules={degraded!r}"
                        )
                    else:
                        last_error = f"HTTP {resp.status}"
            except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
                last_error = str(exc)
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
        slot = int(entry["slot"])
        op_ip = str(entry["ip"])
        ctr_name = f"epm-op-{slug}"
        unit = f"epm-pilot0-operator@{slug}.service"
        if self.systemctl_is_active(unit):
            self.systemctl_stop(unit)
        _run_cmd(["docker", "rm", "-f", ctr_name], timeout=60)
        create_args = _build_operator_create_cmd(
            OperatorRollSpec(
                ctr_name=ctr_name,
                slot=slot,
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
            raise HostOperationError(
                f"Failed to register/start operator service {slug}: {reg.stderr.strip()}"
            )

    def register_qualified_release(
        self, admin_db: Path, manifest: ReleaseManifest, host_spec: TargetHostSpec
    ) -> bool:
        if manifest.operator_image is None or not admin_db.is_file():
            return False
        assert_not_symlinked(admin_db)
        digest_hex = manifest.operator_image.digest.removeprefix("sha256:")
        conn = sqlite3.connect(str(admin_db), timeout=10.0)
        try:
            exists = conn.execute(
                "SELECT 1 FROM qualified_releases "
                "WHERE component = 'operator' AND artifact_digest = ? LIMIT 1",
                (digest_hex,),
            ).fetchone()
            if exists is not None:
                return False
            cols = [r[1] for r in conn.execute("PRAGMA table_info(qualified_releases)").fetchall()]
            prev = conn.execute(
                "SELECT * FROM qualified_releases "
                "WHERE component = 'operator' ORDER BY qualified_at DESC LIMIT 1"
            ).fetchone()
            if prev is None:
                return False
            row = dict(zip(cols, prev, strict=True))
            row.update(
                release_id=str(uuid.uuid4()),
                artifact_digest=digest_hex,
                artifact_ref=f"{host_spec.host.image_prefix}-operator:{manifest.release_tag}",
                qualification_ref=f"{host_spec.target}:{manifest.release_tag}",
                state="qualified",
                qualified_at=int(time.time() * 1000),
                revision=1,
            )
            placeholders = ",".join("?" for _ in cols)
            conn.execute(
                f"INSERT INTO qualified_releases ({','.join(cols)}) VALUES ({placeholders})",
                [row[c] for c in cols],
            )
            conn.commit()
            return True
        finally:
            conn.close()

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
        env = dict(os.environ, PYTHONPATH=str(releases_current))
        proc = subprocess.run(
            [
                str(self._python_bin),
                "-B",
                "-m",
                "app.modules.host_agent.infrastructure.service_runtime",
                "verify",
                "--config",
                "/etc/epm/host-services.json",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            return False, proc.stderr.strip() or proc.stdout.strip() or "service_runtime failed"
        return True, "ok"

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
        self, manifest: ReleaseManifest, bundle_archive_path: Path | None
    ) -> Path:
        if bundle_archive_path is not None:
            assert_not_symlinked(bundle_archive_path)
            if not bundle_archive_path.is_file():
                raise HostOperationError(f"Bundle archive missing: {bundle_archive_path}")
            return bundle_archive_path
        if manifest.host_bundle is None:
            raise HostOperationError("Release manifest has no host_bundle reference")
        filename = f"epm-host-bundle-{manifest.release_tag}.tar.gz"
        dest = Path("/var/cache/epm/bundles") / filename
        assert_not_symlinked(dest)
        if dest.is_file():
            return dest
        _ensure_dir_0755(dest.parent)
        location, project, repo, package, version = _parse_generic_artifact_ref(
            manifest.host_bundle.ref
        )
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
            os.replace(downloaded, dest)
            fsync_directory(dest.parent)
            return dest
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def zero_op_reset_and_seed(
        self, host_spec: TargetHostSpec, manifest: ReleaseManifest, releases_current: Path
    ) -> None:
        # Delegate to candidate_onboarding bootstrap after operator wipe on zero-op hosts.
        onboarding_script = releases_current / "gcp" / "candidate_onboarding.py"
        if onboarding_script.is_file() and Path(host_spec.host.onboarding_config).is_file():
            proc = _run_cmd(
                [
                    str(self._python_bin),
                    "-B",
                    str(onboarding_script),
                    "--config",
                    host_spec.host.onboarding_config,
                    "bootstrap",
                ],
                timeout=180,
            )
            if proc.returncode != 0:
                raise HostOperationError(
                    f"Zero-op onboarding bootstrap failed: {proc.stderr.strip()}"
                )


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


def _resolve_export_spool(host_services_config: Path) -> tuple[str, int]:
    spool_path = "/srv/epm/export-spool"
    spool_gid = 945
    if host_services_config.is_file() and not host_services_config.is_symlink():
        data = json.loads(host_services_config.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            layout = data.get("layout")
            if isinstance(layout, dict) and isinstance(layout.get("export_spool"), str):
                spool_path = layout["export_spool"]
            gid = data.get("export_spool_gid")
            if isinstance(gid, int) and gid > 0:
                spool_gid = gid
    return spool_path, spool_gid


def _build_operator_create_cmd(
    spec: OperatorRollSpec,
    host_services_config: Path,
) -> list[str]:
    spool_path, spool_gid = _resolve_export_spool(host_services_config)
    op_dir = f"/etc/epm/pilot0-operators/{spec.operator_id}"
    entry_cmd = (
        "rm -f /run/epm-identity-sockets/*.sock; "
        "mkdir -m 700 /tmp/epm-identity-sockets; "
        "exec /opt/epm/venv/bin/python -B "
        "-m app.modules.hosted_access.infrastructure.operator_entry "
        "--configuration /control/deployment.json "
        "--tls-key /control/tls.key "
        "--tls-certificate /control/tls.pem"
    )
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
        "65532:65532",
        "--group-add",
        str(spool_gid),
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges:true",
        "--network",
        f"epm-op-{spec.slot}",
        "--ip",
        spec.op_ip,
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "-v",
        f"/srv/epm/data/workspace/{spec.operator_id}:/data/workspace:rw",
        "-v",
        f"/srv/epm/data/control/{spec.operator_id}:/data/control:rw",
        "-v",
        f"/srv/epm/data/scratch/{spec.operator_id}:/data/scratch:rw",
        "-v",
        f"{op_dir}:/control:ro",
        "-v",
        f"/run/epm-operator-sockets/{spec.operator_id}:/run/epm-identity-sockets:rw",
        "-v",
        "/run/epm-central-identity:/run/epm-central-identity:ro",
        "-v",
        "/run/epm-backup-proxy:/run/epm-backup-proxy:ro",
        "-v",
        "/run/epm-notices:/run/epm:ro",
        "-v",
        f"{spool_path}:/srv/epm/export-spool:rw",
        "--entrypoint",
        "/bin/sh",
        spec.image_id,
        "-c",
        entry_cmd,
    ]


def _parse_generic_artifact_ref(ref: str) -> tuple[str, str, str, str, str]:
    """Parse '<location>-generic.pkg.dev/<project>/<repo>/<package>:<version>'."""
    parts = ref.split("/")
    if len(parts) != 4 or not parts[0].endswith("-generic.pkg.dev") or ":" not in parts[3]:
        raise HostOperationError(f"Unsupported generic host_bundle ref: {ref!r}")
    location = parts[0].removesuffix("-generic.pkg.dev")
    package, version = parts[3].split(":", 1)
    if not all((location, parts[1], parts[2], package, version)):
        raise HostOperationError(f"Incomplete generic host_bundle ref: {ref!r}")
    return location, parts[1], parts[2], package, version


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
