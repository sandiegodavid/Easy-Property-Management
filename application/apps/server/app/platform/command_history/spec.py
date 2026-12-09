"""Declarative command specification dataclasses for writers and validators."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

NoopPolicy = Literal["never", "allowed", "derived"]
NoopEvents = Literal["none", "unchanged_primary_snapshot"]


@dataclass(frozen=True)
class EventRule:
    """Expected or permitted correlated audit event rule for a command."""

    entity_type: str
    action: str
    min_count: int = 1
    max_count: int | None = 1
    role: Literal["primary", "child"] = "primary"
    predicate: Callable[[Mapping[str, object], Mapping[str, object]], bool] | None = None


@dataclass(frozen=True)
class CommandVariant:
    """Branch-specific audit footprint selected by a receipt discriminator."""

    name: str
    matcher: Callable[[Mapping[str, object], Mapping[str, object], Mapping[str, object]], bool]
    event_rules: tuple[EventRule, ...]


@dataclass(frozen=True)
class CommandSpec:
    """Single source of truth for a command's audit footprint and lifecycle hooks."""

    action: str
    scope_kind: str
    target_kind: str
    event_rules: tuple[EventRule, ...] = ()
    variants: tuple[CommandVariant, ...] = ()
    noop_policy: NoopPolicy = "never"
    noop_events: NoopEvents = "none"
    is_create: bool = False
    successor_predicate: (
        Callable[[Mapping[str, object], Mapping[str, object], Mapping[str, object]], bool] | None
    ) = None
    proof: (
        Callable[
            [
                Mapping[str, object],
                Mapping[str, object],
                Mapping[str, object],
                Mapping[str, object] | None,
                Mapping[str, object] | None,
            ],
            None,
        ]
        | None
    ) = None

    def resolve_event_rules(
        self,
        row: Mapping[str, object],
        request: Mapping[str, object],
        response: Mapping[str, object],
    ) -> tuple[EventRule, ...]:
        for variant in self.variants:
            if variant.matcher(row, request, response):
                return variant.event_rules
        return self.event_rules

    def all_event_rules(self) -> tuple[EventRule, ...]:
        rules = list(self.event_rules)
        for variant in self.variants:
            rules.extend(variant.event_rules)
        return tuple(rules)

    def primary_rule(
        self,
        row: Mapping[str, object],
        request: Mapping[str, object],
        response: Mapping[str, object],
    ) -> EventRule | None:
        for rule in self.resolve_event_rules(row, request, response):
            if rule.role == "primary":
                return rule
        return None
