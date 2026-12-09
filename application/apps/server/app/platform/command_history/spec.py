"""Declarative command specifications and brownfield receipt-table adapters."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import inspect
from typing import Literal

from app.platform.command_history.envelope import canonical_uuid, fingerprint

NoopPolicy = Literal["never", "allowed", "derived"]
NoopEvents = Literal["none", "unchanged_chain_snapshot"]
EventRole = Literal["chain_snapshot", "business"]
EventMatchScope = Literal["aggregate", "correlated"]
AggregateKey = str | tuple[str, ...]


def default_request_fingerprint(
    _row: Mapping[str, object],
    request_json: str,
    _request: Mapping[str, object],
) -> str:
    return fingerprint(request_json)


@dataclass(frozen=True)
class EventRule:
    """Expected or permitted correlated audit event rule for a command."""

    entity_type: str
    action: str
    min_count: int = 1
    max_count: int | None = 1
    role: EventRole = "chain_snapshot"
    match_scope: EventMatchScope | None = None
    owned: bool = True
    predicate: Callable[[Mapping[str, object], Mapping[str, object]], bool] | None = None

    def __post_init__(self) -> None:
        if self.min_count < 0:
            raise ValueError("EventRule.min_count must be non-negative.")
        if self.max_count is not None and self.max_count < self.min_count:
            raise ValueError("EventRule.max_count cannot be less than min_count.")
        if self.role not in {"chain_snapshot", "business"}:
            raise ValueError(f"Unsupported EventRule role: {self.role!r}")
        if self.match_scope is None:
            default_scope: EventMatchScope = (
                "aggregate" if self.role == "chain_snapshot" else "correlated"
            )
            object.__setattr__(self, "match_scope", default_scope)
        if self.role == "chain_snapshot" and (
            self.match_scope != "aggregate" or self.min_count != 1 or self.max_count != 1
        ):
            raise ValueError(
                "chain_snapshot EventRule must have match_scope='aggregate' and exact count 1."
            )

    @property
    def is_chain_snapshot(self) -> bool:
        return self.role == "chain_snapshot"


@dataclass(frozen=True)
class VariantContext:
    """Receipt and aggregate context passed to variant matchers."""

    row: Mapping[str, object]
    request: Mapping[str, object]
    response: Mapping[str, object]
    previous: Mapping[str, object] | None = None
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class CommandVariant:
    """Branch-specific audit footprint selected by a receipt discriminator."""

    name: str
    matcher: Callable[..., bool]
    event_rules: tuple[EventRule, ...]

    def matches(self, ctx: VariantContext) -> bool:
        params = len(inspect.signature(self.matcher).parameters)
        if params == 1:
            return bool(self.matcher(ctx))
        return bool(self.matcher(ctx.row, ctx.request, ctx.response))


@dataclass(frozen=True)
class ProofContext:
    """Full validated command context passed to module-owned domain proof hooks."""

    row: Mapping[str, object]
    request: Mapping[str, object]
    response: Mapping[str, object]
    effective: bool
    previous: Mapping[str, object] | None
    before: Mapping[str, object] | None
    after: Mapping[str, object] | None
    raw_after: Mapping[str, object] | None
    correlated_events: tuple[Mapping[str, object], ...]
    operation_event: Mapping[str, object]
    extra: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class CommandSpec:
    """Single source of truth for a command's audit footprint and lifecycle hooks."""

    action: str
    event_rules: tuple[EventRule, ...] = ()
    variants: tuple[CommandVariant, ...] = ()
    noop_policy: NoopPolicy = "never"
    noop_events: NoopEvents = "none"
    is_create: bool = False
    strict_foreign_correlation: bool = True
    successor_predicate: (
        Callable[[Mapping[str, object], Mapping[str, object], Mapping[str, object]], bool] | None
    ) = None
    proof: Callable[..., None] | None = None

    def __post_init__(self) -> None:
        if self.is_create and self.noop_policy != "never":
            raise ValueError("Create CommandSpec must have noop_policy='never'.")
        if self.noop_policy == "derived" and self.noop_events != "none":
            raise ValueError("noop_events must be 'none' when noop_policy is 'derived'.")
        if self.noop_policy == "never" and self.noop_events != "none":
            raise ValueError("noop_events must be 'none' when noop_policy is 'never'.")
        for rule_set in (self.event_rules, *(v.event_rules for v in self.variants)):
            chain_rules = [rule for rule in rule_set if rule.is_chain_snapshot]
            if len(chain_rules) > 1:
                raise ValueError(
                    f"CommandSpec {self.action!r} declares multiple chain_snapshot rules."
                )

    @property
    def normalized_noop_events(self) -> Literal["none", "unchanged_chain_snapshot"]:
        return self.noop_events

    def resolve_event_rules(
        self,
        ctx_or_row: VariantContext | Mapping[str, object],
        request: Mapping[str, object] | None = None,
        response: Mapping[str, object] | None = None,
    ) -> tuple[EventRule, ...]:
        if isinstance(ctx_or_row, VariantContext):
            ctx = ctx_or_row
        else:
            ctx = VariantContext(
                row=ctx_or_row,
                request=request or {},
                response=response or {},
            )
        for variant in self.variants:
            if variant.matches(ctx):
                return variant.event_rules
        return self.event_rules

    def all_event_rules(self) -> tuple[EventRule, ...]:
        rules = list(self.event_rules)
        for variant in self.variants:
            rules.extend(variant.event_rules)
        return tuple(rules)

    def chain_snapshot_rule(
        self,
        ctx: VariantContext | None = None,
    ) -> EventRule | None:
        rules = self.resolve_event_rules(ctx) if ctx is not None else self.event_rules
        for rule in rules:
            if rule.is_chain_snapshot:
                return rule
        return None

    def primary_rule(
        self,
        row: Mapping[str, object],
        request: Mapping[str, object],
        response: Mapping[str, object],
    ) -> EventRule | None:
        return self.chain_snapshot_rule(VariantContext(row=row, request=request, response=response))

    def rule_for(
        self,
        entity_type: str,
        action: str | None = None,
        *,
        ctx: VariantContext | None = None,
    ) -> EventRule:
        rules = self.resolve_event_rules(ctx) if ctx is not None else self.all_event_rules()
        for rule in rules:
            if rule.entity_type == entity_type and (action is None or rule.action == action):
                return rule
        raise KeyError(
            f"CommandSpec {self.action!r} has no rule for ({entity_type!r}, {action!r})."
        )


def _default_agg_id(field_name: str) -> Callable[[Mapping[str, object]], str]:
    def _extract(row: Mapping[str, object]) -> str:
        return str(row[field_name])

    return _extract


@dataclass(frozen=True)
class ReceiptAdapter:
    """Declarative mapping between a module's persisted receipt table and the shared engine."""

    operation_entity_type: str
    aggregate_key: Callable[[Mapping[str, object]], AggregateKey]
    aggregate_entity_id: Callable[[Mapping[str, object]], str]
    operation_audit_action: str = "recorded"
    action_key: Callable[[Mapping[str, object]], str] = lambda row: str(row["action"])
    revision_field: str | None = "revision"
    request_json_field: str = "request_json"
    response_json_field: str = "response_json"
    request_fingerprint_field: str = "request_fingerprint"
    response_fingerprint_field: str | None = "response_fingerprint"
    created_at_field: str = "created_at"
    expected_revision_field: str | None = "expected_revision"
    result_revision_field: str | None = "result_revision"
    effective_field: str | None = "effective"
    ensure_ascii: bool = True
    idempotency_key_validator: Callable[[object], str] = canonical_uuid
    request_fingerprint_fn: Callable[[Mapping[str, object], str, Mapping[str, object]], str] = (
        default_request_fingerprint
    )
    marker_snapshot_fn: Callable[[Mapping[str, object]], Mapping[str, object]] = dict
    timestamp_canonical_strict: bool = True
    revisioned: bool = True
    allowed_actor_kinds: frozenset[str] | None = None
    snapshot_revision_fn: Callable[[Mapping[str, object]], int] | None = None
    allow_any_initial: bool = False

    @classmethod
    def for_aggregate_field(
        cls,
        *,
        operation_entity_type: str,
        aggregate_id_field: str,
        revision_field: str | None = "revision",
        **kwargs,
    ) -> ReceiptAdapter:
        extractor = _default_agg_id(aggregate_id_field)
        return cls(
            operation_entity_type=operation_entity_type,
            aggregate_key=extractor,
            aggregate_entity_id=extractor,
            revision_field=revision_field,
            **kwargs,
        )
