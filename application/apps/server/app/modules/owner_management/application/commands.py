"""Concern revision checks and immutable command results."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from json import loads
from uuid import uuid4

from app.modules.owner_management.application.command_specs import (
    CONCERN_COMMAND_SPECS,
    CONCERN_RECEIPT_ADAPTER,
    concern_receipt_marker,
)
from app.modules.owner_management.domain.models import (
    OwnerConcernConflictError,
    OwnerConcernError,
    OwnerConcernNotFoundError,
    uuid,
)
from app.platform.command_history import (
    SpecAuditScope,
    SpecCommandHooks,
    SpecCommandOutcome,
    SpecCommandRequest,
    canonical_json as canonical,
    execute_spec_command,
    fingerprint as _fingerprint,
)


def fingerprint(value):
    return _fingerprint(canonical(value))


@dataclass(frozen=True)
class ConcernCommand:
    action: str
    concern_id: str | None
    expected_revision: int
    idempotency_key: str
    payload: dict

    def __post_init__(self):
        if self.action not in CONCERN_COMMAND_SPECS:
            raise OwnerConcernError("Unsupported concern command.")
        if type(self.expected_revision) is not int or (
            self.expected_revision != 0 if self.action == "create" else self.expected_revision < 1
        ):
            raise OwnerConcernError("Revision must be zero for creation or a positive integer.")
        for value, label in (
            (self.idempotency_key, "Idempotency key"),
            (self.concern_id, "Concern ID"),
        ):
            if value is None and label == "Concern ID" and self.action == "create":
                continue
            if not isinstance(value, str) or uuid(value, label) != value:
                raise OwnerConcernError(f"{label} must be a canonical UUID.")

    def request(self):
        return {
            "action": self.action,
            "concernId": self.concern_id,
            "expectedRevision": self.expected_revision,
            "payload": self.payload,
        }


def snapshot_view(data):
    # Normalize legacy snapshots without rewriting signed receipt or audit bytes.
    if data.get("concernType") == "vacancy" and data.get("observedOccupancyStatus") is None:
        data["observedOccupancyStatus"] = "unknown"
    return data


def start(tx, command, view):
    prior = tx.command_operation_by_key(command.idempotency_key)
    if prior:
        if prior["request_fingerprint"] != fingerprint(command.request()):
            raise OwnerConcernConflictError(
                "Key was used for a different concern command.", "idempotency_conflict"
            )
        return snapshot_view(loads(prior["result_json"]))
    if command.concern_id is not None:
        current = tx.concern(command.concern_id)
        if current is None:
            raise OwnerConcernNotFoundError("Owner concern was not found.")
        if current.revision != command.expected_revision:
            raise OwnerConcernConflictError(
                "Concern revision has changed.",
                "owner_concern_revision_conflict",
                {"current": view(tx, current), "currentRevision": current.revision},
            )
    return None


def receipt_audit(row):
    return concern_receipt_marker(row)


def finish(tx, command, concern, result, *meta, task=None):
    stamp, correlation, *rest = meta
    if rest and task is None:
        task = rest[0]
    operation_id = str(uuid4())
    result = {**result, "revision": concern.revision, "operationId": operation_id}
    if task is not None:
        result["followUpTask"] = task.to_dict()
    row = {
        "id": operation_id,
        "concern_id": concern.id,
        "action": command.action,
        "idempotency_key": command.idempotency_key,
        "request_json": canonical(command.request()),
        "request_fingerprint": fingerprint(command.request()),
        "expected_revision": command.expected_revision,
        "resulting_revision": concern.revision,
        "result_json": canonical(result),
        "correlation_id": correlation,
        "created_at_utc": stamp,
    }
    tx.insert_command_operation(row)
    tx.record_change(
        entity_type="owner_concern_command_operation",
        entity_id=operation_id,
        action="recorded",
        before=None,
        after=receipt_audit(row),
        reason="owner_concern_command_recorded",
        correlation_id=correlation,
    )
    return result


def execute_concern_command(
    tx,
    command: ConcernCommand,
    *,
    view,
    stamp: str,
    mutate: Callable[
        [SpecAuditScope, object | None, str], tuple[object, dict, bool, object | None]
    ],
) -> dict[str, object]:
    """Execute one owner concern command through the shared spec-enforcing runner."""
    spec = CONCERN_COMMAND_SPECS[command.action]
    current_box: dict[str, object | None] = {"value": None}

    def load_current_revision() -> int:
        if command.concern_id is None:
            return 0
        current = tx.concern(command.concern_id)
        if current is None:
            raise OwnerConcernNotFoundError("Owner concern was not found.")
        current_box["value"] = current
        return current.revision

    def run_mutate(
        scope: SpecAuditScope, correlation: str, operation_id: str
    ) -> SpecCommandOutcome:
        before = current_box["value"]
        concern, result_view, effective, task = mutate(scope, before, correlation)
        result = {**result_view, "revision": concern.revision, "operationId": operation_id}
        if task is not None:
            result["followUpTask"] = task.to_dict()
        return SpecCommandOutcome(
            response=result,
            effective=effective,
            aggregate_entity_id=concern.id,
            operation_id=operation_id,
            previous_snapshot=None if before is None else before.to_dict(),
            receipt_extras={"concern_id": concern.id},
        )

    def on_revision_conflict(_current_rev: int) -> Exception:
        current = current_box["value"]
        return OwnerConcernConflictError(
            "Concern revision has changed.",
            "owner_concern_revision_conflict",
            {
                "current": view(tx, current),
                "currentRevision": current.revision,
            },
        )

    result = execute_spec_command(
        spec,
        CONCERN_RECEIPT_ADAPTER,
        SpecCommandRequest(
            action=command.action,
            expected_revision=command.expected_revision,
            idempotency_key=command.idempotency_key,
            request_payload=command.request(),
            committed_at=stamp,
        ),
        SpecCommandHooks(
            load_prior=tx.command_operation_by_key,
            load_current_revision=load_current_revision,
            record_change=tx.record_change,
            mutate=run_mutate,
            build_receipt=lambda base: base,
            store_receipt=tx.insert_command_operation,
            on_validation_error=lambda err: OwnerConcernError(str(err)),
            on_idempotency_conflict=lambda _p: OwnerConcernConflictError(
                "Key was used for a different concern command.", "idempotency_conflict"
            ),
            on_revision_conflict=on_revision_conflict,
            marker_reason="owner_concern_command_recorded",
        ),
    )
    return snapshot_view(result)
