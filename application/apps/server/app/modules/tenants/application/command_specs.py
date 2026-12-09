"""Declarative command specs and brownfield receipt adapter for tenant commands."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import CommandSpec, EventRule, ReceiptAdapter


def tenant_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    return {
        "id": row["id"],
        "partyId": row["party_id"],
        "action": row["action"],
        "expectedRevision": row["expected_revision"],
        "revision": row["resulting_revision"],
    }


TENANT_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="tenant_command_operation",
    aggregate_id_field="party_id",
    revision_field="revision",
    response_json_field="result_json",
    response_fingerprint_field=None,
    result_revision_field="resulting_revision",
    effective_field=None,
    ensure_ascii=False,
    marker_snapshot_fn=tenant_receipt_marker,
)

TENANT_COMMAND_SPECS: dict[str, CommandSpec] = {
    "create": CommandSpec(
        action="create",
        is_create=True,
        noop_policy="never",
        event_rules=(
            EventRule("tenant_profile", "created", role="chain_snapshot"),
            EventRule("party", "created", role="business", match_scope="aggregate", owned=False),
            EventRule(
                "party_contact_method",
                "created",
                min_count=0,
                max_count=None,
                role="business",
                match_scope="correlated",
                owned=False,
            ),
        ),
    ),
    "designate": CommandSpec(
        action="designate",
        is_create=True,
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "created", role="chain_snapshot"),),
    ),
    "patch": CommandSpec(
        action="patch",
        noop_policy="allowed",
        noop_events="none",
        event_rules=(EventRule("tenant_profile", "updated", role="chain_snapshot"),),
    ),
    "archive": CommandSpec(
        action="archive",
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "status_changed", role="chain_snapshot"),),
    ),
    "restore": CommandSpec(
        action="restore",
        noop_policy="never",
        event_rules=(EventRule("tenant_profile", "status_changed", role="chain_snapshot"),),
    ),
    "resolve_contact": CommandSpec(
        action="resolve_contact",
        noop_policy="never",
        strict_foreign_correlation=False,
        event_rules=(EventRule("tenant_profile", "updated", role="chain_snapshot"),),
    ),
}
