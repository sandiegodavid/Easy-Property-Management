"""Generic spec-driven command receipt and audit chain validator."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from json import loads
from typing import Protocol

from sqlalchemy import bindparam, text

from app.platform.command_history.envelope import (
    CommandIdentityError,
    canonical_json,
    canonical_uuid,
    fingerprint,
    validate_command_concurrency,
)
from app.platform.command_history.spec import CommandSpec, EventRule


class ReceiptStorage(Protocol):
    """Minimal protocol for loading ordered command receipts for chain validation."""

    def load_ordered_receipts(self, connection) -> Iterable[Mapping[str, object]]: ...


@dataclass(frozen=True)
class ChainValidatorConfig:
    """Configuration binding a module's command specs to the generic chain validator."""

    specs: Mapping[str, CommandSpec]
    operation_entity_type: str
    aggregate_id_field: str
    revision_field: str
    operation_audit_action: str = "recorded"
    legacy_entity_types: frozenset[str] = frozenset()
    snapshot_normalizer: Callable[[dict[str, object]], dict[str, object]] | None = None
    request_validator: (
        Callable[[Mapping[str, object], Mapping[str, object], Mapping[str, object]], None] | None
    ) = None

    def declared_entity_types(self) -> tuple[str, ...]:
        entity_types: set[str] = {self.operation_entity_type, *self.legacy_entity_types}
        for spec in self.specs.values():
            for rule in spec.all_event_rules():
                entity_types.add(rule.entity_type)
        return tuple(sorted(entity_types))


def _load_spec_audit_events(
    connection,
    entity_types: tuple[str, ...],
) -> dict[tuple[str, str, str], list[Mapping[str, object]]]:
    if not entity_types:
        return {}
    stmt = text("SELECT * FROM audit_events WHERE entity_type IN :entity_types").bindparams(
        bindparam("entity_types", expanding=True)
    )
    events: dict[tuple[str, str, str], list[Mapping[str, object]]] = {}
    for row in connection.execute(stmt, {"entity_types": list(entity_types)}).mappings():
        events.setdefault((row["entity_type"], row["entity_id"], row["correlation_id"]), []).append(
            row
        )
    return events


def _normalize_snapshot(
    snapshot: dict[str, object],
    normalizer: Callable[[dict[str, object]], dict[str, object]] | None,
) -> dict[str, object]:
    return snapshot if normalizer is None else normalizer(dict(snapshot))


def _check_rule_counts(
    rule: EventRule,
    matched: list[Mapping[str, object]],
    row: Mapping[str, object],
) -> None:
    count = len(matched)
    if count < rule.min_count:
        raise CommandIdentityError(
            f"Command {row['action']} expected at least {rule.min_count} "
            f"({rule.entity_type}, {rule.action}) audit event(s), found {count}."
        )
    if rule.max_count is not None and count > rule.max_count:
        raise CommandIdentityError(
            f"Command {row['action']} expected at most {rule.max_count} "
            f"({rule.entity_type}, {rule.action}) audit event(s), found {count}."
        )
    if rule.predicate is not None:
        for ev in matched:
            if not rule.predicate(row, ev):
                raise CommandIdentityError(
                    f"Command {row['action']} audit event failed rule predicate."
                )


def _validate_receipt_envelope(
    row: Mapping[str, object],
    config: ChainValidatorConfig,
    previous: dict[str, object] | None,
) -> tuple[CommandSpec, dict[str, object], dict[str, object], str, int]:
    agg_id = str(row[config.aggregate_id_field])
    for name in ("id", config.aggregate_id_field, "idempotency_key", "correlation_id"):
        canonical_uuid(str(row[name]))

    action = str(row["action"])
    spec = config.specs.get(action)
    if spec is None:
        raise CommandIdentityError(f"Unknown command action {action!r}.")

    request = loads(str(row["request_json"]))
    response = loads(str(row["response_json"]))
    validate_command_concurrency(request["expectedRevision"], str(row["idempotency_key"]))

    if (
        canonical_json(request) != row["request_json"]
        or canonical_json(response) != row["response_json"]
        or fingerprint(str(row["request_json"])) != row["request_fingerprint"]
        or fingerprint(str(row["response_json"])) != row["response_fingerprint"]
    ):
        raise CommandIdentityError("Command request or response was rewritten.")

    if config.request_validator is not None:
        config.request_validator(row, request, response)

    expected_prev_rev = 0 if previous is None else int(previous[config.revision_field])
    effective = int(row["effective"])
    if (
        int(row["expected_revision"]) != expected_prev_rev
        or int(row["result_revision"]) != int(row["expected_revision"]) + effective
        or (previous is None) != spec.is_create
    ):
        raise CommandIdentityError("Command revision or create/update chain is invalid.")

    if previous is not None and spec.successor_predicate is not None:
        if not spec.successor_predicate(previous, row, request):
            raise CommandIdentityError("Command successor lifecycle check failed.")

    return spec, request, response, agg_id, effective


def _validate_operation_marker(
    row: Mapping[str, object],
    config: ChainValidatorConfig,
    events: dict[tuple[str, str, str], list[Mapping[str, object]]],
) -> None:
    op_events = events.pop(
        (config.operation_entity_type, str(row["id"]), str(row["correlation_id"])),
        [],
    )
    if len(op_events) != 1:
        raise CommandIdentityError("Command operation marker audit cardinality differs.")
    op_event = op_events[0]
    if (
        op_event["action"] != config.operation_audit_action
        or op_event["before_snapshot"] is not None
        or loads(str(op_event["after_snapshot"])) != dict(row)
    ):
        raise CommandIdentityError("Command operation marker audit differs from receipt.")


def _validate_noop_events(
    spec: CommandSpec,
    row: Mapping[str, object],
    previous: dict[str, object] | None,
    events: dict[tuple[str, str, str], list[Mapping[str, object]]],
    config: ChainValidatorConfig,
) -> tuple[dict[str, object] | None, dict[str, object] | None, dict[str, object] | None]:
    agg_id = str(row[config.aggregate_id_field])
    if spec.noop_policy == "never":
        raise CommandIdentityError(f"Ineffective receipt is not permitted for {row['action']!r}.")
    if spec.noop_policy == "allowed" and spec.noop_events == "none":
        for rule in spec.resolve_event_rules(
            row, loads(str(row["request_json"])), loads(str(row["response_json"]))
        ):
            if events.pop((rule.entity_type, agg_id, str(row["correlation_id"])), []):
                raise CommandIdentityError(
                    f"Ineffective {row['action']!r} emitted unexpected business audit events."
                )
        return None, previous, None

    primary_rule = spec.primary_rule(
        row, loads(str(row["request_json"])), loads(str(row["response_json"]))
    )
    if primary_rule is None:
        raise CommandIdentityError(
            f"Command {row['action']!r} requires a primary event rule for unchanged snapshots."
        )
    matched = events.pop((primary_rule.entity_type, agg_id, str(row["correlation_id"])), [])
    if len(matched) != 1:
        raise CommandIdentityError("No-op primary audit cardinality differs.")
    ev = matched[0]
    if ev["action"] != primary_rule.action:
        raise CommandIdentityError("No-op primary audit action differs.")
    before = None if ev["before_snapshot"] is None else loads(str(ev["before_snapshot"]))
    raw_after = loads(str(ev["after_snapshot"]))
    after = _normalize_snapshot(raw_after, config.snapshot_normalizer)
    if before != previous or canonical_json(after) != canonical_json(before):
        raise CommandIdentityError("Ineffective command altered state or broke snapshot chain.")
    return before, after, raw_after


def _validate_effective_events(
    row: Mapping[str, object],
    rules: tuple[EventRule, ...],
    previous: dict[str, object] | None,
    events: dict[tuple[str, str, str], list[Mapping[str, object]]],
    config: ChainValidatorConfig,
) -> tuple[dict[str, object] | None, dict[str, object] | None, dict[str, object] | None]:
    agg_id = str(row[config.aggregate_id_field])
    latest_before: dict[str, object] | None = None
    latest_after: dict[str, object] | None = None
    latest_raw_after: dict[str, object] | None = None
    for rule in rules:
        matched = [
            ev
            for ev in events.pop((rule.entity_type, agg_id, str(row["correlation_id"])), [])
            if ev["action"] == rule.action
        ]
        _check_rule_counts(rule, matched, row)
        if rule.role == "primary" and matched:
            ev = matched[-1]
            before = None if ev["before_snapshot"] is None else loads(str(ev["before_snapshot"]))
            raw_after = loads(str(ev["after_snapshot"]))
            after = _normalize_snapshot(raw_after, config.snapshot_normalizer)
            if before != previous:
                raise CommandIdentityError(
                    "Primary audit before_snapshot breaks aggregate snapshot chain."
                )
            latest_before = before
            latest_after = after
            latest_raw_after = raw_after
    return latest_before, latest_after, latest_raw_after


def validate_command_chain(
    connection,
    *,
    config: ChainValidatorConfig,
    current_states: Mapping[str, Mapping[str, object]],
    receipts: Iterable[Mapping[str, object]],
) -> None:
    """Validate retained command receipts and correlated audit events against specs."""
    events = _load_spec_audit_events(connection, config.declared_entity_types())
    histories: dict[str, dict[str, object]] = {}

    for row in receipts:
        agg_id = str(row[config.aggregate_id_field])
        previous = histories.get(agg_id)
        spec, request, response, agg_id, effective = _validate_receipt_envelope(
            row, config, previous
        )
        _validate_operation_marker(row, config, events)

        if effective == 0:
            before, after, raw_after = _validate_noop_events(spec, row, previous, events, config)
        else:
            rules = spec.resolve_event_rules(row, request, response)
            before, after, raw_after = _validate_effective_events(
                row, rules, previous, events, config
            )

        if spec.proof is not None:
            spec.proof(row, request, response, before, raw_after)
        if after is not None:
            histories[agg_id] = after

    if canonical_json(histories) != canonical_json(current_states) or events:
        raise CommandIdentityError("Current state differs from immutable command history.")
