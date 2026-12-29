"""Strict OPS API contracts; readiness is enforced by the application boundary."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, Field, StrictBool, StrictInt, model_validator

from app.modules.operator.domain.models import (
    Contract,
    OperatorError,
    source_identifier,
    DESTINATIONS,
    CUSTOMIZABLE,
)
from app.platform.actor_context import require_capability, route_capability_dependency
from app.platform.api_errors import domain_problem
from app.modules.operator.api.directory_router import register_directory
from app.modules.operator.api.overview_router import register_overviews
from app.modules.operator.api.search_router import register_search
from app.modules.operator.api.coverage_router import register_coverage
from app.modules.operator.application.recovery_schemas import registered_schemas
from app.modules.operator.api.home_router import register_home

FormKey = Literal[tuple(registered_schemas())]
SourceId = UUID | Literal["1"] | Annotated[str, Field(pattern="^[a-z][a-z0-9_]{0,63}$")]


class PreferenceResponse(Contract):
    appearance: Literal["light", "dark"]
    destinationOrder: list[str]
    hiddenDestinationIds: list[str]
    revision: StrictInt
    updatedAt: AwareDatetime | None
    operationId: UUID | None = None


class RecoveryAction(Contract):
    kind: Literal["api_operation", "setup_guidance"]
    action: str
    label: str


class DegradedModuleNotice(Contract):
    module: str
    label: str
    accessMode: Literal["blocked", "read_only"]
    diagnosticCode: str
    supportReference: str
    detectedAtUtc: AwareDatetime


class PendingPrimaryTransferSummary(Contract):
    transferId: UUID
    direction: Literal["incoming", "outgoing"]
    counterpartyName: str
    expiresAt: AwareDatetime


class PendingBreakGlassSummary(Contract):
    breakGlassId: UUID
    targetKind: Literal["promote_admin", "rebind_email"]
    cooldownEndsAt: AwareDatetime


class CurrentMemberSummary(Contract):
    memberId: UUID
    displayName: str
    role: Literal["primary", "administrator", "editor", "reader"]
    capabilities: list[str]
    pendingPrimaryTransfer: PendingPrimaryTransferSummary | None = None
    pendingBreakGlass: PendingBreakGlassSummary | None = None


class BootstrapResponse(Contract):
    contractVersion: StrictInt
    serverTimeUtc: AwareDatetime
    state: Literal["ready", "busy", "unavailable"]
    workspaceId: UUID | None
    runtimeEpoch: UUID
    canWrite: StrictBool
    reasonCode: (
        Literal[
            "workspace_busy",
            "workspace_missing",
            "workspace_invalid",
            "workspace_migration_required",
            "workspace_unavailable",
            "operator_storage_failure",
        ]
        | None
    )
    capabilities: list[str]
    capabilityVersion: StrictInt
    preferencesState: Literal["available", "unavailable"]
    preferences: PreferenceResponse | None
    recoveryActions: list[RecoveryAction]
    degradedModules: list[DegradedModuleNotice] = Field(default_factory=list)
    currentMember: CurrentMemberSummary | None = None


class MutationInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)
    idempotencyKey: UUID


class ChangeResponse(Contract):
    workspaceId: UUID
    runtimeEpoch: UUID
    sourceRevision: str
    serverTimeUtc: AwareDatetime


class PreferenceInput(MutationInput):
    appearance: Literal["light", "dark"]
    destinationOrder: list[str] = Field(max_length=len(DESTINATIONS))
    hiddenDestinationIds: list[str] = Field(default_factory=list, max_length=len(CUSTOMIZABLE))


class RecoveryInput(MutationInput):
    formKey: FormKey
    schemaVersion: StrictInt = Field(ge=1)
    payload: dict[str, Any]
    sourceKind: (
        Literal[
            "property",
            "space",
            "party",
            "task",
            "communication",
            "maintenance_issue",
            "lease",
            "expense",
            "expense_category",
            "security_deposit_account",
            "owner_rent_report",
            "intake_source",
            "file_link",
            "inspection_lease",
            "condition_report",
            "condition_observation",
            "condition_template",
            "tenant",
            "provider",
            "provider_category",
            "owner_concern",
            "ai_settings",
            "ai_connection",
            "ai_action_limit",
            "ai_draft",
        ]
        | None
    ) = None
    sourceId: SourceId | None = None
    baseSourceRevision: str | None = Field(None, max_length=100)

    @model_validator(mode="after")
    def valid_source_identity(self):
        if self.sourceId is not None:
            source_identifier(self.sourceKind, str(self.sourceId))
        return self


class AttemptInput(MutationInput):
    attemptKey: UUID
    requestFingerprint: str | None = Field(None, pattern="^[0-9a-f]{64}$")


class RecoveryMetadata(Contract):
    label: str | None = None
    id: UUID
    formKey: str
    schemaVersion: StrictInt
    revision: StrictInt
    status: Literal[
        "active", "outcome_unknown", "reconciled", "discarded", "expired", "quarantined"
    ]
    savedAt: AwareDatetime
    expiresAt: AwareDatetime
    sourceKind: str | None
    sourceId: SourceId | None
    baseSourceRevision: str | None


class RecoveredCommandResult(Contract):
    targetId: SourceId
    revision: StrictInt = Field(ge=0)
    status: str | None = Field(max_length=100)
    operationId: UUID


class IntakeRecoveredCommandResult(RecoveredCommandResult):
    evidenceRevisionId: UUID


class FileRecoveredCommandResult(RecoveredCommandResult):
    fileId: UUID
    linkId: UUID


class RecoveryReceipt(Contract):
    sourceKind: str
    sourceId: SourceId
    receiptId: UUID
    attemptKey: UUID
    result: (
        FileRecoveredCommandResult | IntakeRecoveredCommandResult | RecoveredCommandResult | None
    ) = None

    @model_validator(mode="after")
    def valid_receipt_identity(self):
        source_identifier(self.sourceKind, str(self.sourceId))
        if self.result is not None:
            source_identifier(self.sourceKind, str(self.result.targetId))
        return self


class RecoveryResponse(RecoveryMetadata):
    payload: dict[str, Any]
    attemptKey: UUID | None
    requestFingerprint: str | None
    receipt: RecoveryReceipt | None
    reuseState: str
    asOf: AwareDatetime
    operationId: UUID | None = None


class RecoveryPage(Contract):
    items: list[RecoveryMetadata]
    matchingTotal: StrictInt
    nextCursor: str | None
    asOf: AwareDatetime
    sourceRevision: str


def invoke(operation):
    try:
        return operation()
    except OperatorError as error:
        details = (
            {"currentRevision": error.current_revision}
            if getattr(error, "current_revision", None) is not None
            else {}
        )
        raise domain_problem(error, status_code=error.status_code, **details) from error


def build_router(service, *optional_services, **options):
    names = ("directories", "overviews", "search", "coverage", "home")
    resolved = dict(zip(names, optional_services, strict=False))
    resolved.update(options)
    directories = resolved.get("directories")
    overviews = resolved.get("overviews")
    search = resolved.get("search")
    coverage = resolved.get("coverage")
    home = resolved.get("home")
    recovery_dependencies = resolved.get("recovery_dependencies", ())
    coverage_dependencies = resolved.get("coverage_dependencies", ())
    router = APIRouter(prefix="/api/operator", tags=["operator"])
    recovery = APIRouter(dependencies=list(recovery_dependencies))

    if directories is not None:
        dir_router = APIRouter(dependencies=[Depends(require_capability("portfolio.read"))])
        register_directory(dir_router, directories, invoke)
        router.include_router(dir_router)
    if overviews is not None:
        ov_router = APIRouter(dependencies=[Depends(require_capability("home.read"))])
        register_overviews(ov_router, overviews, invoke)
        router.include_router(ov_router)
    if search is not None:
        search_router = APIRouter(dependencies=[Depends(require_capability("search.read"))])
        register_search(search_router, search, invoke)
        router.include_router(search_router)
    if coverage is not None:
        coverage_router = APIRouter(
            dependencies=[
                Depends(route_capability_dependency("portfolio.read", "portfolio.write")),
                *coverage_dependencies,
            ]
        )
        register_coverage(coverage_router, coverage, invoke)
        router.include_router(coverage_router)
    if home is not None:
        home_router = APIRouter(dependencies=[Depends(require_capability("home.read"))])
        register_home(home_router, home)
        router.include_router(home_router)

    @router.get(
        "/bootstrap",
        response_model=BootstrapResponse,
        operation_id="getOperatorBootstrap",
        dependencies=[Depends(require_capability("home.read"))],
    )
    def bootstrap():
        return invoke(service.bootstrap)

    @router.get(
        "/changes",
        response_model=ChangeResponse,
        operation_id="getOperatorChanges",
        dependencies=[Depends(require_capability("home.read"))],
    )
    def changes():
        return invoke(service.changes)

    @router.get(
        "/preferences",
        response_model=PreferenceResponse,
        operation_id="getOperatorPreferences",
        dependencies=[Depends(require_capability("home.read"))],
    )
    def preferences():
        return invoke(service.preferences)

    @router.put(
        "/preferences",
        response_model=PreferenceResponse,
        operation_id="updateOperatorPreferences",
        dependencies=[Depends(require_capability("preferences.self.write"))],
    )
    def update_preferences(data: PreferenceInput):
        return invoke(
            lambda: service.update_preferences(
                appearance=data.appearance,
                destination_order=data.destinationOrder,
                hidden_destination_ids=data.hiddenDestinationIds,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    register_recovery(recovery, service)
    router.include_router(recovery)
    return router


def register_recovery(router, service):
    _register_recovery_collection_routes(router, service)
    _register_recovery_item_routes(router, service)


def _register_recovery_collection_routes(router, service):
    @router.post(
        "/recovery/{record_id}/return",
        response_model=RecoveryResponse,
        operation_id="returnOperatorRecoveryToEditing",
    )
    def return_to_editing(record_id: UUID, data: MutationInput):
        return invoke(
            lambda: service.return_recovery(
                str(record_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get("/recovery", response_model=RecoveryPage, operation_id="listOperatorRecovery")
    def recovery_records(
        limit: int = Query(50, ge=1, le=100),
        cursor: str | None = Query(None, max_length=4096),
        orphaned: bool = Query(False),
    ):
        return invoke(lambda: service.recovery_page(limit=limit, cursor=cursor, orphaned=orphaned))


def _register_recovery_item_routes(router, service):
    @router.get(
        "/recovery/{record_id}", response_model=RecoveryResponse, operation_id="getOperatorRecovery"
    )
    def recovery(record_id: UUID):
        return invoke(lambda: service.recovery(str(record_id)))

    @router.put(
        "/recovery/{record_id}",
        response_model=RecoveryResponse,
        operation_id="saveOperatorRecovery",
        dependencies=[Depends(require_capability("recovery.self.write"))],
    )
    def save_recovery(record_id: UUID, data: RecoveryInput):
        return invoke(
            lambda: service.save_recovery(
                str(record_id),
                form_key=data.formKey,
                schema_version=data.schemaVersion,
                payload=data.payload,
                source_kind=data.sourceKind,
                source_id=str(data.sourceId) if data.sourceId else None,
                base_source_revision=data.baseSourceRevision,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/recovery/{record_id}/discard",
        response_model=RecoveryResponse,
        operation_id="discardOperatorRecovery",
        dependencies=[Depends(require_capability("recovery.self.write"))],
    )
    def discard(record_id: UUID, data: MutationInput):
        return invoke(
            lambda: service.discard_recovery(
                str(record_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/recovery/{record_id}/attempt",
        response_model=RecoveryResponse,
        operation_id="prepareOperatorRecoveryAttempt",
        dependencies=[Depends(require_capability("recovery.self.write"))],
    )
    def attempt(record_id: UUID, data: AttemptInput):
        return invoke(
            lambda: service.prepare_attempt(
                str(record_id),
                attempt_key=str(data.attemptKey),
                request_fingerprint=data.requestFingerprint,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/recovery/{record_id}/reconcile",
        response_model=RecoveryResponse,
        operation_id="reconcileOperatorRecovery",
    )
    def reconcile(record_id: UUID, data: MutationInput):
        return invoke(
            lambda: service.reconcile_recovery(
                str(record_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )
