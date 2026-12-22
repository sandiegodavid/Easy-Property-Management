from datetime import date, datetime
from enum import Enum
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, status
from pydantic import AwareDatetime, BaseModel, Field, StrictBool, StrictInt, model_validator

from app.modules.finance.api.router import Contract
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    ReceiptAllocationCommand,
)
from app.modules.owner_accounting.application.service import OwnerRentReportService
from app.modules.owner_accounting.domain.models import (
    OwnerRentReportCommand,
    OwnerReportConflictError,
    OwnerReportError,
    OwnerReportNotFoundError,
    RejectOwnerRentReportCommand,
    VerifyOwnerRentReportCommand,
)
from app.platform.api_errors import (
    api_problem,
    domain_problem,
    require_module_ready,
    workspace_unavailable,
)
from app.platform.date_page_cursor import decode_date_cursor


class PaymentMethodKind(str, Enum):
    automatic_bank_payment = "automatic_bank_payment"
    bank_transfer = "bank_transfer"
    check = "check"
    cash = "cash"
    online_payment = "online_payment"
    other = "other"


class ReportStatus(str, Enum):
    pending = "pending"
    verified = "verified"
    rejected = "rejected"


class ReceiptLifecycle(str, Enum):
    active = "active"
    voided = "voided"


class AllocationInput(Contract):
    expectationId: UUID
    amountMinor: StrictInt = Field(gt=0)


class CommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)


class ReportInput(CommandInput):
    leaseId: UUID
    ownerPartyId: UUID
    receivedOn: date
    amountMinor: StrictInt = Field(gt=0, le=9_999_999_999)
    paymentMethodKind: PaymentMethodKind
    reportedAtUtc: AwareDatetime | None = None
    idempotencyKey: UUID
    paymentMethodLabel: str | None = Field(None, max_length=100)
    maskedReference: str | None = Field(None, max_length=100)
    otherPaymentMethodNote: str | None = Field(None, max_length=200)
    sourceNote: str | None = Field(None, max_length=4000)
    replacesReportId: UUID | None = None


class PatchInput(CommandInput):
    ownerPartyId: UUID | None = None
    receivedOn: date | None = None
    amountMinor: StrictInt | None = Field(None, gt=0, le=9_999_999_999)
    paymentMethodKind: PaymentMethodKind | None = None
    paymentMethodLabel: str | None = Field(None, max_length=100)
    maskedReference: str | None = Field(None, max_length=100)
    otherPaymentMethodNote: str | None = Field(None, max_length=200)
    reportedAtUtc: AwareDatetime | None = None
    sourceNote: str | None = Field(None, max_length=4000)
    idempotencyKey: UUID


class VerifyInput(CommandInput):
    expectedRentLedgerRevision: StrictInt = Field(ge=0)
    confirmed: StrictBool
    reviewNote: str = Field(min_length=1, max_length=1000)
    idempotencyKey: UUID
    existingReceiptId: UUID | None = None
    receiptIdempotencyKey: UUID | None = None
    allocations: list[AllocationInput] = Field(default_factory=list)
    replacesReceiptId: UUID | None = None

    @model_validator(mode="after")
    def verify_mode(self):
        if (self.existingReceiptId is None) == (self.receiptIdempotencyKey is None):
            raise ValueError("Choose exactly one existing receipt or receipt creation.")
        if self.existingReceiptId is not None:
            if self.allocations or self.replacesReceiptId is not None:
                raise ValueError(
                    "Existing receipt verification cannot include allocations or replacement."
                )
        elif not 1 <= len(self.allocations) <= 100:
            raise ValueError("Receipt creation requires between 1 and 100 allocations.")
        return self


class RejectInput(CommandInput):
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)
    idempotencyKey: UUID


class OwnerEvidenceLinkResponse(Contract):
    id: UUID
    entity_type: str
    entity_id: UUID
    purpose: str
    created_at: AwareDatetime
    file_id: UUID | None
    archived_at: AwareDatetime | None
    archive_reason: str | None
    original_name: str
    media_type: str
    size_bytes: StrictInt = Field(ge=0)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    storage_state: Literal["available", "missing", "quarantined"]
    verified_at: AwareDatetime
    integrity_check_state: Literal["verified", "verification_pending"] = "verified"


class OwnerReceiptAllocationResponse(Contract):
    id: UUID
    receiptId: UUID
    expectationId: UUID
    appliedOn: date | None = None
    appliedAsCredit: bool = False
    amountMinor: StrictInt = Field(gt=0)
    createdAt: AwareDatetime
    expectationDueOn: date | None
    expectationPeriodStartsOn: date | None
    expectationPeriodEndsOn: date | None


class OwnerRentReportResponse(Contract):
    reportRevision: StrictInt = Field(ge=1)
    id: UUID
    leaseId: UUID
    propertyId: UUID
    spaceId: UUID
    propertyTimezoneSnapshot: str
    ownerPartyId: UUID
    ownerDisplayNameSnapshot: str
    receivedOn: date
    amountMinor: StrictInt = Field(gt=0)
    currencyCode: str
    paymentMethodKind: PaymentMethodKind
    paymentMethodLabel: str | None
    maskedReference: str | None
    otherPaymentMethodNote: str | None
    reportedAtUtc: AwareDatetime
    sourceNote: str | None
    status: ReportStatus
    verifiedReceiptId: UUID | None
    reviewedAt: AwareDatetime | None
    reviewNote: str | None
    replacesReportId: UUID | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime
    receiptLifecycleStatus: ReceiptLifecycle | None
    financiallyEffective: StrictBool
    evidenceCount: StrictInt = Field(ge=0)
    files: list[OwnerEvidenceLinkResponse] | None = None
    receiptAllocations: list[OwnerReceiptAllocationResponse] | None = None
    currentOwnerState: Literal["active", "archived"] | None = None
    priorReportId: UUID | None = None
    replacementReportId: UUID | None = None
    replacementReceiptId: UUID | None = None


class OwnerRentReportPageResponse(Contract):
    items: list[OwnerRentReportResponse]
    nextCursor: str | None


class OwnerRentReportMutationResponse(OwnerRentReportResponse):
    operationId: UUID


class OwnerRentReportVerificationResponse(OwnerRentReportMutationResponse):
    rentLedgerRevision: StrictInt = Field(ge=0)


class OwnerReportRecoveryResponse(Contract):
    operationId: UUID
    reportId: UUID
    result: OwnerRentReportVerificationResponse | OwnerRentReportMutationResponse


class OwnerReportConflictContext(Contract):
    currentRevision: StrictInt | None = Field(None, ge=0)
    reportId: UUID | None = None
    candidateReceiptIds: list[UUID] | None = None


class OwnerReportConflictDetail(Contract):
    code: str
    message: str
    details: OwnerReportConflictContext | None = None
    scopeKind: str | None = None
    scopeId: UUID | None = None
    currentRevision: StrictInt | None = Field(None, ge=0)


class OwnerReportConflictResponse(Contract):
    detail: OwnerReportConflictDetail


class ReportFilters(BaseModel):
    ownerPartyId: UUID | None = None
    propertyId: UUID | None = None
    spaceId: UUID | None = None
    leaseId: UUID | None = None
    receivedFrom: date | None = None
    receivedTo: date | None = None
    status: ReportStatus | None = None
    hasEvidence: bool | None = None
    receiptLifecycle: ReceiptLifecycle | None = None
    newestFirst: bool = False
    cursor: str | None = None
    pageSize: int = Query(100, ge=1, le=500)


def build_router(service: OwnerRentReportService, runtime):
    router = APIRouter(
        prefix="/api",
        tags=["owner-accounting"],
        responses={409: {"model": OwnerReportConflictResponse}},
    )

    def ready(write=False):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    _register_reports(router, service, ready)
    _register_corrections(router, service, ready)
    _register_decisions(router, service, ready, runtime)
    return router


def _register_reports(router, service, ready):
    @router.post(
        "/owner-rent-reports",
        status_code=status.HTTP_201_CREATED,
        response_model=OwnerRentReportMutationResponse,
        operation_id="createOwnerRentReport",
    )
    def create(data: ReportInput):
        ready(True)
        return _invoke(
            lambda: service.create(
                OwnerRentReportCommand(
                    str(data.leaseId),
                    str(data.ownerPartyId),
                    data.receivedOn.isoformat(),
                    data.amountMinor,
                    data.paymentMethodKind.value,
                    str(data.idempotencyKey),
                    data.reportedAtUtc.isoformat() if data.reportedAtUtc else None,
                    data.paymentMethodLabel,
                    data.maskedReference,
                    data.otherPaymentMethodNote,
                    data.sourceNote,
                    str(data.replacesReportId) if data.replacesReportId else None,
                ),
                expected_revision=data.expectedRevision,
            )
        )

    @router.get(
        "/owner-rent-reports",
        response_model=OwnerRentReportPageResponse,
        operation_id="listOwnerRentReports",
    )
    def reports(filters: ReportFilters = Query()):
        ready()
        try:
            parsed = (
                decode_date_cursor(filters.cursor, "owner-report", filters.newestFirst)
                if filters.cursor is not None
                else None
            )
        except ValueError as error:
            raise api_problem(400, "owner_rent_report_validation", str(error)) from error
        return _invoke(
            lambda: service.list(
                owner_party_id=str(filters.ownerPartyId) if filters.ownerPartyId else None,
                property_id=str(filters.propertyId) if filters.propertyId else None,
                space_id=str(filters.spaceId) if filters.spaceId else None,
                lease_id=str(filters.leaseId) if filters.leaseId else None,
                received_from=None
                if filters.receivedFrom is None
                else filters.receivedFrom.isoformat(),
                received_to=None if filters.receivedTo is None else filters.receivedTo.isoformat(),
                status=None if filters.status is None else filters.status.value,
                has_evidence=filters.hasEvidence,
                receipt_lifecycle=None
                if filters.receiptLifecycle is None
                else filters.receiptLifecycle.value,
                cursor=parsed,
                newest_first=filters.newestFirst,
                page_size=filters.pageSize,
            )
        )

    @router.get(
        "/owner-rent-reports/{report_id}",
        response_model=OwnerRentReportResponse,
        operation_id="getOwnerRentReport",
    )
    def detail(report_id: UUID):
        ready()
        return _invoke(lambda: service.detail(str(report_id)))


def _register_corrections(router, service, ready):
    @router.patch(
        "/owner-rent-reports/{report_id}",
        response_model=OwnerRentReportMutationResponse,
        operation_id="patchOwnerRentReport",
    )
    def patch(report_id: UUID, data: PatchInput):
        ready(True)
        raw = data.model_dump(exclude={"idempotencyKey", "expectedRevision"}, exclude_unset=True)
        names = {
            "ownerPartyId": "owner_party_id",
            "receivedOn": "received_on",
            "amountMinor": "amount_minor",
            "paymentMethodKind": "payment_method_kind",
            "paymentMethodLabel": "payment_method_label",
            "maskedReference": "masked_reference",
            "otherPaymentMethodNote": "other_payment_method_note",
            "reportedAtUtc": "reported_at_utc",
            "sourceNote": "source_note",
        }
        values = {
            names[key]: (
                value.isoformat()
                if isinstance(value, (date, datetime))
                else str(value)
                if isinstance(value, UUID)
                else value.value
                if isinstance(value, Enum)
                else value
            )
            for key, value in raw.items()
        }
        return _invoke(
            lambda: service.patch(
                str(report_id),
                values,
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )


def _register_decisions(router, service, ready, runtime):
    @router.post(
        "/owner-rent-reports/{report_id}/verify",
        response_model=OwnerRentReportVerificationResponse,
        operation_id="verifyOwnerRentReport",
    )
    def verify(report_id: UUID, data: VerifyInput):
        ready(True)
        require_module_ready(runtime, "finance", write=True)
        return _invoke(
            lambda: service.verify(
                str(report_id),
                VerifyOwnerRentReportCommand(
                    data.confirmed,
                    data.reviewNote,
                    str(data.existingReceiptId) if data.existingReceiptId else None,
                    str(data.receiptIdempotencyKey) if data.receiptIdempotencyKey else None,
                    tuple(
                        ReceiptAllocationCommand(str(item.expectationId), item.amountMinor)
                        for item in data.allocations
                    ),
                    str(data.replacesReceiptId) if data.replacesReceiptId else None,
                ),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
                expected_ledger_revision=data.expectedRentLedgerRevision,
            )
        )

    @router.post(
        "/owner-rent-reports/{report_id}/reject",
        response_model=OwnerRentReportMutationResponse,
        operation_id="rejectOwnerRentReport",
    )
    def reject(report_id: UUID, data: RejectInput):
        ready(True)
        return _invoke(
            lambda: service.reject(
                str(report_id),
                RejectOwnerRentReportCommand(data.confirmed, data.reason),
                str(data.idempotencyKey),
                expected_revision=data.expectedRevision,
            )
        )

    @router.get(
        "/owner-rent-report-operations/{key}",
        response_model=OwnerReportRecoveryResponse,
        operation_id="getOwnerRentReportOperation",
    )
    def operation(key: UUID):
        ready()
        return _invoke(lambda: service.command_operation(str(key)))


def _invoke(call):
    try:
        return call()
    except OwnerReportNotFoundError as error:
        raise domain_problem(error, status_code=404) from error
    except OwnerReportConflictError as error:
        raise domain_problem(error, status_code=409, details=error.details) from error
    except OwnerReportError as error:
        raise domain_problem(error, status_code=400) from error
    except FinanceNotFoundError as error:
        raise domain_problem(error, status_code=404, code="owner_rent_report_not_found") from error
    except FinanceConflictError as error:
        raise domain_problem(error, status_code=409, code=error.code, **error.details) from error
    except FinanceError as error:
        raise domain_problem(error, status_code=400, code="owner_rent_report_validation") from error
