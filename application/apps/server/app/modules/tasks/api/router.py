from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from app.modules.tasks.application.waiting import FollowUpQuery, WaitingCommand, WaitingError
from app.modules.tasks.application.waiting_service import TaskWaitingService
from app.modules.tasks.application.mutations import TaskMutationCommand, TaskMutationService

from app.platform.api_errors import api_problem, domain_problem, workspace_unavailable

from app.modules.tasks.application.service import (
    TaskConflictError,
    TaskError,
    TaskNotFoundError,
    TaskService,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime


def build_router(
    service: TaskService,
    runtime: WorkspaceRuntime,
    waiting: TaskWaitingService | None = None,
    mutations: TaskMutationService | None = None,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/tasks", tags=["tasks"], responses={409: {"model": TaskConflictResponse}}
    )

    def ready(write: bool = False) -> None:
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    def invoke(fn):
        try:
            return fn()
        except WaitingError as error:
            details = (
                {"currentRevision": error.current_revision}
                if getattr(error, "current_revision", None) is not None
                else {}
            )
            raise domain_problem(error, status_code=error.status_code, **details) from error
        except TaskNotFoundError as error:
            raise domain_problem(error, status_code=404, code="task_not_found") from error
        except TaskConflictError as error:
            raise domain_problem(error, status_code=409, code="task_conflict") from error
        except TaskError as error:
            raise domain_problem(error, status_code=400, code="task_validation") from error

    _register_creation(service, router, ready, invoke)
    _register_directory(service, waiting, router, ready, invoke)
    _register_waiting(waiting, router, ready, invoke)
    _register_lookup(service, mutations, router, ready, invoke)
    task_change = _register_changes(mutations, router, ready, invoke)
    _register_reminders(service, router, ready, invoke, task_change)
    return router


def _register_creation(service, router, ready, invoke) -> None:
    @router.post(
        "",
        status_code=status.HTTP_201_CREATED,
        response_model=TaskCreationResponse,
        operation_id="createTask",
    )
    def create(data: TaskCreationRequest):
        ready(True)
        return invoke(
            lambda: service.create_command(
                data.model_dump(mode="json", exclude={"expectedRevision", "idempotencyKey"}),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get(
        "/creation-operations/{key}",
        response_model=TaskCreationResponse,
        operation_id="getTaskCreationOperation",
    )
    def creation_receipt(key: UUID):
        ready()
        return invoke(lambda: service.creation_receipt(str(key)))


def _task_list_filters(
    status: str | None = None,
    due: str | None = None,
    priority: str | None = None,
    includeVoided: bool = False,
) -> dict[str, object]:
    return {
        "status": status,
        "due": due,
        "priority": priority,
        "include_voided": includeVoided,
    }


def _task_list_scope_and_page(
    relatedEntityType: str | None = None,
    relatedEntityId: str | None = None,
    pageSize: int = Query(100, ge=1, le=500),
    cursor: str | None = None,
) -> dict[str, object]:
    if (relatedEntityType is None) != (relatedEntityId is None):
        raise api_problem(
            422,
            "task_validation",
            "relatedEntityType and relatedEntityId must be supplied together.",
        )
    return {
        "related_entity_type": relatedEntityType,
        "related_entity_id": relatedEntityId,
        "page_size": pageSize,
        "cursor": cursor,
    }


def _follow_up_filters(
    state: Literal["scheduled", "due", "overdue", "unscheduled"] | None = None,
    actionable: bool | None = None,
    priority: Literal["low", "normal", "high", "urgent"] | None = None,
) -> tuple[str | None, bool | None, str | None]:
    return state, actionable, priority


def _follow_up_scope_and_page(
    relatedEntityType: str | None = None,
    relatedEntityId: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
    cursor: str | None = None,
) -> tuple[str | None, str | None, int, str | None]:
    return (
        relatedEntityType,
        str(relatedEntityId) if relatedEntityId else None,
        limit,
        cursor,
    )


def _register_directory(service, waiting, router, ready, invoke) -> None:
    @router.get("", response_model=TaskPageResponse, operation_id="listTasks")
    def list_tasks(
        filters=Depends(_task_list_filters),
        scope=Depends(_task_list_scope_and_page),
    ):
        ready()
        now = service.instant()
        tasks, next_cursor = invoke(lambda: service.page(**filters, **scope, as_of=now))
        return {
            "items": [service.view(task, now) for task in tasks],
            "nextCursor": next_cursor,
            "asOf": now.isoformat(),
        }

    @router.get("/summary", response_model=TaskSummaryResponse, operation_id="getTaskSummary")
    def summary(limitPerBucket: int = Query(20, ge=1, le=100)):
        ready()
        return invoke(lambda: service.summary(limit_per_bucket=limitPerBucket))

    @router.get("/follow-ups", response_model=FollowUpPageResponse, operation_id="getTaskFollowUps")
    def follow_ups(
        filters=Depends(_follow_up_filters),
        scope=Depends(_follow_up_scope_and_page),
    ):
        ready()
        if waiting is None:
            raise workspace_unavailable("Follow-up service is unavailable.")
        return invoke(lambda: waiting.follow_ups(FollowUpQuery(*filters, *scope)))

    @router.get(
        "/waiting-operations/{key}",
        response_model=WaitingMutationResponse,
        operation_id="getTaskWaitingOperation",
    )
    def operation(key: UUID):
        ready()
        if waiting is None:
            raise workspace_unavailable("Follow-up service is unavailable.")
        return invoke(lambda: waiting.operation(str(key)))


def _register_waiting(waiting, router, ready, invoke) -> None:
    def waiting_change(task_id, data, action):
        ready(True)
        if waiting is None:
            raise workspace_unavailable("Follow-up service is unavailable.")
        return invoke(
            lambda: waiting.mutate(
                WaitingCommand(
                    task_id=str(task_id),
                    action=action,
                    expected_revision=data.expectedRevision,
                    idempotency_key=str(data.idempotencyKey),
                    kind=getattr(data, "waitingForKind", None),
                    label=getattr(data, "waitingForLabel", None),
                    follow_up_at=data.followUpAt.isoformat()
                    if getattr(data, "followUpAt", None)
                    else None,
                    timezone=getattr(data, "followUpTimezone", None),
                    confirmed=getattr(data, "confirmed", False),
                    clear_follow_up=getattr(data, "clearFollowUp", False),
                )
            )
        )

    @router.post(
        "/{task_id}/waiting", response_model=WaitingMutationResponse, operation_id="setTaskWaiting"
    )
    def set_waiting(task_id: UUID, data: WaitingSetRequest):
        return waiting_change(task_id, data, "set")

    @router.post(
        "/{task_id}/waiting/clear",
        response_model=WaitingMutationResponse,
        operation_id="clearTaskWaiting",
    )
    def clear_waiting(task_id: UUID, data: WaitingClearRequest):
        return waiting_change(task_id, data, "clear")

    @router.post(
        "/{task_id}/waiting/follow-up",
        response_model=WaitingMutationResponse,
        operation_id="rescheduleTaskFollowUp",
    )
    def reschedule(task_id: UUID, data: FollowUpRequest):
        return waiting_change(task_id, data, "reschedule")


def _register_lookup(service, mutations, router, ready, invoke) -> None:
    @router.get(
        "/due-reminders", response_model=TaskReminderPage, operation_id="listDueTaskReminders"
    )
    def due_reminders(
        cursor: UUID | None = None,
        limit: int = Query(10, ge=1, le=100),
        relatedEntityType: str | None = None,
        relatedEntityId: UUID | None = None,
    ):
        ready()
        if bool(relatedEntityType) != bool(relatedEntityId):
            raise api_problem(
                422, "task_validation", "Select a related record and its type together."
            )
        scope = (relatedEntityType, str(relatedEntityId)) if relatedEntityType else None
        page = service.unit_of_work.reminder_queue(
            now=service.instant().isoformat(),
            limit=limit,
            after=str(cursor) if cursor else None,
            scope=scope,
        )
        if page is None:
            raise api_problem(404, "task_not_found", "Reminder page is no longer available.")
        return page

    @router.get("/{task_id}", response_model=TaskResponse, operation_id="getTask")
    def get(task_id: UUID):
        ready()
        return invoke(lambda: service.view(service.get(str(task_id))))

    @router.get(
        "/mutation-operations/{key}",
        response_model=TaskMutationResponse,
        operation_id="getTaskMutationOperation",
    )
    def mutation_receipt(key: UUID):
        ready()
        if mutations is None:
            raise workspace_unavailable("Task mutation service is unavailable.")
        return invoke(lambda: mutations.operation(str(key)))


def _register_changes(mutations, router, ready, invoke):
    def task_change(task_id, data, action, reminder_id=None):
        ready(True)
        if mutations is None:
            raise workspace_unavailable("Task mutation service is unavailable.")
        return invoke(
            lambda: mutations.mutate(
                TaskMutationCommand(
                    str(task_id),
                    action,
                    data.expectedRevision,
                    str(data.idempotencyKey),
                    outcome_note=getattr(data, "outcomeNote", None),
                    reminder_id=str(reminder_id) if reminder_id else None,
                    remind_at_utc=data.remindAtUtc.isoformat()
                    if hasattr(data, "remindAtUtc")
                    else None,
                    changes=tuple(
                        sorted(
                            (
                                PATCH_FIELDS[key],
                                value.isoformat()
                                if isinstance(value, datetime)
                                else str(value)
                                if isinstance(value, UUID)
                                else value,
                            )
                            for key, value in data.model_dump(
                                exclude={"expectedRevision", "idempotencyKey"}, exclude_unset=True
                            ).items()
                        )
                    )
                    if action == "edit"
                    else (),
                    confirmed=getattr(data, "confirmed", False),
                )
            )
        )

    @router.post(
        "/{task_id}/complete", response_model=TaskMutationResponse, operation_id="completeTask"
    )
    def complete(task_id: UUID, data: OutcomeRequest):
        return task_change(task_id, data, "complete")

    @router.post("/{task_id}/start", response_model=TaskMutationResponse, operation_id="startTask")
    def start(task_id: UUID, data: TaskMutationRequest):
        return task_change(task_id, data, "start")

    @router.patch("/{task_id}", response_model=TaskMutationResponse, operation_id="editTask")
    def edit(task_id: UUID, data: TaskPatchRequest):
        return task_change(task_id, data, "edit")

    @router.delete("/{task_id}", response_model=TaskMutationResponse, operation_id="deleteTask")
    def delete(task_id: UUID, data: TaskConfirmationRequest):
        return task_change(task_id, data, "delete")

    @router.post(
        "/{task_id}/reopen", response_model=TaskMutationResponse, operation_id="reopenTask"
    )
    def reopen(task_id: UUID, data: TaskConfirmationRequest):
        return task_change(task_id, data, "reopen")

    @router.post(
        "/{task_id}/cancel", response_model=TaskMutationResponse, operation_id="cancelTask"
    )
    def cancel(task_id: UUID, data: OutcomeRequest):
        return task_change(task_id, data, "cancel")

    return task_change


def _register_reminders(service, router, ready, invoke, task_change) -> None:
    @router.get(
        "/{task_id}/reminder-page",
        response_model=TaskReminderPage,
        operation_id="getTaskReminderPage",
    )
    def reminder_page(
        task_id: UUID,
        cursor: UUID | None = None,
        anchor: UUID | None = None,
        view: Literal["all", "pending", "history"] = "all",
        limit: int = Query(20, ge=1, le=100),
    ):
        ready()
        page = service.unit_of_work.reminder_queue(
            now=service.instant().isoformat(),
            limit=limit,
            task_id=str(task_id),
            after=str(cursor) if cursor else None,
            anchor=str(anchor) if anchor else None,
            view=view,
        )
        if page is None:
            raise api_problem(
                404, "task_not_found", "Task or reminder page is no longer available."
            )
        return page

    @router.get(
        "/{task_id}/reminders",
        response_model=list[ReminderResponse],
        operation_id="listTaskReminders",
    )
    def reminders(task_id: UUID, limit: int = Query(100, ge=1, le=100)):
        ready()
        return invoke(lambda: service.reminders(str(task_id), limit=limit))

    @router.post(
        "/{task_id}/reminders",
        status_code=status.HTTP_201_CREATED,
        response_model=TaskMutationResponse,
        operation_id="addTaskReminder",
    )
    def add_reminder(task_id: UUID, data: ReminderRequest):
        return task_change(task_id, data, "add_reminder")

    @router.post(
        "/{task_id}/reminders/{reminder_id}/acknowledge",
        response_model=TaskMutationResponse,
        operation_id="acknowledgeTaskReminder",
    )
    def acknowledge(task_id: UUID, reminder_id: UUID, data: TaskConfirmationRequest):
        return task_change(task_id, data, "acknowledge", reminder_id)

    @router.post(
        "/{task_id}/reminders/{reminder_id}/dismiss",
        response_model=TaskMutationResponse,
        operation_id="dismissTaskReminder",
    )
    def dismiss(task_id: UUID, reminder_id: UUID, data: TaskConfirmationRequest):
        return task_change(task_id, data, "dismiss", reminder_id)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskConflictDetail(Contract):
    code: Literal["task_conflict", "task_waiting_conflict"]
    message: str
    currentRevision: StrictInt | None = Field(default=None, ge=0)


class TaskConflictResponse(Contract):
    detail: TaskConflictDetail


class TaskResponse(Contract):
    id: UUID
    title: str
    notes: str | None
    status: Literal["open", "in_progress", "completed", "cancelled"]
    priority: Literal["low", "normal", "high", "urgent"]
    dueAtUtc: AwareDatetime | None
    dueTimezone: str | None
    isAllDay: bool
    completedAtUtc: AwareDatetime | None
    cancelledAtUtc: AwareDatetime | None
    outcomeNote: str | None
    relatedEntityType: str | None
    relatedEntityId: str | None
    relatedLabel: str | None
    createdAtUtc: AwareDatetime
    updatedAtUtc: AwareDatetime
    revision: StrictInt = Field(ge=0)
    waitingForKind: str | None
    waitingForLabel: str | None
    followUpAt: AwareDatetime | None
    followUpTimezone: str | None
    waitingSetAtUtc: AwareDatetime | None
    waitingClearedAtUtc: AwareDatetime | None
    deletedAtUtc: AwareDatetime | None
    isWaiting: bool
    waitingFor: "WaitingForResponse | None"
    followUpState: Literal["scheduled", "due", "overdue", "unscheduled"] | None
    followUpDueToday: bool
    followUpActionable: bool
    taskDeadlineState: Literal["none", "overdue", "today", "upcoming", "inactive"]
    asOf: AwareDatetime


class DueReminderResponse(Contract):
    id: UUID
    taskId: UUID
    remindAtUtc: AwareDatetime
    status: Literal["pending", "acknowledged", "dismissed", "sent"]
    acknowledgedAtUtc: AwareDatetime | None
    dismissedAtUtc: AwareDatetime | None
    createdAtUtc: AwareDatetime
    taskTitle: str
    taskDueAtUtc: AwareDatetime | None
    taskDueTimezone: str | None
    taskIsAllDay: bool
    relatedLabel: str | None
    taskRevision: StrictInt = Field(ge=0)
    taskWaitingForKind: str | None
    taskWaitingForLabel: str | None
    taskFollowUpAt: AwareDatetime | None
    taskFollowUpTimezone: str | None
    taskFollowUpState: Literal["scheduled", "due", "overdue", "unscheduled"] | None
    taskFollowUpDueToday: bool
    taskFollowUpActionable: bool
    taskDeadlineState: Literal["none", "overdue", "today", "upcoming", "inactive"]


class TaskSummaryResponse(Contract):
    asOf: AwareDatetime
    overdue: list[TaskResponse]
    overdueTotal: int
    today: list[TaskResponse]
    todayTotal: int
    next7days: list[TaskResponse]
    next7daysTotal: int
    dueReminders: list[DueReminderResponse]
    dueRemindersTotal: int


class TaskPageResponse(Contract):
    items: list[TaskResponse]
    nextCursor: str | None
    asOf: AwareDatetime


class TaskCreateRequest(Contract):
    title: str = Field(min_length=1, max_length=240)
    notes: str | None = None
    status: Literal["open", "in_progress", "completed", "cancelled"] = "open"
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    dueAtUtc: AwareDatetime | None = None
    dueTimezone: str | None = None
    isAllDay: StrictBool = False
    relatedEntityType: str | None = None
    relatedEntityId: str | None = None
    relatedLabel: str | None = None

    @model_validator(mode="after")
    def linked_pair(self):
        related_type = (
            self.relatedEntityType.strip() if self.relatedEntityType is not None else None
        )
        related_id = self.relatedEntityId.strip() if self.relatedEntityId is not None else None
        related_label = self.relatedLabel.strip() if self.relatedLabel is not None else None
        if (related_type is None) != (related_id is None) or related_type == "" or related_id == "":
            raise ValueError(
                "relatedEntityType and relatedEntityId must be nonblank and supplied together"
            )
        if related_label == "":
            raise ValueError("relatedLabel must be nonblank when supplied")
        if related_label is not None and related_type is None:
            raise ValueError("relatedLabel requires relatedEntityType and relatedEntityId")
        return self


class TaskMutationRequest(Contract):
    expectedRevision: StrictInt = Field(ge=1)
    idempotencyKey: UUID


class TaskConfirmationRequest(TaskMutationRequest):
    confirmed: StrictBool

    @model_validator(mode="after")
    def confirmation(self):
        if not self.confirmed:
            raise ValueError("confirmed=true is required.")
        return self


class OutcomeRequest(TaskConfirmationRequest):
    outcomeNote: str | None = Field(default=None, min_length=1, max_length=4000)


PATCH_FIELDS = {
    "title": "title",
    "notes": "notes",
    "priority": "priority",
    "dueAtUtc": "due_at_utc",
    "dueTimezone": "due_timezone",
    "isAllDay": "is_all_day",
    "relatedEntityType": "related_entity_type",
    "relatedEntityId": "related_entity_id",
    "relatedLabel": "related_label",
}


class TaskPatchRequest(TaskMutationRequest):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    notes: str | None = Field(default=None, max_length=10_000)
    priority: Literal["low", "normal", "high", "urgent"] | None = None
    dueAtUtc: AwareDatetime | None = None
    dueTimezone: str | None = None
    isAllDay: StrictBool | None = None
    relatedEntityType: str | None = Field(default=None, min_length=1, max_length=64)
    relatedEntityId: UUID | None = None
    relatedLabel: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def changed_fields(self):
        selected = self.model_fields_set & PATCH_FIELDS.keys()
        if not selected:
            raise ValueError("At least one editable field is required.")
        if any(
            name in selected and getattr(self, name) is None
            for name in ("title", "priority", "isAllDay")
        ):
            raise ValueError("Title, priority and all-day state cannot be cleared.")
        return self


class TaskCreationRequest(TaskCreateRequest):
    expectedRevision: StrictInt = Field(ge=0, le=0)
    idempotencyKey: UUID


class TaskCreationResponse(TaskResponse):
    operationId: UUID


class ReminderRequest(TaskMutationRequest):
    remindAtUtc: AwareDatetime


class ReminderResponse(Contract):
    id: UUID
    taskId: UUID
    remindAtUtc: AwareDatetime
    status: Literal["pending", "acknowledged", "dismissed"]
    acknowledgedAtUtc: AwareDatetime | None
    dismissedAtUtc: AwareDatetime | None
    createdAtUtc: AwareDatetime


class TaskReminderListItem(ReminderResponse):
    taskTitle: str
    reminderTimeZone: str | None


class TaskReminderPage(Contract):
    items: list[TaskReminderListItem]
    matchingTotal: int
    nextCursor: UUID | None
    deleteBlocker: Literal["status", "active_reminders"] | None
    asOf: AwareDatetime


class TaskMutationResponse(Contract):
    task: TaskResponse
    reminder: ReminderResponse | None
    revision: StrictInt
    operationId: UUID


class WaitingForResponse(Contract):
    kind: Literal["person", "organization", "event", "other"]
    label: str


class WaitingMutationResponse(TaskResponse):
    operationId: UUID


class FollowUpPageResponse(Contract):
    items: list[TaskResponse]
    matchingTotal: int
    nextCursor: str | None
    asOf: AwareDatetime
    evaluatedAt: AwareDatetime
    filters: "FollowUpFiltersResponse"


class FollowUpFiltersResponse(Contract):
    state: Literal["scheduled", "due", "overdue", "unscheduled"] | None
    actionable: bool | None
    priority: Literal["low", "normal", "high", "urgent"] | None
    related_entity_type: str | None
    related_entity_id: str | None


class WaitingRequest(Contract):
    expectedRevision: StrictInt = Field(ge=1)
    idempotencyKey: UUID


def _offset_iso_instant(value: object) -> str:
    message = "Follow-up requires an offset-bearing ISO timestamp string."
    if not isinstance(value, str):
        raise ValueError(message)
    try:
        instant = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError(message) from error
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(message)
    return value


FollowUpInstant = Annotated[AwareDatetime, BeforeValidator(_offset_iso_instant)]


class WaitingSetRequest(WaitingRequest):
    waitingForKind: Literal["person", "organization", "event", "other"]
    waitingForLabel: str = Field(min_length=1, max_length=255)
    followUpAt: FollowUpInstant | None = None
    followUpTimezone: str | None = None

    @model_validator(mode="after")
    def paired(self):
        if (self.followUpAt is None) != (self.followUpTimezone is None):
            raise ValueError("Follow-up date and timezone must be paired.")
        return self


class WaitingClearRequest(WaitingRequest):
    confirmed: StrictBool

    @model_validator(mode="after")
    def confirmation(self):
        if not self.confirmed:
            raise ValueError("confirmed=true is required.")
        return self


class FollowUpRequest(WaitingRequest):
    followUpAt: FollowUpInstant | None = None
    followUpTimezone: str | None = None
    clearFollowUp: StrictBool = False

    @model_validator(mode="after")
    def exclusive(self):
        if (self.followUpAt is None) != (self.followUpTimezone is None) or self.clearFollowUp == (
            self.followUpAt is not None
        ):
            raise ValueError("Supply paired date/zone or clearFollowUp=true.")
        return self
