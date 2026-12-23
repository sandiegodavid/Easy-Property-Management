"""Typed FIN-002 HTTP contract."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from app.modules.files.application.errors import FileError
from app.modules.files.application.service import FileService
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.finance.api.conflicts import FinanceConflictDetail
from app.modules.finance.application.expense_service import (
    ExpenseService,
    PossibleDuplicateExpenseError,
)
from app.modules.finance.domain.expense_models import (
    CategoryCreateCommand,
    CategoryPatchCommand,
    ExpenseCreateCommand,
    ExpenseDuplicateReviewCommand,
    ExpensePatchCommand,
    ExpenseQueryCommand,
    RefundCreateCommand,
)
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    VoidCommand,
)
from app.modules.finance.infrastructure.file_link_facts import SQLiteExpenseFileLinkFacts
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.api_errors import domain_problem, workspace_unavailable
from fastapi import APIRouter, Query, status
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CategoryCommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=1)
    idempotencyKey: UUID

    @field_validator("idempotencyKey", mode="before")
    @classmethod
    def canonical_key(cls, value):
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError("idempotencyKey must be a canonical UUID.")
        return value


class CategoryInput(CategoryCommandInput):
    expectedRevision: StrictInt = Field(ge=0, le=0)
    displayName: str = Field(min_length=1, max_length=100)
    description: str | None = Field(None, max_length=1000)
    displayOrder: StrictInt = Field(0, ge=0, le=10_000)


class CategoryPatchInput(CategoryCommandInput):
    displayName: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = Field(None, max_length=1000)
    displayOrder: StrictInt | None = Field(None, ge=0, le=10_000)

    @model_validator(mode="after")
    def reject_null_nonnullable_fields(self):
        if not self.model_fields_set & {"displayName", "description", "displayOrder"}:
            raise ValueError("Select at least one category field.")
        if "displayName" in self.model_fields_set and self.displayName is None:
            raise ValueError("displayName cannot be null.")
        if "displayOrder" in self.model_fields_set and self.displayOrder is None:
            raise ValueError("displayOrder cannot be null.")
        return self


class ConfirmReasonInput(Contract):
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)


class CategoryLifecycleInput(ConfirmReasonInput, CategoryCommandInput):
    pass


class ExpenseCommandInput(Contract):
    expectedRevision: StrictInt = Field(ge=0)
    idempotencyKey: UUID


class ExpenseVoidInput(ConfirmReasonInput, ExpenseCommandInput):
    pass


class ExpenseInput(ExpenseCommandInput):
    idempotencyKey: UUID
    propertyId: UUID
    spaceId: UUID | None = None
    categoryId: UUID
    providerPartyId: UUID | None = None
    payeeName: str | None = Field(None, min_length=1, max_length=200)
    paidByKind: Literal["local_operator", "party"]
    paidByPartyId: UUID | None = None
    paidOn: date
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$", strict=True)
    currencyCode: Literal["USD"]
    description: str = Field(min_length=1, max_length=500)
    reference: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=4000)
    replacesExpenseId: UUID | None = None
    duplicateConfirmed: StrictBool = False
    duplicateReviewToken: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    historicalEntryConfirmed: StrictBool = False
    historicalEntryReason: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def validate_pairs(self):
        if (self.providerPartyId is None) == (self.payeeName is None):
            raise ValueError("Provide exactly one providerPartyId or payeeName.")
        if (self.paidByKind == "local_operator") != (self.paidByPartyId is None):
            raise ValueError("paidByPartyId is required exactly when paidByKind is party.")
        if (self.historicalEntryReason is not None) != self.historicalEntryConfirmed:
            raise ValueError(
                "historicalEntryConfirmed and historicalEntryReason must be supplied together."
            )
        return self


class ExpenseDuplicateReviewInput(Contract):
    propertyId: UUID
    paidOn: date
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$", strict=True)
    providerPartyId: UUID | None = None
    payeeName: str | None = Field(None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def validate_payee(self):
        if (self.providerPartyId is None) == (self.payeeName is None):
            raise ValueError("Provide exactly one providerPartyId or payeeName.")
        return self


class ExpenseDuplicateCandidate(Contract):
    id: UUID
    paidOn: date
    amount: str
    payeeName: str
    description: str


class ExpenseDuplicateReviewResponse(Contract):
    reviewToken: str | None
    candidates: list[ExpenseDuplicateCandidate] = Field(max_length=10)


class ExpensePatchInput(ExpenseCommandInput):
    categoryId: UUID | None = None
    notes: str | None = Field(None, max_length=4000)
    categoryChangeReason: str | None = Field(None, max_length=1000)
    historicalEntryConfirmed: StrictBool = False
    historicalEntryReason: str | None = Field(None, max_length=1000)

    @model_validator(mode="after")
    def reject_null_category(self):
        if "categoryId" in self.model_fields_set and self.categoryId is None:
            raise ValueError("categoryId cannot be null.")
        if "categoryId" in self.model_fields_set and self.categoryChangeReason is None:
            raise ValueError("categoryChangeReason is required when categoryId changes.")
        if "categoryId" not in self.model_fields_set and self.categoryChangeReason is not None:
            raise ValueError("categoryChangeReason requires categoryId.")
        if (self.historicalEntryReason is not None) != self.historicalEntryConfirmed:
            raise ValueError(
                "historicalEntryConfirmed and historicalEntryReason must be supplied together."
            )
        return self


class RefundInput(ExpenseCommandInput):
    idempotencyKey: UUID
    receivedOn: date
    amount: str = Field(pattern=r"^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$", strict=True)
    currencyCode: Literal["USD"]
    notes: str | None = Field(None, max_length=4000)
    replacesRefundId: UUID | None = None
    duplicateConfirmed: StrictBool = False


class CategoryResponse(Contract):
    expenseCount: StrictInt | None = None
    restoreConflictCategoryId: UUID | None = None
    revision: StrictInt = Field(ge=1)
    operationId: UUID | None = None
    id: UUID
    displayName: str
    normalizedName: str
    description: str | None
    displayOrder: int
    archivedAt: AwareDatetime | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime


class CategoryMutationResponse(CategoryResponse):
    operationId: UUID


class RecordSummary(Contract):
    id: UUID
    displayName: str


class ProviderSummary(Contract):
    partyId: UUID
    displayName: str
    archived: bool


class EvidenceResponse(Contract):
    linkId: UUID
    fileId: UUID
    originalName: str
    mediaType: str
    sizeBytes: int
    contentSha256: str
    purpose: Literal["receipt", "invoice", "proof_of_payment", "supporting_document"]
    createdAt: AwareDatetime
    archivedAt: AwareDatetime | None
    archiveReason: str | None
    storageState: Literal["available", "missing", "quarantined"]
    integrityCheckState: Literal["verified", "verification_pending"] = "verified"
    available: StrictBool
    verifiedAt: AwareDatetime


class RefundResponse(Contract):
    id: UUID
    expenseId: UUID
    idempotencyKey: UUID
    receivedOn: date
    amount: str
    currencyCode: Literal["USD"]
    notes: str | None
    replacesRefundId: UUID | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    createdAt: AwareDatetime
    lifecycleStatus: Literal["active", "voided"]


class RetainedExpenseEvidenceInput(Contract):
    sourceLinkId: UUID
    confirmed: StrictBool


class ExpenseCorrectionSummary(Contract):
    voidReason: str | None = None
    id: UUID
    paidOn: date
    amount: str
    lifecycleStatus: Literal["active", "voided"]
    replacesExpenseId: UUID | None


class ExpenseCorrectionPage(Contract):
    items: list[ExpenseCorrectionSummary]
    nextOffset: StrictInt | None


class ExpenseResponse(Contract):
    expenseRevision: StrictInt
    id: UUID
    idempotencyKey: UUID
    propertyId: UUID
    spaceId: UUID | None
    categoryId: UUID
    providerPartyId: UUID | None
    payeeName: str
    paidByKind: Literal["local_operator", "party"]
    paidByPartyId: UUID | None
    paidOn: date
    amount: str
    currencyCode: Literal["USD"]
    description: str
    reference: str | None
    notes: str | None
    replacesExpenseId: UUID | None
    voidedAt: AwareDatetime | None
    voidReason: str | None
    createdAt: AwareDatetime
    updatedAt: AwareDatetime
    category: CategoryResponse
    property: RecordSummary
    space: RecordSummary | None
    provider: ProviderSummary | None
    refunds: list[RefundResponse]
    activeRefundedAmount: str
    netAmount: str
    lifecycleStatus: Literal["active", "voided"]
    activeEvidence: list[EvidenceResponse]
    archivedEvidence: list[EvidenceResponse]
    correctionChain: list[ExpenseCorrectionSummary]
    nextCorrectionOffset: StrictInt | None = None


class ExpensePageResponse(Contract):
    items: list[ExpenseResponse]
    nextCursor: str | None


class ExpenseMutationResponse(ExpenseResponse):
    operationId: UUID


class RefundMutationResponse(RefundResponse):
    expenseRevision: StrictInt
    operationId: UUID


class ExpenseConflictDetail(FinanceConflictDetail):
    reviewToken: str | None = None
    candidates: list[ExpenseDuplicateCandidate] | None = None
    currentCategory: CategoryResponse | None = None


class ExpenseConflictResponse(Contract):
    detail: ExpenseConflictDetail


class ExpenseFilters(BaseModel):
    propertyId: UUID | None = None
    spaceId: UUID | None = None
    includePropertyWide: bool = False
    withoutMaintenanceLink: bool = False
    exactAmount: str | None = None
    categoryId: UUID | None = None
    providerPartyId: UUID | None = None
    paidByKind: Literal["local_operator", "party"] | None = None
    paidByPartyId: UUID | None = None
    paidFrom: date | None = None
    paidTo: date | None = None
    hasEvidence: bool | None = None
    includeVoided: bool = False
    voidedOnly: bool = False
    newestFirst: bool = False
    search: str | None = None
    cursor: str | None = None
    pageSize: int = Query(100, ge=1, le=500)


def build_router(
    service: ExpenseService, runtime: WorkspaceRuntime, files: FileService
) -> APIRouter:
    router = APIRouter(tags=["expenses"], responses={409: {"model": ExpenseConflictResponse}})

    def ready(write=False):
        if not runtime.ready or runtime.error:
            raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
        if write and not runtime.can_write:
            raise workspace_unavailable("Workspace writer lock is unavailable.")

    def invoke(operation):
        try:
            return operation()
        except PossibleDuplicateExpenseError as error:
            raise domain_problem(
                error,
                status_code=409,
                code="possible_duplicate_expense",
                **error.review,
            ) from error
        except FinanceNotFoundError as error:
            raise domain_problem(error, status_code=404, code="finance_not_found") from error
        except FinanceConflictError as error:
            raise domain_problem(
                error, status_code=409, code=error.code, **error.details
            ) from error
        except FinanceError as error:
            raise domain_problem(error, status_code=400, code="finance_validation") from error

    _register_duplicate_review(router, service, ready, invoke)
    _register_categories(router, service, ready, invoke)
    _register_expenses(router, service, ready, invoke)
    _register_evidence(router, service, ready, invoke, files)
    _register_corrections(router, service, ready, invoke)
    return router


def _replacement_evidence(data, expense_id, service):
    if not data.confirmed:
        raise FinanceError("Confirm that the supporting file belongs to this replacement.")
    replacement = service.expense(str(expense_id))
    original_id = replacement["replacesExpenseId"]
    if replacement["voidedAt"] or not original_id:
        raise FinanceConflictError("Choose an active replacement expense.")
    original = service.expense(original_id)
    source = next(
        (
            entry
            for entry in original["activeEvidence"]
            if entry["linkId"] == str(data.sourceLinkId)
        ),
        None,
    )
    if source is None or not source["available"]:
        raise FinanceConflictError("The original file is unavailable for linking.")
    return replacement, original_id, source


def _register_duplicate_review(router, service, ready, invoke):
    @router.post(
        "/api/expenses/duplicate-review",
        response_model=ExpenseDuplicateReviewResponse,
        operation_id="reviewExpenseDuplicates",
    )
    def review_duplicates(data: ExpenseDuplicateReviewInput):
        ready()
        return invoke(
            lambda: service.review_duplicates(
                ExpenseDuplicateReviewCommand(
                    property_id=str(data.propertyId),
                    paid_on=data.paidOn.isoformat(),
                    amount=data.amount,
                    provider_party_id=str(data.providerPartyId) if data.providerPartyId else None,
                    payee_name=data.payeeName,
                )
            )
        )


def _register_categories(router, service, ready, invoke):
    @router.get(
        "/api/expense-categories",
        response_model=list[CategoryResponse],
        operation_id="listExpenseCategories",
    )
    def categories(includeArchived: bool = False):
        ready()
        return invoke(lambda: service.list_categories(include_archived=includeArchived))

    @router.post(
        "/api/expense-categories",
        response_model=CategoryMutationResponse,
        status_code=201,
        operation_id="createExpenseCategory",
    )
    def create_category(data: CategoryInput):
        ready(True)
        return invoke(
            lambda: service.create_category(
                CategoryCreateCommand(data.displayName, data.description, data.displayOrder),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.patch(
        "/api/expense-categories/{category_id}",
        response_model=CategoryMutationResponse,
        operation_id="patchExpenseCategory",
    )
    def patch_category(category_id: UUID, data: CategoryPatchInput):
        ready(True)
        fields = frozenset(
            {
                {
                    "displayName": "display_name",
                    "description": "description",
                    "displayOrder": "display_order",
                }[name]
                for name in data.model_fields_set
                if name in {"displayName", "description", "displayOrder"}
            }
        )
        return invoke(
            lambda: service.patch_category(
                str(category_id),
                CategoryPatchCommand(fields, data.displayName, data.description, data.displayOrder),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/expense-categories/{category_id}/archive",
        response_model=CategoryMutationResponse,
        operation_id="archiveExpenseCategory",
    )
    def archive_category(category_id: UUID, data: CategoryLifecycleInput):
        ready(True)
        return invoke(
            lambda: service.archive_category(
                str(category_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/expense-categories/{category_id}/restore",
        response_model=CategoryMutationResponse,
        operation_id="restoreExpenseCategory",
    )
    def restore_category(category_id: UUID, data: CategoryLifecycleInput):
        ready(True)
        return invoke(
            lambda: service.restore_category(
                str(category_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.get(
        "/api/expense-categories/operations/by-key/{key}",
        response_model=CategoryMutationResponse,
        operation_id="getExpenseCategoryOperationByKey",
    )
    def category_operation_by_key(key: UUID):
        ready()
        return invoke(lambda: service.category_operation_by_key(str(key)))


def _register_expenses(router, service, ready, invoke):
    @router.post(
        "/api/expenses",
        response_model=ExpenseMutationResponse,
        status_code=status.HTTP_201_CREATED,
        operation_id="recordExpense",
    )
    def record_expense(data: ExpenseInput):
        ready(True)
        return invoke(
            lambda: service.record_expense(
                ExpenseCreateCommand(
                    str(data.idempotencyKey),
                    str(data.propertyId),
                    str(data.categoryId),
                    data.paidByKind,
                    data.paidOn.isoformat(),
                    data.amount,
                    data.currencyCode,
                    data.description,
                    str(data.spaceId) if data.spaceId else None,
                    str(data.providerPartyId) if data.providerPartyId else None,
                    data.payeeName,
                    str(data.paidByPartyId) if data.paidByPartyId else None,
                    data.reference,
                    data.notes,
                    str(data.replacesExpenseId) if data.replacesExpenseId else None,
                    data.duplicateConfirmed,
                    data.historicalEntryConfirmed,
                    data.historicalEntryReason,
                    duplicate_review_token=data.duplicateReviewToken,
                ),
                expected_revision=data.expectedRevision,
            )
        )

    @router.get("/api/expenses", response_model=ExpensePageResponse, operation_id="listExpenses")
    def expenses(filters: ExpenseFilters = Query()):
        ready()
        return invoke(
            lambda: service.list_expenses(
                ExpenseQueryCommand(
                    property_id=str(filters.propertyId) if filters.propertyId else None,
                    space_id=str(filters.spaceId) if filters.spaceId else None,
                    include_property_wide=filters.includePropertyWide,
                    without_maintenance_link=filters.withoutMaintenanceLink,
                    exact_amount=filters.exactAmount,
                    category_id=str(filters.categoryId) if filters.categoryId else None,
                    provider_party_id=str(filters.providerPartyId)
                    if filters.providerPartyId
                    else None,
                    paid_by_kind=filters.paidByKind,
                    paid_by_party_id=str(filters.paidByPartyId) if filters.paidByPartyId else None,
                    paid_from=filters.paidFrom.isoformat() if filters.paidFrom else None,
                    paid_to=filters.paidTo.isoformat() if filters.paidTo else None,
                    has_evidence=filters.hasEvidence,
                    include_voided=filters.includeVoided,
                    voided_only=filters.voidedOnly,
                    search=filters.search,
                    cursor=filters.cursor,
                    newest_first=filters.newestFirst,
                    page_size=filters.pageSize,
                )
            )
        )

    @router.get(
        "/api/expenses/{expense_id}", response_model=ExpenseResponse, operation_id="getExpense"
    )
    def expense(expense_id: UUID):
        ready()
        return invoke(lambda: service.expense(str(expense_id)))

    @router.get(
        "/api/expenses/{expense_id}/corrections",
        response_model=ExpenseCorrectionPage,
        operation_id="listExpenseCorrections",
    )
    def expense_corrections(expense_id: UUID, offset: int = Query(0, ge=0, le=2**63 - 1)):
        ready()
        return invoke(lambda: service.expense_corrections(str(expense_id), offset=offset))


def _register_evidence(router, service, ready, invoke, files):
    @router.post(
        "/api/expenses/{expense_id}/retained-evidence",
        response_model=ExpenseResponse,
        operation_id="linkRetainedExpenseEvidence",
    )
    def link_retained_evidence(expense_id: UUID, data: RetainedExpenseEvidenceInput):
        ready(True)

        def operation():
            replacement, original_id, source = _replacement_evidence(data, expense_id, service)

            def already_linked(expense):
                return any(
                    entry["fileId"] == source["fileId"] and entry["purpose"] == source["purpose"]
                    for entry in expense["activeEvidence"]
                )

            def validate_source(connection, candidate):
                predecessor = SQLiteExpenseFileLinkFacts().active_replacement_predecessor(
                    connection, candidate.entity_id
                )
                if predecessor != original_id or not any(
                    link.id == str(data.sourceLinkId)
                    and link.file_id == candidate.file_id
                    and link.purpose == candidate.purpose
                    and link.storage_state == "available"
                    for link in SQLiteFileLinkReader().active_links_for_entities(
                        connection, "expense", [original_id]
                    )[original_id]
                ):
                    raise FileError("The original evidence or replacement is no longer eligible.")

            if not already_linked(replacement):
                try:
                    files.link_existing_file(
                        source["fileId"],
                        entity_type="expense",
                        entity_id=str(expense_id),
                        purpose=source["purpose"],
                        validate_source=validate_source,
                    )
                except FileError as error:
                    if not already_linked(service.expense(str(expense_id))):
                        raise FinanceConflictError(
                            "The original file could not be linked."
                        ) from error
            return service.expense(str(expense_id))

        return invoke(operation)


def _register_corrections(router, service, ready, invoke):
    @router.patch(
        "/api/expenses/{expense_id}",
        response_model=ExpenseMutationResponse,
        operation_id="patchExpense",
    )
    def patch_expense(expense_id: UUID, data: ExpensePatchInput):
        ready(True)
        fields = frozenset(
            {
                {"categoryId": "category_id", "notes": "notes"}[name]
                for name in data.model_fields_set
                if name in {"categoryId", "notes"}
            }
        )
        return invoke(
            lambda: service.patch_expense(
                str(expense_id),
                ExpensePatchCommand(
                    fields,
                    str(data.categoryId) if data.categoryId else None,
                    data.notes,
                    data.categoryChangeReason,
                    data.historicalEntryConfirmed,
                    data.historicalEntryReason,
                ),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/expenses/{expense_id}/void",
        response_model=ExpenseMutationResponse,
        operation_id="voidExpense",
    )
    def void_expense(expense_id: UUID, data: ExpenseVoidInput):
        ready(True)
        return invoke(
            lambda: service.void_expense(
                str(expense_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )

    @router.post(
        "/api/expenses/{expense_id}/refunds",
        response_model=RefundMutationResponse,
        status_code=201,
        operation_id="recordExpenseRefund",
    )
    def record_refund(expense_id: UUID, data: RefundInput):
        ready(True)
        return invoke(
            lambda: service.record_refund(
                str(expense_id),
                RefundCreateCommand(
                    str(data.idempotencyKey),
                    data.receivedOn.isoformat(),
                    data.amount,
                    data.currencyCode,
                    data.notes,
                    str(data.replacesRefundId) if data.replacesRefundId else None,
                    data.duplicateConfirmed,
                ),
                expected_revision=data.expectedRevision,
            )
        )

    @router.post(
        "/api/expense-refunds/{refund_id}/void",
        response_model=RefundMutationResponse,
        operation_id="voidExpenseRefund",
    )
    def void_refund(refund_id: UUID, data: ExpenseVoidInput):
        ready(True)
        return invoke(
            lambda: service.void_refund(
                str(refund_id),
                VoidCommand(data.confirmed, data.reason),
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        )
