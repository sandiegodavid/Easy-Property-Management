"""Declarative command specs for portfolio inventory commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, CommandVariant, EventRule

_STANDARD_INVENTORY_EVENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "create_property": (
        ("property", "created"),
        ("property_ownership", "created"),
        ("space", "created"),
    ),
    "patch_property": (("property", "updated"),),
    "archive_property": (("property", "status_changed"), ("space", "status_changed")),
    "restore_property": (("property", "status_changed"), ("space", "status_changed")),
    "replace_ownerships": (("property", "ownership_changed"), ("property_ownership", "created")),
    "add_space": (("space", "created"),),
    "patch_space": (("space", "updated"),),
    "archive_space": (("space", "status_changed"),),
    "restore_space": (("space", "status_changed"),),
}


def _rules(pairs: tuple[tuple[str, str], ...]) -> tuple[EventRule, ...]:
    return (
        EventRule("property", "inventory_command_applied", role="primary"),
        *(
            EventRule(entity_type, action, min_count=1, max_count=None, role="child")
            for entity_type, action in pairs
        ),
    )


INVENTORY_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        scope_kind="property",
        target_kind="space"
        if action in {"patch_space", "archive_space", "restore_space"}
        else "property",
        is_create=(action == "create_property"),
        noop_policy="derived",
        noop_events="unchanged_primary_snapshot",
        event_rules=_rules(pairs),
        variants=(
            (
                CommandVariant(
                    name="reschedule",
                    matcher=lambda _row, req, _res: (
                        isinstance(req.get("payload"), dict)
                        and req["payload"].get("scheduleAction") == "reschedule"
                    ),
                    event_rules=_rules(
                        (
                            ("property_ownership", "created"),
                            ("property_ownership", "updated"),
                        )
                    ),
                ),
                CommandVariant(
                    name="cancel",
                    matcher=lambda _row, req, _res: (
                        isinstance(req.get("payload"), dict)
                        and req["payload"].get("scheduleAction") == "cancel"
                    ),
                    event_rules=_rules((("property_ownership", "updated"),)),
                ),
            )
            if action == "replace_ownerships"
            else ()
        ),
    )
    for action, pairs in _STANDARD_INVENTORY_EVENTS.items()
}
