"""Workstation CLI driver for epm-ctl (inspect / plan / apply / verify / rollback / cleanup)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import getpass
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Protocol

from pydantic import ValidationError

from app.modules.host_agent.infrastructure.reconciler_contracts import (
    EXIT_ERROR,
    EXIT_IDENTITY_MISMATCH,
    EXIT_SMOKE_FAILED,
    AuditHistoryEvent,
    HostReconcileRequest,
    ReconcilePlan,
    ReconcileResult,
)
from app.modules.host_agent.infrastructure.reconciler_ops import utc_now_iso
from app.modules.host_agent.infrastructure.release_manifest import (
    ReleaseManifest,
    ReleaseManifestError,
    TargetHostSpec,
    assert_not_symlinked,
    load_release_manifest,
    load_target_host,
)
from app.platform.config import application_root

APP_ROOT = application_root()
HOSTS_DIR = APP_ROOT / "deploy" / "hosts"
TARGET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
HOST_RECONCILER_CMD = (
    "sudo env PYTHONPATH=/opt/epm/releases/current "
    "/opt/epm/host-agent/bin/python -B "
    "-m app.modules.host_agent.infrastructure.reconciler"
)


class WorkstationTransport(Protocol):
    """Dependency-inversion seam for GCP VM verification, IAP SSH RPC, and local smoke runner."""

    def fetch_vm_instance_id(self, spec: TargetHostSpec) -> str: ...
    def send_host_request(
        self, spec: TargetHostSpec, request: HostReconcileRequest
    ) -> ReconcileResult: ...
    def run_canary_smoke(
        self, spec: TargetHostSpec, canary_slug: str, storage_state: Path | None
    ) -> tuple[bool, str]: ...


def resolve_smoke_storage_state(raw_path: str | None) -> Path | None:
    """Validate and resolve --smoke-storage-state to an absolute non-symlinked readable file."""
    if raw_path is None:
        return None
    abs_path = Path(os.path.abspath(os.path.expanduser(raw_path)))
    assert_not_symlinked(abs_path)
    if not abs_path.is_file():
        raise ReleaseManifestError(f"Smoke storageState file not found: {abs_path}")
    if abs_path.stat().st_size == 0:
        raise ReleaseManifestError(f"Smoke storageState file is empty: {abs_path}")
    with abs_path.open("rb") as handle:
        handle.read(1)
    return abs_path


class GcpIapTransport:
    """Default workstation transport using gcloud IAP SSH and local Playwright SMOKE-01..05."""

    def fetch_vm_instance_id(self, spec: TargetHostSpec) -> str:
        proc = subprocess.run(
            [
                "gcloud",
                "compute",
                "instances",
                "describe",
                spec.gcp.vm,
                f"--project={spec.gcp.project}",
                f"--zone={spec.gcp.zone}",
                "--format=value(id)",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(
                f"Failed to verify GCP VM instance ID for {spec.gcp.vm}: {proc.stderr.strip()}"
            )
        return proc.stdout.strip()

    def send_host_request(
        self, spec: TargetHostSpec, request: HostReconcileRequest
    ) -> ReconcileResult:
        try:
            proc = subprocess.run(
                [
                    "gcloud",
                    "compute",
                    "ssh",
                    spec.gcp.vm,
                    f"--project={spec.gcp.project}",
                    f"--zone={spec.gcp.zone}",
                    "--tunnel-through-iap",
                    f"--command={HOST_RECONCILER_CMD}",
                ],
                input=request.model_dump_json(),
                capture_output=True,
                text=True,
                timeout=900,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return ReconcileResult(
                ok=False,
                exit_code=EXIT_ERROR,
                verb=request.verb,
                target=spec.target,
                message=f"SSH RPC transport error: {exc}",
            )
        raw = proc.stdout.strip()
        if not raw:
            return ReconcileResult(
                ok=False,
                exit_code=proc.returncode or EXIT_ERROR,
                verb=request.verb,
                target=spec.target,
                message=proc.stderr.strip() or "Empty response from epm-ctl-host",
            )
        last_line = raw.splitlines()[-1]
        try:
            return ReconcileResult.model_validate_json(last_line)
        except (ValueError, ValidationError) as exc:
            stderr_tail = proc.stderr.strip()[-300:]
            return ReconcileResult(
                ok=False,
                exit_code=proc.returncode or EXIT_ERROR,
                verb=request.verb,
                target=spec.target,
                message=(
                    f"Non-JSON response from epm-ctl-host ({exc}); "
                    f"stdout={last_line[:200]!r} stderr={stderr_tail!r}"
                ),
            )

    def run_canary_smoke(
        self, spec: TargetHostSpec, canary_slug: str, storage_state: Path | None
    ) -> tuple[bool, str]:
        if storage_state is None:
            return (
                False,
                "Missing --smoke-storage-state (required for SMOKE-01..05 canary verification)",
            )
        try:
            resolved = resolve_smoke_storage_state(str(storage_state))
        except (ReleaseManifestError, OSError) as exc:
            return False, str(exc)
        env = dict(os.environ)
        env["EPM_SMOKE_BASE_URL"] = f"https://{canary_slug}.{spec.host.domain}"
        env["EPM_SMOKE_STORAGE_STATE"] = str(resolved)
        proc = subprocess.run(
            ["npm", "run", "test:smoke"],
            cwd=str(APP_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()[-400:]
            return False, detail or "SMOKE-01..05 failed"
        return True, "SMOKE-01..05 passed (5/5)"


def resolve_target_spec(target: str, *, hosts_dir: Path = HOSTS_DIR) -> TargetHostSpec:
    if not TARGET_NAME_RE.fullmatch(target):
        raise ReleaseManifestError(f"Invalid target name: {target!r}")
    return load_target_host(target, hosts_dir=hosts_dir)


def verify_instance_fence(spec: TargetHostSpec, transport: WorkstationTransport) -> str | None:
    actual_id = transport.fetch_vm_instance_id(spec)
    if actual_id != spec.gcp.instance_id:
        return (
            f"GCP VM instance ID mismatch for {spec.target} ({spec.gcp.vm}): "
            f"expected {spec.gcp.instance_id}, got {actual_id}"
        )
    return None


def _format_plan_human(plan: ReconcilePlan) -> str:
    lines = [
        f"Plan for target={plan.target} release={plan.release_tag} mode={plan.mode}",
        f"  schema_compat_ok: {plan.schema_compat_ok}"
        + (f" ({plan.schema_compat_reason})" if plan.schema_compat_reason else ""),
        f"  zero_changes: {plan.zero_changes}",
        f"  images_to_pull: {list(plan.images_to_pull)}",
        f"  bundle_needs_stage: {plan.bundle_needs_stage}",
        f"  onboarding_needs_update: {plan.onboarding_needs_update}",
        f"  daemon_reload_needed: {plan.daemon_reload_needed}",
        f"  pointer_will_change: {plan.pointer_will_change}",
        f"  symlink_will_change: {plan.symlink_will_change}",
        f"  services_to_restart: {list(plan.services_to_restart)}",
        f"  canary_slug: {plan.canary_slug} (present={plan.canary_present})",
        f"  cohort_slugs: {list(plan.cohort_slugs)}",
        f"  backup_gates: {list(plan.backup_gates)}",
    ]
    for diff in plan.unit_diffs:
        marker = "CHANGE" if diff.changed else "UNCHANGED"
        cur_sha = diff.current_sha256 or "absent"
        lines.append(f"  unit [{marker}] {diff.unit_name}: {cur_sha} -> {diff.desired_sha256}")
    return "\n".join(lines)


def _emit_result(result: ReconcileResult, *, as_json: bool) -> None:
    if as_json:
        print(result.model_dump_json(indent=2))
        return
    print(f"[{result.verb}] target={result.target} ok={result.ok} exit={result.exit_code}")
    if result.message:
        print(f"  {result.message}")
    if result.plan is not None:
        print(_format_plan_human(result.plan))
    if result.drift_reasons:
        for reason in result.drift_reasons:
            print(f"  DRIFT: {reason}")
    if result.changed_items:
        print(f"  changed: {', '.join(result.changed_items)}")
    if result.cleanup_output:
        print(result.cleanup_output)


def _load_release_arg(release_path: str) -> ReleaseManifest:
    return load_release_manifest(Path(release_path))


@dataclass(frozen=True)
class _CliContext:
    spec: TargetHostSpec
    transport: WorkstationTransport
    actor: str


def _record_smoke_audit(
    ctx: _CliContext,
    first_res: ReconcileResult,
    *,
    passed: bool,
    detail: str,
) -> None:
    event = AuditHistoryEvent(
        timestamp=utc_now_iso(),
        actor=ctx.actor,
        target=ctx.spec.target,
        verb="apply",
        mode="rollout",
        from_tag=first_res.from_tag,
        to_tag=first_res.to_tag,
        changed_items=first_res.changed_items,
        smoke_verdict="passed" if passed else "failed",
        outcome="ok" if passed else "halted_smoke",
        detail=detail,
    )
    ctx.transport.send_host_request(
        ctx.spec,
        HostReconcileRequest(
            verb="record-audit", target_spec=ctx.spec, actor=ctx.actor, audit_event=event
        ),
    )


def _preflight_smoke_state_if_needed(
    ctx: _CliContext,
    args: argparse.Namespace,
    release: ReleaseManifest,
) -> tuple[Path | None, ReconcileResult | None]:
    resolved_state = resolve_smoke_storage_state(args.smoke_storage_state)
    if args.mode != "rollout" or resolved_state is not None:
        return resolved_state, None
    plan_res = ctx.transport.send_host_request(
        ctx.spec,
        HostReconcileRequest(
            verb="plan", target_spec=ctx.spec, release=release, mode=args.mode, actor=ctx.actor
        ),
    )
    if not plan_res.ok:
        return None, plan_res
    plan = plan_res.plan
    needs_smoke = bool(
        plan and (plan.canary_slug is not None or (plan.canary_present and bool(plan.cohort_slugs)))
    )
    if needs_smoke:
        return None, ReconcileResult(
            ok=False,
            exit_code=EXIT_ERROR,
            verb="apply",
            target=ctx.spec.target,
            to_tag=release.release_tag,
            message=(
                "Refusing rollout before mutating host: --smoke-storage-state is required "
                f"for canary {ctx.spec.rollout.canary_slug!r} SMOKE-01..05 verification"
            ),
        )
    return None, None


def _finish_post_canary(
    ctx: _CliContext,
    args: argparse.Namespace,
    first_req: HostReconcileRequest,
    first_res: ReconcileResult,
) -> ReconcileResult:
    if args.skip_cohort:
        return first_res.model_copy(
            update={
                "awaiting_canary_smoke": False,
                "message": "Canary passed SMOKE-01..05; cohort skipped per --skip-cohort",
            }
        )
    active_res = first_res
    if first_res.remaining_cohort_slugs:
        cohort_res = ctx.transport.send_host_request(
            ctx.spec, first_req.model_copy(update={"phase": "cohort"})
        )
        if not cohort_res.ok:
            return cohort_res
        active_res = cohort_res
    verify_res = ctx.transport.send_host_request(
        ctx.spec, HostReconcileRequest(verb="verify", target_spec=ctx.spec, actor=ctx.actor)
    )
    return active_res.model_copy(
        update={
            "ok": verify_res.ok,
            "exit_code": verify_res.exit_code,
            "canary_rolled": first_res.canary_rolled,
            "awaiting_canary_smoke": False,
            "drift_reasons": verify_res.drift_reasons,
            "message": f"Rollout completed and verified: {verify_res.message}",
        }
    )


def _execute_apply_with_canary_gate(
    args: argparse.Namespace,
    spec: TargetHostSpec,
    transport: WorkstationTransport,
    actor: str,
) -> ReconcileResult:
    ctx = _CliContext(spec=spec, transport=transport, actor=actor)
    release = _load_release_arg(args.release)
    storage_state, preflight_err = _preflight_smoke_state_if_needed(ctx, args, release)
    if preflight_err is not None:
        return preflight_err

    initial_phase = "all" if args.mode == "redeploy-zero-op" else "canary"
    first_req = HostReconcileRequest(
        verb="apply",
        target_spec=spec,
        release=release,
        mode=args.mode,
        phase=initial_phase,
        confirm_zero_op_token=args.confirm_zero_op,
        local_archive_path=args.local_archive,
        bundle_archive_path=args.bundle_archive,
        actor=actor,
    )
    first_res = transport.send_host_request(spec, first_req)
    if not first_res.ok:
        return first_res

    if first_res.awaiting_canary_smoke:
        canary_slug = first_res.canary_rolled or spec.rollout.canary_slug or ""
        smoke_ok, smoke_detail = transport.run_canary_smoke(spec, canary_slug, storage_state)
        _record_smoke_audit(ctx, first_res, passed=smoke_ok, detail=smoke_detail)
        if not smoke_ok:
            rollback_cmd = f"application/scripts/epm-ctl rollback --target {spec.target}"
            return ReconcileResult(
                ok=False,
                exit_code=EXIT_SMOKE_FAILED,
                verb="apply",
                target=spec.target,
                from_tag=first_res.from_tag,
                to_tag=first_res.to_tag,
                changed_items=first_res.changed_items,
                canary_rolled=first_res.canary_rolled,
                remaining_cohort_slugs=first_res.remaining_cohort_slugs,
                awaiting_canary_smoke=True,
                message=(
                    f"Canary SMOKE-01..05 FAILED on {canary_slug}: {smoke_detail}. "
                    f"Cohort rollout HALTED. Roll back immediately with: {rollback_cmd}"
                ),
            )
        return _finish_post_canary(ctx, args, first_req, first_res)

    if first_res.remaining_cohort_slugs and not args.skip_cohort:
        return _finish_post_canary(ctx, args, first_req, first_res)
    return first_res


def _execute_verify(
    args: argparse.Namespace,
    spec: TargetHostSpec,
    transport: WorkstationTransport,
    actor: str,
) -> ReconcileResult:
    storage_state = resolve_smoke_storage_state(args.smoke_storage_state)
    res = transport.send_host_request(
        spec, HostReconcileRequest(verb="verify", target_spec=spec, actor=actor)
    )
    if res.ok and args.run_smoke and spec.rollout.canary_slug:
        smoke_ok, detail = transport.run_canary_smoke(spec, spec.rollout.canary_slug, storage_state)
        if not smoke_ok:
            return res.model_copy(
                update={"ok": False, "exit_code": EXIT_SMOKE_FAILED, "message": detail}
            )
    return res


def _dispatch_command(
    args: argparse.Namespace,
    spec: TargetHostSpec,
    transport: WorkstationTransport,
    actor: str,
) -> ReconcileResult:
    if args.command == "apply":
        return _execute_apply_with_canary_gate(args, spec, transport, actor)
    if args.command == "verify":
        return _execute_verify(args, spec, transport, actor)
    if args.command == "plan":
        req = HostReconcileRequest(
            verb="plan",
            target_spec=spec,
            release=_load_release_arg(args.release),
            mode=args.mode,
            actor=actor,
        )
    elif args.command == "rollback":
        req = HostReconcileRequest(
            verb="rollback",
            target_spec=spec,
            to_tag=args.to,
            allow_incompatible_rollback=args.allow_incompatible_rollback,
            actor=actor,
        )
    elif args.command == "cleanup":
        req = HostReconcileRequest(
            verb="cleanup", target_spec=spec, apply_cleanup=args.apply, actor=actor
        )
    else:
        req = HostReconcileRequest(verb="inspect", target_spec=spec, actor=actor)
    return transport.send_host_request(spec, req)


def run_cli(
    argv: list[str] | None = None,
    *,
    transport: WorkstationTransport | None = None,
    hosts_dir: Path = HOSTS_DIR,
) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    active_transport = transport or GcpIapTransport()
    actor = os.environ.get("EPM_ACTOR") or getpass.getuser()

    try:
        spec = resolve_target_spec(args.target, hosts_dir=hosts_dir)
    except (ReleaseManifestError, OSError, ValueError) as exc:
        print(f"Target spec error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    try:
        mismatch = verify_instance_fence(spec, active_transport)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"Instance verification error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if mismatch is not None:
        err = ReconcileResult(
            ok=False,
            exit_code=EXIT_IDENTITY_MISMATCH,
            verb=args.command,
            target=spec.target,
            message=mismatch,
        )
        _emit_result(err, as_json=args.json)
        return EXIT_IDENTITY_MISMATCH

    try:
        result = _dispatch_command(args, spec, active_transport, actor)
    except (ReleaseManifestError, OSError, ValueError, subprocess.SubprocessError) as exc:
        result = ReconcileResult(
            ok=False,
            exit_code=EXIT_ERROR,
            verb=args.command,
            target=spec.target,
            message=str(exc),
        )
    _emit_result(result, as_json=args.json)
    return result.exit_code


def _add_common_args(sub: argparse.ArgumentParser) -> None:
    sub.add_argument(
        "--target", required=True, help="Target host inventory name (candidate|pilot0)"
    )
    sub.add_argument("--json", action="store_true", help="Emit structured JSON result")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="epm-ctl",
        description="Declarative host release & configuration reconciler CLI for hosted EPM.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_p = sub.add_parser("inspect", help="Read-only live host state inspection")
    _add_common_args(inspect_p)

    plan_p = sub.add_parser("plan", help="Read-only convergence plan diff against release.json")
    _add_common_args(plan_p)
    plan_p.add_argument("--release", required=True, help="Path to release-<tag>.json")
    plan_p.add_argument("--mode", choices=("rollout", "redeploy-zero-op"), default="rollout")

    apply_p = sub.add_parser("apply", help="Idempotently converge host to release.json")
    _add_common_args(apply_p)
    apply_p.add_argument("--release", required=True, help="Path to release-<tag>.json")
    apply_p.add_argument("--mode", choices=("rollout", "redeploy-zero-op"), default="rollout")
    apply_p.add_argument("--confirm-zero-op", default=None, help="Typed zero-op confirm token")
    apply_p.add_argument("--local-archive", default=None, help="Offline images-<tag>.tar on host")
    apply_p.add_argument(
        "--bundle-archive", default=None, help="Offline host-bundle tar.gz on host"
    )
    apply_p.add_argument("--smoke-storage-state", default=None, help="Playwright storageState path")
    apply_p.add_argument("--skip-cohort", action="store_true", help="Stop after canary + smoke")

    verify_p = sub.add_parser("verify", help="Assert zero drift against current-release.json")
    _add_common_args(verify_p)
    verify_p.add_argument("--run-smoke", action="store_true", help="Also run SMOKE-01..05")
    verify_p.add_argument("--smoke-storage-state", default=None)

    rollback_p = sub.add_parser("rollback", help="Roll back to previous-release.json or --to tag")
    _add_common_args(rollback_p)
    rollback_p.add_argument("--to", default=None, help="Archived release tag to roll back to")
    rollback_p.add_argument("--allow-incompatible-rollback", action="store_true")

    cleanup_p = sub.add_parser("cleanup", help="Inspect or prune unreferenced releases & images")
    _add_common_args(cleanup_p)
    cleanup_p.add_argument("--apply", action="store_true", help="Apply cleanup (default dry-run)")
    return parser


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv)
