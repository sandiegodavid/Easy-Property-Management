"""Declarative command specs for tenant profile commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, EventRule

TENANT_COMMAND_SPECS: dict[str, CommandSpec] = {
    "create": CommandSpec(
        action="create",
        scope_kind="tenant",
        target_kind="party",
        is_create=True,
        noop_policy="never",
        event_rules=(
            EventRule("tenant_profile", "created"),
            EventRule("party", "created", role="child"),
            EventRule("party_contact_method", "created", min_count=0, max_count=None, role="child"),
        ),
    ),
    "designate": CommandSpec(
        action="designate",
        scope_kind="tenant",
        target_kind="party",
        is_create=True,
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "created"),),
    ),
    "patch": CommandSpec(
        action="patch",
        scope_kind="tenant",
        target_kind="party",
        noop_policy="allowed",
        noop_events="none",
        event_rules=(EventRule("tenant_profile", "updated"),),
    ),
    "archive": CommandSpec(
        action="archive",
        scope_kind="tenant",
        target_kind="party",
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "status_changed"),),
    ),
    "restore": CommandSpec(
        action="restore",
        scope_kind="tenant",
        target_kind="party",
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "status_changed"),),
    ),
    "resolve_contact": CommandSpec(
        action="resolve_contact",
        scope_kind="tenant",
        target_kind="party",
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "updated"),),
    ),
}
