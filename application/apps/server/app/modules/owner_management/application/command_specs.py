"""Declarative command specs for owner concern commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, EventRule

_CONCERN_ACTION_VERBS = {
    "create": "created",
    "patch": "updated",
    "in_progress": "status_changed",
    "open": "status_changed",
    "resolved": "status_changed",
    "dismissed": "status_changed",
    "follow_up": "follow_up_created",
}

CONCERN_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        scope_kind="owner_concern",
        target_kind="concern",
        is_create=(action == "create"),
        noop_policy="allowed" if action == "patch" else "never",
        noop_events="none",
        event_rules=(
            EventRule("owner_concern", verb),
            *(
                (
                    EventRule("task", "created", min_count=0, max_count=1, role="child"),
                    EventRule(
                        "owner_concern_follow_up_operation",
                        "created",
                        min_count=0,
                        max_count=1,
                        role="child",
                    ),
                )
                if action in {"create", "follow_up"}
                else ()
            ),
        ),
    )
    for action, verb in _CONCERN_ACTION_VERBS.items()
}
