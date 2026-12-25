"""Local-only loopback workspace integrity & remediation FastAPI router and DTOs."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.modules.finance.api.prepaid_check_router import PrepaidCheckMutationResponse
from app.modules.workspace.application.backup_models import BackupError
from app.platform.api_errors import api_problem
from app.platform.remediation_registry import (
    RemediationCommand,
    RemediationError,
    execute_remediation,
)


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


class RecoveryRemediationResult(BaseModel):
    """Typed receipt for operator.reconcile_or_quarantine_recovery_record."""

    id: str
    formKey: str
    schemaVersion: StrictInt
    revision: StrictInt
    status: Literal[
        "active", "outcome_unknown", "reconciled", "discarded", "expired", "quarantined"
    ]
    savedAt: str
    expiresAt: str
    sourceKind: str | None = None
    sourceId: str | None = None
    baseSourceRevision: str | None = None
    payload: dict[str, Any]
    attemptKey: str | None = None
    requestFingerprint: str | None = None
    receipt: dict[str, Any] | None = None
    reuseState: str
    asOf: str
    operationId: str


class WorkspaceRemediationResponse(BaseModel):
    actionId: str
    module: str
    targetId: str
    replayed: bool
    preRemediationBackupRef: str
    result: PrepaidCheckMutationResponse | RecoveryRemediationResult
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


class LocalBackupCaptureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passphrase: str = Field(min_length=12, max_length=256)


class LocalBackupCaptureResponse(BaseModel):
    archivePath: str
    createdAt: str
    degradedModules: list[str]


def _integrity_payload(runtime) -> dict[str, object]:
    if not runtime.ready or runtime.error:
        raise api_problem(
            503, "workspace_unavailable", str(runtime.error or "Workspace is not ready.")
        )
    reports = [
        runtime.degraded_modules[key].to_admin_dict() for key in sorted(runtime.degraded_modules)
    ]
    return {"status": "degraded" if reports else "ok", "degradedModules": reports}


def _capture_local_backup(runtime, backups, passphrase: str) -> dict[str, object]:
    if not runtime.ready or not runtime.can_write or runtime.error:
        raise api_problem(
            503, "workspace_unavailable", str(runtime.error or "Workspace writes unavailable.")
        )
    if backups is None:
        raise api_problem(503, "backup_unavailable", "Local backup service is unavailable.")
    try:
        result = backups.create_backup(passphrase=passphrase, allow_degraded_capture=True)
    except BackupError as error:
        raise api_problem(409, "pre_remediation_backup_failed", str(error)) from error
    return {
        "archivePath": str(result.archive_path),
        "createdAt": str(
            result.archive_contents.header.get("createdAt") or datetime.now(UTC).isoformat()
        ),
        "degradedModules": list(result.degraded_modules),
    }


def build_local_integrity_router(
    *, runtime, prepaid_checks, operator_service=None, backups=None
) -> APIRouter:
    """Local-only loopback workspace integrity & remediation endpoints (never mounted on hosted)."""
    router = APIRouter(tags=["workspace"])

    @router.get(
        "/api/workspace/integrity",
        response_model=WorkspaceIntegrityResponse,
        operation_id="getWorkspaceIntegrity",
    )
    def integrity_status() -> dict[str, object]:
        return _integrity_payload(runtime)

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
        return _integrity_payload(runtime)

    @router.post(
        "/api/workspace/integrity/backup",
        response_model=LocalBackupCaptureResponse,
        operation_id="createLocalPreRemediationBackup",
    )
    def create_pre_remediation_backup(body: LocalBackupCaptureInput) -> dict[str, object]:
        return _capture_local_backup(runtime, backups, body.passphrase)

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
