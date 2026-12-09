"""Declarative command specs for finance expense category commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, EventRule

EXPENSE_CATEGORY_ACTION_VERBS = {
    "create": "created",
    "patch": "updated",
    "archive": "archived",
    "restore": "restored",
}

EXPENSE_CATEGORY_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        scope_kind="expense_category",
        target_kind="category",
        is_create=(action == "create"),
        noop_policy="derived",
        noop_events="none",
        event_rules=(EventRule("expense_category", verb),),
    )
    for action, verb in EXPENSE_CATEGORY_ACTION_VERBS.items()
}
