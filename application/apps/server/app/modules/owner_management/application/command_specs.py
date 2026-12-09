"""Declarative command specs and brownfield receipt adapter for owner concerns."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import (
    CommandSpec,
    CommandVariant,
    EventRule,
    ReceiptAdapter,
    VariantContext,
)

_CONCERN_ACTION_VERBS = {
    "create": "created",
    "patch": "updated",
    "in_progress": "status_changed",
    "open": "status_changed",
    "resolved": "status_changed",
    "dismissed": "status_changed",
    "follow_up": "follow_up_created",
}

CONCERN_BUSINESS_ACTIONS = frozenset(_CONCERN_ACTION_VERBS.values())


def concern_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "id": row["id"],
        "concernId": row["concern_id"],
        "action": row["action"],
        "expectedRevision": row["expected_revision"],
        "revision": row["resulting_revision"],
    }


def _has_initial_follow_up(ctx: VariantContext) -> bool:
    payload = ctx.request.get("payload")
    return isinstance(payload, Mapping) and payload.get("follow_up") is not None


CONCERN_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="owner_concern_command_operation",
    aggregate_id_field="concern_id",
    revision_field="revision",
    response_json_field="result_json",
    response_fingerprint_field=None,
    created_at_field="created_at_utc",
    result_revision_field="resulting_revision",
    effective_field=None,
    ensure_ascii=True,
    marker_snapshot_fn=concern_receipt_marker,
)

_FOLLOW_UP_CHILD_RULES = (
    EventRule("task", "created", role="business", match_scope="correlated", owned=False),
    EventRule(
        "owner_concern_follow_up_operation",
        "created",
        role="business",
        match_scope="correlated",
    ),
)

CONCERN_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        is_create=(action == "create"),
        noop_policy="allowed" if action == "patch" else "never",
        noop_events="none",
        event_rules=(
            EventRule("owner_concern", verb, role="chain_snapshot"),
            *(_FOLLOW_UP_CHILD_RULES if action == "follow_up" else ()),
        ),
        variants=(
            (
                CommandVariant(
                    name="with_follow_up",
                    matcher=_has_initial_follow_up,
                    event_rules=(
                        EventRule("owner_concern", "created", role="chain_snapshot"),
                        EventRule(
                            "owner_concern",
                            "follow_up_created",
                            role="business",
                            match_scope="aggregate",
                        ),
                        *_FOLLOW_UP_CHILD_RULES,
                    ),
                ),
            )
            if action == "create"
            else ()
        ),
    )
    for action, verb in _CONCERN_ACTION_VERBS.items()
}
