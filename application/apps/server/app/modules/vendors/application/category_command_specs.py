"""Declarative command specs and brownfield receipt adapter for provider categories."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import CommandSpec, EventRule, ReceiptAdapter

CATEGORY_ACTION_VERBS = {
    "create": "created",
    "patch": "updated",
    "archive": "archived",
    "restore": "restored",
}


def category_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "id": row["id"],
        "categoryId": row["category_id"],
        "action": row["action"],
        "expectedRevision": row["expected_revision"],
        "revision": row["resulting_revision"],
    }


CATEGORY_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="provider_category_command_operation",
    aggregate_id_field="category_id",
    revision_field="revision",
    response_json_field="result_json",
    response_fingerprint_field=None,
    result_revision_field="resulting_revision",
    effective_field=None,
    ensure_ascii=False,
    marker_snapshot_fn=category_receipt_marker,
)

CATEGORY_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        event_rules=(
            EventRule(entity_type="provider_category", action=verb, role="chain_snapshot"),
        ),
        noop_policy="never" if action == "create" else "allowed",
        noop_events="none",
        is_create=(action == "create"),
    )
    for action, verb in CATEGORY_ACTION_VERBS.items()
}
