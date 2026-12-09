"""Category-owned concurrency and immutable command receipts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
from uuid import uuid4

from app.modules.vendors.application.category_command_specs import (
    CATEGORY_COMMAND_SPECS,
    CATEGORY_RECEIPT_ADAPTER,
    category_receipt_marker,
)
from app.modules.vendors.application.commands import identifier
from app.modules.vendors.application.errors import (
    ProviderError,
    ProviderLifecycleConflict,
    ProviderNotFoundError,
)
from app.platform.command_history import (
    SpecAuditScope,
    SpecCommandHooks,
    SpecCommandOutcome,
    SpecCommandRequest,
    canonical_json,
    execute_spec_command,
    fingerprint,
)


def canonical(value: object) -> str:
    return canonical_json(value, ensure_ascii=False)


@dataclass(frozen=True)
class CategoryCommand:
    action: str
    category_id: str | None
    expected_revision: int
    idempotency_key: str
    payload: dict

    def __post_init__(self):
        if self.action not in CATEGORY_COMMAND_SPECS:
            raise ProviderError("Unsupported category command.")
        if type(self.expected_revision) is not int or (
            self.expected_revision != 0 if self.action == "create" else self.expected_revision < 1
        ):
            raise ProviderError(
                "Category revision must be zero for creation or a positive integer."
            )
        identifier(self.idempotency_key)
        if self.action == "create":
            if self.category_id is not None:
                raise ProviderError("Category creation cannot select an existing ID.")
        else:
            identifier(self.category_id)

    def request(self):
        return {
            "action": self.action,
            "categoryId": self.category_id,
            "expectedRevision": self.expected_revision,
            "payload": self.payload,
        }


def start_category(tx, command):
    previous = tx.category_operation_by_key(command.idempotency_key)
    if previous:
        if previous["request_fingerprint"] != fingerprint(canonical(command.request())):
            raise ProviderLifecycleConflict(
                "Category key was used for another command.",
                code="provider_category_idempotency_conflict",
            )
        return json.loads(previous["result_json"])
    if command.category_id is not None:
        current = tx.category(command.category_id)
        if current is None:
            raise ProviderNotFoundError("Provider category was not found.")
        check_category_revision(current, command.expected_revision)
    return None


def check_category_revision(category, expected_revision):
    if type(expected_revision) is not int or expected_revision < 1:
        raise ProviderError("expectedCategoryRevision must be a positive integer.")
    if category.revision != expected_revision:
        raise ProviderLifecycleConflict(
            "Category revision has changed.",
            code="provider_category_revision_conflict",
            current=category.to_dict(),
        )


def category_receipt_audit(row):
    return category_receipt_marker(row)


def finish_category(tx, command, category, now, correlation):
    operation_id = str(uuid4())
    count = tx.effective_assignment_counts([category.id]).get(category.id, 0)
    result = {
        "category": {**category.to_dict(), "effectiveProviderCount": count},
        "revision": category.revision,
        "operationId": operation_id,
    }
    request_json = canonical(command.request())
    row = {
        "id": operation_id,
        "category_id": category.id,
        "action": command.action,
        "idempotency_key": command.idempotency_key,
        "request_json": request_json,
        "request_fingerprint": fingerprint(request_json),
        "expected_revision": command.expected_revision,
        "resulting_revision": category.revision,
        "result_json": canonical(result),
        "correlation_id": correlation,
        "created_at": now,
    }
    tx.insert_category_operation(row)
    tx.record_change(
        entity_type="provider_category_command_operation",
        entity_id=operation_id,
        action="recorded",
        before=None,
        after=category_receipt_audit(row),
        reason="provider_category_command_recorded",
        correlation_id=correlation,
    )
    return result


def execute_category_command(
    tx,
    command: CategoryCommand,
    *,
    now: str,
    mutate: Callable[[SpecAuditScope, object | None, str], tuple[object, bool]],
) -> dict[str, object]:
    """Run one provider-category command through the shared spec-enforcing runner."""
    spec = CATEGORY_COMMAND_SPECS[command.action]
    current_box: dict[str, object | None] = {"value": None}

    def load_current_revision() -> int:
        if command.category_id is None:
            return 0
        current = tx.category(command.category_id)
        if current is None:
            raise ProviderNotFoundError("Provider category was not found.")
        current_box["value"] = current
        return current.revision

    def run_mutate(
        scope: SpecAuditScope, correlation: str, operation_id: str
    ) -> SpecCommandOutcome:
        before = current_box["value"]
        category, effective = mutate(scope, before, correlation)
        count = tx.effective_assignment_counts([category.id]).get(category.id, 0)
        result = {
            "category": {**category.to_dict(), "effectiveProviderCount": count},
            "revision": category.revision,
            "operationId": operation_id,
        }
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
        return ProviderLifecycleConflict(
            "Category revision has changed.",
            code="provider_category_revision_conflict",
            current=None if current is None else current.to_dict(),
        )

    return execute_spec_command(
        spec,
        CATEGORY_RECEIPT_ADAPTER,
        SpecCommandRequest(
            action=command.action,
            expected_revision=command.expected_revision,
            idempotency_key=command.idempotency_key,
            request_payload=command.request(),
            committed_at=now,
        ),
        SpecCommandHooks(
            load_prior=tx.category_operation_by_key,
            load_current_revision=load_current_revision,
            record_change=tx.record_change,
            mutate=run_mutate,
            build_receipt=lambda base: base,
            store_receipt=tx.insert_category_operation,
            on_validation_error=lambda err: ProviderError(str(err)),
            on_idempotency_conflict=lambda _p: ProviderLifecycleConflict(
                "Category key was used for another command.",
                code="provider_category_idempotency_conflict",
            ),
            on_revision_conflict=on_revision_conflict,
            marker_reason="provider_category_command_recorded",
        ),
    )
