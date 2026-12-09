"""Declarative command specs and brownfield receipt adapter for expense categories."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import CommandSpec, EventRule, ReceiptAdapter

EXPENSE_CATEGORY_ACTION_VERBS = {
    "create": "created",
    "patch": "updated",
    "archive": "archived",
    "restore": "restored",
}


def expense_category_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "id": row["id"],
        "categoryId": row["category_id"],
        "action": row["action"],
        "expectedRevision": row["expected_revision"],
        "revision": row["resulting_revision"],
    }


EXPENSE_CATEGORY_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="expense_category_command_operation",
    aggregate_id_field="category_id",
    revision_field="revision",
    response_json_field="result_json",
    response_fingerprint_field=None,
    result_revision_field="resulting_revision",
    effective_field=None,
    ensure_ascii=True,
    marker_snapshot_fn=expense_category_receipt_marker,
)

EXPENSE_CATEGORY_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        event_rules=(EventRule("expense_category", verb, role="chain_snapshot"),),
        noop_policy="allowed" if action == "patch" else "never",
        noop_events="none",
        is_create=(action == "create"),
    )
    for action, verb in EXPENSE_CATEGORY_ACTION_VERBS.items()
}
