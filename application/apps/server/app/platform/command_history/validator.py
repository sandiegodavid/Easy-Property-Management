"""Generic spec-driven command receipt and audit chain validator."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import inspect
from json import loads
from typing import Protocol

from sqlalchemy import bindparam, text

from app.platform.command_history.envelope import (
    CommandIdentityError,
    canonical_json,
    canonical_utc,
    canonical_uuid,
    fingerprint,
    validate_command_concurrency,
)
from app.platform.command_history.spec import (
    AggregateKey,
    CommandSpec,
    EventRule,
    ProofContext,
    ReceiptAdapter,
    VariantContext,
)


class ReceiptStorage(Protocol):
    """Protocol for loading deterministically ordered command receipts."""

    def load_ordered_receipts(self, connection) -> Iterable[Mapping[str, object]]: ...


@dataclass(frozen=True)
class ListReceiptStorage:
    """In-memory ReceiptStorage adapter for unit tests or pre-ordered sequences."""

    receipts: Iterable[Mapping[str, object]]

    def load_ordered_receipts(self, _connection) -> Iterable[Mapping[str, object]]:
        return self.receipts


@dataclass(frozen=True)
class ChainValidatorConfig:
    """Configuration binding a module's command specs and receipt adapter to validation."""

    specs: Mapping[str, CommandSpec]
    adapter: ReceiptAdapter
    legacy_entity_types: frozenset[str] = frozenset()
    snapshot_normalizer: Callable[[dict[str, object]], dict[str, object]] | None = None
    request_validator: (
        Callable[[Mapping[str, object], Mapping[str, object], Mapping[str, object]], None] | None
    ) = None
    owned_event_predicate: Callable[[Mapping[str, object]], bool] | None = None
    check_current_states: bool = True

    def resolved_adapter(self) -> ReceiptAdapter:
        return self.adapter

    def declared_entity_types(self) -> tuple[str, ...]:
        adapter = self.resolved_adapter()
        entity_types: set[str] = {adapter.operation_entity_type, *self.legacy_entity_types}
        for spec in self.specs.values():
            for rule in spec.all_event_rules():
                entity_types.add(rule.entity_type)
        return tuple(sorted(entity_types))

    def owned_entity_types(self) -> frozenset[str]:
        adapter = self.resolved_adapter()
        owned: set[str] = {adapter.operation_entity_type}
        for spec in self.specs.values():
            for rule in spec.all_event_rules():
                if rule.owned:
                    owned.add(rule.entity_type)
        return frozenset(owned)

    def is_owned_event(self, event: Mapping[str, object]) -> bool:
        if self.owned_event_predicate is not None:
            return bool(self.owned_event_predicate(event))
        return str(event["entity_type"]) in self.owned_entity_types()


def _load_spec_audit_events(
    connection,
    entity_types: tuple[str, ...],
) -> list[dict[str, object]]:
    if not entity_types:
        return []
    stmt = text(
        "SELECT rowid AS _audit_position, * FROM audit_events "
        "WHERE entity_type IN :entity_types ORDER BY rowid"
    ).bindparams(bindparam("entity_types", expanding=True))
    return [
        dict(row)
        for row in connection.execute(stmt, {"entity_types": list(entity_types)}).mappings()
    ]


def _normalize_snapshot(
    snapshot: dict[str, object],
    normalizer: Callable[[dict[str, object]], dict[str, object]] | None,
) -> dict[str, object]:
    return snapshot if normalizer is None else normalizer(dict(snapshot))


def _check_rule_counts(
    rule: EventRule,
    matched: list[dict[str, object]],
    row: Mapping[str, object],
    allowed_actor_kinds: frozenset[str] | None,
) -> None:
    count = len(matched)
    if count < rule.min_count:
        raise CommandIdentityError(
            f"Command {row['action']!r} expected at least {rule.min_count} "
            f"({rule.entity_type}, {rule.action}) audit event(s), found {count}."
        )
    if rule.max_count is not None and count > rule.max_count:
        raise CommandIdentityError(
            f"Command {row['action']!r} expected at most {rule.max_count} "
            f"({rule.entity_type}, {rule.action}) audit event(s), found {count}."
        )
    for ev in matched:
        if allowed_actor_kinds is not None and ev.get("actor_kind") not in allowed_actor_kinds:
            raise CommandIdentityError(
                f"Command {row['action']!r} audit event has invalid actor_kind."
            )
        if rule.predicate is not None and not rule.predicate(row, ev):
            raise CommandIdentityError(
                f"Command {row['action']!r} audit event failed rule predicate."
            )


def _snapshot_revision(snapshot: Mapping[str, object], adapter: ReceiptAdapter) -> int:
    if adapter.snapshot_revision_fn is not None:
        return int(adapter.snapshot_revision_fn(snapshot))
    assert adapter.revision_field is not None
    return int(snapshot[adapter.revision_field])


def _extract_effective_and_revisions(
    row: Mapping[str, object],
    adapter: ReceiptAdapter,
    spec: CommandSpec,
    previous: dict[str, object] | None,
    request: Mapping[str, object],
) -> int:
    if not adapter.revisioned:
        return 1

    assert adapter.expected_revision_field is not None
    assert adapter.result_revision_field is not None
    assert adapter.revision_field is not None

    exp_rev = row[adapter.expected_revision_field]
    res_rev = row[adapter.result_revision_field]
    if type(exp_rev) is not int or type(res_rev) is not int or exp_rev < 0 or res_rev < 0:
        raise CommandIdentityError("Command revision values must be non-negative integers.")

    if "expectedRevision" in request and (
        type(request["expectedRevision"]) is not int or request["expectedRevision"] != exp_rev
    ):
        raise CommandIdentityError("Command request expectedRevision differs from receipt.")

    if adapter.effective_field is not None:
        raw_effective = row[adapter.effective_field]
        if type(raw_effective) is not int or raw_effective not in (0, 1):
            raise CommandIdentityError("Command effective flag must be 0 or 1.")
        effective = raw_effective
    else:
        effective = res_rev - exp_rev
        if effective not in (0, 1):
            raise CommandIdentityError("Command revision delta must be 0 or 1.")

    expected_prev_rev = 0 if previous is None else _snapshot_revision(previous, adapter)
    if (
        exp_rev != expected_prev_rev
        or res_rev != exp_rev + effective
        or (not adapter.allow_any_initial and (previous is None) != spec.is_create)
    ):
        raise CommandIdentityError("Command revision or create/update chain is invalid.")

    return effective


def _invoke_proof(spec: CommandSpec, ctx: ProofContext) -> None:
    if spec.proof is None:
        return
    params = len(inspect.signature(spec.proof).parameters)
    if params == 1:
        spec.proof(ctx)
    else:
        spec.proof(ctx.row, ctx.request, ctx.response, ctx.before, ctx.raw_after)


class _ChainValidatorRun:
    """Per-validation-run state for replaying receipts against loaded audit events."""

    def __init__(
        self,
        connection,
        config: ChainValidatorConfig,
        initial_states: Mapping[AggregateKey, Mapping[str, object]] | None,
        extra: dict[str, object] | None,
    ) -> None:
        self.config = config
        self.adapter = config.resolved_adapter()
        self.loaded_events = _load_spec_audit_events(connection, config.declared_entity_types())
        self.marker_events: dict[str, list[dict[str, object]]] = {}
        self.business_by_corr: dict[str, list[dict[str, object]]] = {}
        for ev in self.loaded_events:
            if ev["entity_type"] == self.adapter.operation_entity_type:
                self.marker_events.setdefault(str(ev["entity_id"]), []).append(ev)
            else:
                self.business_by_corr.setdefault(str(ev["correlation_id"]), []).append(ev)
        self.consumed_ids: set[str] = set()
        self.histories: dict[AggregateKey, dict[str, object]] = (
            {key: dict(val) for key, val in initial_states.items()} if initial_states else {}
        )
        self.extra: dict[str, object] = {} if extra is None else extra
        self.seen_ids: set[str] = set()
        self.seen_keys: set[str] = set()
        self.seen_correlations: set[str] = set()

    def _validate_envelope(
        self,
        row: Mapping[str, object],
        previous: dict[str, object] | None,
    ) -> tuple[CommandSpec, dict[str, object], dict[str, object], AggregateKey, str, int]:
        adapter = self.adapter
        receipt_id = canonical_uuid(row["id"])
        correlation_id = canonical_uuid(row["correlation_id"])
        idem_key = adapter.idempotency_key_validator(row["idempotency_key"])
        canonical_utc(
            row[adapter.created_at_field],
            strict_isoformat=adapter.timestamp_canonical_strict,
        )
        if (
            receipt_id in self.seen_ids
            or idem_key in self.seen_keys
            or correlation_id in self.seen_correlations
        ):
            raise CommandIdentityError("Duplicate command receipt identity.")
        self.seen_ids.add(receipt_id)
        self.seen_keys.add(idem_key)
        self.seen_correlations.add(correlation_id)

        agg_key = adapter.aggregate_key(row)
        agg_entity_id = canonical_uuid(adapter.aggregate_entity_id(row))
        action_key = adapter.action_key(row)
        spec = self.config.specs.get(action_key)
        if spec is None:
            raise CommandIdentityError(f"Unknown command action {action_key!r}.")

        request, response = self._parse_and_check_payloads(row, idem_key)
        if self.config.request_validator is not None:
            self.config.request_validator(row, request, response)

        effective = _extract_effective_and_revisions(row, adapter, spec, previous, request)
        if previous is not None and spec.successor_predicate is not None:
            if not spec.successor_predicate(previous, row, request):
                raise CommandIdentityError("Command successor lifecycle check failed.")
        return spec, request, response, agg_key, agg_entity_id, effective

    def _parse_and_check_payloads(
        self,
        row: Mapping[str, object],
        idem_key: str,
    ) -> tuple[dict[str, object], dict[str, object]]:
        adapter = self.adapter
        raw_request = row[adapter.request_json_field]
        raw_response = row[adapter.response_json_field]
        request = loads(str(raw_request))
        response = loads(str(raw_response))
        if not isinstance(request, dict) or not isinstance(response, dict):
            raise CommandIdentityError("Command request and response must be JSON objects.")
        if adapter.revisioned and "expectedRevision" in request:
            validate_command_concurrency(
                request["expectedRevision"],
                idem_key,
                key_validator=adapter.idempotency_key_validator,
            )
        expected_req = canonical_json(request, ensure_ascii=adapter.ensure_ascii)
        expected_res = canonical_json(response, ensure_ascii=adapter.ensure_ascii)
        expected_fp = adapter.request_fingerprint_fn(row, str(raw_request), request)
        if (
            expected_req != raw_request
            or expected_res != raw_response
            or expected_fp != row[adapter.request_fingerprint_field]
        ):
            raise CommandIdentityError("Command request or response was rewritten.")
        if (
            adapter.response_fingerprint_field is not None
            and fingerprint(str(raw_response)) != row[adapter.response_fingerprint_field]
        ):
            raise CommandIdentityError("Command response fingerprint differs.")
        return request, response

    def _validate_marker(self, row: Mapping[str, object]) -> dict[str, object]:
        adapter = self.adapter
        op_events = self.marker_events.pop(str(row["id"]), [])
        if len(op_events) != 1:
            raise CommandIdentityError("Command operation marker audit cardinality differs.")
        op_event = op_events[0]
        if (
            op_event["action"] != adapter.operation_audit_action
            or op_event["correlation_id"] != row["correlation_id"]
            or op_event["before_snapshot"] is not None
            or loads(str(op_event["after_snapshot"])) != dict(adapter.marker_snapshot_fn(row))
        ):
            raise CommandIdentityError("Command operation marker audit differs from receipt.")
        if (
            adapter.allowed_actor_kinds is not None
            and op_event.get("actor_kind") not in adapter.allowed_actor_kinds
        ):
            raise CommandIdentityError("Command operation marker actor_kind is invalid.")
        self.consumed_ids.add(str(op_event["id"]))
        return op_event

    def _consume_rule(
        self,
        rule: EventRule,
        corr_events: list[dict[str, object]],
        agg_entity_id: str,
    ) -> list[dict[str, object]]:
        matched: list[dict[str, object]] = []
        for ev in corr_events:
            ev_id = str(ev["id"])
            if ev_id in self.consumed_ids:
                continue
            if ev["entity_type"] != rule.entity_type or ev["action"] != rule.action:
                continue
            if rule.match_scope == "aggregate" and ev["entity_id"] != agg_entity_id:
                continue
            matched.append(ev)
            self.consumed_ids.add(ev_id)
        return matched

    def _check_leftover_correlation(
        self,
        spec: CommandSpec,
        corr_events: list[dict[str, object]],
        row: Mapping[str, object],
    ) -> None:
        for ev in corr_events:
            if str(ev["id"]) in self.consumed_ids:
                continue
            if self.config.is_owned_event(ev) or spec.strict_foreign_correlation:
                raise CommandIdentityError(
                    f"Command {row['action']!r} has unexpected correlated audit "
                    f"({ev['entity_type']}, {ev['action']})."
                )

    def _validate_noop(
        self,
        spec: CommandSpec,
        ctx: VariantContext,
        agg_entity_id: str,
        corr_events: list[dict[str, object]],
    ) -> tuple[
        dict[str, object] | None,
        dict[str, object] | None,
        dict[str, object] | None,
        list[dict[str, object]],
    ]:
        if spec.noop_policy == "never":
            raise CommandIdentityError(
                f"Ineffective receipt is not permitted for {ctx.row['action']!r}."
            )
        if spec.noop_policy == "derived" or spec.normalized_noop_events == "none":
            self._check_leftover_correlation(spec, corr_events, ctx.row)
            return None, dict(ctx.previous) if ctx.previous is not None else None, None, []

        chain_rule = spec.chain_snapshot_rule(ctx)
        if chain_rule is None:
            raise CommandIdentityError(
                f"Command {ctx.row['action']!r} requires a chain_snapshot rule for no-op."
            )
        matched = self._consume_rule(chain_rule, corr_events, agg_entity_id)
        _check_rule_counts(chain_rule, matched, ctx.row, self.adapter.allowed_actor_kinds)
        self._check_leftover_correlation(spec, corr_events, ctx.row)

        ev = matched[0]
        before = None if ev["before_snapshot"] is None else loads(str(ev["before_snapshot"]))
        raw_after = loads(str(ev["after_snapshot"]))
        after = _normalize_snapshot(raw_after, self.config.snapshot_normalizer)
        if before != ctx.previous:
            raise CommandIdentityError("Ineffective command altered state or broke snapshot chain.")
        if before is None:
            if not self.adapter.allow_any_initial or (
                self.adapter.revisioned and _snapshot_revision(after, self.adapter) != 0
            ):
                raise CommandIdentityError(
                    "Ineffective command altered state or broke snapshot chain."
                )
        elif canonical_json(after) != canonical_json(before):
            raise CommandIdentityError("Ineffective command altered state or broke snapshot chain.")
        return before, after, raw_after, matched

    def _validate_effective(
        self,
        spec: CommandSpec,
        ctx: VariantContext,
        agg_entity_id: str,
        corr_events: list[dict[str, object]],
    ) -> tuple[
        dict[str, object] | None,
        dict[str, object] | None,
        dict[str, object] | None,
        list[dict[str, object]],
    ]:
        latest_before: dict[str, object] | None = None
        latest_after: dict[str, object] | None = None
        latest_raw_after: dict[str, object] | None = None
        all_matched: list[dict[str, object]] = []

        for rule in spec.resolve_event_rules(ctx):
            matched = self._consume_rule(rule, corr_events, agg_entity_id)
            _check_rule_counts(rule, matched, ctx.row, self.adapter.allowed_actor_kinds)
            all_matched.extend(matched)
            if rule.is_chain_snapshot and matched:
                expected_before = ctx.previous
                for ev in matched:
                    before = (
                        None if ev["before_snapshot"] is None else loads(str(ev["before_snapshot"]))
                    )
                    raw_after = loads(str(ev["after_snapshot"]))
                    after = _normalize_snapshot(raw_after, self.config.snapshot_normalizer)
                    if before != expected_before:
                        raise CommandIdentityError(
                            "Chain snapshot audit before_snapshot breaks aggregate snapshot chain."
                        )
                    latest_before, latest_after, latest_raw_after = before, after, raw_after
                    expected_before = after

        if spec.noop_policy == "derived" and not all_matched:
            raise CommandIdentityError(
                f"Effective derived command {ctx.row['action']!r} emitted no business audits."
            )

        self._check_leftover_correlation(spec, corr_events, ctx.row)
        all_matched.sort(key=lambda item: int(item["_audit_position"]))
        return latest_before, latest_after, latest_raw_after, all_matched

    def process_receipt(self, row: Mapping[str, object]) -> None:
        agg_key = self.adapter.aggregate_key(row)
        previous = self.histories.get(agg_key)
        spec, request, response, agg_key, agg_entity_id, effective = self._validate_envelope(
            row, previous
        )
        op_event = self._validate_marker(row)
        corr_events = self.business_by_corr.get(str(row["correlation_id"]), [])
        vctx = VariantContext(
            row=row,
            request=request,
            response=response,
            previous=previous,
            extra=self.extra,
        )
        if effective == 0:
            before, after, raw_after, matched = self._validate_noop(
                spec, vctx, agg_entity_id, corr_events
            )
        else:
            before, after, raw_after, matched = self._validate_effective(
                spec, vctx, agg_entity_id, corr_events
            )
        _invoke_proof(
            spec,
            ProofContext(
                row=row,
                request=request,
                response=response,
                effective=bool(effective),
                previous=previous,
                before=before,
                after=after,
                raw_after=raw_after,
                correlated_events=tuple(matched),
                operation_event=op_event,
                extra=self.extra,
            ),
        )
        if after is not None:
            self.histories[agg_key] = after

    def finalize(
        self,
        current_states: Mapping[AggregateKey, Mapping[str, object]] | None,
    ) -> None:
        if (
            self.config.check_current_states
            and self.adapter.revisioned
            and current_states is not None
        ):
            if set(self.histories) != set(current_states) or any(
                canonical_json(self.histories[key]) != canonical_json(current_states[key])
                for key in current_states
            ):
                raise CommandIdentityError("Current state differs from immutable command history.")
        if self.marker_events:
            raise CommandIdentityError("Orphan command operation marker audit detected.")
        for ev in self.loaded_events:
            if str(ev["id"]) not in self.consumed_ids and self.config.is_owned_event(ev):
                raise CommandIdentityError(
                    f"Orphan audit event detected for ({ev['entity_type']}, {ev['action']})."
                )


@dataclass(frozen=True)
class ValidationInputs:
    """Per-run state inputs for chain validation (current rows, seeded origins, scratch dict)."""

    current_states: Mapping[AggregateKey, Mapping[str, object]] | None = None
    initial_states: Mapping[AggregateKey, Mapping[str, object]] | None = None
    extra: dict[str, object] | None = None


def validate_command_chain(
    connection,
    *,
    config: ChainValidatorConfig,
    storage: ReceiptStorage,
    inputs: ValidationInputs | None = None,
) -> None:
    """Validate retained command receipts and correlated audit events against specs."""
    state = inputs or ValidationInputs()
    run = _ChainValidatorRun(connection, config, state.initial_states, state.extra)
    for row in storage.load_ordered_receipts(connection):
        run.process_receipt(row)
    run.finalize(state.current_states)
