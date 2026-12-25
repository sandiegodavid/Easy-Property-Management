"""Declarative, idempotent host release & configuration reconciler (epm-ctl-host, PR 4)."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from app.modules.host_agent.infrastructure.host_services import (
    ONBOARDING_SERVICE_ROLES,
    identity_service_unit,
    onboarding_service_unit,
)
from app.modules.host_agent.infrastructure.reconciler_contracts import (
    EXIT_DRIFT,
    EXIT_ERROR,
    EXIT_IDENTITY_MISMATCH,
    EXIT_LOCK_CONTENTION,
    EXIT_OK,
    AuditHistoryEvent,
    AuditOutcome,
    ContainerDigestStatus,
    HostInspectReport,
    HostReconcileRequest,
    ReconcilePlan,
    ReconcileResult,
    UnitDiff,
)
from app.modules.host_agent.infrastructure.reconciler_ops import (
    DEFAULT_HISTORY_PATH,
    DEFAULT_LOCK_PATH,
    HostOperationError,
    HostOperations,
    LiveContainer,
    ReconcileLock,
    ReconcileLockError,
    SystemHostOperations,
    append_audit_event,
    atomic_write_text_file,
    utc_now_iso,
)
from app.modules.host_agent.infrastructure.release_manifest import (
    ReleaseManifest,
    ReleaseManifestError,
    TargetHostSpec,
    assert_not_symlinked,
    load_release_manifest,
    write_release_manifest,
)
from app.modules.host_agent.infrastructure.release_staging import (
    CURRENT_LINK_NAME,
    DEFAULT_RELEASES_ROOT,
    DEFAULT_VENVS_ROOT,
    PREVIOUS_LINK_NAME,
    ReleaseStagingError,
    activate_staged_release,
    rollback_staged_release,
    stage_host_bundle,
    verify_staged_release_dir,
)

STALE_IDENTITY_DROPINS = ("95-source-inspector.conf",)
ADMIN_CONTAINER_NAMES = frozenset({"epm-admin", "epm-h03-admin"})


@dataclass(frozen=True)
class ReconcilerPaths:
    systemd_dir: Path = Path("/etc/systemd/system")
    releases_root: Path = DEFAULT_RELEASES_ROOT
    venvs_root: Path = DEFAULT_VENVS_ROOT
    manifest_archive_dir: Path = Path("/etc/epm/releases")
    lock_path: Path = DEFAULT_LOCK_PATH
    history_path: Path = DEFAULT_HISTORY_PATH
    root_fs_path: Path = Path("/")


def _sha256_text(content: str) -> str:
    return sha256(content.encode("utf-8")).hexdigest()


def _read_existing_sha256(path: Path) -> str | None:
    assert_not_symlinked(path)
    if not path.is_file():
        return None
    return sha256(path.read_bytes()).hexdigest()


def _read_link_target_optional(link_path: Path) -> str | None:
    if not link_path.exists() and not link_path.is_symlink():
        return None
    if not link_path.is_symlink():
        raise ReleaseStagingError(f"Expected symlink at {link_path}, found non-symlink")
    return os.readlink(link_path)


def _desired_units(host_spec: TargetHostSpec, paths: ReconcilerPaths) -> dict[str, str]:
    releases_current = str(paths.releases_root / CURRENT_LINK_NAME)
    units: dict[str, str] = {}
    if host_spec.components.h03_identity:
        units["epm-h03-identity.service"] = identity_service_unit(
            releases_current=releases_current,
            auth_dir=host_spec.host.auth_dir,
        )
    if host_spec.components.h07_onboarding:
        for role in ONBOARDING_SERVICE_ROLES:
            units[f"epm-h07-{role}.service"] = onboarding_service_unit(
                role,
                releases_current=releases_current,
                onboarding_config=host_spec.host.onboarding_config,
            )
    return units


def _compute_unit_diffs(
    host_spec: TargetHostSpec, paths: ReconcilerPaths
) -> tuple[tuple[UnitDiff, ...], tuple[str, ...]]:
    diffs: list[UnitDiff] = []
    for unit_name, desired_content in sorted(_desired_units(host_spec, paths).items()):
        unit_path = paths.systemd_dir / unit_name
        current_sha = _read_existing_sha256(unit_path)
        desired_sha = _sha256_text(desired_content)
        diffs.append(
            UnitDiff(
                unit_name=unit_name,
                path=str(unit_path),
                current_sha256=current_sha,
                desired_sha256=desired_sha,
                changed=(current_sha != desired_sha),
            )
        )
    dropin_dir = paths.systemd_dir / "epm-h03-identity.service.d"
    stale_dropins: list[str] = []
    if dropin_dir.is_dir() and not dropin_dir.is_symlink():
        for name in STALE_IDENTITY_DROPINS:
            candidate = dropin_dir / name
            if candidate.exists() or candidate.is_symlink():
                stale_dropins.append(str(candidate))
    return tuple(diffs), tuple(stale_dropins)


def _classify_containers(
    containers: tuple[LiveContainer, ...], manifest: ReleaseManifest | None
) -> tuple[ContainerDigestStatus, ...]:
    admin_want = manifest.admin_image.digest if manifest else None
    op_want = manifest.operator_image.digest if (manifest and manifest.operator_image) else None
    statuses: list[ContainerDigestStatus] = []
    for container in sorted(containers, key=lambda c: c.name):
        if container.name in ADMIN_CONTAINER_NAMES or container.name.endswith("-admin"):
            in_sync = bool(container.running and admin_want and container.image_id == admin_want)
            statuses.append(
                ContainerDigestStatus(
                    name=container.name,
                    role="admin",
                    running=container.running,
                    actual_digest=container.image_id or None,
                    desired_digest=admin_want,
                    in_sync=in_sync,
                )
            )
        elif container.name.startswith("epm-op-"):
            slug = container.name.removeprefix("epm-op-")
            in_sync = bool(container.running and op_want and container.image_id == op_want)
            statuses.append(
                ContainerDigestStatus(
                    name=container.name,
                    role="operator",
                    slug=slug,
                    running=container.running,
                    actual_digest=container.image_id or None,
                    desired_digest=op_want,
                    in_sync=in_sync,
                )
            )
    return tuple(statuses)


def _operator_slugs_for_rollout(
    containers: tuple[ContainerDigestStatus, ...], canary_slug: str | None
) -> tuple[str | None, tuple[str, ...]]:
    all_slugs = sorted({c.slug for c in containers if c.role == "operator" and c.slug})
    if not all_slugs:
        return None, ()
    if canary_slug and canary_slug in all_slugs:
        cohort = tuple(s for s in all_slugs if s != canary_slug)
        return canary_slug, cohort
    return None, tuple(all_slugs)


def _load_optional_pointer(path: Path) -> ReleaseManifest | None:
    assert_not_symlinked(path)
    if not path.exists():
        return None
    return load_release_manifest(path)


def _archive_release_manifest(manifest: ReleaseManifest, archive_dir: Path) -> None:
    archive_path = archive_dir / f"{manifest.release_tag}.json"
    content = json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    atomic_write_text_file(archive_path, content, mode=0o644)


class HostReconciler:
    """Declarative host release & configuration reconciler with strict fail-closed invariants."""

    def __init__(self, ops: HostOperations, *, paths: ReconcilerPaths = ReconcilerPaths()) -> None:
        self._ops = ops
        self._paths = paths

    def execute(self, request: HostReconcileRequest) -> ReconcileResult:
        """Dispatch one typed reconcile request with disk-UUID fencing and lock protection."""
        mutating = request.verb in {"apply", "rollback"} or (
            request.verb == "cleanup" and request.apply_cleanup
        )
        if not mutating:
            return self._execute_locked_or_readonly(request)
        try:
            with ReconcileLock(self._paths.lock_path):
                return self._execute_locked_or_readonly(request)
        except ReconcileLockError as exc:
            return ReconcileResult(
                ok=False,
                exit_code=EXIT_LOCK_CONTENTION,
                verb=request.verb,
                target=request.target_spec.target,
                message=str(exc),
            )

    def _execute_locked_or_readonly(self, request: HostReconcileRequest) -> ReconcileResult:
        uuid_err = self._verify_disk_uuid(request.target_spec)
        if uuid_err is not None:
            return ReconcileResult(
                ok=False,
                exit_code=EXIT_IDENTITY_MISMATCH,
                verb=request.verb,
                target=request.target_spec.target,
                message=uuid_err,
            )
        handlers = {
            "inspect": self._handle_inspect,
            "plan": self._handle_plan,
            "apply": self._handle_apply,
            "verify": self._handle_verify,
            "rollback": self._handle_rollback,
            "cleanup": self._handle_cleanup,
        }
        try:
            return handlers[request.verb](request)
        except (HostOperationError, ReleaseManifestError, ReleaseStagingError, ValueError) as exc:
            return ReconcileResult(
                ok=False,
                exit_code=EXIT_ERROR,
                verb=request.verb,
                target=request.target_spec.target,
                message=str(exc),
            )

    def _verify_disk_uuid(self, host_spec: TargetHostSpec) -> str | None:
        mount = Path(host_spec.host.data_mount)
        actual_uuid = self._ops.read_mount_uuid(mount)
        expected_uuid = host_spec.host.data_disk_uuid
        if actual_uuid != expected_uuid:
            return (
                f"Target disk UUID mismatch on {mount}: expected {expected_uuid}, got {actual_uuid}"
            )
        return None

    def _build_inspect_report(
        self, host_spec: TargetHostSpec, max_backup_age_seconds: int
    ) -> HostInspectReport:
        cur_ptr = _load_optional_pointer(Path(host_spec.host.current_release_path))
        prev_ptr = _load_optional_pointer(Path(host_spec.host.previous_release_path))
        cur_link = _read_link_target_optional(self._paths.releases_root / CURRENT_LINK_NAME)
        prev_link = _read_link_target_optional(self._paths.releases_root / PREVIOUS_LINK_NAME)
        containers = _classify_containers(self._ops.list_containers(), cur_ptr)
        unit_diffs, stale_dropins = _compute_unit_diffs(host_spec, self._paths)
        backup = self._ops.verify_admin_control_backup(
            Path(host_spec.host.admin_recovery_db), max_backup_age_seconds
        )
        drift = self._collect_drift_reasons(
            cur_ptr, cur_link, containers, unit_diffs, stale_dropins
        )
        return HostInspectReport(
            target=host_spec.target,
            vm=host_spec.gcp.vm,
            disk_uuid=host_spec.host.data_disk_uuid,
            current_release_tag=cur_ptr.release_tag if cur_ptr else None,
            previous_release_tag=prev_ptr.release_tag if prev_ptr else None,
            current_symlink_target=cur_link,
            previous_symlink_target=prev_link,
            containers=containers,
            unit_diffs=unit_diffs,
            stale_dropins=stale_dropins,
            backup_status=backup,
            root_free_bytes=self._ops.disk_free_bytes(self._paths.root_fs_path),
            data_disk_free_bytes=self._ops.disk_free_bytes(Path(host_spec.host.data_mount)),
            drift_reasons=drift,
        )

    def _collect_drift_reasons(
        self,
        cur_ptr: ReleaseManifest | None,
        cur_link: str | None,
        containers: tuple[ContainerDigestStatus, ...],
        unit_diffs: tuple[UnitDiff, ...],
        stale_dropins: tuple[str, ...],
    ) -> tuple[str, ...]:
        reasons = self._pointer_and_release_drift(cur_ptr, cur_link)
        reasons.extend(f"systemd unit drift: {d.unit_name}" for d in unit_diffs if d.changed)
        reasons.extend(f"stale drop-in present: {dropin}" for dropin in stale_dropins)
        reasons.extend(
            f"container drift: {c.name} (actual={c.actual_digest}, desired={c.desired_digest})"
            for c in containers
            if not c.in_sync
        )
        return tuple(reasons)

    def _pointer_and_release_drift(
        self, cur_ptr: ReleaseManifest | None, cur_link: str | None
    ) -> list[str]:
        if cur_ptr is None:
            return ["missing /etc/epm/current-release.json"]
        if cur_ptr.host_bundle is None:
            return []
        if cur_link != cur_ptr.release_tag:
            return [
                f"releases/current ({cur_link!r}) != current-release.json ({cur_ptr.release_tag!r})"
            ]
        try:
            verify_staged_release_dir(self._paths.releases_root / cur_link)
        except (ReleaseStagingError, ReleaseManifestError) as exc:
            return [f"staged release integrity failed: {exc}"]
        return []

    def _handle_inspect(self, request: HostReconcileRequest) -> ReconcileResult:
        report = self._build_inspect_report(request.target_spec, request.max_backup_age_seconds)
        return ReconcileResult(
            ok=True,
            exit_code=EXIT_OK,
            verb="inspect",
            target=request.target_spec.target,
            from_tag=report.current_release_tag,
            drift_reasons=report.drift_reasons,
            message="Host inspection completed",
            inspect=report,
        )

    def _check_schema_compat(
        self,
        cur_ptr: ReleaseManifest | None,
        release: ReleaseManifest,
        request: HostReconcileRequest,
    ) -> tuple[bool, str | None]:
        live_ops = self._ops.count_live_operators(Path(request.target_spec.host.admin_db))
        if (
            cur_ptr is not None
            and cur_ptr.schema_compat != release.schema_compat
            and request.mode != "redeploy-zero-op"
            and live_ops > 0
        ):
            return (
                False,
                f"Incompatible schema_compat change ({cur_ptr.schema_compat} -> "
                f"{release.schema_compat}) with {live_ops} live operator(s)",
            )
        return True, None

    def _compute_plan(
        self, request: HostReconcileRequest, release: ReleaseManifest
    ) -> ReconcilePlan:
        host_spec = request.target_spec
        cur_ptr = _load_optional_pointer(Path(host_spec.host.current_release_path))
        cur_link = _read_link_target_optional(self._paths.releases_root / CURRENT_LINK_NAME)
        schema_ok, schema_reason = self._check_schema_compat(cur_ptr, release, request)

        images_to_pull = self._missing_images(release)
        bundle_needs_stage = self._bundle_needs_staging(release)
        unit_diffs, stale_dropins = _compute_unit_diffs(host_spec, self._paths)
        daemon_reload = any(d.changed for d in unit_diffs) or bool(stale_dropins)
        pointer_change = cur_ptr is None or cur_ptr.pin_identity() != release.pin_identity()
        symlink_change = release.host_bundle is not None and cur_link != release.release_tag

        containers = _classify_containers(self._ops.list_containers(), release)
        services = self._services_needing_restart(
            host_spec, unit_diffs, stale_dropins, containers, symlink_change
        )
        outdated_ops = tuple(c for c in containers if c.role == "operator" and not c.in_sync)
        canary_slug, cohort_slugs = _operator_slugs_for_rollout(
            outdated_ops, host_spec.rollout.canary_slug
        )
        backup_gates = self._planned_backup_gates(
            host_spec, request.mode, services, canary_slug, cohort_slugs
        )
        zero_changes = request.mode == "rollout" and not any(
            (
                images_to_pull,
                bundle_needs_stage,
                daemon_reload,
                pointer_change,
                symlink_change,
                services,
                canary_slug,
                cohort_slugs,
            )
        )
        return ReconcilePlan(
            target=host_spec.target,
            release_tag=release.release_tag,
            mode=request.mode,
            schema_compat_ok=schema_ok,
            schema_compat_reason=schema_reason,
            images_to_pull=images_to_pull,
            bundle_needs_stage=bundle_needs_stage,
            unit_diffs=unit_diffs,
            stale_dropins_to_remove=stale_dropins,
            daemon_reload_needed=daemon_reload,
            pointer_will_change=pointer_change,
            symlink_will_change=symlink_change,
            services_to_restart=services,
            canary_slug=canary_slug,
            cohort_slugs=cohort_slugs,
            backup_gates=backup_gates,
            zero_changes=zero_changes,
        )

    def _missing_images(self, release: ReleaseManifest) -> tuple[str, ...]:
        missing: list[str] = []
        if self._ops.inspect_docker_image_id(release.admin_image.digest) is None:
            missing.append(release.admin_image.ref)
        if (
            release.operator_image is not None
            and self._ops.inspect_docker_image_id(release.operator_image.digest) is None
        ):
            missing.append(release.operator_image.ref)
        return tuple(missing)

    def _bundle_needs_staging(self, release: ReleaseManifest) -> bool:
        if release.host_bundle is None:
            return False
        target_dir = self._paths.releases_root / release.release_tag
        if not target_dir.is_dir():
            return True
        try:
            verify_staged_release_dir(target_dir)
            return False
        except ReleaseStagingError, ReleaseManifestError:
            return True

    def _services_needing_restart(
        self,
        host_spec: TargetHostSpec,
        unit_diffs: tuple[UnitDiff, ...],
        stale_dropins: tuple[str, ...],
        containers: tuple[ContainerDigestStatus, ...],
        symlink_change: bool,
    ) -> tuple[str, ...]:
        changed_units = {d.unit_name for d in unit_diffs if d.changed}
        restarts: list[str] = []
        if host_spec.components.h07_onboarding:
            for role in ONBOARDING_SERVICE_ROLES:
                unit = f"epm-h07-{role}.service"
                if symlink_change or unit in changed_units:
                    restarts.append(unit)
        admin_outdated = any(c.role == "admin" and not c.in_sync for c in containers)
        admin_present = any(c.role == "admin" for c in containers)
        if host_spec.components.h03_identity and (
            symlink_change
            or "epm-h03-identity.service" in changed_units
            or bool(stale_dropins)
            or admin_outdated
            or not admin_present
        ):
            restarts.append("epm-h03-identity.service")
        return tuple(restarts)

    def _planned_backup_gates(
        self,
        host_spec: TargetHostSpec,
        mode: str,
        services_to_restart: tuple[str, ...],
        canary_slug: str | None,
        cohort_slugs: tuple[str, ...],
    ) -> tuple[str, ...]:
        if mode == "redeploy-zero-op":
            return ()
        gates: list[str] = []
        if (
            "epm-h03-identity.service" in services_to_restart
            and host_spec.rollout.require_admin_backup_before_restart
        ):
            gates.append("admin-recovery.sqlite fresh verified control recovery point")
        for slug in ([canary_slug] if canary_slug else []) + list(cohort_slugs):
            gates.append(f"operator_backup_runner.py --slug {slug}")
        return tuple(gates)

    def _handle_plan(self, request: HostReconcileRequest) -> ReconcileResult:
        if request.release is None:
            raise HostOperationError("plan requires a release manifest")
        plan = self._compute_plan(request, request.release)
        return ReconcileResult(
            ok=plan.schema_compat_ok,
            exit_code=EXIT_OK if plan.schema_compat_ok else EXIT_ERROR,
            verb="plan",
            target=request.target_spec.target,
            to_tag=request.release.release_tag,
            message=plan.schema_compat_reason or "Plan computed",
            plan=plan,
        )

    def _enforce_zero_op_gate(self, request: HostReconcileRequest) -> None:
        host_spec = request.target_spec
        if not host_spec.rollout.allow_zero_op_redeploy:
            raise HostOperationError(
                f"Zero-op redeploy is disabled for target {host_spec.target!r}"
            )
        expected_token = f"DELETE {host_spec.target.upper()} OPERATORS"
        if request.confirm_zero_op_token != expected_token:
            raise HostOperationError(
                f"Zero-op redeploy requires confirmation token {expected_token!r}"
            )
        live_ops = self._ops.count_live_operators(Path(host_spec.host.admin_db))
        if live_ops > 0:
            raise HostOperationError(
                f"Refusing zero-op redeploy while {live_ops} live operator(s) remain in "
                "admin.sqlite; wipe operators via epm-hosted-redeploy.sh first"
            )

    def _enforce_admin_backup_gate(
        self, request: HostReconcileRequest, services_to_restart: tuple[str, ...]
    ) -> None:
        host_spec = request.target_spec
        if (
            request.mode == "redeploy-zero-op"
            or not host_spec.rollout.require_admin_backup_before_restart
            or "epm-h03-identity.service" not in services_to_restart
        ):
            return
        status = self._ops.verify_admin_control_backup(
            Path(host_spec.host.admin_recovery_db), request.max_backup_age_seconds
        )
        if not status.admin_control_ok:
            raise HostOperationError(
                f"Refusing Admin restart without fresh verified control recovery point: "
                f"{status.admin_control_detail}"
            )

    def _stage_artifacts(
        self, request: HostReconcileRequest, release: ReleaseManifest, changed: list[str]
    ) -> None:
        if request.local_archive_path:
            self._ops.load_docker_archive(Path(request.local_archive_path))
            changed.append(f"loaded_archive:{Path(request.local_archive_path).name}")
        for label, pin in (
            ("admin", release.admin_image),
            ("operator", release.operator_image),
        ):
            if pin is None:
                continue
            if self._ops.inspect_docker_image_id(pin.digest) is None:
                pulled_id = self._ops.pull_docker_image(pin.ref)
                if pulled_id != pin.digest:
                    raise HostOperationError(
                        f"Pulled {label} image digest mismatch: expected {pin.digest}, got {pulled_id}"
                    )
                changed.append(f"pulled_image:{label}:{pin.digest}")
        if release.host_bundle is not None:
            bundle_path = self._ops.ensure_bundle_archive(
                release,
                Path(request.bundle_archive_path) if request.bundle_archive_path else None,
            )
            staged = stage_host_bundle(
                bundle_path,
                releases_root=self._paths.releases_root,
                venvs_root=self._paths.venvs_root,
                expected_sha256=release.host_bundle.sha256,
                expected_release_tag=release.release_tag,
            )
            if not staged.already_staged:
                changed.append(f"staged_bundle:{release.release_tag}")

    def _render_units(
        self, host_spec: TargetHostSpec, plan: ReconcilePlan, changed: list[str]
    ) -> bool:
        desired = _desired_units(host_spec, self._paths)
        reloaded = False
        for diff in plan.unit_diffs:
            if diff.changed:
                atomic_write_text_file(Path(diff.path), desired[diff.unit_name], mode=0o644)
                changed.append(f"rendered_unit:{diff.unit_name}")
        for dropin_str in plan.stale_dropins_to_remove:
            dropin_path = Path(dropin_str)
            dropin_path.unlink(missing_ok=True)
            changed.append(f"removed_stale_dropin:{dropin_path.name}")
        if plan.daemon_reload_needed:
            self._ops.systemctl_daemon_reload()
            reloaded = True
            changed.append("systemctl:daemon-reload")
        return reloaded

    def _restart_control_plane(
        self, host_spec: TargetHostSpec, services: tuple[str, ...]
    ) -> tuple[str, ...]:
        restarted: list[str] = []
        for unit in services:
            self._ops.systemctl_restart(unit)
            restarted.append(unit)
        if "epm-h03-identity.service" in restarted:
            url = f"https://admin.{host_spec.host.domain}/health/ready"
            ok, detail = self._ops.check_health_ready(url, require_zero_degraded=False)
            if not ok:
                raise HostOperationError(f"Admin health check failed at {url}: {detail}")
        return tuple(restarted)

    def _roll_operator_slug(self, slug: str, image_digest: str, host_spec: TargetHostSpec) -> None:
        releases_current = self._paths.releases_root / CURRENT_LINK_NAME
        backup_ok, detail = self._ops.run_operator_backup(slug, releases_current)
        if not backup_ok:
            raise HostOperationError(
                f"Refusing to restart operator {slug}: off-host backup gate failed ({detail})"
            )
        self._ops.roll_operator_container(slug, image_digest, host_spec, releases_current)
        url = f"https://{slug}.{host_spec.host.domain}/health/ready"
        ok, health_detail = self._ops.check_health_ready(url, require_zero_degraded=True)
        if not ok:
            raise HostOperationError(f"Operator {slug} health check failed: {health_detail}")

    def _activate_pointers_and_catalog(
        self,
        request: HostReconcileRequest,
        release: ReleaseManifest,
        changed: list[str],
    ) -> None:
        host_spec = request.target_spec
        _archive_release_manifest(release, self._paths.manifest_archive_dir)
        ptr_changed = write_release_manifest(
            release,
            current_path=Path(host_spec.host.current_release_path),
            previous_path=Path(host_spec.host.previous_release_path),
        )
        if ptr_changed:
            changed.append(f"pointer:{release.release_tag}")
        if release.host_bundle is not None:
            act = activate_staged_release(
                release.release_tag, releases_root=self._paths.releases_root
            )
            if act.changed:
                changed.append(f"symlink:current->{release.release_tag}")
        if self._ops.register_qualified_release(Path(host_spec.host.admin_db), release, host_spec):
            changed.append(f"qualified_release:{release.release_tag}")
        if request.mode == "redeploy-zero-op":
            self._ops.zero_op_reset_and_seed(
                host_spec, release, self._paths.releases_root / CURRENT_LINK_NAME
            )
            changed.append("zero_op_reset_and_seed")

    def _handle_apply(self, request: HostReconcileRequest) -> ReconcileResult:
        if request.release is None:
            raise HostOperationError("apply requires a release manifest")
        host_spec = request.target_spec
        release = request.release
        cur_ptr = _load_optional_pointer(Path(host_spec.host.current_release_path))
        from_tag = cur_ptr.release_tag if cur_ptr else None

        if request.mode == "redeploy-zero-op":
            self._enforce_zero_op_gate(request)

        plan = self._compute_plan(request, release)
        if not plan.schema_compat_ok:
            self._write_audit(
                AuditHistoryEvent(
                    timestamp=utc_now_iso(),
                    actor=request.actor,
                    target=host_spec.target,
                    verb="apply",
                    mode=request.mode,
                    from_tag=from_tag,
                    to_tag=release.release_tag,
                    outcome="refused",
                    detail=plan.schema_compat_reason or "",
                )
            )
            raise HostOperationError(plan.schema_compat_reason or "Incompatible schema_compat")

        if plan.zero_changes:
            self._write_audit(
                AuditHistoryEvent(
                    timestamp=utc_now_iso(),
                    actor=request.actor,
                    target=host_spec.target,
                    verb="apply",
                    mode=request.mode,
                    from_tag=from_tag,
                    to_tag=release.release_tag,
                    outcome="ok",
                    detail="idempotent no-op",
                )
            )
            return ReconcileResult(
                ok=True,
                exit_code=EXIT_OK,
                verb="apply",
                target=host_spec.target,
                from_tag=from_tag,
                to_tag=release.release_tag,
                message="Already converged (0 changes)",
                plan=plan,
            )

        self._enforce_admin_backup_gate(request, plan.services_to_restart)
        changed: list[str] = []
        self._stage_artifacts(request, release, changed)
        daemon_reloaded = self._render_units(host_spec, plan, changed)
        self._activate_pointers_and_catalog(request, release, changed)
        restarted = self._restart_control_plane(host_spec, plan.services_to_restart)
        changed.extend(f"restarted:{unit}" for unit in restarted)

        canary_rolled, cohort_rolled, remaining, awaiting_smoke = self._roll_operators(
            request, plan, release, changed
        )
        self._write_audit(
            AuditHistoryEvent(
                timestamp=utc_now_iso(),
                actor=request.actor,
                target=host_spec.target,
                verb="apply",
                mode=request.mode,
                from_tag=from_tag,
                to_tag=release.release_tag,
                changed_items=tuple(changed),
                outcome="ok",
            )
        )
        return ReconcileResult(
            ok=True,
            exit_code=EXIT_OK,
            verb="apply",
            target=host_spec.target,
            from_tag=from_tag,
            to_tag=release.release_tag,
            changed_items=tuple(changed),
            daemon_reloaded=daemon_reloaded,
            services_restarted=restarted,
            canary_rolled=canary_rolled,
            cohort_rolled=cohort_rolled,
            remaining_cohort_slugs=remaining,
            awaiting_canary_smoke=awaiting_smoke,
            message="Canary rolled; awaiting SMOKE-01..05 before cohort"
            if awaiting_smoke
            else "Host converged cleanly",
            plan=plan,
        )

    def _roll_operators(
        self,
        request: HostReconcileRequest,
        plan: ReconcilePlan,
        release: ReleaseManifest,
        changed: list[str],
    ) -> tuple[str | None, tuple[str, ...], tuple[str, ...], bool]:
        if release.operator_image is None or request.mode == "redeploy-zero-op":
            return None, (), (), False
        digest = release.operator_image.digest
        if request.phase == "canary":
            if plan.canary_slug is not None:
                self._roll_operator_slug(plan.canary_slug, digest, request.target_spec)
                changed.append(f"rolled_canary:{plan.canary_slug}")
                return plan.canary_slug, (), plan.cohort_slugs, True
            return None, (), plan.cohort_slugs, False
        cohort_targets = (
            plan.cohort_slugs
            if request.phase == "cohort"
            else tuple(([plan.canary_slug] if plan.canary_slug else []) + list(plan.cohort_slugs))
        )
        rolled: list[str] = []
        for slug in cohort_targets:
            self._roll_operator_slug(slug, digest, request.target_spec)
            rolled.append(slug)
            changed.append(f"rolled_operator:{slug}")
        return None, tuple(rolled), (), False

    def _handle_verify(self, request: HostReconcileRequest) -> ReconcileResult:
        host_spec = request.target_spec
        report = self._build_inspect_report(host_spec, request.max_backup_age_seconds)
        drift = list(report.drift_reasons)
        admin_url = f"https://admin.{host_spec.host.domain}/health/ready"
        ok_admin, admin_detail = self._ops.check_health_ready(
            admin_url, require_zero_degraded=False
        )
        if not ok_admin:
            drift.append(f"admin health failed: {admin_detail}")
        if host_spec.rollout.canary_slug and any(
            c.slug == host_spec.rollout.canary_slug for c in report.containers
        ):
            canary_url = (
                f"https://{host_spec.rollout.canary_slug}.{host_spec.host.domain}/health/ready"
            )
            ok_canary, canary_detail = self._ops.check_health_ready(
                canary_url, require_zero_degraded=True
            )
            if not ok_canary:
                drift.append(
                    f"canary {host_spec.rollout.canary_slug} health failed: {canary_detail}"
                )
        srv_ok, srv_detail = self._ops.verify_service_runtime(
            self._paths.releases_root / CURRENT_LINK_NAME
        )
        if not srv_ok:
            drift.append(f"service_runtime verify failed: {srv_detail}")
        passed = len(drift) == 0
        return ReconcileResult(
            ok=passed,
            exit_code=EXIT_OK if passed else EXIT_DRIFT,
            verb="verify",
            target=host_spec.target,
            from_tag=report.current_release_tag,
            drift_reasons=tuple(drift),
            message="Zero drift verified" if passed else f"Drift detected ({len(drift)} item(s))",
            inspect=report,
        )

    def _resolve_rollback_manifest(self, request: HostReconcileRequest) -> ReleaseManifest:
        host_spec = request.target_spec
        if request.to_tag is not None:
            archived = self._paths.manifest_archive_dir / f"{request.to_tag}.json"
            assert_not_symlinked(archived)
            if not archived.is_file():
                raise HostOperationError(f"Archived release manifest not found: {archived}")
            return load_release_manifest(archived)
        prev_path = Path(host_spec.host.previous_release_path)
        assert_not_symlinked(prev_path)
        if not prev_path.is_file():
            raise HostOperationError(f"No previous release pointer found at {prev_path}")
        return load_release_manifest(prev_path)

    def _handle_rollback(self, request: HostReconcileRequest) -> ReconcileResult:
        host_spec = request.target_spec
        cur_ptr = _load_optional_pointer(Path(host_spec.host.current_release_path))
        from_tag = cur_ptr.release_tag if cur_ptr else None
        target_manifest = self._resolve_rollback_manifest(request)
        live_ops = self._ops.count_live_operators(Path(host_spec.host.admin_db))
        if cur_ptr is not None and cur_ptr.schema_compat != target_manifest.schema_compat:
            if live_ops > 0 or not request.allow_incompatible_rollback:
                raise HostOperationError(
                    f"Refusing rollback across incompatible schema_compat "
                    f"({cur_ptr.schema_compat} -> {target_manifest.schema_compat}; live_ops={live_ops})"
                )
        plan = self._compute_plan(request, target_manifest)
        self._enforce_admin_backup_gate(request, plan.services_to_restart)
        changed: list[str] = []
        daemon_reloaded = self._render_units(host_spec, plan, changed)
        write_release_manifest(
            target_manifest,
            current_path=Path(host_spec.host.current_release_path),
            previous_path=Path(host_spec.host.previous_release_path),
        )
        changed.append(f"pointer:{target_manifest.release_tag}")
        if target_manifest.host_bundle is not None:
            rollback_staged_release(
                releases_root=self._paths.releases_root, target_tag=target_manifest.release_tag
            )
            changed.append(f"symlink:current->{target_manifest.release_tag}")
        restarted = self._restart_control_plane(host_spec, plan.services_to_restart)
        for unit in restarted:
            changed.append(f"restarted:{unit}")
        if target_manifest.operator_image is not None:
            for slug in ([plan.canary_slug] if plan.canary_slug else []) + list(plan.cohort_slugs):
                self._roll_operator_slug(slug, target_manifest.operator_image.digest, host_spec)
                changed.append(f"rolled_back_operator:{slug}")
        verify_res = self._handle_verify(request)
        outcome: AuditOutcome = "ok" if verify_res.ok else "failed"
        self._write_audit(
            AuditHistoryEvent(
                timestamp=utc_now_iso(),
                actor=request.actor,
                target=host_spec.target,
                verb="rollback",
                mode=request.mode,
                from_tag=from_tag,
                to_tag=target_manifest.release_tag,
                changed_items=tuple(changed),
                outcome=outcome,
                detail=verify_res.message,
            )
        )
        return ReconcileResult(
            ok=verify_res.ok,
            exit_code=verify_res.exit_code,
            verb="rollback",
            target=host_spec.target,
            from_tag=from_tag,
            to_tag=target_manifest.release_tag,
            changed_items=tuple(changed),
            daemon_reloaded=daemon_reloaded,
            services_restarted=restarted,
            drift_reasons=verify_res.drift_reasons,
            message=f"Rolled back to {target_manifest.release_tag}: {verify_res.message}",
            inspect=verify_res.inspect,
        )

    def _handle_cleanup(self, request: HostReconcileRequest) -> ReconcileResult:
        output = self._ops.run_cleanup(apply=request.apply_cleanup, extra_keep=())
        if request.apply_cleanup:
            self._write_audit(
                AuditHistoryEvent(
                    timestamp=utc_now_iso(),
                    actor=request.actor,
                    target=request.target_spec.target,
                    verb="cleanup",
                    mode=request.mode,
                    changed_items=("cleanup:applied",),
                    outcome="ok",
                )
            )
        return ReconcileResult(
            ok=True,
            exit_code=EXIT_OK,
            verb="cleanup",
            target=request.target_spec.target,
            changed_items=("cleanup:applied",) if request.apply_cleanup else (),
            message="Cleanup applied" if request.apply_cleanup else "Cleanup dry-run inspect",
            cleanup_output=output,
        )

    def _write_audit(self, event: AuditHistoryEvent) -> None:
        append_audit_event(self._paths.history_path, event)


def main() -> int:
    """Host entrypoint (epm-ctl-host): reads typed JSON request from stdin, writes JSON result."""
    raw = sys.stdin.read()
    try:
        request = HostReconcileRequest.model_validate_json(raw)
    except Exception as exc:
        err = ReconcileResult(
            ok=False,
            exit_code=EXIT_ERROR,
            verb="inspect",
            target="unknown",
            message=f"Invalid reconcile request JSON: {exc}",
        )
        print(err.model_dump_json())
        return EXIT_ERROR

    reconciler = HostReconciler(SystemHostOperations())
    result = reconciler.execute(request)
    print(result.model_dump_json())
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
