"""Typed request, plan, inspect, result, and audit contracts for epm-ctl (PR 4)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.host_agent.infrastructure.release_manifest import (
    HEX64_RE,
    TAG_RE,
    ReleaseManifest,
    TargetHostSpec,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DRIFT = 2
EXIT_IDENTITY_MISMATCH = 3
EXIT_LOCK_CONTENTION = 4
EXIT_SMOKE_FAILED = 5

DEFAULT_MAX_BACKUP_AGE_SECONDS = 900  # 15 minutes per Design §3.5

ReconcileVerb = Literal["inspect", "plan", "apply", "verify", "rollback", "cleanup", "record-audit"]
ApplyMode = Literal["rollout", "redeploy-zero-op"]
RolloutPhase = Literal["all", "canary", "cohort"]
AuditOutcome = Literal["ok", "failed", "halted_smoke", "refused"]


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AuditHistoryEvent(_ContractModel):
    timestamp: str
    actor: str
    target: str
    verb: ReconcileVerb
    mode: ApplyMode
    from_tag: str | None = None
    to_tag: str | None = None
    changed_items: tuple[str, ...] = ()
    smoke_verdict: str = "not_applicable"
    outcome: AuditOutcome
    detail: str = ""


class HostReconcileRequest(_ContractModel):
    schema_version: Literal[1] = 1
    verb: ReconcileVerb
    target_spec: TargetHostSpec
    release: ReleaseManifest | None = None
    mode: ApplyMode = "rollout"
    phase: RolloutPhase = "canary"
    confirm_zero_op_token: str | None = None
    to_tag: Annotated[str, Field(pattern=TAG_RE.pattern)] | None = None
    local_archive_path: str | None = None
    bundle_archive_path: str | None = None
    apply_cleanup: bool = False
    allow_incompatible_rollback: bool = False
    actor: Annotated[str, Field(min_length=1, max_length=128)] = "operator"
    max_backup_age_seconds: Annotated[int, Field(ge=60, le=86400)] = DEFAULT_MAX_BACKUP_AGE_SECONDS
    audit_event: AuditHistoryEvent | None = None


class UnitDiff(_ContractModel):
    unit_name: str
    path: str
    current_sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)] | None = None
    desired_sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]
    changed: bool


class ContainerDigestStatus(_ContractModel):
    name: str
    container_id: str = ""
    role: Literal["admin", "operator"]
    slug: str | None = None
    running: bool
    actual_digest: str | None = None
    desired_digest: str | None = None
    in_sync: bool


class BackupFreshnessStatus(_ContractModel):
    admin_control_ok: bool
    admin_control_age_seconds: int | None = None
    admin_control_detail: str
    operator_slugs_checked: tuple[str, ...] = ()


class HostInspectReport(_ContractModel):
    target: str
    vm: str
    disk_uuid: str
    current_release_tag: str | None = None
    previous_release_tag: str | None = None
    current_symlink_target: str | None = None
    previous_symlink_target: str | None = None
    containers: tuple[ContainerDigestStatus, ...] = ()
    unit_diffs: tuple[UnitDiff, ...] = ()
    stale_dropins: tuple[str, ...] = ()
    backup_status: BackupFreshnessStatus
    root_free_bytes: int
    data_disk_free_bytes: int
    drift_reasons: tuple[str, ...] = ()


class ReconcilePlan(_ContractModel):
    target: str
    release_tag: str
    mode: ApplyMode
    schema_compat_ok: bool
    schema_compat_reason: str | None = None
    images_to_pull: tuple[str, ...] = ()
    bundle_needs_stage: bool = False
    unit_diffs: tuple[UnitDiff, ...] = ()
    stale_dropins_to_remove: tuple[str, ...] = ()
    onboarding_needs_update: bool = False
    daemon_reload_needed: bool = False
    pointer_will_change: bool = False
    symlink_will_change: bool = False
    services_to_restart: tuple[str, ...] = ()
    canary_slug: str | None = None
    canary_present: bool = False
    cohort_slugs: tuple[str, ...] = ()
    catalog_sync_slugs: tuple[str, ...] = ()
    backup_gates: tuple[str, ...] = ()
    zero_changes: bool = False


class ReconcileResult(_ContractModel):
    ok: bool
    exit_code: int
    verb: ReconcileVerb
    target: str
    from_tag: str | None = None
    to_tag: str | None = None
    changed_items: tuple[str, ...] = ()
    daemon_reloaded: bool = False
    services_restarted: tuple[str, ...] = ()
    canary_rolled: str | None = None
    cohort_rolled: tuple[str, ...] = ()
    remaining_cohort_slugs: tuple[str, ...] = ()
    awaiting_canary_smoke: bool = False
    drift_reasons: tuple[str, ...] = ()
    message: str = ""
    inspect: HostInspectReport | None = None
    plan: ReconcilePlan | None = None
    cleanup_output: str | None = None
