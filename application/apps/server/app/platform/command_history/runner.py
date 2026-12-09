"""Shared write-time spec enforcement and command execution runner."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from json import loads
from uuid import uuid4

from app.platform.command_history.envelope import (
    CommandIdentityError,
    canonical_json,
    fingerprint,
    validate_command_concurrency,
)
from app.platform.command_history.spec import (
    CommandSpec,
    EventRule,
    ReceiptAdapter,
    VariantContext,
)


class CommandSpecViolationError(RuntimeError):
    """Raised before commit when a writer's emitted audits violate its CommandSpec."""


@dataclass(frozen=True)
class EmittedAudit:
    """In-memory record of an audit event emitted during a command transaction."""

    entity_type: str
    entity_id: str
    action: str
    before: object | None = None
    after: object | None = None


class SpecAuditScope:
    """Tracks and enforces a command's audit footprint inside a write transaction."""

    def __init__(
        self,
        *,
        spec: CommandSpec,
        correlation_id: str,
        record_change: Callable[..., object],
    ) -> None:
        self.spec = spec
        self.correlation_id = correlation_id
        self._record_change = record_change
        self._emitted: list[EmittedAudit] = []
        self._allowed_pairs = {(rule.entity_type, rule.action) for rule in spec.all_event_rules()}

    @property
    def emitted(self) -> tuple[EmittedAudit, ...]:
        return tuple(self._emitted)

    @property
    def has_business_events(self) -> bool:
        return bool(self._emitted)

    def emit_chain_snapshot(
        self,
        entity_id: str,
        *,
        before: object | None,
        after: object | None,
        reason: str | None = None,
    ) -> EventRule:
        rule = self.spec.chain_snapshot_rule()
        if rule is None:
            raise CommandSpecViolationError(
                f"CommandSpec {self.spec.action!r} has no chain_snapshot rule."
            )
        self.emit(
            EmittedAudit(
                entity_type=rule.entity_type,
                entity_id=entity_id,
                action=rule.action,
                before=before,
                after=after,
            ),
            reason=reason,
        )
        return rule

    def emit(self, audit: EmittedAudit, *, reason: str | None = None) -> None:
        if (audit.entity_type, audit.action) not in self._allowed_pairs:
            raise CommandSpecViolationError(
                f"Command {self.spec.action!r} emitted undeclared audit "
                f"({audit.entity_type!r}, {audit.action!r})."
            )
        self._record_change(
            entity_type=audit.entity_type,
            entity_id=audit.entity_id,
            action=audit.action,
            before=audit.before,
            after=audit.after,
            reason=reason,
            correlation_id=self.correlation_id,
        )
        self._emitted.append(audit)

    def observe(self, audit: EmittedAudit) -> None:
        """Record an audit emitted by a delegated cross-module port sharing correlation_id."""
        self._emitted.append(audit)

    def _verify_noop(self, aggregate_entity_id: str, ctx: VariantContext) -> None:
        if self.spec.noop_policy == "never":
            raise CommandSpecViolationError(
                f"Command {self.spec.action!r} cannot commit an ineffective receipt."
            )
        if self.spec.noop_policy == "derived" or self.spec.normalized_noop_events == "none":
            if self._emitted:
                raise CommandSpecViolationError(
                    f"Ineffective {self.spec.action!r} emitted unexpected audit event(s)."
                )
            return
        chain_rule = self.spec.chain_snapshot_rule(ctx)
        if chain_rule is None:
            raise CommandSpecViolationError(
                f"Command {self.spec.action!r} requires a chain_snapshot rule for no-op."
            )
        if (
            len(self._emitted) != 1
            or self._emitted[0].entity_type != chain_rule.entity_type
            or self._emitted[0].action != chain_rule.action
            or self._emitted[0].entity_id != aggregate_entity_id
        ):
            raise CommandSpecViolationError(
                f"Ineffective {self.spec.action!r} did not emit its sole chain_snapshot audit."
            )

    def _match_rule_indices(
        self,
        rule: EventRule,
        remaining: list[int],
        aggregate_entity_id: str,
    ) -> list[int]:
        matched: list[int] = []
        for idx in remaining:
            ev = self._emitted[idx]
            if ev.entity_type != rule.entity_type or ev.action != rule.action:
                continue
            if rule.match_scope == "aggregate" and ev.entity_id != aggregate_entity_id:
                continue
            matched.append(idx)
        count = len(matched)
        if count < rule.min_count:
            raise CommandSpecViolationError(
                f"Command {self.spec.action!r} expected at least {rule.min_count} "
                f"({rule.entity_type}, {rule.action}) audit event(s), emitted {count}."
            )
        if rule.max_count is not None and count > rule.max_count:
            raise CommandSpecViolationError(
                f"Command {self.spec.action!r} expected at most {rule.max_count} "
                f"({rule.entity_type}, {rule.action}) audit event(s), emitted {count}."
            )
        return matched

    def verify_before_commit(
        self,
        *,
        effective: bool,
        aggregate_entity_id: str,
        ctx: VariantContext,
    ) -> None:
        """Verify all emitted events satisfy the resolved CommandSpec before receipt commit."""
        if not effective:
            self._verify_noop(aggregate_entity_id, ctx)
            return

        remaining = list(range(len(self._emitted)))
        for rule in self.spec.resolve_event_rules(ctx):
            matched_set = set(self._match_rule_indices(rule, remaining, aggregate_entity_id))
            remaining = [idx for idx in remaining if idx not in matched_set]

        if remaining:
            leftover = [
                (self._emitted[idx].entity_type, self._emitted[idx].action) for idx in remaining
            ]
            raise CommandSpecViolationError(
                f"Command {self.spec.action!r} emitted unexpected audit event(s): {leftover!r}."
            )


@dataclass(frozen=True)
class SpecCommandRequest:
    """Inputs identifying one spec-governed command invocation."""

    action: str
    expected_revision: int | None
    idempotency_key: str
    request_payload: Mapping[str, object]
    committed_at: str
    correlation_id: str | None = None


@dataclass(frozen=True)
class SpecCommandOutcome:
    """Result returned by a module mutation inside execute_spec_command."""

    response: dict[str, object]
    effective: bool
    aggregate_entity_id: str
    receipt_extras: Mapping[str, object] | None = None
    operation_id: str | None = None
    previous_snapshot: Mapping[str, object] | None = None
    variant_extra: dict[str, object] | None = None


@dataclass(frozen=True)
class SpecCommandHooks:
    """Module-owned persistence and error-translation callbacks for execute_spec_command."""

    load_prior: Callable[[str], Mapping[str, object] | None]
    record_change: Callable[..., object]
    mutate: Callable[[SpecAuditScope, str, str], SpecCommandOutcome]
    build_receipt: Callable[[dict[str, object]], dict[str, object]]
    store_receipt: Callable[[Mapping[str, object]], None]
    on_idempotency_conflict: Callable[[Mapping[str, object]], Exception]
    load_current_revision: Callable[[], int] | None = None
    on_validation_error: Callable[[CommandIdentityError], Exception] | None = None
    on_revision_conflict: Callable[[int], Exception] | None = None
    marker_reason: str = "command_recorded"


def _validate_request_concurrency(
    spec: CommandSpec,
    adapter: ReceiptAdapter,
    command: SpecCommandRequest,
    hooks: SpecCommandHooks,
) -> None:
    try:
        if adapter.revisioned:
            if command.expected_revision is None:
                raise CommandIdentityError("Expected revision is required.")
            validate_command_concurrency(
                command.expected_revision,
                command.idempotency_key,
                key_validator=adapter.idempotency_key_validator,
            )
            if spec.is_create and command.expected_revision != 0:
                raise CommandIdentityError("Creation requires expected revision zero.")
        else:
            adapter.idempotency_key_validator(command.idempotency_key)
    except CommandIdentityError as error:
        if hooks.on_validation_error is not None:
            raise hooks.on_validation_error(error) from error
        raise


def _assemble_receipt(
    adapter: ReceiptAdapter,
    command: SpecCommandRequest,
    outcome: SpecCommandOutcome,
    envelope: Mapping[str, object],
) -> dict[str, object]:
    base_receipt: dict[str, object] = {
        "id": envelope["operation_id"],
        "idempotency_key": command.idempotency_key,
        "action": command.action,
        adapter.request_json_field: envelope["request_json"],
        adapter.request_fingerprint_field: envelope["request_hash"],
        adapter.response_json_field: envelope["response_json"],
        "correlation_id": envelope["correlation_id"],
        adapter.created_at_field: command.committed_at,
    }
    if adapter.response_fingerprint_field is not None:
        base_receipt[adapter.response_fingerprint_field] = fingerprint(
            str(envelope["response_json"])
        )
    if adapter.revisioned and command.expected_revision is not None:
        effective_int = int(bool(envelope["effective"]))
        if adapter.expected_revision_field is not None:
            base_receipt[adapter.expected_revision_field] = command.expected_revision
        if adapter.result_revision_field is not None:
            base_receipt[adapter.result_revision_field] = command.expected_revision + effective_int
        if adapter.effective_field is not None:
            base_receipt[adapter.effective_field] = effective_int
    if outcome.receipt_extras:
        base_receipt.update(outcome.receipt_extras)
    return base_receipt


def execute_spec_command(
    spec: CommandSpec,
    adapter: ReceiptAdapter,
    command: SpecCommandRequest,
    hooks: SpecCommandHooks,
) -> dict[str, object]:
    """Execute one spec-governed command inside the caller's already-open write transaction."""
    _validate_request_concurrency(spec, adapter, command, hooks)

    request_json = canonical_json(command.request_payload, ensure_ascii=adapter.ensure_ascii)
    request_hash = adapter.request_fingerprint_fn(
        {"action": command.action}, request_json, command.request_payload
    )

    prior = hooks.load_prior(command.idempotency_key)
    if prior is not None:
        if prior[adapter.request_fingerprint_field] != request_hash:
            raise hooks.on_idempotency_conflict(prior)
        return loads(str(prior[adapter.response_json_field]))

    if adapter.revisioned and hooks.load_current_revision is not None:
        current_rev = hooks.load_current_revision()
        if current_rev != command.expected_revision:
            if hooks.on_revision_conflict is not None:
                raise hooks.on_revision_conflict(current_rev)
            raise CommandIdentityError("Aggregate revision is stale.")

    corr_id = command.correlation_id or str(uuid4())
    op_id = str(uuid4())
    scope = SpecAuditScope(spec=spec, correlation_id=corr_id, record_change=hooks.record_change)
    outcome = hooks.mutate(scope, corr_id, op_id)

    final_op_id = outcome.operation_id or op_id
    effective = (
        scope.has_business_events if spec.noop_policy == "derived" else bool(outcome.effective)
    )
    response_dict = dict(outcome.response)
    response_json = canonical_json(response_dict, ensure_ascii=adapter.ensure_ascii)

    base_receipt = _assemble_receipt(
        adapter,
        command,
        outcome,
        {
            "operation_id": final_op_id,
            "correlation_id": corr_id,
            "request_json": request_json,
            "request_hash": request_hash,
            "response_json": response_json,
            "effective": effective,
        },
    )
    receipt_row = hooks.build_receipt(base_receipt)
    ctx = VariantContext(
        row=receipt_row,
        request=command.request_payload,
        response=response_dict,
        previous=outcome.previous_snapshot,
        extra=outcome.variant_extra or {},
    )
    scope.verify_before_commit(
        effective=effective,
        aggregate_entity_id=outcome.aggregate_entity_id,
        ctx=ctx,
    )

    hooks.store_receipt(receipt_row)
    hooks.record_change(
        entity_type=adapter.operation_entity_type,
        entity_id=final_op_id,
        action=adapter.operation_audit_action,
        before=None,
        after=dict(adapter.marker_snapshot_fn(receipt_row)),
        reason=hooks.marker_reason,
        correlation_id=corr_id,
    )
    return response_dict
