"""Typed FIN-008 HTTP contract."""

from datetime import date
from typing import Literal
from uuid import UUID

from app.modules.finance.api.conflicts import FinanceConflictDetail
from app.modules.finance.application.deposit_service import (
    DepositService,
    PossibleDuplicateDepositReceiptError,
    PossibleDuplicateDepositRefundError,
)
from app.modules.finance.domain.deposit_models import (
    CreditCommand,
    DeductionCommand,
    DepositAccountCreateCommand,
    DepositReceiptCommand,
    DepositRefundCommand,
    SettlementCreateCommand,
)
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    VoidCommand,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.api_errors import domain_problem, workspace_unavailable
from fastapi import APIRouter, Query, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)
    idempotencyKey: UUID


class AccountInput(CommandInput):
    leaseTermId: UUID


class ReceiptInput(CommandInput):
    idempotencyKey: UUID
    receivedOn: date
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
    currencyCode: Literal["USD"]
    receivedByKind: Literal["local_operator", "party"]
    receivedFromPartyId: UUID | None = None
    receivedByPartyId: UUID | None = None
    reference: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=4000)
    replacesReceiptId: UUID | None = None
    duplicateConfirmed: StrictBool = False
    historicalEntryConfirmed: StrictBool = False
    historicalEntryReason: str | None = Field(None, max_length=1000)
    overageConfirmed: StrictBool = False
    overageReason: str | None = Field(None, max_length=1000)
    historicalPartyConfirmed: StrictBool = False
    historicalPartyReason: str | None = Field(None, max_length=1000)


class SettlementInput(CommandInput):
    settlementDueOn: date
    legalRuleReference: str | None = Field(None, max_length=500)
    reviewNotes: str | None = Field(None, max_length=4000)
    eligibilityOverrideConfirmed: StrictBool = False
    eligibilityOverrideReason: str | None = Field(None, max_length=1000)
    deadlineOverrideConfirmed: StrictBool = False
    deadlineOverrideReason: str | None = Field(None, max_length=1000)
    replacesSettlementId: UUID | None = None
    copyDeductionIds: list[UUID] = Field(default_factory=list, max_length=100)
    copyCreditIds: list[UUID] = Field(default_factory=list, max_length=100)
    copySourceIds: list[UUID] = Field(default_factory=list, max_length=100)
    copyFileLinkIds: list[UUID] = Field(default_factory=list, max_length=100)


class SettlementPatchInput(CommandInput):
    settlementDueOn: date | None = None
    legalRuleReference: str | None = Field(None, max_length=500)
    reviewNotes: str | None = Field(None, max_length=4000)
    deadlineOverrideConfirmed: StrictBool | None = None
    deadlineOverrideReason: str | None = Field(None, max_length=1000)


class DeductionInput(CommandInput):
    category: Literal[
        "unpaid_rent", "damage", "cleaning", "missing_property", "contractual_fee", "other"
    ]
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
    description: str = Field(min_length=1, max_length=500)
    rationale: str = Field(min_length=1, max_length=2000)


class CreditInput(CommandInput):
    kind: Literal["interest", "other"]
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
    description: str = Field(min_length=1, max_length=500)
    calculatorPrincipal: str | None = Field(None, pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
    annualRateBasisPoints: StrictInt | None = Field(None, ge=1, le=100000)
    startsOn: date | None = None
    endsOn: date | None = None
    overrideReason: str | None = Field(None, max_length=1000)


class DeductionSourceInput(CommandInput):
    sourceKind: Literal[
        "inspection_comparison",
        "inspection_observation",
        "rent_expectation",
        "expense",
        "late_fee_assessment",
    ]
    sourceId: UUID
    historicalConfirmed: StrictBool = False
    historicalReason: str | None = Field(None, max_length=1000)
    duplicateUseConfirmed: StrictBool = False
    applyToLedger: StrictBool = False


class RefundInput(CommandInput):
    idempotencyKey: UUID
    recipientPartyId: UUID
    paidOn: date
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
    currencyCode: Literal["USD"]
    reference: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=4000)
    recipientOverrideConfirmed: StrictBool = False
    recipientOverrideReason: str | None = Field(None, max_length=1000)
    replacesRefundId: UUID | None = None
    duplicateConfirmed: StrictBool = False
    historicalPartyConfirmed: StrictBool = False
    historicalPartyReason: str | None = Field(None, max_length=1000)


class ConfirmInput(CommandInput):
    confirmed: StrictBool
    zeroDollarClosureConfirmed: StrictBool = False


class SettlementApprovalInput(ConfirmInput):
    approvalFingerprint: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    deficiencyAcknowledged: StrictBool = False


class ReturnNsfReceiptInput(CommandInput):
    confirmed: StrictBool
    returnedOn: date
    reason: str = Field(min_length=1, max_length=1000)


class CarryOverDepositInput(CommandInput):
    fromLeaseId: UUID
    fromExpectedRevision: StrictInt | None = Field(None, ge=0)
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$")
    transferredOn: date
    notes: str | None = Field(None, max_length=1000)
    confirmed: StrictBool


class VoidDepositTransferInput(CommandInput):
    fromExpectedRevision: StrictInt = Field(ge=0)
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


class SettlementNoticeInput(CommandInput):
    forwardingAddress: str | None = Field(None, max_length=500)
    noticeSentOn: date | None = None
    noticeDeliveryMethod: (
        Literal["mail", "certified_mail", "email", "hand_delivered", "portal", "other"] | None
    ) = None
    noticeReference: str | None = Field(None, max_length=200)


class SettlementDisputeInput(CommandInput):
    disputeStatus: Literal["none", "open", "resolved"]
    disputeRecordedOn: date | None = None
    disputeNotes: str | None = Field(None, max_length=2000)
    disputeResolvedOn: date | None = None


class RefundDeliveryInput(CommandInput):
    deliveryStatus: Literal["issued", "cleared", "returned_unclaimed", "escheated"]
    updatedOn: date | None = None
    notes: str | None = Field(None, max_length=1000)


class LeaseReceiptInput(ReceiptInput):
    leaseTermId: UUID | None = None


class LeaseSettlementInput(SettlementInput):
    leaseTermId: UUID | None = None


class VoidInput(CommandInput):
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


class DepositSettlementHistoryItem(Contract):
    id: UUID
    status: Literal["draft", "approved", "completed", "voided"]
    updatedAt: AwareDatetime
    createdAt: AwareDatetime
    approvedAt: AwareDatetime | None
    completedAt: AwareDatetime | None
    voidedAt: AwareDatetime | None
    reason: str | None


class DepositResponse(Contract):
    depositAccountRevision: StrictInt
    id: UUID
    leaseId: UUID
    leaseTermId: UUID
    propertyId: UUID
    spaceId: UUID
    agreedAmount: str
    currencyCode: Literal["USD"]
    activeReceivedAmount: str
    activeRefundedAmount: str
    transferredInAmount: str = "0.00"
    transferredOutAmount: str = "0.00"
    varianceAmount: str
    settlementId: UUID | None = None
    replacementSourceSettlementId: UUID | None = None
    settlementStatus: Literal["draft", "approved", "completed"] | None = None
    settlementHistory: list[DepositSettlementHistoryItem] = Field(default_factory=list)
    deadlineState: Literal["due", "due_today", "overdue", "complete"] | None = None
    actualMoveOutOn: date | None = None
    depositReturnWindowDays: StrictInt | None = None
    depositInterestRateBasisPoints: StrictInt | None = None
    depositRuleReference: str | None = None
    suggestedSettlementDueOn: date | None = None
    leaseStatus: Literal["draft", "executed", "ended", "terminated", "void"] | None = None
    unresolvedBalance: bool
    createdAt: AwareDatetime
    updatedAt: AwareDatetime


DepositQueueStage = Literal[
    "needs_review",
    "refund_due",
    "ready_to_complete",
    "ready_for_settlement",
    "to_collect",
    "holding",
    "completed",
]


class DepositDirectoryItem(DepositResponse):
    propertyName: str
    rentalName: str
    leaseStartsOn: date
    leaseEndsOn: date | None
    settlementDueOn: date | None
    propertyLocalDate: date
    queueStage: DepositQueueStage
    queueReason: Literal[
        "continue_settlement",
        "review_evidence",
        "review_draft",
        "additional_receipts",
        "excess_refunds",
        "completed_balance",
        "view_completed",
        "record_refund",
        "complete_settlement",
        "replace_settlement",
        "prepare_settlement",
        "received_overage",
        "record_payment",
        "view_account",
        "open_dispute",
    ]
    queueAmount: str | None


class DepositPageResponse(Contract):
    items: list[DepositDirectoryItem]
    nextCursor: str | None
    queueCounts: dict[DepositQueueStage, int]


class ReceiptResponse(Contract):
    id: UUID
    accountId: UUID
    idempotencyKey: UUID
    receivedOn: date
    amount: str
    currencyCode: Literal["USD"]
    receivedFromPartyId: UUID | None
    receivedFromName: str | None
    receivedByKind: Literal["local_operator", "party"]
    receivedByPartyId: UUID | None
    receivedByName: str | None
    reference: str | None
    notes: str | None
    replacesReceiptId: UUID | None
    replacedByReceiptId: UUID | None = None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    reversalKind: Literal["void", "nsf_return"] | None = None
    returnedOn: date | None = None
    createdAt: AwareDatetime
    lifecycleStatus: Literal["active", "voided"]


class DepositReceiptHistoryItem(ReceiptResponse):
    capturedBySettlementId: UUID | None


class EvidenceResponse(Contract):
    linkId: UUID
    fileId: UUID
    purpose: str
    createdAt: AwareDatetime
    archivedAt: AwareDatetime | None
    archiveReason: str | None
    originalName: str
    mediaType: str
    sizeBytes: StrictInt
    contentSha256: str
    storageState: Literal["available", "missing", "quarantined"]
    available: bool
    verifiedAt: AwareDatetime | None


class DeductionSourceRecord(Contract):
    id: UUID
    deductionId: UUID
    sourceKind: Literal[
        "inspection_comparison",
        "inspection_observation",
        "rent_expectation",
        "expense",
        "late_fee_assessment",
    ]
    sourceId: UUID
    sourceSummary: str
    outstandingAmount: str | None
    historicalConfirmed: bool
    historicalReason: str | None
    duplicateUseConfirmed: bool
    applyToLedger: bool = False
    applicationStatus: Literal["not_applicable", "applied", "reversed"] = "not_applicable"
    appliedRentAdjustmentId: UUID | None = None
    appliedLateFeeReceiptId: UUID | None = None
    createdAt: AwareDatetime


class DeductionSourceResponse(DeductionSourceRecord):
    sourceHref: str | None = None
    reviewedAmount: str | None = None
    currentAmount: str | None = None


class DeductionSourcePreviewResponse(Contract):
    sourceKind: Literal[
        "inspection_comparison",
        "inspection_observation",
        "rent_expectation",
        "expense",
        "late_fee_assessment",
    ]
    sourceId: UUID
    sourceSummary: str
    active: bool
    outstandingAmount: str | None
    netExpenseAmount: str | None = None


class DeductionLineResponse(Contract):
    id: UUID
    settlementId: UUID
    category: Literal[
        "unpaid_rent", "damage", "cleaning", "missing_property", "contractual_fee", "other"
    ]
    amount: str
    description: str
    rationale: str
    createdAt: AwareDatetime
    updatedAt: AwareDatetime


class DeductionEvidenceIssue(Contract):
    code: Literal["missing", "file_unavailable", "source_unavailable", "source_ineligible"]
    label: str | None
    message: str
    blocking: bool


class SettlementDeductionRecord(DeductionLineResponse):
    sources: list[DeductionSourceRecord]
    evidence: list[EvidenceResponse]


class DeductionResponse(SettlementDeductionRecord):
    sources: list[DeductionSourceResponse]
    evidenceIssues: list[DeductionEvidenceIssue]


class CreditResponse(Contract):
    id: UUID
    settlementId: UUID
    kind: Literal["interest", "other"]
    amount: str
    description: str
    calculatorPrincipal: str | None
    annualRateBasisPoints: StrictInt | None
    startsOn: date | None
    endsOn: date | None
    dayCount: StrictInt | None
    calculatedAmount: str | None
    overrideReason: str | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime


class RefundResponse(Contract):
    id: UUID
    accountId: UUID
    authorizedBySettlementId: UUID
    idempotencyKey: UUID
    recipientPartyId: UUID
    recipientName: str
    paidOn: date
    amount: str
    currencyCode: Literal["USD"]
    reference: str | None
    notes: str | None
    recipientOverrideReason: str | None
    replacesRefundId: UUID | None
    replacedByRefundId: UUID | None = None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    deliveryStatus: Literal["issued", "cleared", "returned_unclaimed", "escheated"] = "issued"
    deliveryStatusUpdatedOn: date | None = None
    deliveryStatusNotes: str | None = None
    createdAt: AwareDatetime
    lifecycleStatus: Literal["active", "voided"]


class SettlementApprovalBlocker(Contract):
    description: str
    deductionId: UUID | None
    message: str


class SettlementReceiptSummary(Contract):
    id: UUID
    receivedOn: date
    amount: str
    payer: str | None


class SettlementRecord(Contract):
    id: UUID
    accountId: UUID
    status: Literal["draft", "approved", "completed", "voided"]
    settlementDueOn: date
    legalRuleReference: str | None
    reviewNotes: str | None
    eligibilityOverrideReason: str | None
    deadlineOverrideReason: str | None
    receiptTotal: str | None
    creditTotal: str | None
    deductionTotal: str | None
    refundDue: str | None
    tenantOwes: str | None = None
    deficiencyAcknowledged: bool = False
    forwardingAddress: str | None = None
    noticeSentOn: date | None = None
    noticeDeliveryMethod: (
        Literal["mail", "certified_mail", "email", "hand_delivered", "portal", "other"] | None
    ) = None
    noticeReference: str | None = None
    disputeStatus: Literal["none", "open", "resolved"] = "none"
    disputeRecordedOn: date | None = None
    disputeNotes: str | None = None
    disputeResolvedOn: date | None = None
    replacesSettlementId: UUID | None
    replacedBySettlementId: UUID | None
    approvedAt: AwareDatetime | None
    completedAt: AwareDatetime | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    deductions: list[SettlementDeductionRecord]
    credits: list[CreditResponse]
    refunds: list[RefundResponse]
    evidence: list[EvidenceResponse]
    sourceWarnings: list[str]
    inspectionWarnings: list[str]
    unsettledReceiptAmount: str
    createdAt: AwareDatetime
    updatedAt: AwareDatetime


class SettlementResponse(SettlementRecord):
    deductions: list[DeductionResponse]
    leaseId: UUID
    leasePartyIds: list[UUID] = Field(default_factory=list)
    propertyName: str
    rentalName: str
    actualMoveOutOn: date | None
    leaseStartsOn: date
    leaseEndsOn: date | None
    propertyTimeZone: str
    proposedReceiptTotal: str | None
    approvalBlockers: list[SettlementApprovalBlocker]
    includedReceipts: list[SettlementReceiptSummary]
    receiptsOutsideApproval: list[SettlementReceiptSummary]
    approvalFingerprint: str | None = None
    accountActivityAsOf: AwareDatetime | None = None
    refundVoidBlockedBySettlementId: UUID | None = None


class DeletedMutationResponse(Contract):
    deleted: Literal[True]
    id: UUID
    depositAccountRevision: StrictInt
    operationId: UUID


class DepositMutationResponse(DepositResponse):
    depositAccountRevision: StrictInt
    operationId: UUID


class ReceiptMutationResponse(ReceiptResponse):
    depositAccountRevision: StrictInt
    operationId: UUID


class SettlementCommandReceipt(SettlementRecord):
    """Original committed result for commands saved before settlement review context."""

    depositAccountRevision: StrictInt
    operationId: UUID


class SettlementMutationResponse(SettlementResponse, SettlementCommandReceipt):
    pass


SettlementMutationResult = SettlementMutationResponse | SettlementCommandReceipt


class DeductionLineMutationResponse(DeductionLineResponse):
    depositAccountRevision: StrictInt
    operationId: UUID


class CreditMutationResponse(CreditResponse):
    depositAccountRevision: StrictInt
    operationId: UUID


class DeductionSourceMutationResponse(DeductionSourceResponse):
    depositAccountRevision: StrictInt
    operationId: UUID


class RefundMutationResponse(RefundResponse):
    depositAccountRevision: StrictInt
    operationId: UUID


class TransferResponse(Contract):
    id: UUID
    fromAccountId: UUID
    toAccountId: UUID
    fromLeaseId: UUID
    toLeaseId: UUID
    idempotencyKey: UUID
    amount: str
    currencyCode: Literal["USD"]
    transferredOn: date
    notes: str | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    createdAt: AwareDatetime


class TransferMutationResponse(TransferResponse):
    fromAccountRevision: StrictInt | None = None
    depositAccountRevision: StrictInt
    operationId: UUID


class DepositConflictDetail(FinanceConflictDetail):
    candidates: list[ReceiptResponse | RefundResponse] | None = None


class DepositConflictResponse(Contract):
    detail: DepositConflictDetail


def build_router(service: DepositService, runtime: WorkspaceRuntime):
    router = APIRouter(
        tags=["security deposits"], responses={409: {"model": DepositConflictResponse}}
    )

    def ready(write=False):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    def invoke(fn):
        try:
            return fn()
        except PossibleDuplicateDepositReceiptError as error:
            raise domain_problem(
                error,
                status_code=409,
                code="possible_duplicate_deposit_receipt",
                candidates=error.candidates,
            ) from error
        except PossibleDuplicateDepositRefundError as error:
            raise domain_problem(
                error,
                status_code=409,
                code="possible_duplicate_deposit_refund",
                candidates=error.candidates,
            ) from error
        except FinanceNotFoundError as error:
            raise domain_problem(error, status_code=404, code="finance_not_found") from error
        except FinanceConflictError as error:
            raise domain_problem(
                error, status_code=409, code=error.code, **error.details
            ) from error
        except FinanceError as error:
            raise domain_problem(error, status_code=422, code="finance_validation") from error

    _register_accounts(service, router, ready, invoke)
    _register_lookup(service, router, ready, invoke)
    _register_collections(service, router, ready, invoke)
    _register_settlements(service, router, ready, invoke)
    _register_deductions(service, router, ready, invoke)
    _register_credits(service, router, ready, invoke)
    _register_decisions(service, router, ready, invoke)
    _register_refunds(service, router, ready, invoke)
    _register_transfers(service, router, ready, invoke)
    _register_notices(service, router, ready, invoke)
    return router


def _register_accounts(service, router, ready, invoke) -> None:
    @router.post(
        "/api/leases/{lease_id}/security-deposit",
        response_model=DepositMutationResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="createSecurityDepositAccount",
    )
    def create(lease_id: UUID, data: AccountInput):
        ready(True)
        return invoke(
            lambda: service.create_account(
                str(lease_id),
                DepositAccountCreateCommand(str(data.leaseTermId)),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get(
        "/api/leases/{lease_id}/security-deposit",
        response_model=DepositResponse,
        operation_id="getLeaseSecurityDeposit",
    )
    def lease_account(lease_id: UUID):
        ready()
        return invoke(lambda: service.account_for_lease(str(lease_id)))

    @router.get(
        "/api/security-deposits/{account_id}/receipts",
        response_model=list[DepositReceiptHistoryItem],
        operation_id="listSecurityDepositReceipts",
    )
    def receipt_history(account_id: UUID):
        ready()
        return invoke(lambda: service.receipt_history(str(account_id)))

    @router.get(
        "/api/security-deposits/{account_id}/refunds",
        response_model=list[RefundResponse],
        operation_id="listSecurityDepositRefunds",
    )
    def refund_history(account_id: UUID):
        ready()
        return invoke(lambda: service.refund_history(str(account_id)))


class AccountFilters(BaseModel):
    leaseId: UUID | None = None
    propertyId: UUID | None = None
    spaceId: UUID | None = None
    settlementStatus: Literal["draft", "approved", "completed"] | None = None
    deadlineState: Literal["due", "due_today", "overdue", "complete"] | None = None
    unresolvedBalance: bool | None = None
    queueStage: DepositQueueStage | None = None
    dueWithinDays: int | None = Query(None, ge=0, le=90)
    attentionHorizonDays: int | None = Query(None, ge=0, le=90)
    cursor: str | None = None
    pageSize: int = Query(100, ge=1, le=500)


def _register_lookup(service, router, ready, invoke) -> None:
    @router.get(
        "/api/security-deposits",
        response_model=DepositPageResponse,
        operation_id="listSecurityDeposits",
    )
    def accounts(filters: AccountFilters = Query()):
        ready()
        return invoke(
            lambda: service.list_accounts(
                lease_id=str(filters.leaseId) if filters.leaseId else None,
                property_id=str(filters.propertyId) if filters.propertyId else None,
                space_id=str(filters.spaceId) if filters.spaceId else None,
                settlement_state=filters.settlementStatus,
                deadline_state=filters.deadlineState,
                unresolved_balance=filters.unresolvedBalance,
                queue_stage=filters.queueStage,
                due_within_days=filters.dueWithinDays,
                attention_horizon_days=filters.attentionHorizonDays,
                cursor=filters.cursor,
                page_size=filters.pageSize,
            )
        )

    @router.get(
        "/api/security-deposits/{account_id}",
        response_model=DepositResponse,
        operation_id="getSecurityDepositAccount",
    )
    def account(account_id: UUID):
        ready()
        return invoke(lambda: service.account(str(account_id)))

    @router.get(
        "/api/security-deposits/{account_id}/deduction-source-preview",
        response_model=DeductionSourcePreviewResponse,
        operation_id="previewSecurityDepositDeductionSource",
    )
    def source_preview(
        account_id: UUID,
        sourceKind: Literal[
            "inspection_comparison",
            "inspection_observation",
            "rent_expectation",
            "expense",
            "late_fee_assessment",
        ],
        sourceId: UUID,
    ):
        ready()
        return invoke(lambda: service.source_preview(str(account_id), sourceKind, str(sourceId)))


def _register_collections(service, router, ready, invoke) -> None:
    @router.post(
        "/api/leases/{lease_id}/security-deposit/receipts",
        response_model=ReceiptMutationResponse,
        status_code=201,
        operation_id="recordLeaseSecurityDepositReceipt",
    )
    def lease_receipt(lease_id: UUID, data: LeaseReceiptInput):
        ready(True)
        return invoke(
            lambda: service.record_receipt_for_lease(
                str(lease_id),
                DepositReceiptCommand(
                    str(data.idempotencyKey),
                    data.receivedOn.isoformat(),
                    data.amount,
                    data.currencyCode,
                    data.receivedByKind,
                    str(data.receivedFromPartyId) if data.receivedFromPartyId else None,
                    str(data.receivedByPartyId) if data.receivedByPartyId else None,
                    data.reference,
                    data.notes,
                    str(data.replacesReceiptId) if data.replacesReceiptId else None,
                    data.duplicateConfirmed,
                    data.historicalEntryConfirmed,
                    data.historicalEntryReason,
                    data.overageConfirmed,
                    data.overageReason,
                    data.historicalPartyConfirmed,
                    data.historicalPartyReason,
                ),
                lease_term_id=str(data.leaseTermId) if data.leaseTermId else None,
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/api/leases/{lease_id}/security-deposit/settlements",
        response_model=SettlementMutationResult,
        status_code=201,
        operation_id="createLeaseSecurityDepositSettlement",
    )
    def lease_settlement(lease_id: UUID, data: LeaseSettlementInput):
        ready(True)
        return invoke(
            lambda: service.create_settlement_for_lease(
                str(lease_id),
                SettlementCreateCommand(
                    data.settlementDueOn.isoformat(),
                    data.legalRuleReference,
                    data.reviewNotes,
                    data.eligibilityOverrideConfirmed,
                    data.eligibilityOverrideReason,
                    data.deadlineOverrideConfirmed,
                    data.deadlineOverrideReason,
                    str(data.replacesSettlementId) if data.replacesSettlementId else None,
                    copy_deduction_ids=tuple(map(str, data.copyDeductionIds)),
                    copy_credit_ids=tuple(map(str, data.copyCreditIds)),
                    copy_source_ids=tuple(map(str, data.copySourceIds)),
                    copy_file_link_ids=tuple(map(str, data.copyFileLinkIds)),
                ),
                lease_term_id=str(data.leaseTermId) if data.leaseTermId else None,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposits/{account_id}/receipts",
        response_model=ReceiptMutationResponse,
        status_code=201,
        operation_id="recordSecurityDepositReceipt",
    )
    def receipt(account_id: UUID, data: ReceiptInput):
        ready(True)
        return invoke(
            lambda: service.record_receipt(
                str(account_id),
                DepositReceiptCommand(
                    str(data.idempotencyKey),
                    data.receivedOn.isoformat(),
                    data.amount,
                    data.currencyCode,
                    data.receivedByKind,
                    str(data.receivedFromPartyId) if data.receivedFromPartyId else None,
                    str(data.receivedByPartyId) if data.receivedByPartyId else None,
                    data.reference,
                    data.notes,
                    str(data.replacesReceiptId) if data.replacesReceiptId else None,
                    data.duplicateConfirmed,
                    data.historicalEntryConfirmed,
                    data.historicalEntryReason,
                    data.overageConfirmed,
                    data.overageReason,
                    data.historicalPartyConfirmed,
                    data.historicalPartyReason,
                ),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/api/security-deposit-receipts/{receipt_id}/void",
        response_model=ReceiptMutationResponse,
        operation_id="voidSecurityDepositReceipt",
    )
    def void_receipt(receipt_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void_receipt(
                str(receipt_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_settlements(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposits/{account_id}/settlements",
        response_model=SettlementMutationResult,
        status_code=201,
        operation_id="createSecurityDepositSettlement",
    )
    def settlement(account_id: UUID, data: SettlementInput):
        ready(True)
        return invoke(
            lambda: service.create_settlement(
                str(account_id),
                SettlementCreateCommand(
                    data.settlementDueOn.isoformat(),
                    data.legalRuleReference,
                    data.reviewNotes,
                    data.eligibilityOverrideConfirmed,
                    data.eligibilityOverrideReason,
                    data.deadlineOverrideConfirmed,
                    data.deadlineOverrideReason,
                    str(data.replacesSettlementId) if data.replacesSettlementId else None,
                    copy_deduction_ids=tuple(map(str, data.copyDeductionIds)),
                    copy_credit_ids=tuple(map(str, data.copyCreditIds)),
                    copy_source_ids=tuple(map(str, data.copySourceIds)),
                    copy_file_link_ids=tuple(map(str, data.copyFileLinkIds)),
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.patch(
        "/api/security-deposit-settlements/{settlement_id}",
        response_model=SettlementMutationResult,
        operation_id="patchSecurityDepositSettlement",
    )
    def patch_settlement(settlement_id: UUID, data: SettlementPatchInput):
        ready(True)
        fields = frozenset(
            {
                "settlementDueOn": "settlement_due_on",
                "legalRuleReference": "legal_rule_reference",
                "reviewNotes": "review_notes",
                "deadlineOverrideConfirmed": "deadline_override_confirmed",
                "deadlineOverrideReason": "deadline_override_reason",
            }[name]
            for name in data.model_fields_set
            if name not in {"expectedRevision", "idempotencyKey"}
        )
        return invoke(
            lambda: service.patch_settlement(
                str(settlement_id),
                fields=fields,
                settlement_due_on=data.settlementDueOn.isoformat()
                if data.settlementDueOn
                else None,
                legal_rule_reference=data.legalRuleReference,
                review_notes=data.reviewNotes,
                deadline_override_confirmed=data.deadlineOverrideConfirmed,
                deadline_override_reason=data.deadlineOverrideReason,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_deductions(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/deductions",
        response_model=DeductionLineMutationResponse,
        status_code=201,
        operation_id="addSecurityDepositDeduction",
    )
    def deduction(settlement_id: UUID, data: DeductionInput):
        ready(True)
        return invoke(
            lambda: service.add_deduction(
                str(settlement_id),
                DeductionCommand(data.category, data.amount, data.description, data.rationale),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposit-deductions/{deduction_id}/sources",
        response_model=DeductionSourceMutationResponse,
        status_code=201,
        operation_id="addSecurityDepositDeductionSource",
    )
    def deduction_source(deduction_id: UUID, data: DeductionSourceInput):
        ready(True)
        return invoke(
            lambda: service.add_deduction_source(
                str(deduction_id),
                data.sourceKind,
                str(data.sourceId),
                historical_confirmed=data.historicalConfirmed,
                historical_reason=data.historicalReason,
                duplicate_use_confirmed=data.duplicateUseConfirmed,
                apply_to_ledger=data.applyToLedger,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.delete(
        "/api/security-deposit-deduction-sources/{source_id}",
        response_model=DeletedMutationResponse,
        operation_id="deleteSecurityDepositDeductionSource",
    )
    def delete_deduction_source(source_id: UUID, data: CommandInput):
        ready(True)
        return invoke(
            lambda: service.delete_deduction_source(
                str(source_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.patch(
        "/api/security-deposit-deductions/{deduction_id}",
        response_model=DeductionLineMutationResponse,
        operation_id="patchSecurityDepositDeduction",
    )
    def patch_deduction(deduction_id: UUID, data: DeductionInput):
        ready(True)
        return invoke(
            lambda: service.update_deduction(
                str(deduction_id),
                DeductionCommand(data.category, data.amount, data.description, data.rationale),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.delete(
        "/api/security-deposit-deductions/{deduction_id}",
        response_model=DeletedMutationResponse,
        operation_id="deleteSecurityDepositDeduction",
    )
    def delete_deduction(deduction_id: UUID, data: CommandInput):
        ready(True)
        return invoke(
            lambda: service.delete_deduction(
                str(deduction_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_credits(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/credits",
        response_model=CreditMutationResponse,
        status_code=201,
        operation_id="addSecurityDepositCredit",
    )
    def credit(settlement_id: UUID, data: CreditInput):
        ready(True)
        return invoke(
            lambda: service.add_credit(
                str(settlement_id),
                CreditCommand(
                    data.kind,
                    data.amount,
                    data.description,
                    data.calculatorPrincipal,
                    data.annualRateBasisPoints,
                    data.startsOn.isoformat() if data.startsOn else None,
                    data.endsOn.isoformat() if data.endsOn else None,
                    data.overrideReason,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.patch(
        "/api/security-deposit-credits/{credit_id}",
        response_model=CreditMutationResponse,
        operation_id="patchSecurityDepositCredit",
    )
    def patch_credit(credit_id: UUID, data: CreditInput):
        ready(True)
        return invoke(
            lambda: service.update_credit(
                str(credit_id),
                CreditCommand(
                    data.kind,
                    data.amount,
                    data.description,
                    data.calculatorPrincipal,
                    data.annualRateBasisPoints,
                    data.startsOn.isoformat() if data.startsOn else None,
                    data.endsOn.isoformat() if data.endsOn else None,
                    data.overrideReason,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.delete(
        "/api/security-deposit-credits/{credit_id}",
        response_model=DeletedMutationResponse,
        operation_id="deleteSecurityDepositCredit",
    )
    def delete_credit(credit_id: UUID, data: CommandInput):
        ready(True)
        return invoke(
            lambda: service.delete_credit(
                str(credit_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_decisions(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/approve",
        response_model=SettlementMutationResult,
        operation_id="approveSecurityDepositSettlement",
    )
    def approve(settlement_id: UUID, data: SettlementApprovalInput):
        ready(True)
        return invoke(
            lambda: service.approve_settlement(
                str(settlement_id),
                data.confirmed,
                zero_dollar_closure_confirmed=data.zeroDollarClosureConfirmed,
                deficiency_acknowledged=data.deficiencyAcknowledged,
                approval_fingerprint=data.approvalFingerprint,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/complete",
        response_model=SettlementMutationResult,
        operation_id="completeSecurityDepositSettlement",
    )
    def complete(settlement_id: UUID, data: ConfirmInput):
        ready(True)
        if not data.confirmed:
            return invoke(
                lambda: (_ for _ in ()).throw(
                    FinanceConflictError("Settlement completion requires confirmation.")
                )
            )
        return invoke(
            lambda: service.complete_settlement(
                str(settlement_id),
                data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/void",
        response_model=SettlementMutationResult,
        operation_id="voidSecurityDepositSettlement",
    )
    def void(settlement_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void_settlement(
                str(settlement_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )


def _register_refunds(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/refunds",
        response_model=RefundMutationResponse,
        status_code=201,
        operation_id="recordSecurityDepositRefund",
    )
    def refund(settlement_id: UUID, data: RefundInput):
        ready(True)
        return invoke(
            lambda: service.record_refund(
                str(settlement_id),
                DepositRefundCommand(
                    str(data.idempotencyKey),
                    str(data.recipientPartyId),
                    data.paidOn.isoformat(),
                    data.amount,
                    data.currencyCode,
                    data.reference,
                    data.notes,
                    data.recipientOverrideConfirmed,
                    data.recipientOverrideReason,
                    str(data.replacesRefundId) if data.replacesRefundId else None,
                    data.duplicateConfirmed,
                    data.historicalPartyConfirmed,
                    data.historicalPartyReason,
                ),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/api/security-deposit-refunds/{refund_id}/void",
        response_model=RefundMutationResponse,
        operation_id="voidSecurityDepositRefund",
    )
    def void_refund(refund_id: UUID, data: VoidInput):
        ready(True)
        return invoke(
            lambda: service.void_refund(
                str(refund_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get(
        "/api/security-deposit-settlements/{settlement_id}",
        response_model=SettlementResponse,
        operation_id="getSecurityDepositSettlement",
    )
    def detail(settlement_id: UUID):
        ready()
        return invoke(lambda: service.settlement(str(settlement_id)))


def _register_transfers(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposits/{account_id}/receipts/{receipt_id}/return-nsf",
        response_model=ReceiptMutationResponse,
        operation_id="returnNsfSecurityDepositReceipt",
    )
    def return_nsf_receipt(account_id: UUID, receipt_id: UUID, data: ReturnNsfReceiptInput):
        ready(True)
        return invoke(
            lambda: service.return_nsf_receipt(
                str(receipt_id),
                account_id=str(account_id),
                returned_on=data.returnedOn.isoformat(),
                reason=data.reason,
                confirmed=data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/leases/{lease_id}/security-deposit/carry-over",
        response_model=TransferMutationResponse,
        status_code=201,
        operation_id="carryOverSecurityDeposit",
    )
    def carry_over(lease_id: UUID, data: CarryOverDepositInput):
        ready(True)
        amount_minor = int(data.amount.replace(".", ""))
        return invoke(
            lambda: service.carry_over_deposit(
                str(lease_id),
                from_lease_id=str(data.fromLeaseId),
                from_expected_revision=data.fromExpectedRevision,
                amount_minor=amount_minor,
                transferred_on=data.transferredOn.isoformat(),
                notes=data.notes,
                confirmed=data.confirmed,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposits/{account_id}/sync-agreed-amount",
        response_model=DepositMutationResponse,
        operation_id="syncSecurityDepositAgreedAmount",
    )
    def sync_agreed_amount(account_id: UUID, data: CommandInput):
        ready(True)
        return invoke(
            lambda: service.sync_agreed_amount(
                str(account_id),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get(
        "/api/security-deposits/{account_id}/transfers",
        response_model=list[TransferResponse],
        operation_id="listSecurityDepositTransfers",
    )
    def list_transfers(account_id: UUID):
        ready()
        return invoke(lambda: service.transfers(str(account_id)))

    @router.post(
        "/api/security-deposits/{account_id}/transfers/{transfer_id}/void",
        response_model=TransferMutationResponse,
        operation_id="voidSecurityDepositTransfer",
    )
    def void_transfer(account_id: UUID, transfer_id: UUID, data: VoidDepositTransferInput):
        ready(True)
        return invoke(
            lambda: service.void_transfer(
                str(account_id),
                str(transfer_id),
                VoidCommand(data.confirmed, data.reason),
                idempotency_key=str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
                from_expected_revision=data.fromExpectedRevision,
            )
        )


def _register_notices(service, router, ready, invoke) -> None:
    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/notice",
        response_model=SettlementMutationResult,
        operation_id="recordSecurityDepositSettlementNotice",
    )
    def record_notice(settlement_id: UUID, data: SettlementNoticeInput):
        ready(True)
        return invoke(
            lambda: service.record_settlement_notice(
                str(settlement_id),
                forwarding_address=data.forwardingAddress,
                notice_sent_on=data.noticeSentOn.isoformat() if data.noticeSentOn else None,
                notice_delivery_method=data.noticeDeliveryMethod,
                notice_reference=data.noticeReference,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposit-settlements/{settlement_id}/dispute",
        response_model=SettlementMutationResult,
        operation_id="recordSecurityDepositSettlementDispute",
    )
    def record_dispute(settlement_id: UUID, data: SettlementDisputeInput):
        ready(True)
        return invoke(
            lambda: service.record_settlement_dispute(
                str(settlement_id),
                dispute_status=data.disputeStatus,
                dispute_recorded_on=data.disputeRecordedOn.isoformat()
                if data.disputeRecordedOn
                else None,
                dispute_notes=data.disputeNotes,
                dispute_resolved_on=data.disputeResolvedOn.isoformat()
                if data.disputeResolvedOn
                else None,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/security-deposits/{account_id}/refunds/{refund_id}/delivery-status",
        response_model=RefundMutationResponse,
        operation_id="updateSecurityDepositRefundDelivery",
    )
    def update_refund_delivery(account_id: UUID, refund_id: UUID, data: RefundDeliveryInput):
        ready(True)
        return invoke(
            lambda: service.update_refund_delivery(
                str(refund_id),
                account_id=str(account_id),
                delivery_status=data.deliveryStatus,
                updated_on=data.updatedOn.isoformat() if data.updatedOn else None,
                notes=data.notes,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )
