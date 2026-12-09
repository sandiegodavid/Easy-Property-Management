"""Allowlisted deterministic Tier 2 remediation registry and local-only HTTP router."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import text

from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceNotFoundError,
    PrepaidCheckTransitionCommand,
)
from app.platform.actor_context import SupportActor, support_actor_scope
from app.platform.api_errors import api_problem
from app.platform.module_integrity import diagnose_finance_prepaid_checks
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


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


def _replay_prepaid_void(database_path, idempotency_key: str, target_id: str) -> dict | None:
    """Return prior voided prepaid-check result when idempotency_key already committed."""
    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT action, target_prepaid_check_id, result_prepaid_check_id, "
                        "correlation_id FROM prepaid_check_operations "
                        "WHERE idempotency_key = :key"
                    ),
                    {"key": idempotency_key},
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                return None
            if row["action"] != "void" or row["target_prepaid_check_id"] != target_id:
                raise RemediationError(
                    "remediation_idempotency_conflict",
                    "This idempotency key was already used for a different remediation.",
                    status_code=409,
                )
            return {
                "replayed": True,
                "prepaidCheckId": row["result_prepaid_check_id"],
                "correlationId": row["correlation_id"],
            }
    finally:
        engine.dispose()


def _record_remediation_audit(
    database_path,
    recorder,
    command: RemediationCommand,
    *,
    recheck_cleared: bool,
    correlation_id: str,
) -> None:
    engine = create_sqlite_engine(database_path)
    try:
        with immediate_transaction(engine) as conn:
            recorder.record_change(
                conn.connection.dbapi_connection,
                entity_type="workspace_remediation",
                entity_id=command.idempotency_key,
                action="applied",
                before=None,
                after={
                    "actionId": command.action_id,
                    "module": "finance",
                    "targetId": command.target_id,
                    "expectedTargetRevision": command.expected_target_revision,
                    "findingDigest": command.expected_finding_digest,
                    "preRemediationBackupRef": command.pre_remediation_backup_ref,
                    "adminOperationId": (
                        command.support_actor.admin_operation_id
                        if command.support_actor is not None
                        else None
                    ),
                    "consentReference": command.consent_reference,
                    "recheckCleared": recheck_cleared,
                },
                reason=command.approval_reason,
                correlation_id=correlation_id,
                occurred_at=datetime.now(UTC),
            )
    finally:
        engine.dispose()


def execute_remediation(
    command: RemediationCommand,
    *,
    runtime,
    prepaid_checks,
    recorder,
) -> dict[str, object]:
    """Execute an allowlisted deterministic Tier 2 repair and re-check the module live."""
    if not runtime.ready or not runtime.can_write or runtime.error:
        raise RemediationError(
            "workspace_unavailable",
            str(runtime.error or "Workspace writes are unavailable."),
            status_code=503,
        )
    target_id = _canonical_uuid(command.target_id, "targetId")
    idem_key = _canonical_uuid(command.idempotency_key, "idempotencyKey")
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

    if command.action_id != "finance.void_superseded_prepaid_check":
        raise RemediationError(
            "unsupported_remediation_action",
            f"Unsupported remediation action: {command.action_id}",
            status_code=400,
        )

    database_path = runtime.service.paths.database
    replayed = _replay_prepaid_void(database_path, idem_key, target_id)
    if replayed is not None:
        return {
            "actionId": command.action_id,
            "module": "finance",
            "targetId": target_id,
            "replayed": True,
            "preRemediationBackupRef": backup_ref,
            "result": replayed,
            "remainingDegradedModules": [
                report.to_admin_dict() for report in runtime.degraded_modules.values()
            ],
        }

    engine = create_sqlite_engine(database_path)
    try:
        with engine.connect() as conn:
            findings = diagnose_finance_prepaid_checks(conn)
    finally:
        engine.dispose()

    matching = next((item for item in findings if item.target_id == target_id), None)
    if matching is None:
        raise RemediationError(
            "finding_changed",
            "Target prepaid check no longer matches a superseded scheduled-check finding.",
            status_code=409,
        )
    if matching.digest() != command.expected_finding_digest:
        raise RemediationError(
            "finding_changed",
            "Inspected finding digest no longer matches live database state; re-inspect first.",
            status_code=409,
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
    correlation_id = str(uuid4())
    with scope_ctx:
        try:
            result = prepaid_checks.void(
                target_id,
                PrepaidCheckTransitionCommand(
                    idempotency_key=idem_key,
                    confirmed=True,
                    reason=audit_reason,
                ),
                expected_revision=command.expected_target_revision,
            )
        except FinanceNotFoundError as error:
            raise RemediationError(
                "remediation_target_not_found", str(error), status_code=404
            ) from error
        except FinanceConflictError as error:
            raise RemediationError("remediation_conflict", str(error), status_code=409) from error

        runtime.recheck_degraded_modules(modules={"finance"})
        recheck_cleared = "finance" not in runtime.degraded_modules
        _record_remediation_audit(
            database_path,
            recorder,
            command,
            recheck_cleared=recheck_cleared,
            correlation_id=correlation_id,
        )

    return {
        "actionId": command.action_id,
        "module": "finance",
        "targetId": target_id,
        "replayed": False,
        "preRemediationBackupRef": backup_ref,
        "result": json.loads(json.dumps(result, default=str)),
        "recheckCleared": recheck_cleared,
        "remainingDegradedModules": [
            report.to_admin_dict() for report in runtime.degraded_modules.values()
        ],
    }


class LocalRemediationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actionId: str = Field(min_length=1, max_length=120)
    targetId: UUID
    expectedTargetRevision: StrictInt = Field(ge=0)
    expectedFindingDigest: str = Field(pattern=r"^[0-9a-f]{64}$")
    approvalReason: str = Field(min_length=1, max_length=500)
    preRemediationBackupRef: str = Field(min_length=1, max_length=500)
    idempotencyKey: UUID


def build_local_integrity_router(*, runtime, prepaid_checks, recorder) -> APIRouter:
    """Local-only loopback workspace integrity & remediation endpoints (never mounted on hosted)."""
    router = APIRouter(tags=["workspace"])

    @router.get("/api/workspace/integrity", operation_id="getWorkspaceIntegrity")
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

    @router.post("/api/workspace/integrity/check", operation_id="checkWorkspaceIntegrity")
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

    @router.post("/api/workspace/integrity/remediate", operation_id="remediateWorkspaceIntegrity")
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
                recorder=recorder,
            )
        except RemediationError as error:
            raise api_problem(error.status_code, error.code, str(error)) from error

    return router
