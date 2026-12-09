"""Declarative command specs for owner rent report commands."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import CommandSpec, EventRule


def _pending_predecessor(
    previous: Mapping[str, object],
    _row: Mapping[str, object],
    _request: Mapping[str, object],
) -> bool:
    return previous.get("status") == "pending"


OWNER_REPORT_ACTION_VERBS = {
    "create": "created",
    "patch": "patched",
    "verify": "verified",
    "reject": "rejected",
}

OWNER_REPORT_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        scope_kind="owner_rent_report",
        target_kind="report",
        event_rules=(EventRule(entity_type="owner_rent_report", action=verb),),
        noop_policy="allowed",
        noop_events="unchanged_primary_snapshot",
        is_create=(action == "create"),
        successor_predicate=None if action == "create" else _pending_predecessor,
    )
    for action, verb in OWNER_REPORT_ACTION_VERBS.items()
}
