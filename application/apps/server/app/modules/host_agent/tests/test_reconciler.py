"""Focused tests for epm-ctl PR 4 reconciler, host ops, safety gates, and workstation CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import sqlite3
import stat
import sys
import time

import pytest

from app.modules.host_agent.infrastructure.host_bundle import (
    HostBundleBuildSpec,
    build_host_bundle,
)
from app.modules.host_agent.infrastructure.reconciler import HostReconciler, ReconcilerPaths
from app.modules.host_agent.infrastructure.reconciler_contracts import (
    EXIT_DRIFT,
    EXIT_ERROR,
    EXIT_IDENTITY_MISMATCH,
    EXIT_LOCK_CONTENTION,
    EXIT_OK,
    EXIT_SMOKE_FAILED,
    BackupFreshnessStatus,
    HostReconcileRequest,
    ReconcileResult,
)
from app.modules.host_agent.infrastructure.reconciler_ops import (
    HostOperationError,
    LiveContainer,
    ReconcileLock,
    ReconcileLockError,
    SystemHostOperations,
    _inspect_control_backup_db,
)
from app.modules.host_agent.infrastructure.release_manifest import (
    HostBundlePin,
    ImagePin,
    ReleaseManifest,
    TargetHostSpec,
    load_target_host,
)

APP_ROOT = Path(__file__).resolve().parents[6]
SCRIPTS_DIR = APP_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import epm_ctl  # noqa: E402


@dataclass
class FakeHostOps:
    disk_uuid: str
    images: dict[str, str] = field(default_factory=dict)
    containers: list[LiveContainer] = field(default_factory=list)
    active_units: set[str] = field(default_factory=lambda: {"epm-h03-identity.service"})
    admin_backup_ok: bool = True
    admin_backup_age: int = 120
    operator_backup_ok: dict[str, bool] = field(default_factory=dict)
    health_ok: dict[str, bool] = field(default_factory=dict)
    service_runtime_ok: bool = True
    live_operator_count: int = 2
    bundle_archives: dict[str, Path] = field(default_factory=dict)
    daemon_reloads: int = 0
    restarted_units: list[str] = field(default_factory=list)
    pulled_refs: list[str] = field(default_factory=list)
    loaded_archives: list[Path] = field(default_factory=list)
    backed_up_slugs: list[str] = field(default_factory=list)
    rolled_slugs: list[tuple[str, str]] = field(default_factory=list)
    qualified_tags: list[str] = field(default_factory=list)
    zero_op_calls: int = 0
    cleanup_calls: list[bool] = field(default_factory=list)

    def read_mount_uuid(self, mount_point: Path) -> str:
        del mount_point
        return self.disk_uuid

    def disk_free_bytes(self, path: Path) -> int:
        del path
        return 20 * 1024**3

    def inspect_docker_image_id(self, ref_or_digest: str) -> str | None:
        return self.images.get(ref_or_digest)

    def pull_docker_image(self, ref: str) -> str:
        self.pulled_refs.append(ref)
        digest = self.images.get(f"registry:{ref}")
        if digest is None:
            raise HostOperationError(f"Unknown registry ref: {ref}")
        self.images[digest] = digest
        return digest

    def load_docker_archive(self, archive_path: Path) -> None:
        self.loaded_archives.append(archive_path)

    def list_containers(self) -> tuple[LiveContainer, ...]:
        return tuple(self.containers)

    def systemctl_is_active(self, unit: str) -> bool:
        return unit in self.active_units

    def systemctl_daemon_reload(self) -> None:
        self.daemon_reloads += 1

    def systemctl_restart(self, unit: str) -> None:
        if unit == "epm-ingress-projection.service" and self.systemctl_is_active(
            "epm-h03-identity.service"
        ):
            raise HostOperationError("Refusing deny-only projection while identity is active")
        self.restarted_units.append(unit)
        if unit == "epm-h03-identity.service":
            # Simulate identity restarting admin container with latest pointer digest
            admin_digest = self.images.get("active_admin_after_restart")
            if admin_digest:
                self._set_container_digest("epm-admin", admin_digest)

    def systemctl_stop(self, unit: str) -> None:
        self.active_units.discard(unit)

    def check_health_ready(self, url: str, *, require_zero_degraded: bool) -> tuple[bool, str]:
        del require_zero_degraded
        ok = self.health_ok.get(url, True)
        return (ok, "ready" if ok else "unhealthy")

    def verify_admin_control_backup(
        self, admin_recovery_db: Path, max_age_seconds: int
    ) -> BackupFreshnessStatus:
        del admin_recovery_db, max_age_seconds
        return BackupFreshnessStatus(
            admin_control_ok=self.admin_backup_ok,
            admin_control_age_seconds=self.admin_backup_age if self.admin_backup_ok else 7200,
            admin_control_detail="fresh"
            if self.admin_backup_ok
            else "stale control recovery point",
        )

    def run_operator_backup(self, slug: str, releases_current: Path) -> tuple[bool, str]:
        del releases_current
        self.backed_up_slugs.append(slug)
        ok = self.operator_backup_ok.get(slug, True)
        return (ok, "verified" if ok else "r2 backup failed")

    def roll_operator_container(
        self, slug: str, image_digest: str, host_spec: TargetHostSpec, releases_current: Path
    ) -> None:
        del host_spec, releases_current
        self.rolled_slugs.append((slug, image_digest))
        self._set_container_digest(f"epm-op-{slug}", image_digest)

    def register_qualified_release(
        self, admin_db: Path, manifest: ReleaseManifest, host_spec: TargetHostSpec
    ) -> bool:
        del admin_db, host_spec
        if manifest.release_tag in self.qualified_tags:
            return False
        self.qualified_tags.append(manifest.release_tag)
        return True

    def count_live_operators(self, admin_db: Path) -> int:
        del admin_db
        return self.live_operator_count

    def verify_service_runtime(self, releases_current: Path) -> tuple[bool, str]:
        del releases_current
        return (self.service_runtime_ok, "ok" if self.service_runtime_ok else "runtime error")

    def run_cleanup(self, *, apply: bool, extra_keep: tuple[str, ...]) -> str:
        del extra_keep
        self.cleanup_calls.append(apply)
        return json.dumps({"applied": apply})

    def ensure_bundle_archive(
        self, manifest: ReleaseManifest, bundle_archive_path: Path | None
    ) -> Path:
        if bundle_archive_path is not None:
            return bundle_archive_path
        return self.bundle_archives[manifest.release_tag]

    def zero_op_reset_and_seed(
        self, host_spec: TargetHostSpec, manifest: ReleaseManifest, releases_current: Path
    ) -> None:
        del host_spec, manifest, releases_current
        self.zero_op_calls += 1

    def _set_container_digest(self, name: str, digest: str) -> None:
        self.containers = [
            LiveContainer(name=c.name, image_id=digest, running=True) if c.name == name else c
            for c in self.containers
        ]


def _make_target_spec(tmp_path: Path) -> TargetHostSpec:
    base = load_target_host("pilot0", hosts_dir=APP_ROOT / "deploy" / "hosts")
    etc_dir = tmp_path / "etc" / "epm"
    etc_dir.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "srv" / "epm" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    host_update = base.host.model_copy(
        update={
            "data_mount": str(data_dir),
            "current_release_path": str(etc_dir / "current-release.json"),
            "previous_release_path": str(etc_dir / "previous-release.json"),
            "admin_db": str(data_dir / "admin.sqlite"),
            "admin_recovery_db": str(data_dir / "admin-recovery.sqlite"),
        }
    )
    return base.model_copy(update={"host": host_update})


def _make_paths(tmp_path: Path) -> ReconcilerPaths:
    return ReconcilerPaths(
        systemd_dir=tmp_path / "etc" / "systemd" / "system",
        releases_root=tmp_path / "opt" / "epm" / "releases",
        venvs_root=tmp_path / "opt" / "epm" / "venvs",
        manifest_archive_dir=tmp_path / "etc" / "epm" / "releases",
        lock_path=tmp_path / "run" / "epm" / "reconcile.lock",
        history_path=tmp_path / "var" / "lib" / "epm" / "release-history.jsonl",
        root_fs_path=tmp_path,
    )


def _make_release(
    tmp_path: Path,
    tag: str,
    admin_hex: str,
    op_hex: str,
    *,
    schema_compat: str = "greenfield-v1",
) -> tuple[ReleaseManifest, Path]:
    lock = tmp_path / f"{tag}.lock"
    lock.write_text("fastapi==0.115.0\n", encoding="utf-8")
    archive = tmp_path / f"epm-host-bundle-{tag}.tar.gz"
    built = build_host_bundle(
        HostBundleBuildSpec(
            application_dir=APP_ROOT,
            lock_file=lock,
            output_archive=archive,
            release_tag=tag,
            git_commit="a14369e6",
        )
    )
    manifest = ReleaseManifest(
        release_tag=tag,
        release_ref=f"rel:{tag}",
        created_at="2026-12-25T19:00:00Z",
        git_commit="a14369e6",
        schema_compat=schema_compat,
        admin_image=ImagePin(
            ref=f"us-west1-docker.pkg.dev/p/r/epm-admin@sha256:{admin_hex}",
            digest=f"sha256:{admin_hex}",
        ),
        operator_image=ImagePin(
            ref=f"us-west1-docker.pkg.dev/p/r/epm-operator@sha256:{op_hex}",
            digest=f"sha256:{op_hex}",
        ),
        host_bundle=HostBundlePin(
            ref=f"us-west1-generic.pkg.dev/p/r/epm-host-bundle:{tag}",
            sha256=built.sha256,
            python_lock_sha256=built.manifest.python_lock_sha256,
        ),
        seed_dataset_sha256=built.manifest.seed_dataset_sha256,
    )
    return manifest, archive


def test_full_apply_idempotency_verify_rollback_and_audit_permissions(tmp_path: Path) -> None:
    spec = _make_target_spec(tmp_path)
    paths = _make_paths(tmp_path)
    rel1, arch1 = _make_release(tmp_path, "pilot0-20261224-r1", "1" * 64, "2" * 64)
    rel2, arch2 = _make_release(tmp_path, "pilot0-20261225-r1", "3" * 64, "4" * 64)

    # Plant stale 95-source-inspector.conf drop-in to verify automatic removal
    dropin = paths.systemd_dir / "epm-h03-identity.service.d" / "95-source-inspector.conf"
    dropin.parent.mkdir(parents=True)
    dropin.write_text("[Service]\nExecStart=/old\n", encoding="utf-8")

    ops = FakeHostOps(
        disk_uuid=spec.host.data_disk_uuid,
        images={
            f"registry:{rel1.admin_image.ref}": rel1.admin_image.digest,
            f"registry:{rel1.operator_image.ref}": rel1.operator_image.digest,
            f"registry:{rel2.admin_image.ref}": rel2.admin_image.digest,
            f"registry:{rel2.operator_image.ref}": rel2.operator_image.digest,
            "active_admin_after_restart": rel1.admin_image.digest,
        },
        containers=[
            LiveContainer(name="epm-admin", image_id=f"sha256:{'0' * 64}", running=True),
            LiveContainer(name="epm-op-demo-a", image_id=f"sha256:{'0' * 64}", running=True),
            LiveContainer(name="epm-op-tenant-b", image_id=f"sha256:{'0' * 64}", running=True),
        ],
        bundle_archives={rel1.release_tag: arch1, rel2.release_tag: arch2},
    )
    reconciler = HostReconciler(ops, paths=paths)

    # 1. Plan detects pulls, staging, unit renders, stale drop-in, canary, cohort, and backup gates
    plan_res = reconciler.execute(HostReconcileRequest(verb="plan", target_spec=spec, release=rel1))
    assert plan_res.ok and plan_res.plan is not None
    assert plan_res.plan.daemon_reload_needed is True
    assert plan_res.plan.canary_slug == "demo-a"
    assert plan_res.plan.cohort_slugs == ("tenant-b",)
    assert len(plan_res.plan.backup_gates) == 3

    # 2. Canary apply converges units, removes stale drop-in, backs up & rolls demo-a only
    res1 = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="canary")
    )
    assert res1.ok and res1.awaiting_canary_smoke is True
    assert res1.canary_rolled == "demo-a"
    assert res1.remaining_cohort_slugs == ("tenant-b",)
    assert not dropin.exists()
    assert ops.daemon_reloads == 1
    assert ops.backed_up_slugs == ["demo-a"]
    assert "epm-ingress-projection.service" not in ops.restarted_units

    # 3. Cohort apply rolls tenant-b (0 additional daemon-reloads!)
    res1_cohort = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="cohort")
    )
    assert res1_cohort.ok and res1_cohort.cohort_rolled == ("tenant-b",)
    assert ops.daemon_reloads == 1
    assert ops.backed_up_slugs == ["demo-a", "tenant-b"]

    # 4. Verify asserts zero drift
    ver1 = reconciler.execute(HostReconcileRequest(verb="verify", target_spec=spec))
    assert ver1.ok and ver1.exit_code == EXIT_OK and ver1.drift_reasons == ()

    # 5. Idempotent re-apply produces 0 writes, 0 reloads, 0 restarts
    restarts_before = len(ops.restarted_units)
    noop = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="all")
    )
    assert noop.ok and noop.changed_items == () and noop.daemon_reloaded is False
    assert len(ops.restarted_units) == restarts_before

    # 6. Upgrade to rel2 (0 daemon-reloads because systemd units are already on /releases/current!)
    ops.images["active_admin_after_restart"] = rel2.admin_image.digest
    res2 = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel2, phase="all")
    )
    assert res2.ok and ops.daemon_reloads == 1

    # 7. Rollback restores rel1 and passes verify
    ops.images["active_admin_after_restart"] = rel1.admin_image.digest
    rb = reconciler.execute(HostReconcileRequest(verb="rollback", target_spec=spec))
    assert rb.ok and rb.to_tag == rel1.release_tag and rb.drift_reasons == ()

    # 8. Audit trail file is 0600 and contains structured JSONL events
    assert stat.S_IMODE(paths.history_path.stat().st_mode) == 0o600
    events = [json.loads(line) for line in paths.history_path.read_text().splitlines()]
    assert len(events) >= 4
    assert events[-1]["verb"] == "rollback" and events[-1]["to_tag"] == rel1.release_tag


def test_fail_closed_gates_uuid_lock_backup_schema_and_ingress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _make_target_spec(tmp_path)
    paths = _make_paths(tmp_path)
    rel1, arch1 = _make_release(tmp_path, "pilot0-20261224-r1", "1" * 64, "2" * 64)
    rel_v2, arch_v2 = _make_release(
        tmp_path, "pilot0-20261225-r1", "3" * 64, "4" * 64, schema_compat="v2-breaking"
    )
    ops = FakeHostOps(
        disk_uuid="wrong-uuid-0000-0000-0000-000000000000",
        images={
            rel1.admin_image.digest: rel1.admin_image.digest,
            rel1.operator_image.digest: rel1.operator_image.digest,
            rel_v2.admin_image.digest: rel_v2.admin_image.digest,
            rel_v2.operator_image.digest: rel_v2.operator_image.digest,
        },
        containers=[
            LiveContainer(name="epm-admin", image_id=f"sha256:{'0' * 64}", running=True),
            LiveContainer(name="epm-op-demo-a", image_id=f"sha256:{'0' * 64}", running=True),
        ],
        bundle_archives={rel1.release_tag: arch1, rel_v2.release_tag: arch_v2},
    )
    reconciler = HostReconciler(ops, paths=paths)

    # 1. Disk UUID mismatch aborts with exit code 3 before touching anything
    bad_uuid = reconciler.execute(HostReconcileRequest(verb="inspect", target_spec=spec))
    assert bad_uuid.exit_code == EXIT_IDENTITY_MISMATCH
    ops.disk_uuid = spec.host.data_disk_uuid

    # 2. Exclusive flock contention aborts with exit code 4
    with ReconcileLock(paths.lock_path):
        locked = reconciler.execute(
            HostReconcileRequest(verb="apply", target_spec=spec, release=rel1)
        )
        assert locked.exit_code == EXIT_LOCK_CONTENTION
        with pytest.raises(ReconcileLockError):
            with ReconcileLock(paths.lock_path):
                pass

    # 3. Stale Admin control backup blocks Admin restart fail-closed
    ops.admin_backup_ok = False
    no_admin_bk = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="all")
    )
    assert not no_admin_bk.ok and "control recovery point" in no_admin_bk.message
    assert ops.restarted_units == []
    ops.admin_backup_ok = True

    # 4. Failed Operator backup blocks Operator restart fail-closed
    ops.operator_backup_ok["demo-a"] = False
    ops.images["active_admin_after_restart"] = rel1.admin_image.digest
    no_op_bk = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="canary")
    )
    assert not no_op_bk.ok and "off-host backup gate failed" in no_op_bk.message
    assert ops.rolled_slugs == []
    ops.operator_backup_ok["demo-a"] = True

    # Retry converges cleanly after transient operator backup failure (interrupted-apply retry!)
    retry = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="canary")
    )
    assert retry.ok and retry.canary_rolled == "demo-a"

    # 5. Incompatible schema_compat refused while live operators exist
    bad_schema = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel_v2, phase="all")
    )
    assert not bad_schema.ok and "Incompatible schema_compat" in bad_schema.message

    # 6. Zero-op redeploy refused without exact typed confirmation token
    bad_zero_op = reconciler.execute(
        HostReconcileRequest(
            verb="apply",
            target_spec=spec,
            release=rel_v2,
            mode="redeploy-zero-op",
            confirm_zero_op_token="WRONG TOKEN",
        )
    )
    assert not bad_zero_op.ok and "DELETE PILOT0 OPERATORS" in bad_zero_op.message

    # 7. Verify detects live container drift with exit code 2
    ops.containers[0] = LiveContainer(name="epm-admin", image_id=f"sha256:{'9' * 64}", running=True)
    drifted = reconciler.execute(HostReconcileRequest(verb="verify", target_spec=spec))
    assert not drifted.ok and drifted.exit_code == EXIT_DRIFT and drifted.drift_reasons

    # 8. SystemHostOperations refuses deny-only epm-ingress-projection while identity is active
    sys_ops = SystemHostOperations()
    monkeypatch.setattr(
        sys_ops, "systemctl_is_active", lambda unit: unit == "epm-h03-identity.service"
    )
    with pytest.raises(HostOperationError, match="Refusing to start/restart"):
        sys_ops.systemctl_restart("epm-ingress-projection.service")


def test_admin_recovery_sqlite_freshness_inspection(tmp_path: Path) -> None:
    db = tmp_path / "admin-recovery.sqlite"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE control_recovery_points "
        "(point_id TEXT PRIMARY KEY, state TEXT, captured_at INTEGER, verified_at INTEGER)"
    )
    now_ms = int(time.time() * 1000)
    conn.execute(
        "INSERT INTO control_recovery_points VALUES ('p1', 'verified', ?, ?)",
        (now_ms - 65_000, now_ms - 60_000),
    )
    conn.commit()
    conn.close()

    fresh = _inspect_control_backup_db(db, max_age_seconds=900)
    assert fresh.admin_control_ok is True
    assert fresh.admin_control_age_seconds is not None and fresh.admin_control_age_seconds < 120

    stale = _inspect_control_backup_db(db, max_age_seconds=10)
    assert stale.admin_control_ok is False

    admin_db = tmp_path / "admin.sqlite"
    aconn = sqlite3.connect(str(admin_db))
    aconn.execute(
        "CREATE TABLE operators (operator_id TEXT PRIMARY KEY, desired_access TEXT, setup_state TEXT)"
    )
    aconn.execute("INSERT INTO operators VALUES ('op-1', 'enabled', 'active')")
    aconn.execute("INSERT INTO operators VALUES ('op-2', 'retired', 'retired')")
    aconn.commit()
    aconn.close()
    assert SystemHostOperations().count_live_operators(admin_db) == 1


class _FakeTransport:
    def __init__(self, instance_id: str, *, smoke_ok: bool) -> None:
        self.instance_id = instance_id
        self.smoke_ok = smoke_ok
        self.sent_requests: list[HostReconcileRequest] = []
        self.smoke_calls: list[str] = []

    def fetch_vm_instance_id(self, spec: TargetHostSpec) -> str:
        del spec
        return self.instance_id

    def send_host_request(
        self, spec: TargetHostSpec, request: HostReconcileRequest
    ) -> ReconcileResult:
        self.sent_requests.append(request)
        if request.verb == "apply" and request.phase == "canary":
            return ReconcileResult(
                ok=True,
                exit_code=EXIT_OK,
                verb="apply",
                target=spec.target,
                to_tag=request.release.release_tag if request.release else None,
                canary_rolled="demo-a",
                remaining_cohort_slugs=("tenant-b",),
                awaiting_canary_smoke=True,
                message="Canary rolled",
            )
        return ReconcileResult(
            ok=True,
            exit_code=EXIT_OK,
            verb=request.verb,
            target=spec.target,
            cohort_rolled=("tenant-b",) if request.phase == "cohort" else (),
            message="ok",
        )

    def run_canary_smoke(
        self, spec: TargetHostSpec, canary_slug: str, storage_state: Path | None
    ) -> tuple[bool, str]:
        del spec, storage_state
        self.smoke_calls.append(canary_slug)
        return (self.smoke_ok, "5/5 passed" if self.smoke_ok else "SMOKE-03 failed")


def test_epm_ctl_cli_instance_fence_and_canary_smoke_halt(tmp_path: Path, capsys) -> None:
    rel, _arch = _make_release(tmp_path, "pilot0-20261225-r1", "1" * 64, "2" * 64)
    rel_file = tmp_path / "release.json"
    rel_file.write_text(rel.model_dump_json(indent=2), encoding="utf-8")
    hosts_dir = APP_ROOT / "deploy" / "hosts"

    # 1. Wrong GCP VM instance ID aborts with exit code 3 before SSH
    bad_transport = _FakeTransport("9999999999999999999", smoke_ok=True)
    rc_bad = epm_ctl.run_cli(
        ["inspect", "--target", "pilot0", "--json"],
        transport=bad_transport,
        hosts_dir=hosts_dir,
    )
    assert rc_bad == EXIT_IDENTITY_MISMATCH
    assert bad_transport.sent_requests == []
    capsys.readouterr()

    # 2. Canary SMOKE failure halts cohort rollout with exit code 5 and prints rollback command
    pilot0 = load_target_host("pilot0", hosts_dir=hosts_dir)
    fail_smoke = _FakeTransport(pilot0.gcp.instance_id, smoke_ok=False)
    rc_fail = epm_ctl.run_cli(
        ["apply", "--target", "pilot0", "--release", str(rel_file)],
        transport=fail_smoke,
        hosts_dir=hosts_dir,
    )
    out = capsys.readouterr().out
    assert rc_fail == EXIT_SMOKE_FAILED
    assert fail_smoke.smoke_calls == ["demo-a"]
    assert [r.phase for r in fail_smoke.sent_requests] == ["canary"]
    assert "epm-ctl rollback --target pilot0" in out

    # 3. Passing SMOKE proceeds to cohort rollout + verify
    pass_smoke = _FakeTransport(pilot0.gcp.instance_id, smoke_ok=True)
    rc_pass = epm_ctl.run_cli(
        ["apply", "--target", "pilot0", "--release", str(rel_file), "--json"],
        transport=pass_smoke,
        hosts_dir=hosts_dir,
    )
    assert rc_pass == EXIT_OK
    assert [(r.verb, r.phase) for r in pass_smoke.sent_requests] == [
        ("apply", "canary"),
        ("apply", "cohort"),
        ("verify", "canary"),
    ]
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # 4. Invalid target name fails closed
    rc_inv = epm_ctl.run_cli(
        ["inspect", "--target", "../etc"], transport=pass_smoke, hosts_dir=hosts_dir
    )
    assert rc_inv == EXIT_ERROR
