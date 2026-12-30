"""Focused tests for epm-ctl PR 4 reconciler, live-host ops, safety gates, and CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import time

import pytest

from app.modules.host_agent.infrastructure import epm_ctl_cli, reconciler_ops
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
    ReconcilePlan,
    ReconcileResult,
)
from app.modules.host_agent.infrastructure.reconciler_ops import (
    HostOperationError,
    LiveContainer,
    OperatorRollSpec,
    ReconcileLock,
    ReconcileLockError,
    SystemHostOperations,
    _build_operator_create_cmd,
    _inspect_control_backup_db,
    _parse_batched_container_inspect,
    _parse_generic_artifact_ref,
)
from app.modules.host_agent.infrastructure.release_manifest import (
    HostBundlePin,
    ImagePin,
    ReleaseManifest,
    TargetHostSpec,
    load_target_host,
)
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore

APP_ROOT = Path(__file__).resolve().parents[6]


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
    tagged_refs: list[tuple[str, str]] = field(default_factory=list)
    loaded_archives: list[Path] = field(default_factory=list)
    backed_up_slugs: list[str] = field(default_factory=list)
    rolled_slugs: list[tuple[str, str]] = field(default_factory=list)
    catalog_drift_slugs: set[str] = field(default_factory=set)
    recorded_deployments: list[tuple[str, str | None, str, str]] = field(default_factory=list)
    qualified_ids: dict[str, str] = field(default_factory=dict)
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

    def tag_docker_image(self, image_digest: str, tag_ref: str) -> None:
        self.tagged_refs.append((image_digest, tag_ref))
        self.images[tag_ref] = image_digest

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
            admin_digest = self.images.get("active_admin_after_restart")
            if admin_digest:
                self._set_admin_digest(admin_digest)

    def systemctl_stop(self, unit: str) -> None:
        self.active_units.discard(unit)

    def check_container_health_ready(
        self, container_ref: str, *, require_zero_degraded: bool
    ) -> tuple[bool, str]:
        del require_zero_degraded
        ok = self.health_ok.get(container_ref, True)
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
        self.containers = [
            LiveContainer(
                name=c.name, container_id=c.container_id, image_id=image_digest, running=True
            )
            if c.name == f"epm-op-{slug}"
            else c
            for c in self.containers
        ]

    def register_qualified_release(
        self, admin_db: Path, manifest: ReleaseManifest, host_spec: TargetHostSpec
    ) -> tuple[str | None, bool]:
        del admin_db, host_spec
        if manifest.release_tag in self.qualified_ids:
            return self.qualified_ids[manifest.release_tag], False
        rid = f"rel-id-{manifest.release_tag}"
        self.qualified_ids[manifest.release_tag] = rid
        return rid, True

    def find_operator_catalog_drift_slugs(
        self,
        admin_db: Path,
        running_in_sync_slugs: tuple[str, ...],
        target_digest: str | None,
    ) -> tuple[str, ...]:
        del admin_db, target_digest
        return tuple(sorted(s for s in running_in_sync_slugs if s in self.catalog_drift_slugs))

    def record_operator_deployment_release(
        self,
        admin_db: Path,
        slug: str,
        release_id: str | None,
        release_tag: str,
        image_digest: str,
    ) -> bool:
        del admin_db
        if not release_id:
            return False
        self.recorded_deployments.append((slug, release_id, release_tag, image_digest))
        if slug in self.catalog_drift_slugs:
            self.catalog_drift_slugs.remove(slug)
            return True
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

    def _set_admin_digest(self, digest: str) -> None:
        self.containers = [
            LiveContainer(
                name=c.name,
                container_id=c.container_id,
                image_id=digest,
                running=True,
                role_hint=c.role_hint,
            )
            if c.role_hint == "admin" or c.name == "epm-admin"
            else c
            for c in self.containers
        ]


def _make_target_spec(tmp_path: Path) -> TargetHostSpec:
    base = load_target_host("pilot0", hosts_dir=APP_ROOT / "deploy" / "hosts")
    etc_dir = tmp_path / "etc" / "epm"
    etc_dir.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "srv" / "epm" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    onboarding_cfg = etc_dir / "onboarding.json"
    onboarding_cfg.write_text(
        json.dumps(
            {
                "deployment_id": "dep-1",
                "release_id": "old-rel-id",
                "release_digest": "0" * 64,
                "application_dir": "/opt/epm/h07-onboarding/schema-lib",
            }
        ),
        encoding="utf-8",
    )
    host_update = base.host.model_copy(
        update={
            "data_mount": str(data_dir),
            "current_release_path": str(etc_dir / "current-release.json"),
            "previous_release_path": str(etc_dir / "previous-release.json"),
            "onboarding_config": str(onboarding_cfg),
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
            ref=f"ar-generic://us-west1/p/epm-hosted-generic/epm-host-bundle/{tag}/epm-host-bundle-{tag}.tar.gz",
            sha256=built.sha256,
            python_lock_sha256=built.manifest.python_lock_sha256,
        ),
        seed_dataset_sha256=built.manifest.seed_dataset_sha256,
    )
    return manifest, archive


def test_full_apply_unnamed_admin_onboarding_idempotency_and_rollback(tmp_path: Path) -> None:
    spec = _make_target_spec(tmp_path)
    paths = _make_paths(tmp_path)
    rel1, arch1 = _make_release(tmp_path, "pilot0-20261224-r1", "1" * 64, "2" * 64)
    rel2, arch2 = _make_release(tmp_path, "pilot0-20261225-r1", "3" * 64, "4" * 64)

    dropin = paths.systemd_dir / "epm-h03-identity.service.d" / "95-source-inspector.conf"
    dropin.parent.mkdir(parents=True)
    dropin.write_text("[Service]\nExecStart=/old\n", encoding="utf-8")

    # Unnamed live Admin container (random Docker name, identified via registration.json role_hint)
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
            LiveContainer(
                name="quizzical_lovelace",
                container_id="cid-admin-1",
                image_id=f"sha256:{'0' * 64}",
                running=True,
                role_hint="admin",
            ),
            LiveContainer(name="epm-op-demo-a", image_id=f"sha256:{'0' * 64}", running=True),
            LiveContainer(name="epm-op-tenant-b", image_id=f"sha256:{'0' * 64}", running=True),
        ],
        bundle_archives={rel1.release_tag: arch1, rel2.release_tag: arch2},
    )
    reconciler = HostReconciler(ops, paths=paths)

    plan_res = reconciler.execute(HostReconcileRequest(verb="plan", target_spec=spec, release=rel1))
    assert plan_res.ok and plan_res.plan is not None
    assert plan_res.plan.onboarding_needs_update is True
    assert plan_res.plan.canary_slug == "demo-a" and plan_res.plan.canary_present is True
    assert plan_res.plan.cohort_slugs == ("tenant-b",)

    res1 = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="canary")
    )
    assert res1.ok and res1.awaiting_canary_smoke is True and res1.canary_rolled == "demo-a"
    assert not dropin.exists()
    assert (rel1.operator_image.digest, "epm-pilot0-operator:pilot0-20261224-r1") in ops.tagged_refs

    # onboarding.json updated with canonical release_dir, release_id, and release_digest
    onb = json.loads(Path(spec.host.onboarding_config).read_text(encoding="utf-8"))
    assert onb["release_id"] == "rel-id-pilot0-20261224-r1"
    assert onb["release_digest"] == "2" * 64
    assert onb["application_dir"] == str((paths.releases_root / rel1.release_tag).resolve())

    # Retry canary phase while demo-a is ALREADY in sync & tenant-b still outdated:
    # MUST still require smoke before rolling cohort (Finding 7)
    res1_retry_canary = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="canary")
    )
    assert res1_retry_canary.ok and res1_retry_canary.awaiting_canary_smoke is True
    assert res1_retry_canary.remaining_cohort_slugs == ("tenant-b",)

    # Cohort phase rolls tenant-b without restarting unnamed Admin again!
    restarts_before_cohort = len(ops.restarted_units)
    res1_cohort = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="cohort")
    )
    assert res1_cohort.ok and res1_cohort.cohort_rolled == ("tenant-b",)
    assert len(ops.restarted_units) == restarts_before_cohort

    # Verify zero drift + idempotent no-op apply
    ver1 = reconciler.execute(HostReconcileRequest(verb="verify", target_spec=spec))
    assert ver1.ok and ver1.exit_code == EXIT_OK and ver1.drift_reasons == ()
    noop = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="all")
    )
    assert noop.ok and noop.changed_items == () and noop.daemon_reloaded is False

    # Upgrade to rel2 (0 additional daemon-reloads), then rollback to rel1
    ops.images["active_admin_after_restart"] = rel2.admin_image.digest
    assert reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel2, phase="all")
    ).ok
    assert ops.daemon_reloads == 1

    ops.images["active_admin_after_restart"] = rel1.admin_image.digest
    rb = reconciler.execute(HostReconcileRequest(verb="rollback", target_spec=spec))
    assert rb.ok and rb.to_tag == rel1.release_tag and rb.drift_reasons == ()
    assert stat.S_IMODE(paths.history_path.stat().st_mode) == 0o600


def test_fail_closed_gates_rollback_preflight_audit_failures_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _make_target_spec(tmp_path)
    paths = _make_paths(tmp_path)
    rel1, arch1 = _make_release(tmp_path, "pilot0-20261224-r1", "1" * 64, "2" * 64)
    rel2, arch2 = _make_release(tmp_path, "pilot0-20261225-r1", "3" * 64, "4" * 64)
    ops = FakeHostOps(
        disk_uuid="wrong-uuid-0000-0000-0000-000000000000",
        images={
            rel1.admin_image.digest: rel1.admin_image.digest,
            rel1.operator_image.digest: rel1.operator_image.digest,
            rel2.admin_image.digest: rel2.admin_image.digest,
            rel2.operator_image.digest: rel2.operator_image.digest,
        },
        containers=[
            LiveContainer(
                name="epm-admin", container_id="cid-a", image_id=f"sha256:{'0' * 64}", running=True
            ),
            LiveContainer(name="epm-op-demo-a", image_id=f"sha256:{'0' * 64}", running=True),
        ],
        bundle_archives={rel1.release_tag: arch1, rel2.release_tag: arch2},
    )
    reconciler = HostReconciler(ops, paths=paths)

    assert (
        reconciler.execute(HostReconcileRequest(verb="inspect", target_spec=spec)).exit_code
        == EXIT_IDENTITY_MISMATCH
    )
    ops.disk_uuid = spec.host.data_disk_uuid

    with ReconcileLock(paths.lock_path):
        assert (
            reconciler.execute(
                HostReconcileRequest(verb="apply", target_spec=spec, release=rel1)
            ).exit_code
            == EXIT_LOCK_CONTENTION
        )
        with pytest.raises(ReconcileLockError):
            with ReconcileLock(paths.lock_path):
                pass

    # Refused Admin backup gate MUST still append an audit event (Finding 11)
    ops.admin_backup_ok = False
    refused = reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="all")
    )
    assert not refused.ok and "control recovery point" in refused.message
    events = [json.loads(line) for line in paths.history_path.read_text().splitlines()]
    assert events[-1]["outcome"] == "refused"
    ops.admin_backup_ok = True

    # Apply rel1 -> rel2, then tamper staged rel1 before rollback -> MUST fail preflight with ZERO pointer split-brain (Finding 10)
    ops.images["active_admin_after_restart"] = rel1.admin_image.digest
    assert reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="all")
    ).ok
    ops.images["active_admin_after_restart"] = rel2.admin_image.digest
    assert reconciler.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel2, phase="all")
    ).ok

    (paths.releases_root / rel1.release_tag / "gcp" / "run_identity.py").write_text(
        "# corrupt", encoding="utf-8"
    )
    bad_rb = reconciler.execute(HostReconcileRequest(verb="rollback", target_spec=spec))
    assert not bad_rb.ok
    cur_after = json.loads(Path(spec.host.current_release_path).read_text(encoding="utf-8"))
    assert cur_after["release_tag"] == rel2.release_tag  # pointer NOT mutated!

    # Zero-op redeploy on the SAME release tag MUST restart all epm-h07-* daemons and identity
    ops.live_operator_count = 0
    ops.restarted_units.clear()
    ops.containers = [
        LiveContainer(
            name="epm-admin", container_id="cid-a", image_id=rel2.admin_image.digest, running=True
        )
    ]
    zop = reconciler.execute(
        HostReconcileRequest(
            verb="apply",
            target_spec=spec,
            release=rel2,
            mode="redeploy-zero-op",
            phase="all",
            confirm_zero_op_token="DELETE PILOT0 OPERATORS",
        )
    )
    assert zop.ok and ops.zero_op_calls == 1
    assert set(ops.restarted_units) == {
        "epm-h07-capacity.service",
        "epm-h07-controller.service",
        "epm-h07-worker.service",
        "epm-h07-test-sender.service",
        "epm-h03-identity.service",
    }

    # Delayed Type=simple Admin startup after systemctl restart polls until in-sync Admin appears
    polls = {"count": 0}
    orig_list = ops.list_containers

    def _delayed_admin_containers() -> tuple[LiveContainer, ...]:
        polls["count"] += 1
        if polls["count"] <= 2:
            return (
                LiveContainer(
                    name="old_admin",
                    container_id="cid-old",
                    image_id=f"sha256:{'0' * 64}",
                    running=True,
                    role_hint="admin",
                ),
            )
        return (
            LiveContainer(
                name="new_admin",
                container_id="cid-new",
                image_id=rel2.admin_image.digest,
                running=True,
                role_hint="admin",
            ),
        )

    delayed_reconciler = HostReconciler(
        ops, paths=paths, admin_ready_timeout_seconds=5.0, admin_poll_interval_seconds=0.01
    )
    monkeypatch.setattr(ops, "list_containers", _delayed_admin_containers)
    restarted_delayed = delayed_reconciler._restart_control_plane(
        spec, ("epm-h03-identity.service",), rel2
    )
    assert restarted_delayed == ("epm-h03-identity.service",)
    assert polls["count"] == 3
    monkeypatch.setattr(ops, "list_containers", orig_list)

    # Symlinked drop-in dir rejected
    dropin_dir = paths.systemd_dir / "epm-h03-identity.service.d"
    dropin_dir.symlink_to(tmp_path)
    assert (
        reconciler.execute(HostReconcileRequest(verb="inspect", target_spec=spec)).exit_code
        == EXIT_ERROR
    )
    dropin_dir.unlink()

    # Cleanup dry-run vs apply
    c_dry = reconciler.execute(
        HostReconcileRequest(verb="cleanup", target_spec=spec, apply_cleanup=False)
    )
    c_apply = reconciler.execute(
        HostReconcileRequest(verb="cleanup", target_spec=spec, apply_cleanup=True)
    )
    assert c_dry.ok and c_apply.ok and ops.cleanup_calls == [False, True]

    # Live container drift returns EXIT_DRIFT
    ops.containers = [
        LiveContainer(
            name="epm-admin", container_id="cid-a", image_id=f"sha256:{'9' * 64}", running=True
        )
    ]
    drifted = reconciler.execute(HostReconcileRequest(verb="verify", target_spec=spec))
    assert not drifted.ok and drifted.exit_code == EXIT_DRIFT and drifted.drift_reasons

    # Symlinked lock & history paths fail closed
    link_lock = tmp_path / "lock-link"
    link_lock.symlink_to(paths.lock_path)
    with pytest.raises(Exception, match="Symlink"):
        with ReconcileLock(link_lock):
            pass

    # SystemHostOperations refuses deny-only projection while identity active
    sys_ops = SystemHostOperations()
    monkeypatch.setattr(sys_ops, "systemctl_is_active", lambda u: u == "epm-h03-identity.service")
    with pytest.raises(HostOperationError, match="Refusing to start/restart"):
        sys_ops.systemctl_restart("epm-ingress-projection.service")

    # verify_service_runtime uses verify-shared (never deny-only verify) when identity is active
    called_cmds: list[list[str]] = []
    fake_shared_cfg = tmp_path / "shared-services.json"
    fake_shared_cfg.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(reconciler_ops, "DEFAULT_SHARED_SERVICES_CONFIG", fake_shared_cfg)
    monkeypatch.setattr(
        reconciler_ops,
        "_run_cmd",
        lambda args, **_kw: (
            called_cmds.append(args),
            subprocess.CompletedProcess(args, 0, "", ""),
        )[1],
    )
    ok_srv, _ = sys_ops.verify_service_runtime(paths.releases_root / "current")
    assert ok_srv is True
    assert "verify-shared" in called_cmds[-1]
    assert str(fake_shared_cfg) in called_cmds[-1]
    monkeypatch.setattr(sys_ops, "systemctl_is_active", lambda _u: False)
    ok_inactive, inactive_detail = sys_ops.verify_service_runtime(paths.releases_root / "current")
    assert ok_inactive is False and "not active" in inactive_detail


def test_system_host_ops_live_parity_schemas_and_bundle_refs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. _build_operator_create_cmd parity with launch_operator.py (NO backup-proxy, epm-op-<slug>, rw central-identity, -ec)
    spool = tmp_path / "export-spool"
    spool.mkdir()
    svc_cfg = tmp_path / "host-services.json"
    svc_cfg.write_text(
        json.dumps({"layout": {"export_spool": str(spool)}, "export_spool_gid": 945}),
        encoding="utf-8",
    )
    cmd = _build_operator_create_cmd(
        OperatorRollSpec(
            ctr_name="epm-op-demo-a",
            slug="demo-a",
            op_ip="10.248.1.2",
            operator_id="op-uuid-1",
            image_id=f"sha256:{'a' * 64}",
        ),
        svc_cfg,
    )
    joined = " ".join(cmd)
    assert "--network epm-op-demo-a" in joined
    assert "/run/epm-backup-proxy" not in joined
    assert "type=bind,source=/run/epm-central-identity,target=/run/epm-central-identity" in cmd
    assert "/tmp:rw,nosuid,nodev,noexec,size=32m" in cmd
    assert "-ec" in cmd

    # Missing export_spool fails closed
    svc_cfg.write_text(
        json.dumps({"layout": {"export_spool": str(tmp_path / "missing-spool")}}), encoding="utf-8"
    )
    with pytest.raises(HostOperationError, match="export spool directory missing"):
        _build_operator_create_cmd(
            OperatorRollSpec("epm-op-demo-a", "demo-a", "10.248.1.2", "op-1", f"sha256:{'a' * 64}"),
            svc_cfg,
        )

    # 2. _parse_generic_artifact_ref supports PR 2 ar-generic:// and rejects local://
    parsed = _parse_generic_artifact_ref(
        "ar-generic://us-west1/proj-1/epm-hosted-generic/epm-host-bundle/pilot0-r1/epm-host-bundle-pilot0-r1.tar.gz"
    )
    assert parsed == (
        "us-west1",
        "proj-1",
        "epm-hosted-generic",
        "epm-host-bundle",
        "pilot0-r1",
        "epm-host-bundle-pilot0-r1.tar.gz",
    )
    with pytest.raises(HostOperationError, match="--bundle-archive"):
        _parse_generic_artifact_ref("local://epm-host-bundle-pilot0-r1.tar.gz")

    # Corrupt cached bundle re-downloads cleanly
    rel, arch = _make_release(tmp_path, "pilot0-20261225-r1", "1" * 64, "2" * 64)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cached = cache_dir / f"epm-host-bundle-{rel.release_tag}.tar.gz"
    cached.write_bytes(b"corrupt-partial")

    def _fake_download(args: list[str], **_kwargs):
        dest_dir = Path([a for a in args if a.startswith("--destination=")][0].split("=", 1)[1])
        (dest_dir / cached.name).write_bytes(arch.read_bytes())
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(reconciler_ops, "_run_cmd", _fake_download)
    fetched = SystemHostOperations().ensure_bundle_archive(rel, None, cache_dir=cache_dir)
    assert fetched == cached and sha256(fetched.read_bytes()).hexdigest() == rel.host_bundle.sha256

    # 3. _parse_batched_container_inspect matches unnamed Admin container via registration.json ID
    parsed_ctrs = _parse_batched_container_inspect(
        f"abc123def456\t/happy_curie\tsha256:{'1' * 64}\ttrue\n"
        f"fff999\t/epm-op-demo-a\tsha256:{'2' * 64}\ttrue\n",
        admin_cid="abc123def456",
    )
    assert parsed_ctrs[0].role_hint == "admin" and parsed_ctrs[0].name == "happy_curie"
    assert parsed_ctrs[1].role_hint is None and parsed_ctrs[1].name == "epm-op-demo-a"


def test_real_admin_and_admin_recovery_sqlite_schemas(tmp_path: Path) -> None:
    # Real admin-recovery.sqlite schema from admin_recovery_0001_initial
    rec_dir = tmp_path / "rec"
    rec_dir.mkdir(mode=0o700)
    rec_db = rec_dir / "admin-recovery.sqlite"
    initialize_store(HostedStore.ADMIN_RECOVERY, rec_db, application_directory=APP_ROOT)

    now_ms = int(time.time() * 1000)
    conn = sqlite3.connect(str(rec_db))
    conn.execute(
        "INSERT INTO control_recovery_operations VALUES "
        "('00000000-0000-4000-8000-000000000001','backup','idem-1',?,'{}','system','sys:runner',"
        "NULL,NULL,NULL,1,'succeeded','{}',NULL,?,?,1)",
        ("a" * 64, now_ms - 60_000, now_ms - 50_000),
    )
    conn.execute(
        "INSERT INTO control_recovery_points VALUES "
        "('00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',"
        "'ref:manifest-1',?,'v1',?,?,?,'key:1',1024,'verified',?,1)",
        ("b" * 64, now_ms - 60_000, now_ms - 50_000, now_ms + 3_600_000, now_ms - 50_000),
    )
    conn.execute(
        "INSERT INTO control_backup_state VALUES "
        "(1,'00000000-0000-4000-8000-000000000002','ref:snap-1','ref:inv-1','ref:cfg-1',1,"
        "'healthy',?,?,NULL,0,NULL,1)",
        (now_ms - 50_000, now_ms - 50_000),
    )
    conn.commit()

    assert _inspect_control_backup_db(rec_db, 900, now_ms=now_ms).admin_control_ok is True
    # Future verified_at skew rejected
    assert (
        _inspect_control_backup_db(rec_db, 900, now_ms=now_ms - 100_000).admin_control_ok is False
    )
    # Expired retain_until rejected
    assert (
        _inspect_control_backup_db(rec_db, 900, now_ms=now_ms + 4_000_000).admin_control_ok is False
    )
    # Dirty state rejected
    conn.execute("UPDATE control_backup_state SET dirty_since = ? WHERE id = 1", (now_ms - 10_000,))
    conn.commit()
    assert _inspect_control_backup_db(rec_db, 900, now_ms=now_ms).admin_control_ok is False
    conn.close()

    # Real admin.sqlite schema from admin_0001_initial -> register_qualified_release + count_live_operators
    adm_dir = tmp_path / "adm"
    adm_dir.mkdir(mode=0o700)
    adm_db = adm_dir / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, adm_db, application_directory=APP_ROOT)
    aconn = sqlite3.connect(str(adm_db))
    aconn.execute(
        "INSERT INTO qualified_releases VALUES "
        "('00000000-0000-4000-8000-000000000010','operator','oci_image',?,'epm-pilot0-operator:old',"
        "'ref:compat',?,'0001_initial_schema','access_0001_initial',NULL,NULL,NULL,"
        "'recovery_0001_initial','pilot0:old','qualified',?,1)",
        ("1" * 64, "c" * 64, now_ms - 100_000),
    )
    aconn.commit()
    aconn.close()

    rel, _arch = _make_release(tmp_path, "pilot0-20261225-r1", "a" * 64, "b" * 64)
    spec = load_target_host("pilot0", hosts_dir=APP_ROOT / "deploy" / "hosts")
    # Prove register_qualified_release succeeds while Admin holds process-lifetime writer.lock!
    writer_lock = adm_dir / "writer.lock"
    lock_fd = os.open(writer_lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rid, inserted = SystemHostOperations().register_qualified_release(adm_db, rel, spec)
        assert rid is not None and inserted is True
        rid2, inserted2 = SystemHostOperations().register_qualified_release(adm_db, rel, spec)
        assert rid2 == rid and inserted2 is False
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
    assert SystemHostOperations().count_live_operators(adm_db) == 0


class _FakeTransport:
    def __init__(
        self, instance_id: str, *, smoke_ok: bool, cohort: tuple[str, ...] = ("tenant-b",)
    ) -> None:
        self.instance_id = instance_id
        self.smoke_ok = smoke_ok
        self.cohort = cohort
        self.sent_requests: list[HostReconcileRequest] = []
        self.smoke_calls: list[tuple[str, Path | None]] = []

    def fetch_vm_instance_id(self, spec: TargetHostSpec) -> str:
        del spec
        return self.instance_id

    def send_host_request(
        self, spec: TargetHostSpec, request: HostReconcileRequest
    ) -> ReconcileResult:
        self.sent_requests.append(request)
        if request.verb == "plan" and request.release is not None:
            return ReconcileResult(
                ok=True,
                exit_code=EXIT_OK,
                verb="plan",
                target=spec.target,
                plan=ReconcilePlan(
                    target=spec.target,
                    release_tag=request.release.release_tag,
                    mode=request.mode,
                    schema_compat_ok=True,
                    canary_slug="demo-a",
                    canary_present=True,
                    cohort_slugs=self.cohort,
                ),
            )
        if request.verb == "apply" and request.phase == "canary":
            return ReconcileResult(
                ok=True,
                exit_code=EXIT_OK,
                verb="apply",
                target=spec.target,
                to_tag=request.release.release_tag if request.release else None,
                canary_rolled="demo-a",
                remaining_cohort_slugs=self.cohort,
                awaiting_canary_smoke=True,
                message="Canary rolled",
            )
        return ReconcileResult(
            ok=True,
            exit_code=EXIT_OK,
            verb=request.verb,
            target=spec.target,
            cohort_rolled=self.cohort if request.phase == "cohort" else (),
            message="ok",
        )

    def run_canary_smoke(
        self, spec: TargetHostSpec, canary_slug: str, storage_state: Path | None
    ) -> tuple[bool, str]:
        del spec
        self.smoke_calls.append((canary_slug, storage_state))
        return (self.smoke_ok, "5/5 passed" if self.smoke_ok else "SMOKE-03 failed")


def test_epm_ctl_cli_preflight_smoke_state_halt_and_audit(tmp_path: Path, capsys) -> None:
    rel, _arch = _make_release(tmp_path, "pilot0-20261225-r1", "1" * 64, "2" * 64)
    rel_file = tmp_path / "release.json"
    rel_file.write_text(rel.model_dump_json(indent=2), encoding="utf-8")
    smoke_state = tmp_path / "demo-a-state.json"
    smoke_state.write_text('{"cookies": []}', encoding="utf-8")
    hosts_dir = APP_ROOT / "deploy" / "hosts"
    pilot0 = load_target_host("pilot0", hosts_dir=hosts_dir)

    # 1. Wrong GCP instance ID aborts with exit code 3 before SSH
    bad_t = _FakeTransport("9999999999999999999", smoke_ok=True)
    assert (
        epm_ctl_cli.run_cli(["inspect", "--target", "pilot0"], transport=bad_t, hosts_dir=hosts_dir)
        == EXIT_IDENTITY_MISMATCH
    )
    assert bad_t.sent_requests == []

    # 2. Missing --smoke-storage-state refuses BEFORE mutating host (Finding 12)
    no_state_t = _FakeTransport(pilot0.gcp.instance_id, smoke_ok=True)
    rc_no_state = epm_ctl_cli.run_cli(
        ["apply", "--target", "pilot0", "--release", str(rel_file)],
        transport=no_state_t,
        hosts_dir=hosts_dir,
    )
    assert rc_no_state == EXIT_ERROR
    assert [r.verb for r in no_state_t.sent_requests] == ["plan"]  # zero mutating apply calls!

    # 3. Failing SMOKE halts cohort, records halted_smoke audit event, prints rollback command
    fail_t = _FakeTransport(pilot0.gcp.instance_id, smoke_ok=False)
    capsys.readouterr()
    rc_fail = epm_ctl_cli.run_cli(
        [
            "apply",
            "--target",
            "pilot0",
            "--release",
            str(rel_file),
            "--smoke-storage-state",
            str(smoke_state),
        ],
        transport=fail_t,
        hosts_dir=hosts_dir,
    )
    out = capsys.readouterr().out
    assert rc_fail == EXIT_SMOKE_FAILED
    assert "epm-ctl rollback --target pilot0" in out
    assert [r.verb for r in fail_t.sent_requests] == ["apply", "record-audit"]
    assert fail_t.sent_requests[1].audit_event is not None
    assert fail_t.sent_requests[1].audit_event.outcome == "halted_smoke"
    assert fail_t.sent_requests[1].audit_event.smoke_verdict == "failed"

    # 4. Passing SMOKE with empty cohort still runs post-apply verify (Finding 7)
    solo_t = _FakeTransport(pilot0.gcp.instance_id, smoke_ok=True, cohort=())
    rc_solo = epm_ctl_cli.run_cli(
        [
            "apply",
            "--target",
            "pilot0",
            "--release",
            str(rel_file),
            "--smoke-storage-state",
            str(smoke_state),
            "--json",
        ],
        transport=solo_t,
        hosts_dir=hosts_dir,
    )
    assert rc_solo == EXIT_OK
    assert [r.verb for r in solo_t.sent_requests] == ["apply", "record-audit", "verify"]

    # 5. Passing SMOKE with cohort rolls cohort + runs verify
    full_t = _FakeTransport(pilot0.gcp.instance_id, smoke_ok=True, cohort=("tenant-b",))
    rc_full = epm_ctl_cli.run_cli(
        [
            "apply",
            "--target",
            "pilot0",
            "--release",
            str(rel_file),
            "--smoke-storage-state",
            str(smoke_state),
        ],
        transport=full_t,
        hosts_dir=hosts_dir,
    )
    assert rc_full == EXIT_OK
    assert [(r.verb, r.phase) for r in full_t.sent_requests] == [
        ("apply", "canary"),
        ("record-audit", "canary"),
        ("apply", "cohort"),
        ("verify", "canary"),
    ]
    assert full_t.smoke_calls[0][1] == smoke_state.resolve()

    # 6. Malformed --release returns EXIT_ERROR cleanly (no raw traceback)
    bad_rel = tmp_path / "bad.json"
    bad_rel.write_text("{not-json", encoding="utf-8")
    assert (
        epm_ctl_cli.run_cli(
            ["plan", "--target", "pilot0", "--release", str(bad_rel)],
            transport=full_t,
            hosts_dir=hosts_dir,
        )
        == EXIT_ERROR
    )
    assert "sudo env PYTHONPATH=/opt/epm/releases/current" in epm_ctl_cli.HOST_RECONCILER_CMD


def _seed_admin_with_operator(
    adm_db: Path,
    *,
    now_ms: int,
    slug: str = "demo-a",
    setup_state: str = "active",
    desired_access: str = "enabled",
    deploy_state: str = "applied",
) -> tuple[str, str, str]:
    initialize_store(HostedStore.ADMIN, adm_db, application_directory=APP_ROOT)
    dep_id = "00000000-0000-4000-8000-000000000001"
    pol_id = "00000000-0000-4000-8000-000000000002"
    rel_old = "00000000-0000-4000-8000-000000000010"
    rel_withdrawn = "00000000-0000-4000-8000-000000000011"
    op_id = "00000000-0000-4000-8000-000000000020"
    ws_id = "00000000-0000-4000-8000-000000000021"
    cd_id = "00000000-0000-4000-8000-000000000030"
    conn = sqlite3.connect(str(adm_db))
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        "INSERT INTO control_meta VALUES (1, ?, 'stedana.com', 'https://login.stedana.com', 1, ?)",
        (dep_id, now_ms),
    )
    conn.execute(
        "INSERT INTO workspace_policies VALUES "
        "(?, 'pilot', 1, NULL, 1, 'unmetered_fair_use', NULL, 86400, 7, 1, 0, ?)",
        (pol_id, now_ms),
    )
    conn.execute(
        "INSERT INTO qualified_releases VALUES "
        "(?,'operator','oci_image',?,'epm-pilot0-operator:old','ref:compat',?,"
        "'0001_initial_schema','access_0001_initial',NULL,NULL,NULL,"
        "'recovery_0001_initial','pilot0:old','qualified',?,1)",
        (rel_old, "1" * 64, "c" * 64, now_ms - 100_000),
    )
    conn.execute(
        "INSERT INTO qualified_releases VALUES "
        "(?,'operator','oci_image',?,'epm-pilot0-operator:withdrawn','ref:compat',?,"
        "'0001_initial_schema','access_0001_initial',NULL,NULL,NULL,"
        "'recovery_0001_initial','pilot0:withdrawn','withdrawn',?,1)",
        (rel_withdrawn, "9" * 64, "c" * 64, now_ms - 50_000),
    )
    conn.execute(
        "INSERT INTO operators VALUES "
        "(?, ?, 'Demo A', 'demoa@example.com', 'iss:demoa@example.com', ?, 'iss', 'sub-1', "
        "?, ?, ?, 'dctech92130@gmail.com', 1, 1, ?, ?, NULL)",
        (op_id, ws_id, slug, pol_id, desired_access, setup_state, now_ms, now_ms),
    )
    obs_rel = rel_old if deploy_state == "applied" else None
    obs_ref = "seed:initial" if deploy_state == "applied" else None
    obs_at = now_ms if deploy_state == "applied" else None
    conn.execute(
        "INSERT INTO component_deployments VALUES "
        "(?, ?, 'operator', 'workspace', ?, ?, ?, ?, NULL, ?, ?, ?, 1)",
        (cd_id, dep_id, op_id, ws_id, rel_old, obs_rel, deploy_state, obs_ref, obs_at),
    )
    conn.commit()
    conn.close()
    return rel_old, rel_withdrawn, op_id


def test_real_admin_sqlite_catalog_drift_sync_and_guards(tmp_path: Path) -> None:
    now_ms = int(time.time() * 1000)
    adm_db = tmp_path / "admin.sqlite"
    rel_old, rel_withdrawn, op_id = _seed_admin_with_operator(adm_db, now_ms=now_ms)
    spec = load_target_host("pilot0", hosts_dir=APP_ROOT / "deploy" / "hosts")
    rel_new, _ = _make_release(tmp_path, "pilot0-20261229-r5", "a" * 64, "b" * 64)
    sys_ops = SystemHostOperations()

    # Register new operator release -> drift detected for already-in-sync container on "b"*64
    new_rid, inserted = sys_ops.register_qualified_release(adm_db, rel_new, spec)
    assert new_rid is not None and inserted is True
    assert sys_ops.find_operator_catalog_drift_slugs(adm_db, ("demo-a",), "sha256:" + "b" * 64) == (
        "demo-a",
    )

    # Unknown or withdrawn release_id fails closed under PRAGMA foreign_keys = ON + state check
    with pytest.raises(HostOperationError, match="not qualified"):
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", "00000000-0000-4000-8000-000000009999", "r5", "sha256:" + "b" * 64
        )
    with pytest.raises(HostOperationError, match="not qualified"):
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", rel_withdrawn, "r5", "sha256:" + "9" * 64
        )

    # Valid update sets desired/observed, strips sha256: prefix, increments revision
    updated = sys_ops.record_operator_deployment_release(
        adm_db, "demo-a", new_rid, "pilot0-20261229-r5", "sha256:" + "b" * 64
    )
    assert updated is True
    conn = sqlite3.connect(str(adm_db))
    row = conn.execute(
        "SELECT desired_release_id, observed_release_id, state, observation_ref, observed_at, revision "
        "FROM component_deployments WHERE operator_id = ?",
        (op_id,),
    ).fetchone()
    assert row[:3] == (new_rid, new_rid, "applied")
    assert row[3] == f"epm-ctl:pilot0-20261229-r5:{'b' * 12}"
    assert isinstance(row[4], int) and row[5] == 2

    # Idempotent repeat returns False and does not bump revision
    assert (
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", new_rid, "pilot0-20261229-r5", "sha256:" + "b" * 64
        )
        is False
    )
    assert conn.execute("SELECT revision FROM component_deployments").fetchone()[0] == 2
    assert (
        sys_ops.find_operator_catalog_drift_slugs(adm_db, ("demo-a",), "sha256:" + "b" * 64) == ()
    )

    # Rollback to rel_old updates cleanly
    assert (
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", rel_old, "old", "sha256:" + "1" * 64
        )
        is True
    )
    assert conn.execute(
        "SELECT desired_release_id, observed_release_id, revision FROM component_deployments"
    ).fetchone() == (rel_old, rel_old, 3)

    # Active non-terminal provisioning_jobs row on needs_attention operator is skipped
    conn.execute("UPDATE operators SET setup_state = 'pending' WHERE operator_id = ?", (op_id,))
    conn.execute(
        "INSERT INTO operations ("
        "  operation_id, operator_id, component_deployment_id, kind, idempotency_key, "
        "  request_hash, request_json, actor_principal_id, system_actor, expected_revision, "
        "  access_epoch, state, effect_reference, result_json, error_code, "
        "  created_at, updated_at, revision"
        ") VALUES ("
        "  '00000000-0000-4000-8000-000000000090', ?, '00000000-0000-4000-8000-000000000030', "
        "  'provision', 'k-prov-1', ?, '{}', NULL, 'system:test', 1, 1, 'pending', "
        "  NULL, NULL, NULL, ?, ?, 1"
        ")",
        (op_id, "d" * 64, now_ms, now_ms),
    )
    conn.execute(
        "INSERT INTO provisioning_jobs ("
        "  operation_id, deployment_id, profile, operator_id, workspace_id, host_id, mode, "
        "  assignment_revision, access_epoch, release_id, seed_digest, authorization_ref, "
        "  stage, state, attempt, next_due_at, lease_owner, lease_until, fence, last_reason, revision"
        ") VALUES ("
        "  '00000000-0000-4000-8000-000000000090', '00000000-0000-4000-8000-000000000001', "
        "  'hosted', ?, '00000000-0000-4000-8000-000000000021', "
        "  '00000000-0000-4000-8000-000000000091', 'automatic', 1, 1, ?, NULL, 'auth:1', "
        "  'prepare', 'waiting', 1, NULL, NULL, NULL, 1, NULL, 1"
        ")",
        (op_id, rel_old),
    )
    conn.execute(
        "UPDATE operators SET setup_state = 'needs_attention' WHERE operator_id = ?", (op_id,)
    )
    conn.commit()
    assert (
        sys_ops.find_operator_catalog_drift_slugs(adm_db, ("demo-a",), "sha256:" + "b" * 64) == ()
    )
    assert (
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", new_rid, "r5", "sha256:" + "b" * 64
        )
        is False
    )

    # Pending/preparing operator or retired operator or missing DB returns False safely
    conn.execute("UPDATE operators SET setup_state = 'preparing' WHERE operator_id = ?", (op_id,))
    conn.commit()
    assert (
        sys_ops.find_operator_catalog_drift_slugs(adm_db, ("demo-a",), "sha256:" + "b" * 64) == ()
    )
    assert (
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", new_rid, "r5", "sha256:" + "b" * 64
        )
        is False
    )
    conn.execute(
        "UPDATE operators SET setup_state = 'active', desired_access = 'retired' WHERE operator_id = ?",
        (op_id,),
    )
    conn.commit()
    assert (
        sys_ops.record_operator_deployment_release(
            adm_db, "demo-a", new_rid, "r5", "sha256:" + "b" * 64
        )
        is False
    )
    conn.close()
    assert (
        sys_ops.record_operator_deployment_release(
            tmp_path / "missing.sqlite", "demo-a", new_rid, "r5", "sha256:" + "b" * 64
        )
        is False
    )


def test_reconciler_apply_catchup_and_rollback_sync_catalog(tmp_path: Path) -> None:
    spec = _make_target_spec(tmp_path)
    paths = _make_paths(tmp_path)
    rel1, arch1 = _make_release(tmp_path, "pilot0-20261229-r1", "a" * 64, "b" * 64)
    rel2, arch2 = _make_release(tmp_path, "pilot0-20261229-r2", "c" * 64, "d" * 64)
    ops = FakeHostOps(
        disk_uuid=spec.host.data_disk_uuid,
        images={
            rel1.admin_image.digest: rel1.admin_image.digest,
            rel1.operator_image.digest: rel1.operator_image.digest,
            f"registry:{rel2.admin_image.ref}": rel2.admin_image.digest,
            f"registry:{rel2.operator_image.ref}": rel2.operator_image.digest,
        },
        containers=[
            LiveContainer(
                name="epm-admin",
                container_id="adm1",
                image_id=rel1.admin_image.digest,
                running=True,
                role_hint="admin",
            ),
            LiveContainer(
                name="epm-op-demo-a",
                container_id="op1",
                image_id=rel1.operator_image.digest,
                running=True,
            ),
        ],
        bundle_archives={rel1.release_tag: arch1, rel2.release_tag: arch2},
    )
    rec = HostReconciler(ops, paths=paths)
    # 1. Converge on rel1 with already-in-sync demo-a having catalog drift
    ops.catalog_drift_slugs.add("demo-a")
    plan1 = rec.execute(HostReconcileRequest(verb="plan", target_spec=spec, release=rel1))
    assert plan1.plan is not None
    assert plan1.plan.catalog_sync_slugs == ("demo-a",)
    assert plan1.plan.canary_slug is None
    assert plan1.plan.zero_changes is False

    res1 = rec.execute(HostReconcileRequest(verb="apply", target_spec=spec, release=rel1))
    assert res1.ok and "catalog:demo-a" in res1.changed_items
    assert ops.rolled_slugs == []  # no container restart needed for catch-up
    assert ops.recorded_deployments[-1][0] == "demo-a"

    # Subsequent plan is now zero_changes=True
    plan1_after = rec.execute(HostReconcileRequest(verb="plan", target_spec=spec, release=rel1))
    assert plan1_after.plan is not None and plan1_after.plan.zero_changes is True

    # 2. Roll out rel2 -> rolls demo-a and records rel2 release_id
    ops.images["active_admin_after_restart"] = rel2.admin_image.digest
    res2 = rec.execute(HostReconcileRequest(verb="apply", target_spec=spec, release=rel2))
    assert res2.ok and res2.canary_rolled == "demo-a"
    assert ops.recorded_deployments[-1] == (
        "demo-a",
        "rel-id-pilot0-20261229-r2",
        "pilot0-20261229-r2",
        rel2.operator_image.digest,
    )

    # 3. Rollback to rel1 -> rolls back demo-a and records rel1 release_id
    ops.images["active_admin_after_restart"] = rel1.admin_image.digest
    rb = rec.execute(HostReconcileRequest(verb="rollback", target_spec=spec))
    assert rb.ok
    assert ops.recorded_deployments[-1] == (
        "demo-a",
        "rel-id-pilot0-20261229-r1",
        "pilot0-20261229-r1",
        rel1.operator_image.digest,
    )

    # 4. phase="cohort" catch-up syncs already-in-sync operator catalog
    ops.catalog_drift_slugs.add("demo-a")
    res_cohort = rec.execute(
        HostReconcileRequest(verb="apply", target_spec=spec, release=rel1, phase="cohort")
    )
    assert res_cohort.ok and "catalog:demo-a" in res_cohort.changed_items

    # 5. Unhealthy already-in-sync container is skipped during catch-up
    ops.catalog_drift_slugs.add("demo-a")
    ops.health_ok["epm-op-demo-a"] = False
    before_count = len(ops.recorded_deployments)
    res_unhealthy = rec.execute(HostReconcileRequest(verb="apply", target_spec=spec, release=rel1))
    assert res_unhealthy.ok and "catalog:demo-a" not in res_unhealthy.changed_items
    assert len(ops.recorded_deployments) == before_count
    ops.health_ok["epm-op-demo-a"] = True

    # 6. Rollback catch-up syncs already-in-sync healthy operator on rollback target
    ops.catalog_drift_slugs.add("demo-a")
    ops.images["active_admin_after_restart"] = rel1.admin_image.digest
    rb_catchup = rec.execute(
        HostReconcileRequest(verb="rollback", target_spec=spec, to_tag=rel1.release_tag)
    )
    assert rb_catchup.ok and "catalog:demo-a" in rb_catchup.changed_items

    # 7. Failed post-roll /health/ready leaves recorded_deployments untouched
    ops.health_ok["epm-op-demo-a"] = False
    ops.images["active_admin_after_restart"] = rel2.admin_image.digest
    before_fail = len(ops.recorded_deployments)
    res_fail = rec.execute(HostReconcileRequest(verb="apply", target_spec=spec, release=rel2))
    assert not res_fail.ok and "loopback /health/ready failed" in res_fail.message
    assert len(ops.recorded_deployments) == before_fail
