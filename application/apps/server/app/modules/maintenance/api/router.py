from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.platform.api_errors import (
    api_problem,
    domain_problem,
    require_module_ready,
    workspace_unavailable,
)

from app.modules.maintenance.application.service import MaintenanceService
from app.modules.maintenance.application.work_journal_service import WorkJournalService
from app.modules.maintenance.domain.models import (
    AppointmentCreate,
    AssignmentCreate,
    CostCreate,
    IssueCreate,
    MaintenanceConflictError,
    MaintenanceError,
    MaintenanceNotFoundError,
    QuoteCreate,
    ReporterAttribution,
    ReporterCorrection,
)
from app.modules.maintenance.domain.work_journal import WorkJournalCreate
from app.modules.workspace.application.runtime import WorkspaceRuntime


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)
    idempotencyKey: UUID


class ReporterInput(Contract):
    role: Literal["owner", "tenant", "manager", "staff"]
    subjectKind: Literal["party", "local_operator"]
    partyId: UUID | None = None
    historicalSelectionConfirmed: StrictBool | None = None
    historicalSelectionReason: str | None = Field(None, min_length=1, max_length=1000)


class IssueInput(CommandInput):
    propertyId: UUID
    spaceId: UUID | None = None
    inspectionObservationId: UUID | None = None
    summary: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1, max_length=10000)
    category: Literal[
        "plumbing",
        "electrical",
        "heating_cooling",
        "appliance",
        "structural",
        "safety_security",
        "pest",
        "exterior_grounds",
        "cleaning",
        "other",
    ]
    categoryDetail: str | None = Field(None, max_length=200)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    reportedAtUtc: AwareDatetime | None = None
    reporter: ReporterInput
    idempotencyKey: UUID


class IssuePatch(CommandInput):
    reporter: ReporterInput | None = None
    reporterCorrectionReason: str | None = Field(None, min_length=1, max_length=1000)
    summary: str | None = Field(None, min_length=1, max_length=240)
    description: str | None = Field(None, min_length=1, max_length=10000)
    category: (
        Literal[
            "plumbing",
            "electrical",
            "heating_cooling",
            "appliance",
            "structural",
            "safety_security",
            "pest",
            "exterior_grounds",
            "cleaning",
            "other",
        ]
        | None
    ) = None
    categoryDetail: str | None = Field(None, max_length=200)
    priority: Literal["low", "normal", "high", "urgent"] | None = None


class Reason(CommandInput):
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


class IssueTransitionReason(Reason):
    endOpenAssignment: StrictBool = False


class ReporterCorrectionInput(CommandInput):
    reporter: ReporterInput
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


ENTRY_NOTICE_METHOD = Literal["email", "sms", "phone", "written", "in_person", "portal", "other"]


class AppointmentInput(CommandInput):
    assignmentId: UUID | None = None
    providerPartyId: UUID | None = None
    startsAtUtc: AwareDatetime
    endsAtUtc: AwareDatetime | None = None
    scheduledTimezone: str | None = Field(None, max_length=100)
    purpose: str = Field(min_length=1, max_length=500)
    instructions: str | None = Field(None, max_length=4000)
    entryNoticeSentAt: AwareDatetime | None = None
    entryNoticeMethod: ENTRY_NOTICE_METHOD | None = None
    entryNoticeNotes: str | None = Field(None, max_length=1000)
    idempotencyKey: UUID


class CostInput(CommandInput):
    contextKind: Literal["operator_estimate", "work_reported"]
    label: str = Field(min_length=1, max_length=200)
    amount: str
    observedOn: date
    sourceNote: str | None = Field(None, max_length=4000)
    replacesCostContextId: UUID | None = None
    idempotencyKey: UUID


class ExpenseLinkInput(CommandInput):
    expenseId: UUID
    replacesLinkId: UUID | None = None
    confirmed: StrictBool = False
    idempotencyKey: UUID


class AppointmentPatch(CommandInput):
    assignmentId: UUID | None = None
    providerPartyId: UUID | None = None
    startsAtUtc: AwareDatetime
    endsAtUtc: AwareDatetime | None = None
    scheduledTimezone: str | None = Field(None, max_length=100)
    purpose: str = Field(min_length=1, max_length=500)
    instructions: str | None = Field(None, max_length=4000)
    entryNoticeSentAt: AwareDatetime | None = None
    entryNoticeMethod: ENTRY_NOTICE_METHOD | None = None
    entryNoticeNotes: str | None = Field(None, max_length=1000)
    rescheduleReason: str | None = Field(None, max_length=1000)


class AppointmentFinish(CommandInput):
    confirmed: StrictBool
    outcomeNote: str | None = Field(None, max_length=4000)


class FollowUpInput(CommandInput):
    title: str = Field(min_length=1, max_length=240)
    notes: str | None = Field(None, max_length=10000)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    dueAtUtc: AwareDatetime | None = None
    dueTimezone: str | None = None
    idempotencyKey: UUID


class QuoteInput(CommandInput):
    providerPartyId: UUID
    label: str = Field(min_length=1, max_length=200)
    scopeSummary: str = Field(min_length=1, max_length=4000)
    amount: str
    receivedOn: date
    validThrough: date | None = None
    earliestWorkStartOn: date | None = None
    estimatedWorkFinishOn: date | None = None
    termsNotes: str | None = Field(None, max_length=4000)
    replacesQuoteId: UUID | None = None
    idempotencyKey: UUID


class AssignmentInput(CommandInput):
    providerPartyId: UUID
    quoteId: UUID | None = None
    selectionReason: str | None = Field(None, max_length=1000)
    instructions: str | None = Field(None, max_length=4000)
    directAssignmentConfirmed: StrictBool | None = None
    avoidOverrideConfirmed: StrictBool | None = None
    avoidOverrideReason: str | None = Field(None, max_length=1000)
    replacesAssignmentId: UUID | None = None
    replacementConfirmed: StrictBool | None = None
    endReason: str | None = Field(None, max_length=1000)
    idempotencyKey: UUID


class WorkJournalInput(CommandInput):
    assignmentId: UUID | None = None
    entryKind: Literal[
        "work_started",
        "progress_update",
        "work_blocked",
        "work_completed",
        "general_note",
        "correction",
    ]
    correctedEntryKind: (
        Literal["work_started", "progress_update", "work_blocked", "work_completed", "general_note"]
        | None
    ) = None
    sourceKind: Literal["operator_observation", "provider_report", "other_report"]
    occurredAtUtc: AwareDatetime
    summary: str = Field(min_length=1, max_length=240)
    detail: str | None = Field(None, max_length=4000)
    outcomeStatus: Literal["completed", "partially_completed", "unsuccessful"] | None = None
    outcomeSummary: str | None = Field(None, max_length=4000)
    followUpRequired: StrictBool | None = None
    operatorVerified: StrictBool | None = None
    correctsEntryId: UUID | None = None
    correctionReason: str | None = Field(None, max_length=1000)
    historicalEntryConfirmed: StrictBool | None = None
    idempotencyKey: UUID


class AppointmentResponse(Contract):
    id: UUID
    issueId: UUID
    assignmentId: UUID | None = None
    providerPartyId: UUID | None = None
    startsAtUtc: AwareDatetime
    endsAtUtc: AwareDatetime | None
    scheduledTimezone: str
    purpose: str
    instructions: str | None
    entryNoticeSentAt: AwareDatetime | None = None
    entryNoticeMethod: ENTRY_NOTICE_METHOD | None = None
    entryNoticeNotes: str | None = None
    status: Literal["scheduled", "completed", "cancelled"]
    completedAt: AwareDatetime | None
    outcomeNote: str | None
    cancelledAt: AwareDatetime | None
    cancellationReason: str | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime


class CostResponse(Contract):
    id: UUID
    issueId: UUID
    contextKind: Literal["operator_estimate", "work_reported"]
    label: str
    amountMinor: int
    currencyCode: Literal["USD"]
    observedOn: str
    sourceNote: str | None
    replacesCostContextId: UUID | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    createdAt: AwareDatetime


class ExpenseLinkResponse(Contract):
    id: UUID
    issueId: UUID
    expenseId: UUID
    createdAt: AwareDatetime
    archivedAt: AwareDatetime | None
    archiveReason: str | None


class FileSummaryResponse(Contract):
    id: UUID
    entityType: str
    entityId: UUID
    purpose: str
    fileId: UUID
    createdAt: AwareDatetime
    archivedAt: AwareDatetime | None
    archiveReason: str | None
    originalName: str
    mediaType: str
    sizeBytes: int
    contentSha256: str
    storageState: Literal["available", "missing", "quarantined"]
    integrityCheckState: Literal["verified", "verification_pending"] = "verified"
    available: bool
    verifiedAt: AwareDatetime


class TaskSummaryResponse(Contract):
    id: UUID
    title: str
    status: Literal["open", "in_progress", "completed", "cancelled"]
    priority: Literal["low", "normal", "high", "urgent"]
    dueAtUtc: AwareDatetime | None
    dueTimezone: str | None
    isAllDay: bool
    relatedEntityType: str
    relatedEntityId: UUID
    deletedAtUtc: AwareDatetime | None = None


class PropertySummaryResponse(Contract):
    id: UUID
    displayName: str | None
    status: str | None = None
    timeZone: str | None = None


class SpaceSummaryResponse(Contract):
    id: UUID
    displayName: str | None
    status: str | None = None


class ExpenseSummaryResponse(Contract):
    id: UUID
    propertyId: UUID
    spaceId: UUID | None
    lifecycleStatus: Literal["active", "voided"]
    netAmountMinor: int
    currencyCode: Literal["USD"]
    occurredOn: str
    payeeSnapshot: str
    voidedAt: AwareDatetime | None = None


class AppointmentSummaryResponse(Contract):
    id: UUID
    startsAtUtc: AwareDatetime
    endsAtUtc: AwareDatetime | None
    status: Literal["scheduled", "completed", "cancelled"]


class ReporterResponse(Contract):
    role: Literal["owner", "tenant", "manager", "staff"]
    subjectKind: Literal["party", "local_operator"]
    partyId: UUID | None
    displayName: str
    currentPartyState: Literal["active", "archived"] | None = None


class CommunicationSummaryResponse(Contract):
    id: UUID
    subject: str
    channel: str
    direction: str
    status: str
    occurredAtUtc: AwareDatetime
    occurredTimezone: str


class DetailedAppointmentResponse(AppointmentResponse):
    files: list[FileSummaryResponse] = []


class DetailedCostResponse(CostResponse):
    files: list[FileSummaryResponse] = []


class QuoteFields(Contract):
    id: UUID
    issueId: UUID
    providerPartyId: UUID
    providerDisplayNameSnapshot: str
    label: str
    scopeSummary: str
    amountMinor: int
    currencyCode: Literal["USD"]
    receivedOn: str
    validThrough: str | None
    earliestWorkStartOn: str | None
    estimatedWorkFinishOn: str | None
    termsNotes: str | None
    replacesQuoteId: UUID | None
    withdrawnAt: AwareDatetime | None
    withdrawalReason: str | None
    declinedAt: AwareDatetime | None = None
    declineReason: str | None = None
    createdAt: AwareDatetime
    currentPartyState: Literal["active", "archived"] | None = None
    currentProviderProfileState: Literal["active", "archived"] | None = None


class QuoteResponse(QuoteFields):
    files: list[FileSummaryResponse] = []


class AssignmentResponse(Contract):
    id: UUID
    issueId: UUID
    providerPartyId: UUID
    providerDisplayNameSnapshot: str
    quoteId: UUID | None
    providerSelectionStatusSnapshot: Literal["neutral", "preferred", "avoid"]
    selectionReason: str | None
    avoidOverrideReason: str | None
    instructions: str | None
    replacesAssignmentId: UUID | None
    assignedAt: AwareDatetime
    endedAt: AwareDatetime | None
    endReason: str | None
    currentPartyState: Literal["active", "archived"] | None = None
    currentProviderProfileState: Literal["active", "archived"] | None = None
    files: list[FileSummaryResponse] = []


class QuoteComparisonItem(QuoteFields):
    documentCount: int
    isCurrentAssignment: bool
    isHistoricalAssignment: bool


class QuoteComparisonResponse(Contract):
    issueId: UUID
    quotes: list[QuoteComparisonItem]
    nextOffset: int | None


class DetailedExpenseLinkResponse(ExpenseLinkResponse):
    expense: ExpenseSummaryResponse | None


class WorkJournalPreviewResponse(Contract):
    id: UUID
    issueId: UUID
    assignmentId: UUID | None
    entryKind: Literal[
        "work_started",
        "progress_update",
        "work_blocked",
        "work_completed",
        "general_note",
        "correction",
    ]
    correctedEntryKind: (
        Literal["work_started", "progress_update", "work_blocked", "work_completed", "general_note"]
        | None
    )
    effectiveKind: Literal[
        "work_started", "progress_update", "work_blocked", "work_completed", "general_note"
    ]
    sourceKind: Literal["operator_observation", "provider_report", "other_report"]
    occurredAtUtc: AwareDatetime
    occurredTimezone: str
    summary: str
    detail: str | None
    outcomeStatus: Literal["completed", "partially_completed", "unsuccessful"] | None
    outcomeSummary: str | None
    followUpRequired: bool | None
    operatorVerified: bool | None
    correctsEntryId: UUID | None
    correctionReason: str | None
    recordedAtUtc: AwareDatetime
    isEffective: bool
    files: list[FileSummaryResponse] = []


class IssueSummaryResponse(Contract):
    revision: StrictInt = Field(ge=0)
    id: UUID
    propertyId: UUID
    spaceId: UUID | None
    summary: str
    category: str
    priority: str
    status: str
    reportedAtUtc: AwareDatetime
    reportedTimezone: str
    reporter: ReporterResponse
    property: PropertySummaryResponse
    space: SpaceSummaryResponse | None
    currentAppointment: AppointmentSummaryResponse | None
    activeFollowUpCount: int
    evidenceCount: int
    linkedExpenseCount: int
    activeQuoteCount: int = 0
    currentAssignmentProviderSnapshot: str | None = None


class CostSummaryResponse(Contract):
    latestEstimateMinor: int | None = None
    latestWorkReportedMinor: int | None = None
    acceptedQuoteMinor: int | None = None
    linkedExpensesMinor: int = 0
    varianceMinor: int | None = None
    currencyCode: Literal["USD"] = "USD"


class IssueResponse(Contract):
    revision: StrictInt = Field(ge=0)
    id: UUID
    propertyId: UUID
    spaceId: UUID | None
    inspectionObservationId: UUID | None = None
    summary: str
    description: str
    category: str
    categoryDetail: str | None
    priority: str
    status: str
    reportedAtUtc: AwareDatetime
    reportedTimezone: str
    reporter: ReporterResponse
    resolutionSummary: str | None
    resolvedAt: AwareDatetime | None
    cancellationReason: str | None
    cancelledAt: AwareDatetime | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime
    property: PropertySummaryResponse
    space: SpaceSummaryResponse | None
    files: list[FileSummaryResponse]
    appointments: list[DetailedAppointmentResponse]
    costContexts: list[DetailedCostResponse]
    expenseLinks: list[DetailedExpenseLinkResponse]
    costSummary: CostSummaryResponse
    tasks: list[TaskSummaryResponse]
    communications: list[CommunicationSummaryResponse]
    quotes: list[QuoteResponse] = []
    assignments: list[AssignmentResponse] = []
    workJournalPreview: list[WorkJournalPreviewResponse] = []
    workJournalEntryCount: int = 0
    activeCompletionEvidenceCount: int = 0
    actualWorkStarted: WorkJournalPreviewResponse | None = None
    actualWorkCompleted: WorkJournalPreviewResponse | None = None


class IssuePageResponse(Contract):
    items: list[IssueSummaryResponse]
    nextCursor: str | None


class WorkJournalEntryResponse(Contract):
    id: UUID
    issueId: UUID
    assignmentId: UUID | None
    entryKind: Literal[
        "work_started",
        "progress_update",
        "work_blocked",
        "work_completed",
        "general_note",
        "correction",
    ]
    correctedEntryKind: (
        Literal["work_started", "progress_update", "work_blocked", "work_completed", "general_note"]
        | None
    )
    effectiveKind: Literal[
        "work_started", "progress_update", "work_blocked", "work_completed", "general_note"
    ]
    sourceKind: Literal["operator_observation", "provider_report", "other_report"]
    occurredAtUtc: AwareDatetime
    occurredTimezone: str
    summary: str
    detail: str | None
    outcomeStatus: Literal["completed", "partially_completed", "unsuccessful"] | None
    outcomeSummary: str | None
    followUpRequired: bool | None
    operatorVerified: bool | None
    correctsEntryId: UUID | None
    correctionReason: str | None
    recordedAtUtc: AwareDatetime
    isEffective: bool
    files: list[FileSummaryResponse] = []
    issueSummary: str | None = None
    propertyId: UUID | None = None
    spaceId: UUID | None = None
    providerPartyId: UUID | None = None
    providerDisplayNameSnapshot: str | None = None
    assignedAt: AwareDatetime | None = None
    quoteId: UUID | None = None
    quotedEarliestWorkStartOn: str | None = None
    quotedEstimatedWorkFinishOn: str | None = None
    recordedAssignmentToWorkStartSeconds: int | None = None


class WorkJournalPageResponse(Contract):
    items: list[WorkJournalEntryResponse]
    nextCursor: str | None


class CommandMetadata(Contract):
    revision: StrictInt = Field(ge=0)
    operationId: UUID


class IssueCommandResponse(IssueResponse, CommandMetadata):
    pass


class AppointmentCommandResponse(AppointmentResponse, CommandMetadata):
    pass


class CostCommandResponse(CostResponse, CommandMetadata):
    pass


class ExpenseLinkCommandResponse(ExpenseLinkResponse, CommandMetadata):
    pass


class QuoteCommandResponse(QuoteResponse, CommandMetadata):
    pass


class AssignmentCommandResponse(AssignmentResponse, CommandMetadata):
    pass


class TaskSummaryCommandResponse(TaskSummaryResponse, CommandMetadata):
    pass


class WorkJournalEntryCommandResponse(WorkJournalEntryResponse, CommandMetadata):
    pass


class CommandConflictDetail(Contract):
    code: str
    message: str
    currentRevision: StrictInt | None


class CommandConflictResponse(Contract):
    detail: CommandConflictDetail


class CommandReceiptResponse(Contract):
    operationId: UUID
    idempotencyKey: UUID
    issueId: UUID
    action: str
    expectedRevision: StrictInt = Field(ge=0)
    revision: StrictInt = Field(ge=0)
    effective: bool
    createdAt: AwareDatetime
    request: dict[str, object]
    response: (
        IssueCommandResponse
        | AppointmentCommandResponse
        | CostCommandResponse
        | ExpenseLinkCommandResponse
        | QuoteCommandResponse
        | AssignmentCommandResponse
        | TaskSummaryCommandResponse
        | WorkJournalEntryCommandResponse
    )


def build_router(
    service: MaintenanceService, journal: WorkJournalService, runtime: WorkspaceRuntime
):
    router = APIRouter(
        prefix="/api", tags=["maintenance"], responses={409: {"model": CommandConflictResponse}}
    )

    def ready(write=False):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    def invoke(fn):
        try:
            return fn()
        except MaintenanceNotFoundError as e:
            raise domain_problem(e, status_code=404) from e
        except MaintenanceConflictError as e:
            raise domain_problem(e, status_code=409, currentRevision=e.current_revision) from e
        except MaintenanceError as e:
            raise domain_problem(e, status_code=400) from e

    _register_issues(service, router, ready, invoke)
    _register_directory(service, router, ready, invoke)
    _register_journal(journal, router, ready, invoke)
    _register_details(service, router, ready, invoke)
    _register_lifecycle(service, router, ready, invoke)
    _register_costs(service, router, ready, invoke)
    _register_quotes(service, router, ready, invoke)
    _register_assignments(service, router, ready, invoke)
    _register_updates(service, runtime, router, ready, invoke)
    return router


def _register_issues(service, router, ready, invoke) -> None:
    @router.post(
        "/maintenance-issues",
        operation_id="createMaintenanceIssue",
        response_model=IssueCommandResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create(data: IssueInput):
        ready(True)
        reporter = data.reporter
        return invoke(
            lambda: service.create_issue(
                IssueCreate(
                    str(data.propertyId),
                    str(data.spaceId) if data.spaceId else None,
                    data.summary,
                    data.description,
                    data.category,
                    data.categoryDetail,
                    data.priority,
                    data.reportedAtUtc.isoformat() if data.reportedAtUtc else None,
                    ReporterAttribution(
                        reporter.role,
                        reporter.subjectKind,
                        str(reporter.partyId) if reporter.partyId else None,
                        reporter.historicalSelectionConfirmed,
                        reporter.historicalSelectionReason,
                    ),
                    str(data.inspectionObservationId) if data.inspectionObservationId else None,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.get(
        "/maintenance-command-receipts/{operation_id}",
        response_model=CommandReceiptResponse,
        operation_id="getMaintenanceCommandReceipt",
    )
    def receipt(operation_id: UUID):
        ready()
        return invoke(lambda: service.command_receipt(str(operation_id)))


def _issue_location_filters(
    propertyId: UUID | None = None,
    spaceId: UUID | None = None,
    category: Literal[
        "plumbing",
        "electrical",
        "heating_cooling",
        "appliance",
        "structural",
        "safety_security",
        "pest",
        "exterior_grounds",
        "cleaning",
        "other",
    ]
    | None = None,
    priority: Literal["low", "normal", "high", "urgent"] | None = None,
) -> dict[str, object]:
    return {
        "property_id": str(propertyId) if propertyId else None,
        "space_id": str(spaceId) if spaceId else None,
        "category": category,
        "priority": priority,
    }


def _issue_status_filters(
    status: Literal["open", "in_progress", "resolved", "cancelled"] | None = None,
    statuses: Annotated[
        list[Literal["open", "in_progress", "resolved", "cancelled"]] | None,
        Query(min_length=1, max_length=4),
    ] = None,
    reporterRole: Literal["owner", "tenant", "manager", "staff"] | None = None,
    reporterPartyId: UUID | None = None,
) -> dict[str, object]:
    return {
        "status": status,
        "statuses": statuses,
        "reporter_role": reporterRole,
        "reporter_party_id": str(reporterPartyId) if reporterPartyId else None,
    }


def _issue_actor_filters(
    reporterSubjectKind: Literal["party", "local_operator"] | None = None,
    providerPartyId: UUID | None = None,
    hasActiveQuote: bool | None = None,
    hasCurrentAssignment: bool | None = None,
) -> dict[str, object]:
    return {
        "reporter_subject_kind": reporterSubjectKind,
        "provider_party_id": str(providerPartyId) if providerPartyId else None,
        "has_active_quote": hasActiveQuote,
        "has_current_assignment": hasCurrentAssignment,
    }


def _issue_window_filters(
    reportedFrom: AwareDatetime | None = None,
    reportedTo: AwareDatetime | None = None,
    appointmentFrom: AwareDatetime | None = None,
    appointmentTo: AwareDatetime | None = None,
) -> dict[str, object]:
    return {
        "reported_from": reportedFrom.astimezone(UTC).isoformat() if reportedFrom else None,
        "reported_to": reportedTo.astimezone(UTC).isoformat() if reportedTo else None,
        "appointment_from": (
            appointmentFrom.astimezone(UTC).isoformat() if appointmentFrom else None
        ),
        "appointment_to": appointmentTo.astimezone(UTC).isoformat() if appointmentTo else None,
    }


def _issue_relation_filters(
    hasEvidence: bool | None = None,
    hasLinkedExpense: bool | None = None,
    expenseId: UUID | None = None,
    hasActiveTask: bool | None = None,
) -> dict[str, object]:
    return {
        "has_evidence": hasEvidence,
        "has_linked_expense": hasLinkedExpense,
        "expense_id": str(expenseId) if expenseId else None,
        "has_active_task": hasActiveTask,
    }


def _issue_page_filters(
    search: str | None = Query(None, max_length=200),
    sortBy: Literal[
        "priority", "reported_newest", "reported_oldest", "updated_newest"
    ] = "priority",
    cursor: str | None = None,
    pageSize: int = Query(100, ge=1, le=500),
) -> dict[str, object]:
    return {"search": search, "sort_by": sortBy, "cursor": cursor, "page_size": pageSize}


def _issue_primary_filters(
    location=Depends(_issue_location_filters),
    status_filters=Depends(_issue_status_filters),
    actors=Depends(_issue_actor_filters),
) -> dict[str, object]:
    return {**location, **status_filters, **actors}


def _issue_secondary_filters(
    windows=Depends(_issue_window_filters),
    relations=Depends(_issue_relation_filters),
    paging=Depends(_issue_page_filters),
) -> dict[str, object]:
    return {**windows, **relations, **paging}


def _parse_issue_cursor(cursor: str | None, sort_by: str):
    if not cursor:
        return None
    try:
        head, mid, item_id = cursor.split("|", 2)
        if sort_by == "priority":
            if head not in {"urgent", "high", "normal", "low"}:
                raise ValueError
            if datetime.fromisoformat(mid).tzinfo is None:
                raise ValueError
            return (head, mid, str(UUID(item_id)))
        if head != sort_by:
            raise ValueError
        if datetime.fromisoformat(mid).tzinfo is None:
            raise ValueError
        return (mid, str(UUID(item_id)))
    except (ValueError, AttributeError) as error:
        raise api_problem(422, "maintenance_validation", "cursor is invalid.") from error


def _register_directory(service, router, ready, invoke) -> None:
    @router.get(
        "/maintenance-issues",
        response_model=IssuePageResponse,
        operation_id="listMaintenanceIssues",
    )
    def list_issues(
        primary=Depends(_issue_primary_filters),
        secondary=Depends(_issue_secondary_filters),
    ):
        ready()
        filters = {**primary, **secondary}
        filters["cursor"] = _parse_issue_cursor(filters["cursor"], filters["sort_by"])
        return invoke(lambda: service.list_issues(**filters))


def _register_journal(journal, router, ready, invoke) -> None:
    @router.post(
        "/maintenance-issues/{issue_id}/work-journal",
        operation_id="recordMaintenanceWorkJournalEntry",
        response_model=WorkJournalEntryCommandResponse,
        status_code=201,
    )
    def record_work(issue_id: UUID, data: WorkJournalInput):
        ready(True)
        return invoke(
            lambda: journal.record(
                str(issue_id),
                WorkJournalCreate(
                    str(data.assignmentId) if data.assignmentId else None,
                    data.entryKind,
                    data.sourceKind,
                    data.occurredAtUtc.isoformat(),
                    data.summary,
                    data.detail,
                    data.outcomeStatus,
                    data.outcomeSummary,
                    data.followUpRequired,
                    data.operatorVerified,
                    str(data.correctsEntryId) if data.correctsEntryId else None,
                    data.correctedEntryKind,
                    data.correctionReason,
                    data.historicalEntryConfirmed,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.get(
        "/maintenance-issues/{issue_id}/work-journal",
        response_model=WorkJournalPageResponse,
        operation_id="getMaintenanceIssueWorkJournal",
    )
    def issue_work_journal(
        issue_id: UUID,
        cursor: str | None = None,
        pageSize: int = Query(50, ge=1, le=100),
        descending: bool = True,
    ):
        ready()
        return invoke(
            lambda: journal.issue_journal(
                str(issue_id),
                cursor=_journal_cursor(cursor),
                page_size=pageSize,
                descending=descending,
            )
        )

    @router.get(
        "/maintenance-work-journal",
        response_model=WorkJournalPageResponse,
        operation_id="getMaintenanceWorkJournal",
    )
    def provider_work_journal(
        providerPartyId: UUID,
        cursor: str | None = None,
        pageSize: int = Query(50, ge=1, le=100),
        descending: bool = True,
    ):
        ready()
        return invoke(
            lambda: journal.provider_history(
                str(providerPartyId),
                cursor=_journal_cursor(cursor),
                page_size=pageSize,
                descending=descending,
            )
        )


def _register_details(service, router, ready, invoke) -> None:
    @router.get(
        "/maintenance-issues/{issue_id}",
        response_model=IssueResponse,
        operation_id="getMaintenanceIssue",
    )
    def detail(issue_id: UUID):
        ready()
        return invoke(lambda: service.detail(str(issue_id)))

    @router.patch(
        "/maintenance-issues/{issue_id}",
        response_model=IssueCommandResponse,
        operation_id="editMaintenanceIssue",
    )
    def patch(issue_id: UUID, data: IssuePatch):
        ready(True)
        names = {
            "categoryDetail": "category_detail",
            "reporterCorrectionReason": "reporter_correction_reason",
        }
        return invoke(
            lambda: service.patch_issue(
                str(issue_id),
                {
                    names.get(k, k): v
                    for k, v in data.model_dump(
                        mode="json",
                        exclude_unset=True,
                        exclude={"expectedRevision", "idempotencyKey"},
                    ).items()
                },
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-issues/{issue_id}/reporter/correct",
        response_model=IssueCommandResponse,
        operation_id="correctMaintenanceIssueReporter",
    )
    def correct_reporter(issue_id: UUID, data: ReporterCorrectionInput):
        ready(True)
        reporter = data.reporter
        return invoke(
            lambda: service.correct_reporter(
                str(issue_id),
                ReporterCorrection(
                    ReporterAttribution(
                        reporter.role,
                        reporter.subjectKind,
                        str(reporter.partyId) if reporter.partyId else None,
                        reporter.historicalSelectionConfirmed,
                        reporter.historicalSelectionReason,
                    ),
                    data.confirmed,
                    data.reason,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_lifecycle(service, router, ready, invoke) -> None:
    @router.post(
        "/maintenance-issues/{issue_id}/start",
        response_model=IssueCommandResponse,
        operation_id="startMaintenanceIssue",
    )
    def start(issue_id: UUID, data: CommandInput):
        ready(True)
        return invoke(
            lambda: service.transition(
                str(issue_id),
                "start",
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-issues/{issue_id}/return-to-open",
        response_model=IssueCommandResponse,
        operation_id="returnMaintenanceIssueToOpen",
    )
    def return_to_open(issue_id: UUID, data: CommandInput):
        ready(True)
        return invoke(
            lambda: service.transition(
                str(issue_id),
                "return_to_open",
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    def lifecycle_endpoint(action):
        def endpoint(issue_id: UUID, data: IssueTransitionReason):
            ready(True)
            return invoke(
                lambda: service.transition(
                    str(issue_id),
                    action,
                    data.reason,
                    data.confirmed,
                    end_open_assignment=data.endOpenAssignment
                    if action in {"resolve", "cancel"}
                    else False,
                    expected_revision=data.expectedRevision,
                    idempotency_key=str(data.idempotencyKey),
                )
            )

        return endpoint

    for path in ("resolve", "cancel", "reopen"):
        router.add_api_route(
            "/maintenance-issues/{issue_id}/" + path,
            lifecycle_endpoint(path),
            operation_id={
                "resolve": "resolveMaintenanceIssue",
                "cancel": "cancelMaintenanceIssue",
                "reopen": "reopenMaintenanceIssue",
            }[path],
            methods=["POST"],
            response_model=IssueCommandResponse,
        )


def _register_costs(service, router, ready, invoke) -> None:
    @router.post(
        "/maintenance-issues/{issue_id}/appointments",
        operation_id="createMaintenanceAppointment",
        response_model=AppointmentCommandResponse,
        status_code=201,
    )
    def appointment(issue_id: UUID, data: AppointmentInput):
        ready(True)
        return invoke(
            lambda: service.create_appointment(
                str(issue_id),
                AppointmentCreate(
                    data.startsAtUtc.isoformat(),
                    data.endsAtUtc.isoformat() if data.endsAtUtc else None,
                    data.purpose,
                    data.instructions,
                    data.scheduledTimezone,
                    str(data.assignmentId) if data.assignmentId else None,
                    str(data.providerPartyId) if data.providerPartyId else None,
                    data.entryNoticeSentAt.isoformat() if data.entryNoticeSentAt else None,
                    data.entryNoticeMethod,
                    data.entryNoticeNotes,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/maintenance-issues/{issue_id}/cost-contexts",
        operation_id="createMaintenanceCostContext",
        response_model=CostCommandResponse,
        status_code=201,
    )
    def cost(issue_id: UUID, data: CostInput):
        ready(True)
        return invoke(
            lambda: service.create_cost(
                str(issue_id),
                CostCreate(
                    data.contextKind,
                    data.label,
                    data.amount,
                    data.observedOn.isoformat(),
                    data.sourceNote,
                    str(data.replacesCostContextId) if data.replacesCostContextId else None,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/maintenance-issues/{issue_id}/expense-links",
        operation_id="linkMaintenanceExpense",
        response_model=ExpenseLinkCommandResponse,
        status_code=201,
    )
    def expense_link(issue_id: UUID, data: ExpenseLinkInput):
        ready(True)
        return invoke(
            lambda: service.link_expense(
                str(issue_id),
                str(data.expenseId),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
                replaces_link_id=str(data.replacesLinkId) if data.replacesLinkId else None,
                confirmed=data.confirmed,
            )
        )


def _register_quotes(service, router, ready, invoke) -> None:
    @router.post(
        "/maintenance-issues/{issue_id}/quotes",
        operation_id="createMaintenanceQuote",
        response_model=QuoteCommandResponse,
        status_code=201,
    )
    def quote(issue_id: UUID, data: QuoteInput):
        ready(True)
        return invoke(
            lambda: service.create_quote(
                str(issue_id),
                QuoteCreate(
                    str(data.providerPartyId),
                    data.label,
                    data.scopeSummary,
                    data.amount,
                    data.receivedOn.isoformat(),
                    data.validThrough.isoformat() if data.validThrough else None,
                    data.earliestWorkStartOn.isoformat() if data.earliestWorkStartOn else None,
                    data.estimatedWorkFinishOn.isoformat() if data.estimatedWorkFinishOn else None,
                    data.termsNotes,
                    str(data.replacesQuoteId) if data.replacesQuoteId else None,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.get(
        "/maintenance-issues/{issue_id}/quote-comparison",
        response_model=QuoteComparisonResponse,
        operation_id="getMaintenanceQuoteComparison",
    )
    def quote_comparison(
        issue_id: UUID,
        pageSize: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63 - 1),
    ):
        ready()
        return invoke(lambda: service.quote_comparison(str(issue_id), pageSize, offset))

    @router.post(
        "/maintenance-quotes/{quote_id}/withdraw",
        response_model=QuoteCommandResponse,
        operation_id="withdrawMaintenanceQuote",
    )
    def withdraw_quote(quote_id: UUID, data: Reason):
        ready(True)
        return invoke(
            lambda: service.withdraw_quote(
                str(quote_id),
                data.reason,
                data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-quotes/{quote_id}/decline",
        response_model=QuoteCommandResponse,
        operation_id="declineMaintenanceQuote",
    )
    def decline_quote(quote_id: UUID, data: Reason):
        ready(True)
        return invoke(
            lambda: service.decline_quote(
                str(quote_id),
                data.reason,
                data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_assignments(service, router, ready, invoke) -> None:
    @router.post(
        "/maintenance-issues/{issue_id}/assignments",
        operation_id="createMaintenanceAssignment",
        response_model=AssignmentCommandResponse,
        status_code=201,
    )
    def assignment(issue_id: UUID, data: AssignmentInput):
        ready(True)
        return invoke(
            lambda: service.create_assignment(
                str(issue_id),
                AssignmentCreate(
                    str(data.providerPartyId),
                    str(data.quoteId) if data.quoteId else None,
                    data.selectionReason,
                    data.instructions,
                    data.directAssignmentConfirmed,
                    data.avoidOverrideConfirmed,
                    data.avoidOverrideReason,
                    str(data.replacesAssignmentId) if data.replacesAssignmentId else None,
                    data.replacementConfirmed,
                    data.endReason,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/maintenance-assignments/{assignment_id}/end",
        response_model=AssignmentCommandResponse,
        operation_id="endMaintenanceAssignment",
    )
    def end_assignment(assignment_id: UUID, data: Reason):
        ready(True)
        return invoke(
            lambda: service.end_assignment(
                str(assignment_id),
                data.reason,
                data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_updates(service, runtime, router, ready, invoke) -> None:
    @router.patch(
        "/maintenance-appointments/{appointment_id}",
        response_model=AppointmentCommandResponse,
        operation_id="editMaintenanceAppointment",
    )
    def patch_appointment(appointment_id: UUID, data: AppointmentPatch):
        ready(True)
        return invoke(
            lambda: service.update_appointment(
                str(appointment_id),
                AppointmentCreate(
                    data.startsAtUtc.isoformat(),
                    data.endsAtUtc.isoformat() if data.endsAtUtc else None,
                    data.purpose,
                    data.instructions,
                    data.scheduledTimezone,
                    str(data.assignmentId) if data.assignmentId else None,
                    str(data.providerPartyId) if data.providerPartyId else None,
                    data.entryNoticeSentAt.isoformat() if data.entryNoticeSentAt else None,
                    data.entryNoticeMethod,
                    data.entryNoticeNotes,
                ),
                data.rescheduleReason,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-appointments/{appointment_id}/complete",
        operation_id="completeMaintenanceAppointment",
        response_model=AppointmentCommandResponse,
    )
    def complete_appointment(appointment_id: UUID, data: AppointmentFinish):
        ready(True)
        return invoke(
            lambda: service.finish_appointment(
                str(appointment_id),
                cancelled=False,
                reason=data.outcomeNote,
                confirmed=data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-appointments/{appointment_id}/cancel",
        operation_id="cancelMaintenanceAppointment",
        response_model=AppointmentCommandResponse,
    )
    def cancel_appointment(appointment_id: UUID, data: Reason):
        ready(True)
        return invoke(
            lambda: service.finish_appointment(
                str(appointment_id),
                cancelled=True,
                reason=data.reason,
                confirmed=data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-cost-contexts/{context_id}/void",
        response_model=CostCommandResponse,
        operation_id="voidMaintenanceCostContext",
    )
    def void_cost(context_id: UUID, data: Reason):
        ready(True)
        return invoke(
            lambda: service.void_cost(
                str(context_id),
                data.reason,
                data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-expense-links/{link_id}/archive",
        response_model=ExpenseLinkCommandResponse,
        operation_id="archiveMaintenanceExpenseLink",
    )
    def archive_link(link_id: UUID, data: Reason):
        ready(True)
        require_module_ready(runtime, "finance", write=True)
        return invoke(
            lambda: service.archive_expense_link(
                str(link_id),
                data.reason,
                data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/maintenance-issues/{issue_id}/follow-ups",
        operation_id="createMaintenanceFollowUp",
        response_model=TaskSummaryCommandResponse,
        status_code=201,
    )
    def follow_up(issue_id: UUID, data: FollowUpInput):
        ready(True)
        return invoke(
            lambda: service.create_follow_up(
                str(issue_id),
                data.title,
                data.notes,
                data.priority,
                data.dueAtUtc.isoformat() if data.dueAtUtc else None,
                data.dueTimezone,
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )


def _journal_cursor(value):
    if value is None:
        return None
    try:
        occurred, recorded, item_id = value.split("|", 2)
        if (
            datetime.fromisoformat(occurred).tzinfo is None
            or datetime.fromisoformat(recorded).tzinfo is None
        ):
            raise ValueError
        return occurred, recorded, str(UUID(item_id))
    except (ValueError, AttributeError) as error:
        raise api_problem(422, "maintenance_validation", "cursor is invalid.") from error
