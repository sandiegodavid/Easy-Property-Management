"""Typed HTTP boundary for INSP-001."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.modules.files.application.errors import LOCAL_MAX_FILE_BYTES, FileError
from app.modules.files.infrastructure.upload_scratch import stage_upload_file_single_copy
from app.modules.inspections.application.commands import InspectionRevisionConflict
from app.modules.inspections.application.service import (
    AreaInput,
    InspectionConflictError,
    InspectionError,
    InspectionNotFoundError,
    InspectionService,
    ObservationInput,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.actor_context import require_capability
from app.platform.api_errors import api_problem, domain_problem, workspace_unavailable


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandRequest(Contract):
    expectedRevision: StrictInt = Field(ge=0)
    idempotencyKey: UUID


class ObservationRequest(Contract):
    existingId: UUID | None = None
    priorObservationId: UUID | None = None
    usePriorEvidence: StrictBool = False
    itemName: str = Field(min_length=1, max_length=160)
    conditionState: Literal[
        "good", "fair", "poor", "damaged", "missing", "not_tested", "not_applicable"
    ]
    cleanlinessState: Literal["clean", "needs_cleaning", "not_assessed"] | None = None
    observedOn: date | None = None
    isCompleted: StrictBool = False
    notes: str | None = Field(None, max_length=4000)


class AreaRequest(Contract):
    existingId: UUID | None = None
    displayName: str = Field(min_length=1, max_length=160)
    observations: list[ObservationRequest] = Field(default_factory=list)
    notes: str | None = Field(None, max_length=4000)


class CreateReportRequest(CommandRequest):
    reportKind: Literal["pre_move_in", "post_move_out"]
    walkthroughOn: date
    conductedBy: str = Field(min_length=1, max_length=160)
    tenantPresence: Literal["present", "not_present", "declined", "not_recorded"] = "not_recorded"
    generalNotes: str | None = Field(None, max_length=4000)
    areas: list[AreaRequest] = Field(default_factory=list)
    templateId: UUID | None = None


class TemplateRequest(CommandRequest):
    displayName: str = Field(min_length=1, max_length=160)
    applicability: Literal["residential", "office", "any"] = "any"
    notes: str | None = Field(None, max_length=4000)
    areas: list[AreaRequest] = Field(default_factory=list)


class TemplatePatchRequest(CommandRequest):
    displayName: str | None = Field(None, min_length=1, max_length=160)
    applicability: Literal["residential", "office", "any"] | None = None
    notes: str | None = Field(None, max_length=4000)
    areas: list[AreaRequest] | None = None
    archived: StrictBool | None = None


class ReplaceAreasRequest(CommandRequest):
    areas: list[AreaRequest]


class ReportPatchRequest(CommandRequest):
    walkthroughOn: date | None = None
    conductedBy: str | None = Field(None, min_length=1, max_length=160)
    tenantPresence: Literal["present", "not_present", "declined", "not_recorded"] | None = None
    generalNotes: str | None = Field(None, max_length=4000)


class ObservationPatchRequest(CommandRequest):
    conditionState: (
        Literal["good", "fair", "poor", "damaged", "missing", "not_tested", "not_applicable"] | None
    ) = None
    cleanlinessState: Literal["clean", "needs_cleaning", "not_assessed"] | None = None
    observedOn: date | None = None
    isCompleted: StrictBool | None = None
    notes: str | None = Field(None, max_length=4000)


class AcknowledgmentItem(Contract):
    status: Literal["acknowledged", "disputed", "declined", "not_requested", "pending"]
    notes: str | None = Field(None, max_length=4000)


class AcknowledgmentRequest(CommandRequest):
    acknowledgments: dict[str, AcknowledgmentItem]


class FinalizeRequest(CommandRequest):
    confirmed: StrictBool
    timingExceptionReason: str | None = Field(None, max_length=1000)


class CorrectionRequest(CreateReportRequest):
    correctionReason: str = Field(min_length=1, max_length=1000)


class AbandonCorrectionRequest(CommandRequest):
    reason: str = Field(min_length=1, max_length=1000)


class ComparisonItemRequest(Contract):
    preObservationId: UUID | None = None
    postObservationId: UUID | None = None
    comparisonState: Literal[
        "unchanged",
        "improved",
        "normal_wear",
        "possible_tenant_damage",
        "maintenance_needed",
        "not_comparable",
    ]
    operatorNotes: str | None = Field(None, max_length=4000)


class ComparisonRequest(CommandRequest):
    comparisons: list[ComparisonItemRequest]


class EvidenceLinkResponse(Contract):
    id: str
    fileId: str | None = None
    archivedAt: AwareDatetime | None = None
    archiveReason: str | None = None
    revision: StrictInt = 1
    entityType: Literal["condition_observation"]
    entityId: str
    purpose: Literal["condition_photo", "supporting_document"]
    createdAt: AwareDatetime


class EvidenceResponse(Contract):
    id: str
    originalName: str
    mediaType: str
    sizeBytes: int
    contentSha256: str
    storageProvider: Literal["local", "r2"]
    storageState: Literal["available", "missing", "quarantined"]
    integrityCheckState: Literal["verified", "verification_pending"] = "verified"
    available: bool
    verifiedAt: AwareDatetime
    createdAt: AwareDatetime
    links: list[EvidenceLinkResponse]


class ObservationResponse(Contract):
    id: str
    conditionAreaId: str
    itemName: str
    normalizedName: str
    conditionState: Literal[
        "good", "fair", "poor", "damaged", "missing", "not_tested", "not_applicable"
    ]
    cleanlinessState: Literal["clean", "needs_cleaning", "not_assessed"] | None
    observedOn: date
    isCompleted: bool
    completedAt: AwareDatetime | None
    notes: str | None
    sortOrder: int
    files: list[EvidenceResponse]
    hasRetainedEvidence: bool = False
    priorObservationId: str | None
    usePriorEvidence: bool
    priorFiles: list[EvidenceResponse]
    openIssueId: UUID | None
    openTaskId: UUID | None


class AreaResponse(Contract):
    id: str
    conditionReportId: str
    displayName: str
    normalizedName: str
    sortOrder: int
    notes: str | None
    observations: list[ObservationResponse]


class AcknowledgmentResponse(Contract):
    id: str
    conditionReportId: str
    leaseParticipantId: str
    status: Literal["acknowledged", "disputed", "declined", "not_requested", "pending"]
    acknowledgedOn: AwareDatetime | None
    notes: str | None


class TemplateItemResponse(Contract):
    id: str
    templateId: str
    areaDisplayName: str
    areaNormalizedName: str
    itemName: str
    itemNormalizedName: str
    sortOrder: int
    createdAt: AwareDatetime


class ComparisonItemResponse(Contract):
    id: str
    leaseId: str
    preReportId: str
    postReportId: str
    preObservationId: str | None
    postObservationId: str | None
    comparisonState: Literal[
        "unchanged",
        "improved",
        "normal_wear",
        "possible_tenant_damage",
        "maintenance_needed",
        "not_comparable",
    ]
    operatorNotes: str | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime
    supersededAt: AwareDatetime | None


class AttentionResponse(Contract):
    preMoveIn: Literal["complete", "due", "overdue", "not_due"]
    postMoveOut: Literal["complete", "due", "not_due"]


class InspectionWorkItem(Contract):
    key: str
    leaseId: UUID
    propertyName: str
    rentalName: str
    kind: Literal["pre_move_in", "post_move_out", "comparison"]
    action: Literal["continue", "start", "review", "correct", "await_move_out"]
    reportId: UUID | None
    date: date | None


class InspectionWorkPage(Contract):
    items: list[InspectionWorkItem]
    nextCursor: str | None


class FinalizationReadinessResponse(Contract):
    boundaryOn: date | None
    moveOutMissing: bool
    timingReasonRequired: bool
    hasObservations: bool
    walkthroughInFuture: bool
    futureObservationIds: list[UUID]
    incompleteObservationIds: list[UUID]
    pendingParticipantIds: list[UUID]
    activeParticipantIds: list[UUID]
    recordedParticipantIds: list[UUID]
    participantScopeChanged: bool
    conflictingFinalizedReport: bool
    draft: bool
    leaseVoided: bool


class ReportResponse(Contract):
    revision: StrictInt = Field(ge=0)
    id: str
    leaseId: str
    spaceId: str
    reportKind: Literal["pre_move_in", "post_move_out"]
    status: Literal["draft", "finalized", "superseded", "abandoned"]
    abandonedReason: str | None
    walkthroughOn: date
    conductedBy: str
    tenantPresence: Literal["present", "not_present", "declined", "not_recorded"]
    supersedesReportId: str | None
    correctionReason: str | None
    timingExceptionReason: str | None
    generalNotes: str | None
    finalizedAt: AwareDatetime | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime
    areas: list[AreaResponse]
    acknowledgments: list[AcknowledgmentResponse]
    acknowledgmentComplete: bool


class ReportListResponse(Contract):
    revision: StrictInt = Field(ge=0)
    reports: list[ReportResponse]
    attention: AttentionResponse


class TemplateResponse(Contract):
    revision: StrictInt = Field(ge=0)
    id: str
    displayName: str
    normalizedName: str
    applicability: Literal["residential", "office", "any"]
    notes: str | None
    archivedAt: AwareDatetime | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime
    items: list[TemplateItemResponse]


class ComparisonResponse(Contract):
    revision: StrictInt = Field(ge=0)
    preReport: ReportResponse | None
    postReport: ReportResponse | None
    comparisons: list[ComparisonItemResponse]
    requiresFreshReview: bool
    reviewed: bool
    historicalReports: list[ReportResponse]
    previousComparisons: list[ComparisonItemResponse] = Field(default_factory=list)


class ReportCommandResponse(ReportResponse):
    operationId: UUID


class TemplateCommandResponse(TemplateResponse):
    operationId: UUID


class EvidenceCommandResponse(EvidenceResponse):
    revision: StrictInt = Field(ge=0)
    operationId: UUID


class ComparisonCommandResponse(Contract):
    comparisons: list[ComparisonItemResponse]
    reportPair: tuple[str, str]
    revision: StrictInt = Field(ge=0)
    operationId: UUID


class ConditionEvidenceChoice(Contract):
    id: UUID
    on: date
    areaName: str | None
    itemName: str | None
    status: Literal["finalized", "superseded"]
    condition: str


class ConditionEvidencePage(Contract):
    items: list[ConditionEvidenceChoice]
    nextCursor: str | None


class CommandRecoveryResponse(Contract):
    result: (
        ReportCommandResponse
        | TemplateCommandResponse
        | EvidenceCommandResponse
        | ComparisonCommandResponse
    )


class InspectionCurrentState(Contract):
    scopeKind: Literal["lease", "template"]
    scopeId: UUID | None
    revision: StrictInt = Field(ge=0)
    report: ReportResponse | None = None
    template: TemplateResponse | None = None


class InspectionConflictDetail(Contract):
    code: Literal["inspection_revision_conflict", "inspection_conflict"]
    message: str
    current: InspectionCurrentState | None = None


class InspectionConflictResponse(Contract):
    detail: InspectionConflictDetail


def build_router(service: InspectionService, runtime: WorkspaceRuntime) -> APIRouter:
    router = APIRouter(tags=["inspections"], responses={409: {"model": InspectionConflictResponse}})

    def ready(*, write=True):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    _register_work(router, service, ready)
    _register_reports(router, service, ready)
    _register_templates(router, service, ready)
    _register_checklist(router, service, ready)
    _register_evidence(router, service, ready)
    _register_finalization(router, service, ready)
    _register_comparison(router, service, ready)
    return router


def _invoke(operation):
    try:
        return operation()
    except InspectionRevisionConflict as error:
        raise api_problem(
            409, "inspection_revision_conflict", str(error), current=error.current
        ) from error
    except InspectionNotFoundError as error:
        raise domain_problem(error, status_code=404, code="inspection_not_found") from error
    except InspectionConflictError as error:
        raise domain_problem(error, status_code=409, code="inspection_conflict") from error
    except InspectionError as error:
        raise domain_problem(error, status_code=400, code="inspection_validation") from error


def _areas(values):
    return tuple(
        AreaInput(
            value.displayName,
            tuple(
                ObservationInput(
                    x.itemName,
                    x.conditionState,
                    x.cleanlinessState,
                    None if x.observedOn is None else x.observedOn.isoformat(),
                    x.isCompleted,
                    x.notes,
                    str(x.existingId) if x.existingId else None,
                    str(x.priorObservationId) if x.priorObservationId else None,
                    x.usePriorEvidence,
                )
                for x in value.observations
            ),
            value.notes,
            str(value.existingId) if value.existingId else None,
        )
        for value in values
    )


def _command(request):
    return {
        "expected_revision": request.expectedRevision,
        "idempotency_key": str(request.idempotencyKey),
    }


def _register_work(router, service, ready):
    @router.get(
        "/api/inspection-work",
        response_model=InspectionWorkPage,
        operation_id="listInspectionWork",
    )
    def work_page(
        propertyId: UUID | None = None,
        spaceId: UUID | None = None,
        cursor: str | None = Query(None, max_length=64),
        limit: int = Query(10, ge=1, le=40),
    ):
        ready(write=False)
        return service.work_page(
            property_id=str(propertyId) if propertyId else None,
            space_id=str(spaceId) if spaceId else None,
            cursor=cursor,
            limit=limit,
        )

    @router.get(
        "/api/inspection-commands/by-key/{key}",
        response_model=CommandRecoveryResponse,
        operation_id="getInspectionCommandByKey",
    )
    def recover_by_key(key: UUID):
        ready(write=False)
        return _invoke(lambda: {"result": service.recover_command(idempotency_key=str(key))})

    @router.get(
        "/api/inspection-commands/{operation_id}",
        response_model=CommandRecoveryResponse,
        operation_id="getInspectionCommand",
    )
    def recover(operation_id: UUID):
        ready(write=False)
        return _invoke(lambda: {"result": service.recover_command(operation_id=str(operation_id))})


def _register_reports(router, service, ready):
    @router.post(
        "/api/leases/{lease_id}/condition-reports",
        status_code=status.HTTP_201_CREATED,
        response_model=ReportCommandResponse,
        operation_id="createConditionReport",
    )
    def create(lease_id: UUID, request: CreateReportRequest):
        ready()
        return _invoke(
            lambda: service.create(
                str(lease_id),
                report_kind=request.reportKind,
                walkthrough_on=request.walkthroughOn.isoformat(),
                conducted_by=request.conductedBy,
                tenant_presence=request.tenantPresence,
                general_notes=request.generalNotes,
                areas=_areas(request.areas),
                template_id=str(request.templateId) if request.templateId else None,
                **_command(request),
            )
        )

    @router.get(
        "/api/leases/{lease_id}/condition-reports",
        response_model=ReportListResponse,
        operation_id="listConditionReports",
    )
    def list_reports(lease_id: UUID):
        ready(write=False)
        return _invoke(lambda: service.list_for_lease(str(lease_id)))

    @router.get(
        "/api/leases/{lease_id}/condition-evidence/choices",
        response_model=ConditionEvidencePage,
        operation_id="listConditionEvidenceChoices",
    )
    def evidence_choices(
        lease_id: UUID,
        kind: Literal["observation", "comparison"],
        includeHistorical: bool = False,
        cursor: str | None = None,
        limit: int = Query(25, ge=1, le=50),
    ):
        ready(write=False)
        return _invoke(
            lambda: service.evidence_choices(
                str(lease_id),
                kind,
                include_historical=includeHistorical,
                cursor=cursor,
                limit=limit,
            )
        )


def _register_templates(router, service, ready):
    @router.post(
        "/api/condition-checklist-templates",
        status_code=status.HTTP_201_CREATED,
        response_model=TemplateCommandResponse,
        operation_id="createConditionChecklistTemplate",
    )
    def create_template(request: TemplateRequest):
        ready()
        return _invoke(
            lambda: service.create_template(
                display_name=request.displayName,
                applicability=request.applicability,
                notes=request.notes,
                areas=_areas(request.areas),
                **_command(request),
            )
        )

    @router.get(
        "/api/condition-checklist-templates",
        response_model=list[TemplateResponse],
        operation_id="listConditionChecklistTemplates",
    )
    def list_templates(includeArchived: bool = False):
        ready(write=False)
        return _invoke(lambda: service.list_templates(include_archived=includeArchived))

    @router.get(
        "/api/condition-observations/{observation_id}/report",
        response_model=ReportResponse,
        operation_id="getConditionObservationReport",
    )
    def observation_report(observation_id: UUID):
        ready(write=False)
        return _invoke(lambda: service.report_for_observation(str(observation_id)))

    @router.patch(
        "/api/condition-checklist-templates/{template_id}",
        response_model=TemplateCommandResponse,
        operation_id="patchConditionChecklistTemplate",
    )
    def patch_template(template_id: UUID, request: TemplatePatchRequest):
        ready()
        return _invoke(
            lambda: service.patch_template(
                str(template_id),
                display_name=request.displayName,
                applicability=request.applicability,
                notes=request.notes,
                notes_provided="notes" in request.model_fields_set,
                areas=None if request.areas is None else _areas(request.areas),
                archived=request.archived,
                **_command(request),
            )
        )


def _register_checklist(router, service, ready):
    @router.get(
        "/api/condition-reports/{report_id}",
        response_model=ReportResponse,
        operation_id="getConditionReport",
    )
    def get(report_id: UUID):
        ready(write=False)
        return _invoke(lambda: service.get(str(report_id)))

    @router.get(
        "/api/condition-reports/{report_id}/finalization-readiness",
        response_model=FinalizationReadinessResponse,
        operation_id="getConditionReportFinalizationReadiness",
    )
    def finalization_readiness(report_id: UUID):
        ready(write=False)
        return _invoke(lambda: service.finalization_readiness(str(report_id)))

    @router.patch(
        "/api/condition-reports/{report_id}",
        response_model=ReportCommandResponse,
        operation_id="patchConditionReport",
    )
    def patch_report(report_id: UUID, request: ReportPatchRequest):
        ready()
        return _invoke(
            lambda: service.patch_report(
                str(report_id),
                walkthrough_on=None
                if request.walkthroughOn is None
                else request.walkthroughOn.isoformat(),
                conducted_by=request.conductedBy,
                tenant_presence=request.tenantPresence,
                general_notes=request.generalNotes,
                general_notes_provided="generalNotes" in request.model_fields_set,
                **_command(request),
            )
        )

    @router.put(
        "/api/condition-reports/{report_id}/areas",
        response_model=ReportCommandResponse,
        operation_id="replaceConditionReportAreas",
    )
    def replace_areas(report_id: UUID, request: ReplaceAreasRequest):
        ready()
        return _invoke(
            lambda: service.replace_areas(
                str(report_id), _areas(request.areas), **_command(request)
            )
        )

    @router.patch(
        "/api/condition-observations/{observation_id}",
        response_model=ReportCommandResponse,
        operation_id="patchConditionObservation",
    )
    def patch_observation(observation_id: UUID, request: ObservationPatchRequest):
        ready()
        return _invoke(
            lambda: service.patch_observation(
                str(observation_id),
                condition_state=request.conditionState,
                cleanliness_state=request.cleanlinessState,
                cleanliness_state_provided="cleanlinessState" in request.model_fields_set,
                observed_on=None if request.observedOn is None else request.observedOn.isoformat(),
                is_completed=request.isCompleted,
                notes=request.notes,
                notes_provided="notes" in request.model_fields_set,
                **_command(request),
            )
        )

    @router.put(
        "/api/condition-reports/{report_id}/acknowledgments",
        response_model=ReportCommandResponse,
        operation_id="acknowledgeConditionReport",
    )
    def acknowledge(report_id: UUID, request: AcknowledgmentRequest):
        ready()
        return _invoke(
            lambda: service.acknowledge(
                str(report_id),
                {key: value.model_dump() for key, value in request.acknowledgments.items()},
                **_command(request),
            )
        )


def _register_evidence(router, service, ready):
    @router.post(
        "/api/condition-observations/{observation_id}/evidence",
        status_code=status.HTTP_201_CREATED,
        response_model=EvidenceCommandResponse,
        operation_id="attachConditionEvidence",
        dependencies=[Depends(require_capability("files.write"))],
    )
    def attach_evidence(
        observation_id: UUID,
        file: UploadFile = File(...),
        purpose: Literal["condition_photo", "supporting_document"] = Form(...),
        expected_revision: int = Form(..., ge=0),
        idempotency_key: UUID = Form(...),
    ):
        ready()
        files_svc = getattr(service, "files", None)
        max_bytes = getattr(files_svc, "max_upload_bytes", LOCAL_MAX_FILE_BYTES)
        pool = getattr(files_svc, "upload_scratch_pool", None)
        declared_size = getattr(file, "size", None) or 0
        staged_source = None
        try:
            with pool.reserve_if_needed(declared_size) if pool is not None else nullcontext():
                staged_source, _, _ = stage_upload_file_single_copy(file, max_bytes=max_bytes)
                return _invoke(
                    lambda: service.attach_evidence(
                        str(observation_id),
                        staged_source,
                        file.filename or "evidence",
                        file.content_type or "application/octet-stream",
                        purpose,
                        expected_revision=expected_revision,
                        idempotency_key=str(idempotency_key),
                    )
                )
        except FileError as error:
            status_by_code = {
                "file_too_large": 413,
                "file_type_not_allowed": 415,
                "file_type_mismatch": 422,
                "file_rate_limited": 429,
                "file_provider_unavailable": 503,
            }
            raise api_problem(
                status_by_code.get(error.code, 400), error.code, str(error)
            ) from error
        except OSError as error:
            raise api_problem(
                507, "evidence_staging_failed", "Unable to stage evidence."
            ) from error
        finally:
            if staged_source is not None:
                staged_source.close()


def _register_finalization(router, service, ready):
    @router.post(
        "/api/condition-reports/{report_id}/finalize",
        response_model=ReportCommandResponse,
        operation_id="finalizeConditionReport",
    )
    def finalize(report_id: UUID, request: FinalizeRequest):
        ready()
        return _invoke(
            lambda: service.finalize(
                str(report_id),
                confirmed=request.confirmed,
                timing_exception_reason=request.timingExceptionReason,
                **_command(request),
            )
        )

    @router.post(
        "/api/condition-reports/{report_id}/corrections",
        status_code=status.HTTP_201_CREATED,
        response_model=ReportCommandResponse,
        operation_id="correctConditionReport",
    )
    def correction(report_id: UUID, request: CorrectionRequest):
        ready()

        def operation():
            source = service.get(str(report_id))
            return service.create(
                source["leaseId"],
                report_kind=source["reportKind"],
                walkthrough_on=request.walkthroughOn.isoformat(),
                conducted_by=request.conductedBy,
                tenant_presence=request.tenantPresence,
                general_notes=request.generalNotes,
                areas=_areas(request.areas),
                correction_of=str(report_id),
                correction_reason=request.correctionReason,
                **_command(request),
            )

        return _invoke(operation)

    @router.post(
        "/api/condition-reports/{report_id}/abandon-correction",
        response_model=ReportCommandResponse,
        operation_id="abandonInspectionCorrection",
    )
    def abandon_correction(report_id: UUID, request: AbandonCorrectionRequest):
        ready()
        return _invoke(
            lambda: service.abandon_correction(
                str(report_id), reason=request.reason, **_command(request)
            )
        )


def _register_comparison(router, service, ready):
    @router.get(
        "/api/leases/{lease_id}/condition-comparison",
        response_model=ComparisonResponse,
        operation_id="getConditionComparison",
    )
    def comparison(lease_id: UUID):
        ready(write=False)
        return _invoke(lambda: service.comparison(str(lease_id)))

    @router.put(
        "/api/leases/{lease_id}/condition-comparison",
        response_model=ComparisonCommandResponse,
        operation_id="reviewConditionComparison",
    )
    def save_comparison(lease_id: UUID, request: ComparisonRequest):
        ready()
        return _invoke(
            lambda: service.save_comparisons(
                str(lease_id),
                [
                    {
                        "pre_observation_id": str(item.preObservationId)
                        if item.preObservationId
                        else None,
                        "post_observation_id": str(item.postObservationId)
                        if item.postObservationId
                        else None,
                        "comparison_state": item.comparisonState,
                        "operator_notes": item.operatorNotes,
                    }
                    for item in request.comparisons
                ],
                **_command(request),
            )
        )
