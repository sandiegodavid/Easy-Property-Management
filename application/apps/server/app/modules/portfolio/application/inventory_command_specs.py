"""Declarative command specs and brownfield receipt adapter for portfolio inventory."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from app.platform.command_history import (
    CommandSpec,
    CommandVariant,
    EventRule,
    ReceiptAdapter,
    VariantContext,
    bounded_nonblank_key,
)

_STANDARD_INVENTORY_EVENTS: dict[str, tuple[tuple[str, str], ...]] = {
    "create_property": (
        ("property", "created"),
        ("property_ownership", "created"),
        ("space", "created"),
        ("space_occupancy", "created"),
        ("space_availability", "created"),
    ),
    "patch_property": (("property", "updated"),),
    "archive_property": (("property", "status_changed"), ("space", "status_changed")),
    "restore_property": (("property", "status_changed"), ("space", "status_changed")),
    "replace_ownerships": (("property", "ownership_changed"), ("property_ownership", "created")),
    "add_space": (
        ("space", "created"),
        ("space_occupancy", "created"),
        ("space_availability", "created"),
    ),
    "patch_space": (("space", "updated"),),
    "archive_space": (("space", "status_changed"),),
    "restore_space": (("space", "status_changed"),),
}


def inventory_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    return {
        key: value for key, value in row.items() if key not in {"request_json", "response_json"}
    }


def _inventory_snapshot_revision(snapshot: Mapping[str, object]) -> int:
    prop = snapshot["property"]
    assert isinstance(prop, Mapping)
    return int(prop["propertyRevision"])


def _rules(
    required_pairs: tuple[tuple[str, str], ...],
    *,
    optional_pairs: tuple[tuple[str, str], ...] = (),
) -> tuple[EventRule, ...]:
    return (
        EventRule("property", "inventory_command_applied", role="chain_snapshot"),
        *(
            EventRule(
                entity_type,
                action,
                min_count=1,
                max_count=None,
                role="business",
                match_scope="correlated",
                owned=False,
            )
            for entity_type, action in required_pairs
        ),
        *(
            EventRule(
                entity_type,
                action,
                min_count=0,
                max_count=None,
                role="business",
                match_scope="correlated",
                owned=False,
            )
            for entity_type, action in optional_pairs
        ),
    )


def _is_schedule_action(ctx: VariantContext, expected: str) -> bool:
    payload = ctx.request.get("payload")
    return isinstance(payload, Mapping) and payload.get("scheduleAction") == expected


INVENTORY_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="portfolio_inventory_operation",
    aggregate_id_field="property_id",
    revision_field="propertyRevision",
    idempotency_key_validator=lambda value: bounded_nonblank_key(
        value, max_length=200, require_trimmed=True
    ),
    marker_snapshot_fn=inventory_receipt_marker,
    timestamp_canonical_strict=False,
    snapshot_revision_fn=_inventory_snapshot_revision,
)


class _InventorySpec(CommandSpec):
    """Bind inline creation events to the exact submitted owner and contact counts."""

    def resolve_event_rules(self, ctx_or_row, request=None, response=None):
        rules = super().resolve_event_rules(ctx_or_row, request, response)
        if self.action not in {"create_property", "replace_ownerships"}:
            return rules
        payload = (
            ctx_or_row.request if isinstance(ctx_or_row, VariantContext) else request or {}
        ).get("payload", {})
        owners = payload.get("ownerships", [])
        counts = {
            "party": sum(owner.get("inline_party") is not None for owner in owners),
            "party_contact_method": sum(len(owner.get("inline_contacts", [])) for owner in owners),
        }
        return tuple(
            replace(rule, min_count=counts[rule.entity_type], max_count=counts[rule.entity_type])
            if rule.entity_type in counts
            else rule
            for rule in rules
        )


INVENTORY_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: _InventorySpec(
        action=action,
        is_create=(action == "create_property"),
        noop_policy="never" if action == "create_property" else "allowed",
        noop_events="none" if action == "create_property" else "unchanged_chain_snapshot",
        strict_foreign_correlation=False,
        event_rules=_rules(
            pairs,
            optional_pairs=(
                (("party", "created"), ("party_contact_method", "created"))
                if action in {"create_property", "replace_ownerships"}
                else ()
            )
            + (
                (("property_ownership", "updated"), ("property_ownership", "ended"))
                if action == "replace_ownerships"
                else ()
            ),
        ),
        variants=(
            (
                CommandVariant(
                    name="reschedule",
                    matcher=lambda ctx: _is_schedule_action(ctx, "reschedule"),
                    event_rules=_rules(
                        (
                            ("property_ownership", "created"),
                            ("property_ownership", "updated"),
                        )
                    ),
                ),
                CommandVariant(
                    name="cancel",
                    matcher=lambda ctx: _is_schedule_action(ctx, "cancel"),
                    event_rules=_rules((("property_ownership", "updated"),)),
                ),
            )
            if action == "replace_ownerships"
            else ()
        ),
    )
    for action, pairs in _STANDARD_INVENTORY_EVENTS.items()
}
