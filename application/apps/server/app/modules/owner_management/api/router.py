from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from app.platform.api_errors import domain_problem, workspace_unavailable

from app.modules.owner_management.application.service import OwnerConcernService
from app.modules.owner_management.domain.models import (
    ConcernCreateCommand,
    FollowUpInput,
    OwnerConcernConflictError,
    OwnerConcernError,
    OwnerConcernNotFoundError,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FollowUpRequest(Contract):
    title: str = Field(min_length=1, max_length=255)
    notes: str | None = Field(default=None, max_length=10_000)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    dueAtUtc: AwareDatetime | None = None
    dueTimezone: str | None = Field(default=None, max_length=128)


class ConcernCreateRequest(Contract):
    expectedRevision: int = Field(strict=True, ge=0, le=0)
    ownerPartyId: UUID
    propertyId: UUID
    concernType: Literal["general_rental", "lease", "tenant", "vacancy"]
    summary: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=10_000)
    raisedAtUtc: AwareDatetime | None = None
    idempotencyKey: UUID
    spaceId: UUID | None = None
    leaseId: UUID | None = None
    tenantPartyId: UUID | None = None
    originatingCommunicationId: UUID | None = None
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    historicalSelectionConfirmed: StrictBool = False
    historicalSelectionReason: str | None = Field(default=None, max_length=1000)
    duplicateConfirmed: StrictBool = False
    duplicateReviewToken: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    correctionReason: str | None = Field(None, max_length=1000)
    duplicateReason: str | None = Field(default=None, max_length=1000)
    replacesConcernId: UUID | None = None
    followUp: FollowUpRequest | None = None


class ConcernPatchRequest(Contract):
    expectedRevision: int = Field(strict=True, ge=1)
    idempotencyKey: UUID
    summary: str | None = Field(default=None, min_length=1, max_length=240)
    description: str | None = Field(default=None, min_length=1, max_length=10_000)
    priority: Literal["low", "normal", "high", "urgent"] | None = None


class TransitionRequest(Contract):
    taskReviewToken: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    expectedRevision: int = Field(strict=True, ge=1)
    idempotencyKey: UUID
    confirmed: StrictBool
    summary: str | None = Field(default=None, min_length=1, max_length=4000)


class ConcernFollowUpRequest(FollowUpRequest):
    expectedRevision: int = Field(strict=True, ge=1)
    idempotencyKey: UUID


class FollowUpSummary(Contract):
    id: UUID
    status: Literal["open", "in_progress", "completed", "cancelled"]
    title: str
    dueAtUtc: AwareDatetime | None = None
    dueTimezone: str | None = None
    priority: Literal["low", "normal", "high", "urgent"] | None = None
    followUpAtUtc: AwareDatetime | None = None
    followUpTimezone: str | None = None
    waitingForLabel: str | None = None
    concernFollowUp: bool | None = None


class LineageSummary(Contract):
    id: UUID
    status: Literal["open", "in_progress", "resolved", "dismissed"]
    summary: str


class OriginatingCommunicationState(Contract):
    id: UUID
    status: Literal["recorded", "superseded"]
    supersededByCommunicationId: UUID | None = None


class RecentCommunicationSummary(Contract):
    id: UUID
    subject: str
    occurredAtUtc: AwareDatetime
    status: Literal["draft", "recorded", "superseded"]
    channel: Literal["phone", "email", "sms", "in_person", "letter", "other"] | None = None
    canUnlink: bool | None = None
    linkId: UUID | None = None


class ConcernConversationOrigin(Contract):
    propertyId: UUID
    propertyName: str
    ownerId: UUID
    ownerName: str


class ConcernConversationChoice(Contract):
    id: UUID
    subject: str
    channel: Literal["phone", "email", "sms", "in_person", "letter", "other"]
    occurredAtUtc: AwareDatetime


class ConcernConversationChoices(Contract):
    items: list[ConcernConversationChoice]
    nextCursor: str | None = None


class UnlinkConcernConversationRequest(Contract):
    linkId: UUID
    reason: str = Field(min_length=1, max_length=1000)


class ConcernFile(Contract):
    id: UUID
    fileId: UUID
    originalName: str
    storageState: Literal["available", "missing", "quarantined"]
    createdAt: AwareDatetime
    archivedAt: AwareDatetime | None = None
    archiveReason: str | None = None


class CurrentSourceState(Contract):
    propertyStatus: Literal["active", "archived"] | None = None
    propertyDisplayName: str | None = None
    ownerRelationshipCurrent: bool | None = None
    ownerArchived: bool
    ownerDisplayName: str | None = None
    spaceStatus: Literal["active", "archived"] | None = None
    spaceDisplayName: str | None = None
    leaseStatus: str | None = None
    leaseActualMoveOutOn: date | None = None
    tenantArchived: bool
    tenantDisplayName: str | None = None
    tenantProfileActive: bool
    tenantParticipationActive: bool | None = None
    occupancyStatus: Literal["occupied", "vacant", "unknown"] | None = None
    availabilityStatus: (
        Literal["available_now", "available_on", "not_available", "unknown"] | None
    ) = None
    availableOn: date | None = None


class ConcernResponse(Contract):
    id: UUID
    revision: int = Field(strict=True, ge=1)
    operationId: UUID | None = None
    ownerPartyId: UUID
    ownerDisplayNameSnapshot: str
    propertyId: UUID
    propertyDisplayNameSnapshot: str
    spaceId: UUID | None = None
    spaceDisplayNameSnapshot: str | None = None
    leaseId: UUID | None = None
    leaseDisplaySnapshot: str | None = None
    tenantPartyId: UUID | None = None
    tenantDisplayNameSnapshot: str | None = None
    originatingCommunicationId: UUID | None = None
    concernType: Literal["general_rental", "lease", "tenant", "vacancy"]
    summary: str
    description: str
    priority: Literal["low", "normal", "high", "urgent"]
    status: Literal["open", "in_progress", "resolved", "dismissed"]
    raisedAtUtc: AwareDatetime
    propertyTimezoneSnapshot: str
    recordedAtUtc: AwareDatetime
    updatedAtUtc: AwareDatetime
    resolvedAtUtc: AwareDatetime | None = None
    resolutionSummary: str | None = None
    dismissedAtUtc: AwareDatetime | None = None
    dismissalReason: str | None = None
    replacesConcernId: UUID | None = None
    observedOccupancyStatus: str | None = None
    observedAvailabilityStatus: str | None = None
    observedAvailableOn: str | None = None
    followUpTasks: list[FollowUpSummary] = []
    activeFollowUpCount: int | None = None
    taskReviewToken: str | None = None
    nextFollowUp: FollowUpSummary | None = None
    linkedCommunicationCount: int = 0
    predecessor: LineageSummary | None = None
    successor: LineageSummary | None = None
    originatingCommunicationState: OriginatingCommunicationState | None = None
    recentCommunications: list[RecentCommunicationSummary] = []
    currentSourceState: CurrentSourceState


class ConcernFollowUpTaskResponse(Contract):
    """Original Task.to_dict snapshot retained by the concern command receipt."""

    id: UUID
    title: str
    notes: str | None
    status: Literal["open", "in_progress", "completed", "cancelled"]
    priority: Literal["low", "normal", "high", "urgent"]
    dueAtUtc: AwareDatetime | None
    dueTimezone: str | None
    isAllDay: StrictBool
    completedAtUtc: AwareDatetime | None
    cancelledAtUtc: AwareDatetime | None
    outcomeNote: str | None
    relatedEntityType: str | None
    relatedEntityId: UUID | None
    relatedLabel: str | None
    createdAtUtc: AwareDatetime
    updatedAtUtc: AwareDatetime
    revision: int = Field(strict=True, ge=1)
    waitingForKind: str | None
    waitingForLabel: str | None
    followUpAt: AwareDatetime | None
    followUpTimezone: str | None
    waitingSetAtUtc: AwareDatetime | None
    waitingClearedAtUtc: AwareDatetime | None
    deletedAtUtc: AwareDatetime | None


class ConcernMutationResponse(ConcernResponse):
    operationId: UUID
    followUpTask: ConcernFollowUpTaskResponse | None = None


class ConcernConflictDetail(Contract):
    code: str
    message: str
    currentRevision: int | None = Field(default=None, strict=True, ge=1)
    current: ConcernResponse | None = None
    candidateConcernIds: list[UUID] | None = Field(default=None, max_length=20)
    candidates: list[ConcernSummaryResponse] | None = Field(default=None, max_length=20)


class ConcernConflictResponse(Contract):
    detail: ConcernConflictDetail


class ConcernSummaryResponse(Contract):
    leaseDisplaySnapshot: str | None = None
    nextFollowUp: FollowUpSummary | None = None
    id: UUID
    ownerPartyId: UUID
    ownerDisplayNameSnapshot: str
    propertyId: UUID
    propertyDisplayNameSnapshot: str
    spaceId: UUID | None = None
    spaceDisplayNameSnapshot: str | None = None
    concernType: Literal["general_rental", "lease", "tenant", "vacancy"]
    summary: str
    priority: Literal["low", "normal", "high", "urgent"]
    status: Literal["open", "in_progress", "resolved", "dismissed"]
    raisedAtUtc: AwareDatetime
    propertyTimezoneSnapshot: str
    activeFollowUpCount: int
    linkedCommunicationCount: int


class ConcernPage(Contract):
    items: list[ConcernSummaryResponse]
    nextCursor: str | None = None


def _concern_invoke(operation):
    try:
        return operation()
    except OwnerConcernNotFoundError as error:
        raise domain_problem(error, status_code=404) from error
    except OwnerConcernConflictError as error:
        raise domain_problem(error, status_code=409, **error.details) from error
    except OwnerConcernError as error:
        raise domain_problem(error, status_code=400) from error


def _concern_follow(value):
    return (
        None
        if value is None
        else FollowUpInput(
            value.title,
            value.notes,
            value.priority,
            value.dueAtUtc.isoformat() if value.dueAtUtc else None,
            value.dueTimezone,
        )
    )


def _concern_command(data):
    return ConcernCreateCommand(
        str(data.ownerPartyId),
        str(data.propertyId),
        data.concernType,
        data.summary,
        data.description,
        data.raisedAtUtc.isoformat() if data.raisedAtUtc else None,
        str(data.idempotencyKey),
        str(data.spaceId) if data.spaceId else None,
        str(data.leaseId) if data.leaseId else None,
        str(data.tenantPartyId) if data.tenantPartyId else None,
        str(data.originatingCommunicationId) if data.originatingCommunicationId else None,
        data.priority,
        data.historicalSelectionConfirmed,
        data.historicalSelectionReason,
        data.duplicateConfirmed,
        data.duplicateReason,
        str(data.replacesConcernId) if data.replacesConcernId else None,
        _concern_follow(data.followUp),
        duplicate_review_token=data.duplicateReviewToken,
        correction_reason=data.correctionReason,
    )


def _concern_scope_filters(
    ownerPartyId: UUID | None = None,
    propertyId: UUID | None = None,
    spaceId: UUID | None = None,
    leaseId: UUID | None = None,
    tenantPartyId: UUID | None = None,
) -> dict[str, object]:
    return {
        "owner_party_id": str(ownerPartyId) if ownerPartyId else None,
        "property_id": str(propertyId) if propertyId else None,
        "space_id": str(spaceId) if spaceId else None,
        "lease_id": str(leaseId) if leaseId else None,
        "tenant_party_id": str(tenantPartyId) if tenantPartyId else None,
    }


def _concern_attribute_filters(
    concernType: Literal["general_rental", "lease", "tenant", "vacancy"] | None = None,
    priority: Literal["low", "normal", "high", "urgent"] | None = None,
    status: Literal["open", "in_progress", "resolved", "dismissed"] | None = None,
    raisedLocalOnOrAfter: date | None = None,
    raisedLocalOnOrBefore: date | None = None,
) -> dict[str, object]:
    return {
        "concern_type": concernType,
        "priority": priority,
        "status": status,
        "raised_local_on_or_after": raisedLocalOnOrAfter.isoformat()
        if raisedLocalOnOrAfter
        else None,
        "raised_local_on_or_before": raisedLocalOnOrBefore.isoformat()
        if raisedLocalOnOrBefore
        else None,
    }


def _concern_flag_filters(
    activeTask: bool | None = None,
    linkedCommunication: bool | None = None,
    q: str | None = Query(None, max_length=240),
    queue: Literal["active", "closed", "needs_action", "waiting", "all"] | None = None,
) -> dict[str, object]:
    return {
        "active_task": activeTask,
        "linked_communication": linkedCommunication,
        "q": q.strip() if q else None,
        "queue": queue,
    }


def _concern_page_filters(
    pageSize: int = Query(100, ge=1, le=500),
    cursor: str | None = None,
) -> dict[str, object]:
    return {"page_size": pageSize, "cursor": cursor}


def _register_collection_routes(router, service, ready, writable) -> None:
    @router.post(
        "",
        operation_id="create_owner_concern",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def create(data: ConcernCreateRequest):
        return _concern_invoke(
            lambda: service.create(_concern_command(data), expected_revision=data.expectedRevision)
        )

    @router.get(
        "",
        operation_id="list_owner_concerns",
        response_model=ConcernPage,
        dependencies=[Depends(ready)],
    )
    def list_concerns(
        scope=Depends(_concern_scope_filters),
        attributes=Depends(_concern_attribute_filters),
        flags=Depends(_concern_flag_filters),
        paging=Depends(_concern_page_filters),
    ):
        items, next_cursor = _concern_invoke(
            lambda: service.list(**scope, **attributes, **flags, **paging)
        )
        return {"items": items, "nextCursor": next_cursor}

    @router.get(
        "/operations/by-key/{key}",
        operation_id="get_owner_concern_operation_by_key",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(ready)],
    )
    def operation_by_key(key: UUID):
        return _concern_invoke(lambda: service.command_operation_by_key(str(key)))

    @router.get(
        "/operations/{operation_id}",
        operation_id="get_owner_concern_operation",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(ready)],
    )
    def operation_by_id(operation_id: UUID):
        return _concern_invoke(lambda: service.command_operation(str(operation_id)))

    @router.get(
        "/conversation-origins/{communication_id}",
        operation_id="list_owner_concern_conversation_origins",
        response_model=list[ConcernConversationOrigin],
        dependencies=[Depends(ready)],
    )
    def conversation_origins(communication_id: UUID):
        return _concern_invoke(lambda: service.conversation_origins(str(communication_id)))

    @router.get(
        "/origin-conversation-choices",
        operation_id="list_owner_concern_origin_choices",
        response_model=ConcernConversationChoices,
        dependencies=[Depends(ready)],
    )
    def origin_choices(
        propertyId: UUID,
        ownerId: UUID,
        q: str = Query("", max_length=240),
        cursor: str | None = Query(None, max_length=4096),
        limit: int = Query(20, ge=1, le=50),
    ):
        return _concern_invoke(
            lambda: service.conversation_choices(
                q, cursor, limit, property_id=str(propertyId), owner_id=str(ownerId)
            )
        )


def _register_conversation_and_file_routes(root, router, service, guards) -> None:
    ready, writable = guards

    @router.get(
        "/{concern_id}",
        operation_id="get_owner_concern",
        response_model=ConcernResponse,
        dependencies=[Depends(ready)],
    )
    def detail(concern_id: UUID):
        return _concern_invoke(lambda: service.get(str(concern_id)))

    @root.get(
        "/api/files/owner-concerns/{concern_id}",
        tags=["files"],
        operation_id="list_owner_concern_files",
        response_model=list[ConcernFile],
        dependencies=[Depends(ready)],
    )
    def concern_files(concern_id: UUID, history: bool = False, offset: int = Query(0, ge=0)):
        return _concern_invoke(
            lambda: service.files(str(concern_id), history=history, offset=offset)
        )

    @router.get(
        "/{concern_id}/conversations",
        operation_id="list_owner_concern_linked_conversations",
        response_model=list[RecentCommunicationSummary],
        dependencies=[Depends(ready)],
    )
    def linked_conversations(concern_id: UUID, offset: int = Query(0, ge=0)):
        return _concern_invoke(lambda: service.linked_conversations(str(concern_id), offset))

    @router.get(
        "/{concern_id}/conversation-choices",
        operation_id="list_owner_concern_conversation_choices",
        response_model=ConcernConversationChoices,
        dependencies=[Depends(ready)],
    )
    def conversation_choices(
        concern_id: UUID,
        q: str = Query("", max_length=240),
        cursor: str | None = Query(None, max_length=4096),
        limit: int = Query(20, ge=1, le=50),
    ):
        return _concern_invoke(
            lambda: service.conversation_choices(q, cursor, limit, concern_id=str(concern_id))
        )

    @router.post(
        "/{concern_id}/conversations/{communication_id}/unlink",
        operation_id="unlink_owner_concern_conversation",
        status_code=204,
        dependencies=[Depends(writable)],
    )
    def unlink_conversation(
        concern_id: UUID, communication_id: UUID, data: UnlinkConcernConversationRequest
    ):
        _concern_invoke(
            lambda: service.unlink_conversation(
                str(concern_id), str(communication_id), str(data.linkId), data.reason
            )
        )
        return Response(status_code=204)

    @router.put(
        "/{concern_id}/conversations/{communication_id}",
        operation_id="link_owner_concern_conversation",
        status_code=204,
        dependencies=[Depends(writable)],
    )
    def link_conversation(concern_id: UUID, communication_id: UUID):
        _concern_invoke(lambda: service.link_conversation(str(concern_id), str(communication_id)))
        return Response(status_code=204)


def _register_mutation_routes(router, service, writable) -> None:
    @router.patch(
        "/{concern_id}",
        operation_id="update_owner_concern",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def patch(concern_id: UUID, data: ConcernPatchRequest):
        return _concern_invoke(
            lambda: service.patch(
                str(concern_id),
                data.model_dump(exclude_unset=True, exclude={"expectedRevision", "idempotencyKey"}),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/{concern_id}/start",
        operation_id="start_owner_concern",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def start(concern_id: UUID, data: TransitionRequest):
        return _concern_invoke(
            lambda: service.transition(
                str(concern_id),
                "in_progress",
                confirmed=data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/{concern_id}/resolve",
        operation_id="resolve_owner_concern",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def resolve(concern_id: UUID, data: TransitionRequest):
        return _concern_invoke(
            lambda: service.transition(
                str(concern_id),
                "resolved",
                confirmed=data.confirmed,
                task_review_token=data.taskReviewToken,
                narrative=data.summary,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/{concern_id}/dismiss",
        operation_id="dismiss_owner_concern",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def dismiss(concern_id: UUID, data: TransitionRequest):
        return _concern_invoke(
            lambda: service.transition(
                str(concern_id),
                "dismissed",
                confirmed=data.confirmed,
                task_review_token=data.taskReviewToken,
                narrative=data.summary,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/{concern_id}/reopen",
        operation_id="reopen_owner_concern",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def reopen(concern_id: UUID, data: TransitionRequest):
        return _concern_invoke(
            lambda: service.transition(
                str(concern_id),
                "open",
                confirmed=data.confirmed,
                narrative=data.summary,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/{concern_id}/follow-ups",
        operation_id="add_owner_concern_follow_up",
        response_model=ConcernMutationResponse,
        dependencies=[Depends(writable)],
    )
    def follow_up(concern_id: UUID, data: ConcernFollowUpRequest):
        return _concern_invoke(
            lambda: service.follow_up(
                str(concern_id),
                _concern_follow(data),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )


def build_router(service: OwnerConcernService, runtime: WorkspaceRuntime) -> APIRouter:
    root = APIRouter()
    router = APIRouter(
        prefix="/api/owner-concerns",
        tags=["owner concerns"],
        responses={409: {"model": ConcernConflictResponse}},
    )

    def ready():
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))

    def writable():
        ready()
        if not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    _register_collection_routes(router, service, ready, writable)
    _register_conversation_and_file_routes(root, router, service, (ready, writable))
    _register_mutation_routes(router, service, writable)
    root.include_router(router)
    return root
