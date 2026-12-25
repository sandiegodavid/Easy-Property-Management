"""Allowlisted deterministic Tier 2 remediation registry and local-only HTTP router."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import text

from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceNotFoundError,
    PrepaidCheckTransitionCommand,
)
from app.modules.operator.domain.models import (
    OperatorConflict,
    OperatorError,
    OperatorNotFound,
)
from app.platform.actor_context import SupportActor, support_actor_scope
from app.platform.api_errors import api_problem
from app.platform.module_integrity import (
    diagnose_command_recovery,
    diagnose_finance_prepaid_checks,
)
from app.platform.sqlite_engine import create_sqlite_engine
from app.modules.workspace.application.backup_models import BackupError
from app.modules.workspace.application.backup_policy import WorkspaceLockCoordinator
from app.modules.workspace.application.backup_state import BackupStateStore

FINANCE_VOID_ACTION = "finance.void_superseded_prepaid_check"
OPERATOR_RECOVERY_ACTION = "operator.reconcile_or_quarantine_recovery_record"
ACTION_MODULES: dict[str, str] = {
    FINANCE_VOID_ACTION: "finance",
    OPERATOR_RECOVERY_ACTION: "operator_recovery",
}


class RemediationError(RuntimeError):
    """Typed remediation refusal with HTTP status and machine code."""

    def __init__(self, code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class RemediationCommand:
    action_id: str
    target_id: str
    expected_target_revision: int
    expected_finding_digest: str
    approval_reason: str
    idempotency_key: str
    pre_remediation_backup_ref: str
    consent_reference: str | None = None
    support_actor: SupportActor | None = None


def verify_hosted_backup_ready(recovery_service) -> tuple[bool, str | None, int | None, int | None]:
    """Verify off-host recovery covers the live DB state; never mutates business data."""
    if recovery_service is None:
        return False, None, None, None
    if hasattr(recovery_service, "mark_dirty_if_diverged"):
        recovery_service.mark_dirty_if_diverged()
    snap = recovery_service.read_protection_status()
    ready = (
        snap.last_point_id is not None
        and snap.last_verified_at is not None
        and snap.protection_state in {"healthy", "unchanged"}
        and snap.dirty_since is None
    )
    return ready, snap.last_point_id, snap.last_verified_at, snap.dirty_since


def _canonical_uuid(value: str, label: str) -> str:
    try:
        parsed = UUID(value)
    except ValueError as error:
        raise RemediationError(
            "invalid_identifier", f"Invalid {label}.", status_code=400
        ) from error
    if str(parsed) != value:
        raise RemediationError("invalid_identifier", f"Invalid {label}.", status_code=400)
    return value


def _remediation_facts(command: RemediationCommand) -> dict[str, object]:
    return {
        "actionId": command.action_id,
        "module": ACTION_MODULES[command.action_id],
        "targetId": command.target_id,
        "expectedTargetRevision": command.expected_target_revision,
        "findingDigest": command.expected_finding_digest,
        "preRemediationBackupRef": command.pre_remediation_backup_ref.strip(),
        "adminOperationId": command.support_actor.admin_operation_id
        if command.support_actor
        else None,
        "consentReference": command.consent_reference,
    }


def _check_replay_audit_match(
    command: RemediationCommand,
    original_snapshot: str | None,
    recorded_reason: str | None,
    actor_reference: str | None,
) -> str:
    original = json.loads(original_snapshot) if original_snapshot else {}
    expected = _remediation_facts(command)
    # Hosted transport can report a newer verified point on retry.
    if command.support_actor and "preRemediationBackupRef" in original:
        expected["preRemediationBackupRef"] = original["preRemediationBackupRef"]
    if (
        recorded_reason != command.approval_reason.strip()
        or any(original.get(key) != value for key, value in expected.items())
        or (
            command.support_actor
            and actor_reference != f"admin:{command.support_actor.principal_id}"
        )
    ):
        raise RemediationError(
            "remediation_idempotency_conflict",
            "This idempotency key does not match a committed remediation.",
            status_code=409,
        )
    return str(original["preRemediationBackupRef"])


def _replay_prepaid_void(conn, command: RemediationCommand) -> tuple[dict, str] | None:
    row = (
        conn.execute(
            text(
                "SELECT c.action, c.target_id, c.response_json, "
                "a.after_snapshot, a.reason, a.actor_reference "
                "FROM finance_command_operations c LEFT JOIN audit_events a "
                "ON a.entity_type = 'workspace_remediation' "
                "AND a.entity_id = c.idempotency_key "
                "AND a.action = 'applied' WHERE c.idempotency_key = :key"
            ),
            {"key": command.idempotency_key},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    if row["action"] != "void_prepaid_check" or row["target_id"] != command.target_id:
        raise RemediationError(
            "remediation_idempotency_conflict",
            "This idempotency key does not match a committed remediation.",
            status_code=409,
        )
    backup_ref = _check_replay_audit_match(
        command, row["after_snapshot"], row["reason"], row["actor_reference"]
    )
    return json.loads(row["response_json"]), backup_ref


def _replay_operator_recovery(conn, command: RemediationCommand) -> tuple[dict, str] | None:
    row = (
        conn.execute(
            text(
                "SELECT o.entity_type, o.entity_id, o.action, o.result_json, "
                "a.after_snapshot, a.reason, a.actor_reference "
                "FROM operator_operations o LEFT JOIN audit_events a "
                "ON a.entity_type = 'workspace_remediation' "
                "AND a.entity_id = o.idempotency_key "
                "AND a.action = 'applied' WHERE o.idempotency_key = :key"
            ),
            {"key": command.idempotency_key},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    if (
        row["entity_type"] != "operator_recovery"
        or row["entity_id"] != command.target_id
        or row["action"] not in {"reconciled", "quarantined"}
    ):
        raise RemediationError(
            "remediation_idempotency_conflict",
            "This idempotency key does not match a committed remediation.",
            status_code=409,
        )
    backup_ref = _check_replay_audit_match(
        command, row["after_snapshot"], row["reason"], row["actor_reference"]
    )
    return json.loads(row["result_json"]), backup_ref


def _replay_committed_remediation(
    database_path, command: RemediationCommand
) -> tuple[dict, str] | None:
    """Replay only a committed, audited remediation, rejecting cross-action key collisions."""
    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as conn:
            replayed = (
                _replay_prepaid_void(conn, command)
                if command.action_id == FINANCE_VOID_ACTION
                else _replay_operator_recovery(conn, command)
            )
            if replayed is not None:
                return replayed
            prior_audit = conn.execute(
                text(
                    "SELECT 1 FROM audit_events "
                    "WHERE entity_type = 'workspace_remediation' "
                    "AND entity_id = :key AND action = 'applied' LIMIT 1"
                ),
                {"key": command.idempotency_key},
            ).first()
            if prior_audit is not None:
                raise RemediationError(
                    "remediation_idempotency_conflict",
                    "This idempotency key belongs to another committed remediation.",
                    status_code=409,
                )
            return None
    finally:
        engine.dispose()


def _require_local_backup(runtime, backup_ref: str) -> None:
    try:
        path = BackupStateStore(runtime.service.paths.backups).verified_archive(
            backup_ref, runtime.workspace_id
        )
    except BackupError:
        path = None
    if path is None:
        raise RemediationError(
            "pre_remediation_backup_required",
            "Choose an unchanged, verified backup of this workspace before applying a repair.",
            status_code=409,
        )


def _validate_command(command: RemediationCommand) -> tuple[str, str]:
    _canonical_uuid(command.target_id, "targetId")
    _canonical_uuid(command.idempotency_key, "idempotencyKey")
    reason = command.approval_reason.strip()
    backup_ref = command.pre_remediation_backup_ref.strip()
    if not reason:
        raise RemediationError(
            "approval_reason_required", "An approval reason is required.", status_code=400
        )
    if not backup_ref:
        raise RemediationError(
            "pre_remediation_backup_required",
            "A verified pre-remediation backup is required before applying a repair.",
            status_code=409,
        )

    if command.action_id not in ACTION_MODULES:
        raise RemediationError(
            "unsupported_remediation_action",
            f"Unsupported remediation action: {command.action_id}",
            status_code=400,
        )

    return reason, backup_ref


def execute_remediation(
    command: RemediationCommand,
    *,
    runtime,
    prepaid_checks=None,
    operator_service=None,
) -> dict[str, object]:
    """Execute an allowlisted deterministic Tier 2 repair and re-check the module live."""
    if not runtime.ready or not runtime.can_write or runtime.error:
        raise RemediationError(
            "workspace_unavailable",
            str(runtime.error or "Workspace writes are unavailable."),
            status_code=503,
        )
    reason, backup_ref = _validate_command(command)
    database_path = runtime.service.paths.database
    replayed = _replay_committed_remediation(database_path, command)
    if replayed is not None:
        result, original_backup_ref = replayed
        return _remediation_response(runtime, command, result, original_backup_ref, replayed=True)
    if command.support_actor is None:
        try:
            with WorkspaceLockCoordinator(runtime.service.paths).operation():
                _require_local_backup(runtime, backup_ref)
                result = _apply_remediation(
                    command,
                    database_path,
                    reason,
                    prepaid_checks=prepaid_checks,
                    operator_service=operator_service,
                )
        except BackupError as error:
            raise RemediationError("workspace_backup_busy", str(error), status_code=409) from error
    else:
        result = _apply_remediation(
            command,
            database_path,
            reason,
            prepaid_checks=prepaid_checks,
            operator_service=operator_service,
        )
    return _remediation_response(runtime, command, result, backup_ref, replayed=False)


def _verify_matching_finding(
    database_path, command: RemediationCommand, diagnoser, missing_msg: str
):
    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as conn:
            findings = diagnoser(conn)
    finally:
        engine.dispose()
    matching = next((item for item in findings if item.target_id == command.target_id), None)
    if matching is None:
        raise RemediationError("finding_changed", missing_msg, status_code=409)
    if matching.digest() != command.expected_finding_digest:
        raise RemediationError(
            "finding_changed",
            "Inspected finding digest no longer matches live database state; re-inspect first.",
            status_code=409,
        )


def _apply_remediation(
    command: RemediationCommand,
    database_path,
    reason: str,
    *,
    prepaid_checks=None,
    operator_service=None,
):
    if command.action_id == FINANCE_VOID_ACTION:
        return _apply_prepaid_void(command, prepaid_checks, database_path, reason)
    return _apply_operator_recovery_remediation(command, operator_service, database_path, reason)


def _apply_prepaid_void(command, prepaid_checks, database_path, reason: str):
    if prepaid_checks is None:
        raise RemediationError(
            "remediation_service_unavailable",
            "Prepaid check service is unavailable for remediation.",
            status_code=503,
        )
    _verify_matching_finding(
        database_path,
        command,
        diagnose_finance_prepaid_checks,
        "Target prepaid check no longer matches a superseded scheduled-check finding.",
    )
    scope_ctx = (
        support_actor_scope(command.support_actor)
        if command.support_actor is not None
        else nullcontext()
    )
    audit_reason = (
        f"[admin:{command.support_actor.principal_id}] {reason}"
        if command.support_actor is not None
        else reason
    )
    facts = _remediation_facts(command)

    def record_remediation(tx, context):
        tx.record_change(
            entity_type="workspace_remediation",
            entity_id=command.idempotency_key,
            action="applied",
            before=None,
            after=facts,
            reason=reason,
            correlation_id=context.correlation_id,
            occurred_at=datetime.fromisoformat(context.committed_at).astimezone(UTC),
        )

    with scope_ctx:
        try:
            return prepaid_checks.void(
                command.target_id,
                PrepaidCheckTransitionCommand(
                    idempotency_key=command.idempotency_key,
                    confirmed=True,
                    reason=audit_reason,
                ),
                expected_revision=command.expected_target_revision,
                on_void=record_remediation,
                command_context={"workspaceRemediation": facts},
            )
        except FinanceNotFoundError as error:
            raise RemediationError(
                "remediation_target_not_found", str(error), status_code=404
            ) from error
        except FinanceConflictError as error:
            raise RemediationError("remediation_conflict", str(error), status_code=409) from error


def _apply_operator_recovery_remediation(command, operator_service, database_path, reason: str):
    if operator_service is None:
        raise RemediationError(
            "remediation_service_unavailable",
            "Operator recovery service is unavailable for remediation.",
            status_code=503,
        )
    _verify_matching_finding(
        database_path,
        command,
        diagnose_command_recovery,
        "Target recovery record no longer matches an operator recovery integrity finding.",
    )
    scope_ctx = (
        support_actor_scope(command.support_actor)
        if command.support_actor is not None
        else nullcontext()
    )
    audit_reason = (
        f"[admin:{command.support_actor.principal_id}] {reason}"
        if command.support_actor is not None
        else reason
    )
    facts = _remediation_facts(command)

    def record_remediation(tx, correlation_id: str, occurred_at: datetime):
        tx.record_change(
            entity_type="workspace_remediation",
            entity_id=command.idempotency_key,
            action="applied",
            before=None,
            after=facts,
            reason=reason,
            correlation_id=correlation_id,
            occurred_at=occurred_at,
        )

    with scope_ctx:
        try:
            return operator_service.remediate_corrupt_recovery(
                command.target_id,
                expected_revision=command.expected_target_revision,
                idempotency_key=command.idempotency_key,
                reason=audit_reason,
                on_remediated=record_remediation,
            )
        except OperatorNotFound as error:
            raise RemediationError(
                "remediation_target_not_found", str(error), status_code=404
            ) from error
        except OperatorConflict as error:
            raise RemediationError("remediation_conflict", str(error), status_code=409) from error
        except OperatorError as error:
            raise RemediationError("remediation_invalid", str(error), status_code=400) from error


def _remediation_response(runtime, command, result, backup_ref, *, replayed: bool):
    module_key = ACTION_MODULES[command.action_id]
    runtime.recheck_degraded_modules(modules={module_key})
    return {
        "actionId": command.action_id,
        "module": module_key,
        "targetId": command.target_id,
        "replayed": replayed,
        "preRemediationBackupRef": backup_ref,
        "result": json.loads(json.dumps(result, default=str)),
        "recheckCleared": module_key not in runtime.degraded_modules,
        "remainingDegradedModules": [
            report.to_admin_dict() for report in runtime.degraded_modules.values()
        ],
    }


class IntegrityFindingResponse(BaseModel):
    validator: str
    code: str
    targetKind: str
    targetId: str
    targetRevision: int | None
    details: dict[str, str | int | bool | None]


class IntegrityActionResponse(BaseModel):
    actionId: str
    targetId: str
    expectedTargetRevision: int
    findingDigest: str
    summary: str


class IntegrityModuleResponse(BaseModel):
    module: str
    label: str
    accessMode: str
    diagnosticCode: str
    safeSummary: str
    detectedAtUtc: str
    findingDigest: str
    supportReference: str
    findings: list[IntegrityFindingResponse]
    suggestedActions: list[IntegrityActionResponse]


class WorkspaceIntegrityResponse(BaseModel):
    status: str
    degradedModules: list[IntegrityModuleResponse]


class WorkspaceRemediationResponse(BaseModel):
    actionId: str
    module: str
    targetId: str
    replayed: bool
    preRemediationBackupRef: str
    result: dict[str, Any]
    recheckCleared: bool
    remainingDegradedModules: list[IntegrityModuleResponse]


class LocalRemediationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actionId: str = Field(min_length=1, max_length=120)
    targetId: UUID
    expectedTargetRevision: StrictInt = Field(ge=0)
    expectedFindingDigest: str = Field(pattern=r"^[0-9a-f]{64}$")
    approvalReason: str = Field(min_length=1, max_length=500)
    preRemediationBackupRef: str = Field(min_length=1, max_length=500)
    idempotencyKey: UUID


def build_local_integrity_router(*, runtime, prepaid_checks, operator_service=None) -> APIRouter:
    """Local-only loopback workspace integrity & remediation endpoints (never mounted on hosted)."""
    router = APIRouter(tags=["workspace"])

    @router.get(
        "/api/workspace/integrity",
        response_model=WorkspaceIntegrityResponse,
        operation_id="getWorkspaceIntegrity",
    )
    def integrity_status() -> dict[str, object]:
        if not runtime.ready or runtime.error:
            raise api_problem(
                503, "workspace_unavailable", str(runtime.error or "Workspace is not ready.")
            )
        reports = [
            runtime.degraded_modules[key].to_admin_dict()
            for key in sorted(runtime.degraded_modules)
        ]
        return {
            "status": "degraded" if reports else "ok",
            "degradedModules": reports,
        }

    @router.post(
        "/api/workspace/integrity/check",
        response_model=WorkspaceIntegrityResponse,
        operation_id="checkWorkspaceIntegrity",
    )
    def run_integrity_check() -> dict[str, object]:
        if not runtime.ready or runtime.error:
            raise api_problem(
                503, "workspace_unavailable", str(runtime.error or "Workspace is not ready.")
            )
        runtime.recheck_degraded_modules()
        reports = [
            runtime.degraded_modules[key].to_admin_dict()
            for key in sorted(runtime.degraded_modules)
        ]
        return {
            "status": "degraded" if reports else "ok",
            "degradedModules": reports,
        }

    @router.post(
        "/api/workspace/integrity/remediate",
        response_model=WorkspaceRemediationResponse,
        operation_id="remediateWorkspaceIntegrity",
    )
    def remediate_integrity(body: LocalRemediationInput) -> dict[str, object]:
        try:
            return execute_remediation(
                RemediationCommand(
                    action_id=body.actionId,
                    target_id=str(body.targetId),
                    expected_target_revision=body.expectedTargetRevision,
                    expected_finding_digest=body.expectedFindingDigest,
                    approval_reason=body.approvalReason,
                    idempotency_key=str(body.idempotencyKey),
                    pre_remediation_backup_ref=body.preRemediationBackupRef,
                ),
                runtime=runtime,
                prepaid_checks=prepaid_checks,
                operator_service=operator_service,
            )
        except RemediationError as error:
            raise api_problem(error.status_code, error.code, str(error)) from error

    return router
