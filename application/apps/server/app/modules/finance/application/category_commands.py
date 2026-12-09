"""Category-owned concurrency and durable original results for FIN-002."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from json import loads
from uuid import uuid4

from app.modules.finance.application.category_command_specs import (
    EXPENSE_CATEGORY_COMMAND_SPECS,
    EXPENSE_CATEGORY_RECEIPT_ADAPTER,
    expense_category_receipt_marker,
)
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceNotFoundError,
    FinanceValidationError,
)
from app.platform.command_history import (
    CommandIdentityError,
    SpecAuditScope,
    SpecCommandHooks,
    SpecCommandOutcome,
    SpecCommandRequest,
    canonical_json,
    canonical_uuid as _platform_uuid,
    execute_spec_command,
    fingerprint,
)


def _category_uuid(value: str | None) -> str:
    try:
        return _platform_uuid(value)
    except CommandIdentityError as error:
        raise FinanceValidationError(
            "Financial command identities must be canonical UUIDs."
        ) from error


@dataclass(frozen=True)
class ExpenseCategoryCommand:
    action: str
    category_id: str | None
    expected_revision: int
    idempotency_key: str
    payload: dict

    def __post_init__(self):
        if self.action not in EXPENSE_CATEGORY_COMMAND_SPECS:
            raise FinanceValidationError("Unsupported expense category command.")
        if type(self.expected_revision) is not int or (
            self.expected_revision != 0 if self.action == "create" else self.expected_revision < 1
        ):
            raise FinanceValidationError(
                "Category revision must be zero for creation or a positive integer."
            )
        _category_uuid(self.idempotency_key)
        if self.action == "create":
            if self.category_id is not None:
                raise FinanceValidationError("Category creation cannot select an existing ID.")
        else:
            _category_uuid(self.category_id)

    def request(self):
        return {
            "action": self.action,
            "categoryId": self.category_id,
            "expectedRevision": self.expected_revision,
            "payload": self.payload,
        }


def start_category(tx, command):
    previous = tx.category_operation_by_key(command.idempotency_key)
    if previous is not None:
        if previous["request_fingerprint"] != fingerprint(canonical_json(command.request())):
            raise FinanceConflictError(
                "Category key was used for a different request.",
                code="expense_category_idempotency_conflict",
            )
        return loads(previous["result_json"])
    if command.category_id is not None:
        current = tx.category(command.category_id)
        if current is None:
            raise FinanceNotFoundError("Expense category was not found.")
        if current.revision != command.expected_revision:
            raise FinanceConflictError(
                "Expense category revision has changed.",
                code="expense_category_revision_conflict",
                details={"currentCategory": current.to_dict(), "currentRevision": current.revision},
            )
    return None


def category_receipt_audit(row):
    return expense_category_receipt_marker(row)


def finish_category(tx, command, category, stamp, correlation):
    operation_id = str(uuid4())
    result = {**category.to_dict(), "operationId": operation_id}
    request_json = canonical_json(command.request())
    row = {
        "id": operation_id,
        "category_id": category.id,
        "action": command.action,
        "idempotency_key": command.idempotency_key,
        "request_json": request_json,
        "request_fingerprint": fingerprint(request_json),
        "expected_revision": command.expected_revision,
        "resulting_revision": category.revision,
        "result_json": canonical_json(result),
        "correlation_id": correlation,
        "created_at": stamp,
    }
    tx.insert_category_operation(row)
    tx.record_change(
        entity_type="expense_category_command_operation",
        entity_id=operation_id,
        action="recorded",
        before=None,
        after=category_receipt_audit(row),
        reason="expense_category_command_recorded",
        correlation_id=correlation,
    )
    return result


def execute_expense_category_command(
    tx,
    command: ExpenseCategoryCommand,
    *,
    stamp: str,
    mutate: Callable[[SpecAuditScope, object | None, str], tuple[object, bool]],
) -> dict[str, object]:
    """Execute one expense category command through the shared spec-enforcing runner."""
    spec = EXPENSE_CATEGORY_COMMAND_SPECS[command.action]
    current_box: dict[str, object | None] = {"value": None}

    def load_current_revision() -> int:
        if command.category_id is None:
            return 0
        current = tx.category(command.category_id)
        if current is None:
            raise FinanceNotFoundError("Expense category was not found.")
        current_box["value"] = current
        return current.revision

    def run_mutate(
        scope: SpecAuditScope, correlation: str, operation_id: str
    ) -> SpecCommandOutcome:
        before = current_box["value"]
        category, effective = mutate(scope, before, correlation)
        result = {**category.to_dict(), "operationId": operation_id}
        return SpecCommandOutcome(
            response=result,
            effective=effective,
            aggregate_entity_id=category.id,
            operation_id=operation_id,
            previous_snapshot=None if before is None else before.to_dict(),
            receipt_extras={"category_id": category.id},
        )

    def on_revision_conflict(_current_rev: int) -> Exception:
        current = current_box["value"]
        return FinanceConflictError(
            "Expense category revision has changed.",
            code="expense_category_revision_conflict",
            details={
                "currentCategory": None if current is None else current.to_dict(),
                "currentRevision": None if current is None else current.revision,
            },
        )

    return execute_spec_command(
        spec,
        EXPENSE_CATEGORY_RECEIPT_ADAPTER,
        SpecCommandRequest(
            action=command.action,
            expected_revision=command.expected_revision,
            idempotency_key=command.idempotency_key,
            request_payload=command.request(),
            committed_at=stamp,
        ),
        SpecCommandHooks(
            load_prior=tx.category_operation_by_key,
            load_current_revision=load_current_revision,
            record_change=tx.record_change,
            mutate=run_mutate,
            build_receipt=lambda base: base,
            store_receipt=tx.insert_category_operation,
            on_validation_error=lambda err: FinanceValidationError(str(err)),
            on_idempotency_conflict=lambda _p: FinanceConflictError(
                "Category key was used for a different request.",
                code="expense_category_idempotency_conflict",
            ),
            on_revision_conflict=on_revision_conflict,
            marker_reason="expense_category_command_recorded",
        ),
    )
