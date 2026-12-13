"""Typed FIN-001 HTTP contract."""

from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from app.modules.finance.api.conflicts import FinanceConflictDetail, FinanceConflictResponse
from app.modules.finance.api.deposit_router import (
    CreditMutationResponse,
    DeductionLineMutationResponse,
    DeductionSourceMutationResponse,
    DeletedMutationResponse,
    DepositMutationResponse,
    SettlementMutationResult,
)
from app.modules.finance.api.deposit_router import (
    ReceiptMutationResponse as DepositReceiptMutationResponse,
)
from app.modules.finance.api.deposit_router import (
    RefundMutationResponse as DepositRefundMutationResponse,
)
from app.modules.finance.api.expense_router import ExpenseMutationResponse, RefundMutationResponse
from app.modules.finance.api.late_fee_router import (
    CombinedReceiptMutationResponse,
    LateFeeAssessmentMutationResponse,
    LateFeePolicyMutationResponse,
    LateFeeReceiptMutationResponse,
)
from app.modules.finance.api.prepaid_check_router import PrepaidCheckMutationResponse
from app.modules.finance.application.service import SCHEDULE_BLOCKER_RECORD_LIMIT, FinanceService
from app.modules.finance.domain.models import (
    SAFE_MASKED_REFERENCE_PATTERN,
    ApplyCreditCommand,
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    FinanceValidationError,
    ReceiptAllocationCommand,
    RecordReceiptCommand,
    RentAdjustmentCommand,
    ReturnNsfCommand,
    SynchronizeExpectationsCommand,
    TimelinessReviewCommand,
    VoidCommand,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.api_errors import domain_problem, workspace_unavailable
from fastapi import APIRouter, Query, Response, status
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)
    idempotencyKey: UUID


class RentCoverageResponse(Contract):
    hasPeriods: StrictBool
    trackedFrom: date | None = None
    coveredThrough: date | None
    firstUncoveredOn: date | None
    hasGaps: StrictBool
    hasVoidedPeriods: StrictBool
    affectedPeriodIds: list[UUID] = Field(default_factory=list)
    scheduledCheckIds: list[UUID] = Field(default_factory=list)
    chargesBeyondEnd: StrictInt
    scheduledChecks: StrictInt


class LeaseExitTermReview(Contract):
    termId: UUID
    responsibilityThrough: date | None
    hasPeriods: StrictBool
    coveredThrough: date | None
    firstUncoveredOn: date | None


class LeaseExitDepositReview(Contract):
    accountId: UUID
    settlementId: UUID | None
    settlementStatus: Literal["draft", "approved", "completed"] | None


class LeaseExitReview(Contract):
    terms: list[LeaseExitTermReview]
    chargesBeyondEnd: StrictInt
    affectedPeriodIds: list[UUID]
    scheduledChecks: StrictInt
    scheduledCheckIds: list[UUID]
    deposit: LeaseExitDepositReview | None


class SchedulePreviewInput(Contract):
    leaseTermId: UUID
    throughOn: date
    trackingStartsOn: date | None = None
    scheduleAnchorOn: date | None = None
    responsibilityEndsOnOverride: date | None = None
    overrideReason: str | None = Field(None, max_length=1000)
    overrideConfirmed: StrictBool = False


class SynchronizeInput(CommandInput, SchedulePreviewInput):
    scheduleReviewFingerprint: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")


class SchedulePreviewItem(Contract):
    lifecycleStatus: Literal["active", "voided"]
    periodStartsOn: date
    periodEndsOn: date
    dueOn: date
    expectedAmountMinor: StrictInt
    isProrated: StrictBool
    isPartialPeriod: bool = False
    prorationMethod: Literal["actual_days", "thirty_day_month", "none"] = "actual_days"
    occurrenceStartsOn: date | None = None
    occurrenceEndsOn: date | None = None
    prorationNumeratorDays: StrictInt | None
    prorationDenominatorDays: StrictInt | None
    responsibilityBoundaryOn: date | None


class RentCoverageExtensionResponse(Contract):
    id: UUID
    expectationId: UUID
    periodStartsOn: date
    periodEndsOn: date
    createdAt: AwareDatetime


class ScheduleBlockerPeriod(Contract):
    periodStartsOn: date
    periodEndsOn: date


class ScheduleBlockerCheck(Contract):
    id: UUID
    status: Literal["scheduled", "deposited", "returned", "voided"]
    checkDatedOn: date


class ScheduleBlockerRecord(ScheduleBlockerPeriod):
    kind: Literal["charge", "coverage_extension"]
    expectationId: UUID
    lifecycleStatus: Literal["active", "voided"]
    receivedAmountMinor: StrictInt = Field(ge=0)
    prepaidCheck: ScheduleBlockerCheck | None


class ScheduleBlocker(Contract):
    approvedResponsibilityEndsOn: date | None
    proposedResponsibilityEndsOn: date | None
    confirmedScheduleAnchorOn: date | None
    proposedPeriod: ScheduleBlockerPeriod | None
    affectedRecords: list[ScheduleBlockerRecord] = Field(max_length=SCHEDULE_BLOCKER_RECORD_LIMIT)
    affectedRecordCount: StrictInt = Field(ge=0)


class SchedulePreviewConflictDetail(FinanceConflictDetail):
    scheduleBlocker: ScheduleBlocker | None = None


class SchedulePreviewConflictResponse(Contract):
    detail: SchedulePreviewConflictDetail


class SchedulePreviewResponse(Contract):
    rentLedgerRevision: StrictInt = Field(ge=0)
    timeZone: str
    termStartsOn: date
    termEndsOn: date | None
    responsibilityEndsOn: date | None
    actualMoveOutOn: date | None
    baseRentMinor: StrictInt
    paymentFrequency: Literal["weekly", "monthly"]
    scheduleAnchorOn: date
    prorationMethod: Literal["actual_days", "thirty_day_month", "none"]
    scheduleReviewFingerprint: str
    coverageExtensions: list[RentCoverageExtensionResponse] = Field(default_factory=list)
    items: list[SchedulePreviewItem]
    existingItems: list[SchedulePreviewItem]


class AllocationInput(Contract):
    expectationId: UUID
    amountMinor: StrictInt = Field(gt=0)


class ReceiptInput(Contract):
    leaseId: UUID
    idempotencyKey: UUID
    expectedRevision: StrictInt = Field(ge=0)
    receivedOn: date
    amountMinor: StrictInt = Field(gt=0)
    currencyCode: Literal["USD"]
    allocations: list[AllocationInput] = Field(default_factory=list, max_length=100)
    paymentMethodKind: Literal[
        "automatic_bank_payment", "bank_transfer", "check", "cash", "online_payment", "other"
    ]
    paymentMethodLabel: str | None = Field(None, max_length=100)
    maskedReference: str | None = Field(None, max_length=80, pattern=SAFE_MASKED_REFERENCE_PATTERN)
    otherPaymentMethodNote: str | None = Field(None, max_length=200)
    receivedByPartyId: UUID | None = None
    replacesReceiptId: UUID | None = None
    notes: str | None = Field(None, max_length=4000)
    duplicateConfirmed: StrictBool = False
    duplicateReason: str | None = Field(None, max_length=1000)
    allowUnappliedCredit: StrictBool = False

    @field_validator("maskedReference", mode="before")
    @classmethod
    def trim_masked_reference(cls, value):
        return value.strip() if isinstance(value, str) else value


class VoidInput(CommandInput):
    confirmed: StrictBool
    voidReason: str = Field(min_length=1, max_length=1000)


class ReturnNsfInput(CommandInput):
    confirmed: StrictBool
    returnedOn: date
    reason: str = Field(min_length=1, max_length=1000)


class RentAdjustmentInput(CommandInput):
    adjustmentKind: Literal["credit", "charge"]
    category: Literal[
        "concession",
        "repair_credit",
        "habitability_credit",
        "utility_pass_through",
        "nsf_fee",
        "deposit_applied",
        "other",
    ]
    amountMinor: StrictInt = Field(gt=0)
    effectiveOn: date
    reason: str = Field(min_length=1, max_length=500)
    notes: str | None = Field(None, max_length=2000)


class CreditPlanInput(Contract):
    appliedOn: date
    allocations: list[AllocationInput] = Field(min_length=1, max_length=100)


class ApplyCreditInput(CreditPlanInput, CommandInput):
    pass


class CreditPlanAllocation(Contract):
    receiptId: UUID
    expectationId: UUID
    amountMinor: StrictInt
    receivedOn: date


class CreditPlanResponse(Contract):
    appliedAmountMinor: StrictInt
    allocations: list[CreditPlanAllocation]


class EnsureScheduleInput(Contract):
    idempotencyKey: UUID


class ReviewInput(CommandInput):
    decision: Literal["mark_missed", "clear_missed"]
    reason: str = Field(min_length=1, max_length=1000)
    confirmed: StrictBool


class AllocationResponse(Contract):
    id: UUID
    receiptId: UUID
    expectationId: UUID
    amountMinor: int
    appliedOn: date | None = None
    appliedAsCredit: bool = False
    createdAt: AwareDatetime
    expectationDueOn: date
    expectationPeriodStartsOn: date
    expectationPeriodEndsOn: date


class RentChargeBreakdownItem(Contract):
    chargeKind: Literal["base_rent", "pet_rent", "parking", "storage", "utility", "other"]
    label: str
    fullAmountMinor: int
    billedAmountMinor: int
    prorated: bool


class RentAdjustmentResponse(Contract):
    id: UUID
    leaseId: UUID
    expectationId: UUID
    adjustmentKind: Literal["credit", "charge"]
    category: Literal[
        "concession",
        "repair_credit",
        "habitability_credit",
        "utility_pass_through",
        "nsf_fee",
        "deposit_applied",
        "other",
    ]
    amountMinor: int
    effectiveOn: date
    reason: str
    notes: str | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    createdAt: AwareDatetime


class ExpectationAllocationSummaryResponse(Contract):
    allocationId: str
    receiptId: UUID
    receivedOn: date
    amountMinor: int
    receiptLifecycleStatus: Literal["active", "voided"]
    paymentMethodKind: str | None = None
    appliedOn: date | None = None
    appliedAsCredit: bool = False
    reversalKind: str | None = None
    returnedOn: date | None = None


class TimelinessReviewResponse(Contract):
    id: UUID
    expectationId: UUID
    decision: Literal["mark_missed", "clear_missed"]
    reason: str
    createdAt: AwareDatetime


class RentPrepaidCheckSummary(Contract):
    id: UUID
    status: Literal["scheduled", "deposited", "returned", "voided"]
    checkDatedOn: date
    depositedOn: date | None
    returnedOn: date | None
    voidedAt: AwareDatetime | None


class ExpectationResponse(Contract):
    id: UUID
    leaseId: UUID
    leaseTermId: str
    propertyId: UUID
    spaceId: UUID
    propertyName: str | None = None
    rentalName: str | None = None
    rentalKind: str | None = None
    periodStartsOn: date
    periodEndsOn: date
    dueOn: date
    expectedAmountMinor: int
    currencyCode: Literal["USD"]
    paymentFrequency: Literal["monthly", "weekly"]
    scheduleAnchorOn: date
    isProrated: bool
    isPartialPeriod: bool = False
    prorationMethod: Literal["actual_days", "thirty_day_month", "none"] = "actual_days"
    occurrenceStartsOn: date | None = None
    occurrenceEndsOn: date | None = None
    prorationNumeratorDays: int | None
    prorationDenominatorDays: int | None
    responsibilityBoundaryOn: date | None
    responsibilityOverrideReason: str | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    createdAt: AwareDatetime
    lifecycleStatus: Literal["active", "voided"]
    settlementStatus: Literal["unpaid", "partial", "paid"] | None
    timelinessStatus: (
        Literal["upcoming", "due", "late", "missed", "paid_on_time", "paid_late"] | None
    )
    effectiveMissedReview: bool
    settledByCredit: bool = False
    timelinessReviews: list[TimelinessReviewResponse]
    allocationCount: int
    allocationSummaries: list[ExpectationAllocationSummaryResponse]
    receivedAmountMinor: int
    outstandingAmountMinor: int
    daysOverdue: int = 0
    recurringChargesMinor: int = 0
    chargeBreakdownJson: str | None = None
    chargeBreakdown: list[RentChargeBreakdownItem] = Field(default_factory=list)
    creditsMinor: int = 0
    chargesMinor: int = 0
    netExpectedAmountMinor: int = 0
    adjustments: list[RentAdjustmentResponse] = Field(default_factory=list)
    prepaidCheck: RentPrepaidCheckSummary | None = None


class PaymentMethodSuggestionResponse(Contract):
    paymentMethodKind: Literal[
        "automatic_bank_payment", "bank_transfer", "check", "cash", "online_payment", "other"
    ]
    paymentMethodLabel: str | None
    maskedReference: str | None
    otherPaymentMethodNote: str | None


class ReceiptResponse(Contract):
    id: UUID
    leaseId: UUID
    idempotencyKey: str
    receivedOn: date
    amountMinor: int
    currencyCode: Literal["USD"]
    paymentMethodKind: Literal[
        "automatic_bank_payment", "bank_transfer", "check", "cash", "online_payment", "other"
    ]
    paymentMethodLabel: str | None
    maskedReference: str | None
    otherPaymentMethodNote: str | None
    receivedByPartyId: str | None
    replacesReceiptId: str | None
    paymentBatchId: UUID | None = None
    replacementReceiptId: UUID | None = None
    activeReplacementReceiptId: UUID | None = None
    pairedLateFeeReceiptId: UUID | None = None
    pairedLateFeeAmountMinor: int | None = None
    pairedLateFeeVoided: bool | None = None
    prepaidCheckId: UUID | None = None
    ownerReportIds: list[UUID] = Field(default_factory=list)
    hasRelatedLateFeeAssessments: bool = False
    notes: str | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    reversalKind: Literal["operator_void", "nsf_returned"] | None = None
    returnedOn: date | None = None
    unappliedAmountMinor: int = 0
    createdAt: AwareDatetime
    allocations: list[AllocationResponse]


class RentPropertyResponse(Contract):
    id: UUID
    displayName: str
    archived: StrictBool


class RentPropertyPageResponse(Contract):
    items: list[RentPropertyResponse]
    nextCursor: UUID | None


class ExpectationPageResponse(Contract):
    asOf: AwareDatetime
    items: list[ExpectationResponse]
    unappliedCreditMinor: int = 0
    nextCursor: str | None


class ReceiptPageResponse(Contract):
    items: list[ReceiptResponse]
    nextCursor: str | None


class ExpectationMutationResponse(ExpectationResponse):
    rentLedgerRevision: StrictInt = Field(ge=0)
    operationId: UUID


class ReceiptPeriodOutcome(Contract):
    expectationId: UUID
    periodStartsOn: date
    periodEndsOn: date
    outstandingAmountMinor: StrictInt = Field(ge=0)


class ReceiptDetailResponse(ReceiptResponse):
    impactRevision: int
    outstandingAfterReversal: dict[str, int]


class ReceiptMutationResponse(ReceiptResponse):
    rentLedgerRevision: StrictInt = Field(ge=0)
    operationId: UUID
    periodOutcomes: list[ReceiptPeriodOutcome] = Field(default_factory=list, max_length=100)


class SynchronizeResponse(Contract):
    items: list[ExpectationResponse]
    coverageExtensions: list[RentCoverageExtensionResponse] = Field(default_factory=list)
    rentLedgerRevision: StrictInt = Field(ge=0)
    operationId: UUID


class ApplyCreditAllocationResponse(Contract):
    id: UUID
    receiptId: UUID
    expectationId: UUID
    amountMinor: int
    appliedOn: date
    createdAt: AwareDatetime


class ApplyCreditMutationResponse(Contract):
    leaseId: UUID
    appliedAmountMinor: int
    appliedOn: date
    allocations: list[ApplyCreditAllocationResponse]
    remainingUnappliedCreditMinor: int
    rentLedgerRevision: StrictInt = Field(ge=0)
    operationId: UUID


class EnsureScheduleResponse(Contract):
    leaseId: UUID
    status: Literal["synchronized", "up_to_date", "needs_tracking_start", "not_eligible", "blocked"]
    needsTrackingStart: StrictBool
    createdCount: StrictInt = Field(ge=0)
    items: list[ExpectationResponse] = Field(default_factory=list)
    coverageExtensions: list[RentCoverageExtensionResponse] = Field(default_factory=list)
    rentLedgerRevision: StrictInt = Field(ge=0)
    operationId: UUID


class CreditSourceResponse(Contract):
    receiptId: UUID
    receivedOn: date
    availableMinor: int
    expectationIds: list[UUID]


class RentCreditSummaryResponse(Contract):
    availableMinor: int
    nextSourceOffset: int | None
    sources: list[CreditSourceResponse]


class LedgerRevisionResponse(Contract):
    leaseId: UUID
    rentLedgerRevision: StrictInt = Field(ge=0)


class CommandRecoveryResponse(Contract):
    operationId: UUID
    scopeKind: Literal["rent_ledger", "expense", "deposit_account"]
    scopeId: UUID
    action: Literal[
        "synchronize_expectations",
        "ensure_rent_schedule",
        "record_receipt",
        "void_receipt",
        "return_nsf",
        "void_expectation",
        "review_timeliness",
        "create_adjustment",
        "void_adjustment",
        "apply_credit",
        "create_prepaid_check",
        "deposit_prepaid_check",
        "return_prepaid_check",
        "void_prepaid_check",
        "replace_prepaid_check",
        "create_late_fee_policy",
        "void_late_fee_policy",
        "assess_late_fee",
        "auto_assess_late_fees",
        "waive_late_fee",
        "void_late_fee_assessment",
        "create_lease_late_fee_waiver",
        "revoke_lease_late_fee_waiver",
        "record_late_fee_receipt",
        "record_combined_receipt",
        "void_late_fee_receipt",
        "record_expense",
        "patch_expense",
        "void_expense",
        "record_refund",
        "void_refund",
        "create_account",
        "create_settlement",
        "patch_settlement",
        "add_deduction",
        "update_deduction",
        "delete_deduction",
        "add_credit",
        "update_credit",
        "delete_credit",
        "add_deduction_source",
        "delete_deduction_source",
        "approve_settlement",
        "complete_settlement",
        "void_settlement",
    ]
    expectedRevision: StrictInt = Field(ge=0)
    resultRevision: StrictInt = Field(ge=0)
    result: (
        SynchronizeResponse
        | ReceiptMutationResponse
        | ExpectationMutationResponse
        | ApplyCreditMutationResponse
        | ExpenseMutationResponse
        | RefundMutationResponse
        | PrepaidCheckMutationResponse
        | LateFeePolicyMutationResponse
        | LateFeeAssessmentMutationResponse
        | LateFeeReceiptMutationResponse
        | CombinedReceiptMutationResponse
        | DepositMutationResponse
        | DepositReceiptMutationResponse
        | SettlementMutationResult
        | DeductionLineMutationResponse
        | CreditMutationResponse
        | DeductionSourceMutationResponse
        | DepositRefundMutationResponse
        | DeletedMutationResponse
    )


class MoneyPropertyContextsResponse(Contract):
    propertyNames: dict[str, str]
    leaseProperties: dict[str, UUID]


class ReceiptFilters(BaseModel):
    leaseId: str | None = None
    propertyId: UUID | None = None
    amountMinor: int | None = Query(None, ge=1, le=9007199254740991)
    receivedFrom: date | None = None
    receivedTo: date | None = None
    receivedByPartyId: str | None = None
    replacesReceiptId: str | None = None
    includeVoided: bool = False
    voidedOnly: bool = False
    newestFirst: bool = False
    cursor: str | None = None
    pageSize: int = Query(100, ge=1, le=500)


class ExpectationFilters(BaseModel):
    leaseId: str | None = None
    propertyId: str | None = None
    spaceId: UUID | None = None
    status: Literal["unpaid", "partial", "paid", "voided", "open"] | None = None
    dueBand: Literal["today", "overdue"] | None = None
    dueFrom: date | None = None
    dueTo: date | None = None
    timelinessStatus: (
        Literal["upcoming", "due", "late", "missed", "paid_on_time", "paid_late"] | None
    ) = None
    includeVoided: bool = False
    newestFirst: bool = False
    cursor: str | None = None
    pageSize: int = Query(100, ge=1, le=500)


def build_router(service: FinanceService, runtime: WorkspaceRuntime):
    router = APIRouter(tags=["finance"], responses={409: {"model": FinanceConflictResponse}})

    def ready(write=False):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    def invoke(fn):
        try:
            return fn()
        except FinanceNotFoundError as e:
            raise domain_problem(e, status_code=404, code="finance_not_found") from e
        except FinanceConflictError as e:
            raise domain_problem(e, status_code=409, **e.details) from e
        except FinanceValidationError as e:
            raise domain_problem(e, status_code=422, code="finance_validation") from e
        except FinanceError as e:
            raise domain_problem(e, status_code=400, code="finance_validation") from e

    _register_schedule(router, service, ready, invoke)
    _register_expectations(router, service, ready, invoke)
    _register_receipts(router, service, ready, invoke)
    _register_adjustments(router, service, ready, invoke)
    _register_credits(router, service, ready, invoke)
    _register_receipt_directory(router, service, ready, invoke)
    _register_lease_summary(router, service, ready, invoke)
    return router


def _register_schedule(router, service, ready, invoke):
    @router.get(
        "/api/rent-expectation-properties",
        response_model=RentPropertyPageResponse,
        operation_id="listRentExpectationProperties",
    )
    def rent_properties(
        pageSize: int = Query(5, ge=1, le=100),
        cursor: UUID | None = None,
    ):
        ready()
        return invoke(
            lambda: service.properties_with_rent(
                page_size=pageSize, after_id=str(cursor) if cursor else None
            )
        )

    @router.get(
        "/api/money/property-contexts",
        response_model=MoneyPropertyContextsResponse,
        operation_id="getMoneyPropertyContexts",
    )
    def property_contexts(
        propertyIds: list[UUID] = Query(default=[], max_length=25),
        leaseIds: list[UUID] = Query(default=[], max_length=25),
    ):
        ready()
        return invoke(
            lambda: service.money_property_contexts(
                [str(value) for value in propertyIds], [str(value) for value in leaseIds]
            )
        )

    @router.post(
        "/api/leases/{lease_id}/rent-expectations/preview",
        response_model=SchedulePreviewResponse,
        responses={409: {"model": SchedulePreviewConflictResponse}},
        operation_id="previewRentExpectations",
    )
    def preview_schedule(lease_id: UUID, data: SchedulePreviewInput):
        ready()
        return invoke(
            lambda: service.preview_schedule(
                str(lease_id),
                SynchronizeExpectationsCommand(
                    str(data.leaseTermId),
                    data.throughOn.isoformat(),
                    data.scheduleAnchorOn.isoformat() if data.scheduleAnchorOn else None,
                    data.responsibilityEndsOnOverride.isoformat()
                    if data.responsibilityEndsOnOverride
                    else None,
                    data.overrideReason,
                    data.overrideConfirmed,
                    data.trackingStartsOn.isoformat() if data.trackingStartsOn else None,
                ),
            )
        )

    @router.post(
        "/api/leases/{lease_id}/rent-expectations/synchronize",
        response_model=SynchronizeResponse,
        status_code=201,
        operation_id="synchronizeRentExpectations",
    )
    def synchronize(lease_id: UUID, data: SynchronizeInput):
        ready(True)
        return invoke(
            lambda: service.synchronize(
                str(lease_id),
                SynchronizeExpectationsCommand(
                    str(data.leaseTermId),
                    data.throughOn.isoformat(),
                    data.scheduleAnchorOn.isoformat() if data.scheduleAnchorOn else None,
                    data.responsibilityEndsOnOverride.isoformat()
                    if data.responsibilityEndsOnOverride
                    else None,
                    data.overrideReason,
                    data.overrideConfirmed,
                    data.trackingStartsOn.isoformat() if data.trackingStartsOn else None,
                    data.scheduleReviewFingerprint,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_expectations(router, service, ready, invoke):
    @router.get(
        "/api/rent-expectations",
        response_model=ExpectationPageResponse,
        operation_id="listRentExpectations",
    )
    def expectations(filters: ExpectationFilters = Query()):
        ready()
        return invoke(
            lambda: service.list_expectations(
                lease_id=filters.leaseId,
                property_id=filters.propertyId,
                space_id=str(filters.spaceId) if filters.spaceId else None,
                status=filters.status,
                due_band=filters.dueBand,
                due_from=filters.dueFrom.isoformat() if filters.dueFrom else None,
                due_to=filters.dueTo.isoformat() if filters.dueTo else None,
                timeliness=filters.timelinessStatus,
                include_voided=filters.includeVoided,
                cursor=filters.cursor,
                newest_first=filters.newestFirst,
                page_size=filters.pageSize,
            )
        )

    @router.get(
        "/api/rent-expectations/{expectation_id}",
        response_model=ExpectationResponse,
        operation_id="getRentExpectation",
    )
    def expectation(expectation_id: UUID):
        ready()
        return invoke(lambda: service.expectation(str(expectation_id)))

    @router.post(
        "/api/rent-expectations/{expectation_id}/void",
        response_model=ExpectationMutationResponse,
        operation_id="voidRentExpectation",
    )
    def void_expectation(expectation_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void_expectation(
                str(expectation_id),
                VoidCommand(data.confirmed, data.voidReason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/rent-expectations/{expectation_id}/timeliness-reviews",
        response_model=ExpectationMutationResponse,
        operation_id="reviewRentExpectationTimeliness",
    )
    def review(expectation_id: UUID, data: ReviewInput):
        ready(True)
        return invoke(
            lambda: service.review_timeliness(
                str(expectation_id),
                TimelinessReviewCommand(data.decision, data.reason, data.confirmed),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_receipts(router, service, ready, invoke):
    @router.post(
        "/api/rent-receipts",
        response_model=ReceiptMutationResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="recordRentReceipt",
    )
    def receipt(data: ReceiptInput):
        ready(True)
        return invoke(
            lambda: service.record_receipt(
                RecordReceiptCommand(
                    lease_id=str(data.leaseId),
                    idempotency_key=str(data.idempotencyKey),
                    received_on=data.receivedOn.isoformat(),
                    amount_minor=data.amountMinor,
                    currency_code=data.currencyCode,
                    allocations=tuple(
                        ReceiptAllocationCommand(str(x.expectationId), x.amountMinor)
                        for x in data.allocations
                    ),
                    payment_method_kind=data.paymentMethodKind,
                    payment_method_label=data.paymentMethodLabel,
                    masked_reference=data.maskedReference,
                    other_payment_method_note=data.otherPaymentMethodNote,
                    received_by_party_id=str(data.receivedByPartyId)
                    if data.receivedByPartyId
                    else None,
                    replaces_receipt_id=str(data.replacesReceiptId)
                    if data.replacesReceiptId
                    else None,
                    notes=data.notes,
                    duplicate_confirmed=data.duplicateConfirmed,
                    duplicate_reason=data.duplicateReason,
                    allow_unapplied_credit=data.allowUnappliedCredit,
                ),
                expected_revision=data.expectedRevision,
            )
        )


def _register_adjustments(router, service, ready, invoke):
    @router.post(
        "/api/rent-expectations/{expectation_id}/adjustments",
        response_model=ExpectationMutationResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="createRentAdjustment",
    )
    def create_adjustment(expectation_id: UUID, data: RentAdjustmentInput):
        ready(True)
        return invoke(
            lambda: service.create_adjustment(
                str(expectation_id),
                RentAdjustmentCommand(
                    adjustment_kind=data.adjustmentKind,
                    category=data.category,
                    amount_minor=data.amountMinor,
                    effective_on=data.effectiveOn.isoformat(),
                    reason=data.reason,
                    notes=data.notes,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get(
        "/api/rent-adjustments/{adjustment_id}",
        response_model=RentAdjustmentResponse,
        operation_id="readRentAdjustment",
    )
    def adjustment(adjustment_id: UUID):
        ready(False)
        return invoke(lambda: service.adjustment(str(adjustment_id)))

    @router.post(
        "/api/rent-adjustments/{adjustment_id}/void",
        response_model=ExpectationMutationResponse,
        operation_id="voidRentAdjustment",
    )
    def void_adjustment(adjustment_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void_adjustment(
                str(adjustment_id),
                VoidCommand(data.confirmed, data.voidReason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_credits(router, service, ready, invoke):
    @router.post(
        "/api/leases/{lease_id}/rent-credits/preview",
        response_model=CreditPlanResponse,
        operation_id="previewRentCredit",
    )
    def preview_rent_credit(lease_id: UUID, data: CreditPlanInput):
        ready()
        return invoke(
            lambda: service.preview_rent_credit(
                ApplyCreditCommand(
                    lease_id=str(lease_id),
                    idempotency_key=str(uuid4()),
                    applied_on=data.appliedOn.isoformat(),
                    allocations=tuple(
                        ReceiptAllocationCommand(str(row.expectationId), row.amountMinor)
                        for row in data.allocations
                    ),
                )
            )
        )

    @router.post(
        "/api/leases/{lease_id}/rent-credits/apply",
        response_model=ApplyCreditMutationResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="applyRentCredit",
    )
    def apply_rent_credit(lease_id: UUID, data: ApplyCreditInput):
        ready(True)
        return invoke(
            lambda: service.apply_rent_credit(
                ApplyCreditCommand(
                    lease_id=str(lease_id),
                    idempotency_key=str(data.idempotencyKey),
                    applied_on=data.appliedOn.isoformat(),
                    allocations=tuple(
                        ReceiptAllocationCommand(str(x.expectationId), x.amountMinor)
                        for x in data.allocations
                    ),
                ),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/api/leases/{lease_id}/rent-expectations/ensure",
        response_model=EnsureScheduleResponse,
        operation_id="ensureRentSchedule",
    )
    def ensure_rent_schedule(lease_id: UUID, data: EnsureScheduleInput):
        ready(True)
        return invoke(
            lambda: service.ensure_rent_schedule(
                str(lease_id), idempotency_key=str(data.idempotencyKey)
            )
        )


def _register_receipt_directory(router, service, ready, invoke):
    @router.get(
        "/api/leases/{lease_id}/rent-receipts/payment-method-suggestion",
        response_model=PaymentMethodSuggestionResponse,
        operation_id="getRentReceiptPaymentMethodSuggestion",
    )
    def payment_method_suggestion(lease_id: UUID):
        ready()
        value = invoke(lambda: service.payment_method_suggestion(str(lease_id)))
        return Response(status_code=status.HTTP_204_NO_CONTENT) if value is None else value

    @router.get(
        "/api/rent-receipts", response_model=ReceiptPageResponse, operation_id="listRentReceipts"
    )
    def receipts(filters: ReceiptFilters = Query()):
        ready()
        return invoke(
            lambda: service.list_receipts(
                lease_id=filters.leaseId,
                property_id=str(filters.propertyId) if filters.propertyId else None,
                amount_minor=filters.amountMinor,
                received_from=filters.receivedFrom.isoformat() if filters.receivedFrom else None,
                received_to=filters.receivedTo.isoformat() if filters.receivedTo else None,
                received_by_party_id=filters.receivedByPartyId,
                replaces_receipt_id=filters.replacesReceiptId,
                include_voided=filters.includeVoided,
                voided_only=filters.voidedOnly,
                cursor=filters.cursor,
                newest_first=filters.newestFirst,
                page_size=filters.pageSize,
            )
        )

    @router.get(
        "/api/rent-receipts/{receipt_id}",
        response_model=ReceiptDetailResponse,
        operation_id="getRentReceipt",
    )
    def receipt_detail(receipt_id: UUID):
        ready()
        return invoke(lambda: service.receipt(str(receipt_id)))

    @router.post(
        "/api/rent-receipts/{receipt_id}/void",
        response_model=ReceiptMutationResponse,
        operation_id="voidRentReceipt",
    )
    def void_receipt(receipt_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void_receipt(
                str(receipt_id),
                VoidCommand(data.confirmed, data.voidReason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/rent-receipts/{receipt_id}/return-nsf",
        response_model=ReceiptMutationResponse,
        operation_id="returnRentReceiptNsf",
    )
    def return_receipt_nsf(receipt_id: UUID, data: ReturnNsfInput):
        ready(True)
        return invoke(
            lambda: service.return_receipt_nsf(
                str(receipt_id),
                ReturnNsfCommand(
                    confirmed=data.confirmed,
                    returned_on=data.returnedOn.isoformat(),
                    reason=data.reason,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_lease_summary(router, service, ready, invoke):
    @router.get(
        "/api/leases/{lease_id}/exit-review",
        response_model=LeaseExitReview,
        operation_id="getLeaseExitReview",
    )
    def lease_exit_review(
        lease_id: UUID,
        leaseTermIds: list[UUID] = Query(min_length=1, max_length=100),
        proposedRentThrough: date | None = None,
    ):
        ready()
        return invoke(
            lambda: service.lease_exit_review(
                str(lease_id),
                [str(term) for term in leaseTermIds],
                proposed_rent_through=proposedRentThrough,
            )
        )

    @router.get(
        "/api/leases/{lease_id}/rent-coverage",
        response_model=RentCoverageResponse,
        operation_id="getLeaseRentCoverage",
    )
    def rent_coverage(lease_id: UUID, leaseTermId: UUID):
        ready()
        return invoke(lambda: service.rent_coverage(str(lease_id), str(leaseTermId)))

    @router.get(
        "/api/leases/{lease_id}/rent-credits",
        response_model=RentCreditSummaryResponse,
        operation_id="getRentCreditSummary",
    )
    def rent_credit_summary(lease_id: UUID, sourceOffset: int = Query(0, ge=0)):
        ready()
        return invoke(
            lambda: service.rent_credit_summary(str(lease_id), source_offset=sourceOffset)
        )

    @router.get(
        "/api/leases/{lease_id}/rent-ledger",
        response_model=LedgerRevisionResponse,
        operation_id="getRentLedgerRevision",
    )
    def ledger_revision(lease_id: UUID):
        ready()
        return invoke(lambda: service.rent_ledger_revision(str(lease_id)))

    @router.get(
        "/api/finance/command-operations/{idempotency_key}",
        response_model=CommandRecoveryResponse,
        operation_id="getFinanceCommandOperation",
    )
    def command_recovery(idempotency_key: UUID):
        ready()
        return invoke(lambda: service.command_operation(str(idempotency_key)))
