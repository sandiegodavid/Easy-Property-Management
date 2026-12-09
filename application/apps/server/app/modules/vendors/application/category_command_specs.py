"""Declarative command specs for provider category commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, EventRule

CATEGORY_ACTION_VERBS = {
    "create": "created",
    "patch": "updated",
    "archive": "archived",
    "restore": "restored",
}

CATEGORY_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        scope_kind="provider_category",
        target_kind="category",
        event_rules=(EventRule(entity_type="provider_category", action=verb),),
        noop_policy="derived",
        noop_events="none",
        is_create=(action == "create"),
    )
    for action, verb in CATEGORY_ACTION_VERBS.items()
}
