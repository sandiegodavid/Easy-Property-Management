"""Typed FIN-007 prepaid-check API."""

from datetime import date
from typing import Literal
from uuid import UUID

from app.modules.finance.api.conflicts import FinanceConflictResponse
from app.modules.finance.application.prepaid_check_service import PrepaidCheckService
from app.modules.finance.domain.models import (
    SAFE_MASKED_REFERENCE_PATTERN,
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    PrepaidCheckCommand,
    PrepaidCheckTransitionCommand,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.api_errors import domain_problem, workspace_unavailable
from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)


class CreateInput(CommandInput):
    expectationId: UUID
    payerPartyId: UUID
    receivedOn: date
    checkDatedOn: date
    maskedReference: str | None = Field(None, max_length=80, pattern=SAFE_MASKED_REFERENCE_PATTERN)
    idempotencyKey: UUID

    @field_validator("maskedReference", mode="before")
    @classmethod
    def normalize_reference(cls, value):
        return value.strip() if isinstance(value, str) else value


class DepositInput(CommandInput):
    idempotencyKey: UUID
    confirmed: StrictBool
    occurredOn: date | None = None
    existingReceiptId: UUID | None = None


class ReturnInput(CommandInput):
    idempotencyKey: UUID
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)
    returnedOn: date


class VoidInput(CommandInput):
    idempotencyKey: UUID
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


class ReplaceInput(CreateInput):
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


class ExpectationSummary(Contract):
    id: str
    periodStartsOn: date
    periodEndsOn: date
    dueOn: date
    amountMinor: int


class ReceiptSummary(Contract):
    id: str
    receivedOn: date
    voidedAt: str | None
    maskedReference: str | None = None


class ReceiptReview(ReceiptSummary):
    reason: str


class PrepaidCheckResponse(Contract):
    id: str
    expectationId: str
    leaseId: str
    propertyId: str
    spaceId: str
    rentalName: str | None = None
    payerPartyId: str
    receivedOn: date
    checkDatedOn: date
    amountMinor: int
    currencyCode: Literal["USD"]
    maskedReference: str | None
    status: Literal["scheduled", "deposited", "returned", "voided", "replaced"]
    receiptId: str | None
    depositedOn: date | None
    returnedOn: date | None
    returnedReason: str | None
    voidedAt: str | None
    voidReason: str | None
    replacesPrepaidCheckId: str | None
    replacedByPrepaidCheckId: str | None
    replacementReason: str | None
    reminderTaskId: str | None
    reminderStatus: Literal["pending", "acknowledged", "dismissed"] | None
    createdAt: str
    updatedAt: str
    depositEligibility: Literal["not_yet_eligible", "eligible", "not_applicable"]
    nextDepositAction: (
        Literal[
            "deposit",
            "link_receipt",
            "upcoming",
            "rent_paid",
            "rent_partially_paid",
            "receipt_mismatch",
            "payer_inactive",
            "rent_amount_changed",
            "rent_unavailable",
        ]
        | None
    ) = None
    expectation: ExpectationSummary
    receipt: ReceiptSummary | None


class PrepaidCheckDetailResponse(PrepaidCheckResponse):
    canDeposit: bool
    linkableReceipt: ReceiptSummary | None
    receiptToReview: ReceiptReview | None
    rentPaid: bool
    reminderReviewTitle: str | None


class PrepaidCheckPageResponse(Contract):
    items: list[PrepaidCheckResponse]
    nextCursor: str | None


class PrepaidCheckMutationResponse(PrepaidCheckResponse):
    rentLedgerRevision: StrictInt
    operationId: UUID


class CheckFilters(BaseModel):
    leaseId: UUID | None = None
    propertyId: UUID | None = None
    spaceId: UUID | None = None
    payerPartyId: UUID | None = None
    expectationId: UUID | None = None
    status: Literal["scheduled", "deposited", "returned", "voided", "replaced"] | None = None
    eligibility: Literal["not_yet_eligible", "eligible", "not_applicable"] | None = None
    includeActionContext: bool = False
    workQueue: bool = False
    newestFirst: bool = False
    cursor: str | None = None
    pageSize: int = 100


def build_router(service: PrepaidCheckService, runtime: WorkspaceRuntime) -> APIRouter:
    router = APIRouter(
        prefix="/api/prepaid-checks",
        tags=["finance"],
        responses={409: {"model": FinanceConflictResponse}},
    )

    def ready(write: bool = False):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    def invoke(fn):
        try:
            return fn()
        except FinanceNotFoundError as error:
            raise domain_problem(error, status_code=404, code="prepaid_check_not_found") from error
        except FinanceConflictError as error:
            raise domain_problem(error, status_code=409, **error.details) from error
        except FinanceError as error:
            raise domain_problem(
                error, status_code=422, code="prepaid_check_validation_error"
            ) from error

    _register_checks(router, service, ready, invoke)
    _register_transitions(router, service, ready, invoke)
    return router


def create_command(data: CreateInput) -> PrepaidCheckCommand:
    return PrepaidCheckCommand(
        str(data.expectationId),
        str(data.payerPartyId),
        data.receivedOn.isoformat(),
        data.checkDatedOn.isoformat(),
        data.maskedReference,
        str(data.idempotencyKey),
    )


def deposit_command(data: DepositInput) -> PrepaidCheckTransitionCommand:
    return PrepaidCheckTransitionCommand(
        str(data.idempotencyKey),
        data.confirmed,
        occurred_on=data.occurredOn.isoformat() if data.occurredOn else None,
        existing_receipt_id=str(data.existingReceiptId) if data.existingReceiptId else None,
    )


def return_command(data: ReturnInput) -> PrepaidCheckTransitionCommand:
    return PrepaidCheckTransitionCommand(
        str(data.idempotencyKey), data.confirmed, data.reason, data.returnedOn.isoformat()
    )


def void_command(data: VoidInput) -> PrepaidCheckTransitionCommand:
    return PrepaidCheckTransitionCommand(str(data.idempotencyKey), data.confirmed, data.reason)


def _register_checks(router, service, ready, invoke):
    @router.post(
        "",
        response_model=PrepaidCheckMutationResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="createPrepaidCheck",
    )
    def create(data: CreateInput):
        ready(True)
        return invoke(
            lambda: service.create(create_command(data), expected_revision=data.expectedRevision)
        )

    @router.get("", response_model=PrepaidCheckPageResponse, operation_id="listPrepaidChecks")
    def list_checks(filters: CheckFilters = Query()):
        ready()
        return invoke(
            lambda: service.list(
                lease_id=str(filters.leaseId) if filters.leaseId else None,
                property_id=str(filters.propertyId) if filters.propertyId else None,
                space_id=str(filters.spaceId) if filters.spaceId else None,
                payer_party_id=str(filters.payerPartyId) if filters.payerPartyId else None,
                expectation_id=str(filters.expectationId) if filters.expectationId else None,
                status=filters.status,
                eligibility=filters.eligibility,
                include_action_context=filters.includeActionContext,
                work_queue=filters.workQueue,
                cursor=filters.cursor,
                newest_first=filters.newestFirst,
                page_size=filters.pageSize,
            )
        )

    @router.get(
        "/{check_id}", response_model=PrepaidCheckDetailResponse, operation_id="getPrepaidCheck"
    )
    def get(check_id: UUID):
        ready()
        return invoke(lambda: service.get(str(check_id)))


def _register_transitions(router, service, ready, invoke):
    @router.post(
        "/{check_id}/deposit",
        response_model=PrepaidCheckMutationResponse,
        operation_id="depositPrepaidCheck",
    )
    def deposit(check_id: UUID, data: DepositInput):
        ready(True)
        return invoke(
            lambda: service.deposit(
                str(check_id), deposit_command(data), expected_revision=data.expectedRevision
            )
        )

    @router.post(
        "/{check_id}/return",
        response_model=PrepaidCheckMutationResponse,
        operation_id="returnPrepaidCheck",
    )
    def return_check(check_id: UUID, data: ReturnInput):
        ready(True)
        return invoke(
            lambda: service.return_check(
                str(check_id), return_command(data), expected_revision=data.expectedRevision
            )
        )

    @router.post(
        "/{check_id}/void",
        response_model=PrepaidCheckMutationResponse,
        operation_id="voidPrepaidCheck",
    )
    def void(check_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void(
                str(check_id), void_command(data), expected_revision=data.expectedRevision
            )
        )

    @router.post(
        "/{check_id}/replace",
        response_model=PrepaidCheckMutationResponse,
        operation_id="replacePrepaidCheck",
        status_code=status.HTTP_201_CREATED,
    )
    def replace(check_id: UUID, data: ReplaceInput):
        ready(True)
        return invoke(
            lambda: service.replace(
                str(check_id),
                create_command(data),
                confirmed=data.confirmed,
                reason=data.reason,
                expected_revision=data.expectedRevision,
            )
        )
