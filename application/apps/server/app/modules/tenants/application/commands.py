"""Tenant-owned revision checks and immutable command receipts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import json
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.modules.parties.application.identity_commands import canonical, fingerprint, identifier
from app.modules.parties.application.ports import ContactReferenceResolution
from app.modules.tenants.application.command_specs import (
    TENANT_COMMAND_SPECS,
    TENANT_RECEIPT_ADAPTER,
    tenant_receipt_marker,
)
from app.modules.tenants.application.errors import TenantConflictError, TenantError
from app.modules.tenants.application.ports import TenantProfileTransaction
from app.modules.tenants.domain.models import TenantProfile
from app.platform.command_history import (
    SpecAuditScope,
    SpecCommandHooks,
    SpecCommandOutcome,
    SpecCommandRequest,
    execute_spec_command,
)


@dataclass(frozen=True)
class TenantCommand:
    action: str
    party_id: str | None
    expected_revision: int
    idempotency_key: str
    payload: dict

    def __post_init__(self):
        initial = self.action in {
            name for name, spec in TENANT_COMMAND_SPECS.items() if spec.is_create
        }
        if self.action not in TENANT_COMMAND_SPECS:
            raise TenantError("Unsupported Tenant command.")
        if type(self.expected_revision) is not int or (
            self.expected_revision != 0 if initial else self.expected_revision < 1
        ):
            raise TenantError("expectedRevision must be zero for creation or a positive integer.")
        try:
            identifier(self.idempotency_key)
            if self.action == "create":
                if self.party_id is not None:
                    raise ValueError("Creation cannot select an existing Party.")
            else:
                identifier(self.party_id)
        except (ValueError, TypeError) as error:
            raise TenantError("Command identities must be canonical UUIDs.") from error

    def request(self):
        return {
            "action": self.action,
            "partyId": self.party_id,
            "expectedRevision": self.expected_revision,
            "payload": self.payload,
        }


def start(tx: TenantProfileTransaction, command: TenantCommand):
    previous = tx.tenant_operation_by_key(command.idempotency_key)
    if previous is not None:
        if previous["request_fingerprint"] != fingerprint(command.request()):
            raise TenantConflictError(
                "Idempotency key was used for another command.", code="tenant_idempotency_conflict"
            )
        return json.loads(previous["result_json"])
    if command.party_id is not None:
        profile = tx.profile(command.party_id)
        revision = profile.revision if profile else 0
        if revision != command.expected_revision:
            raise TenantConflictError(
                "Tenant revision has changed.",
                code="tenant_revision_conflict",
                current=profile.to_dict() if profile else None,
            )
    return None


def receipt_audit(operation):
    return tenant_receipt_marker(operation)


def finish(
    tx: TenantProfileTransaction,
    command: TenantCommand,
    profile: TenantProfile,
    result: dict,
    now: str,
    correlation: str,
):
    operation_id = str(uuid4())
    result = {**result, "revision": profile.revision, "operationId": operation_id}
    operation = {
        "id": operation_id,
        "party_id": profile.party_id,
        "action": command.action,
        "idempotency_key": command.idempotency_key,
        "request_json": canonical(command.request()),
        "request_fingerprint": fingerprint(command.request()),
        "expected_revision": command.expected_revision,
        "resulting_revision": profile.revision,
        "result_json": canonical(result),
        "correlation_id": correlation,
        "created_at": now,
    }
    tx.insert_tenant_operation(operation)
    tx.record_change(
        entity_type="tenant_command_operation",
        entity_id=operation_id,
        action="recorded",
        before=None,
        after=receipt_audit(operation),
        reason="tenant_command_recorded",
        correlation_id=correlation,
    )
    return result


def execute_tenant_command(
    tx: TenantProfileTransaction,
    command: TenantCommand,
    *,
    now: str,
    correlation_id: str | None = None,
    mutate: Callable[[SpecAuditScope, TenantProfile | None, str], tuple[TenantProfile, dict, bool]],
) -> dict[str, object]:
    """Execute one tenant profile command through the shared spec-enforcing runner."""
    spec = TENANT_COMMAND_SPECS[command.action]
    current_box: dict[str, TenantProfile | None] = {"value": None}

    def load_current_revision() -> int:
        if command.party_id is None:
            return 0
        profile = tx.profile(command.party_id)
        current_box["value"] = profile
        return profile.revision if profile is not None else 0

    def run_mutate(
        scope: SpecAuditScope, correlation: str, operation_id: str
    ) -> SpecCommandOutcome:
        before = current_box["value"]
        profile, view, effective = mutate(scope, before, correlation)
        result = {**view, "revision": profile.revision, "operationId": operation_id}
        return SpecCommandOutcome(
            response=result,
            effective=effective,
            aggregate_entity_id=profile.party_id,
            operation_id=operation_id,
            previous_snapshot=None if before is None else before.to_dict(),
            receipt_extras={"party_id": profile.party_id},
        )

    def on_revision_conflict(_current_rev: int) -> Exception:
        profile = current_box["value"]
        return TenantConflictError(
            "Tenant revision has changed.",
            code="tenant_revision_conflict",
            current=profile.to_dict() if profile is not None else None,
        )

    return execute_spec_command(
        spec,
        TENANT_RECEIPT_ADAPTER,
        SpecCommandRequest(
            action=command.action,
            expected_revision=command.expected_revision,
            idempotency_key=command.idempotency_key,
            request_payload=command.request(),
            committed_at=now,
            correlation_id=correlation_id,
        ),
        SpecCommandHooks(
            load_prior=tx.tenant_operation_by_key,
            load_current_revision=load_current_revision,
            record_change=tx.record_change,
            mutate=run_mutate,
            build_receipt=lambda base: base,
            store_receipt=tx.insert_tenant_operation,
            on_validation_error=lambda err: TenantError(str(err)),
            on_idempotency_conflict=lambda _p: TenantConflictError(
                "Idempotency key was used for another command.",
                code="tenant_idempotency_conflict",
            ),
            on_revision_conflict=on_revision_conflict,
            marker_reason="tenant_command_recorded",
        ),
    )


def resolve_contact(
    tx: TenantProfileTransaction, resolution: ContactReferenceResolution, now: str, correlation: str
):
    """Resolve a Tenant preference in the contact owner's existing transaction."""
    command = TenantCommand(
        "resolve_contact",
        resolution.role_record_id,
        resolution.expected_tenant_revision,
        str(uuid5(NAMESPACE_URL, f"tenant-contact:{correlation}:{resolution.role_record_id}")),
        {"preferred_contact_method_id": resolution.replacement_contact_method_id},
    )

    def mutate(scope: SpecAuditScope, profile: TenantProfile | None, _corr: str):
        assert profile is not None
        updated = replace(
            profile,
            preferred_contact_method_id=resolution.replacement_contact_method_id,
            updated_at=now,
            revision=profile.revision + 1,
        )
        tx.replace_profile(updated)
        scope.emit_chain_snapshot(
            profile.party_id,
            before=profile.to_dict(),
            after=updated.to_dict(),
            reason="preferred_contact_updated",
        )
        return updated, updated.to_dict(), True

    return execute_tenant_command(
        tx,
        command,
        now=now,
        correlation_id=correlation,
        mutate=mutate,
    )
