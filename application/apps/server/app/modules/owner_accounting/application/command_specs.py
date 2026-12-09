"""Declarative command specs and receipt adapter for owner rent report commands."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import CommandSpec, EventRule, ReceiptAdapter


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

OWNER_REPORT_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="owner_rent_report_operation",
    aggregate_id_field="report_id",
    revision_field="reportRevision",
)

OWNER_REPORT_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        event_rules=(
            EventRule(entity_type="owner_rent_report", action=verb, role="chain_snapshot"),
        ),
        noop_policy="never" if action == "create" else "allowed",
        noop_events="none" if action == "create" else "unchanged_chain_snapshot",
        is_create=(action == "create"),
        successor_predicate=None if action == "create" else _pending_predecessor,
    )
    for action, verb in OWNER_REPORT_ACTION_VERBS.items()
}
