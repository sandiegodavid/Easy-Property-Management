"""Declarative command specs and brownfield receipt adapter for lease commands."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import (
    CommandSpec,
    CommandVariant,
    EventRule,
    ReceiptAdapter,
    VariantContext,
    bounded_nonblank_key,
)

_STANDARD_LEASE_AUDITS: dict[str, tuple[tuple[str, str], ...]] = {
    "create": (("lease", "created"), ("lease_term", "created"), ("lease_participant", "created")),
    "patch": (("lease", "updated"),),
    "replace_initial_term": (("lease_term", "replaced"),),
    "record_operating_note": (("lease_operating_note", "created"),),
    "add_participant": (("lease_participant", "created"),),
    "update_participant": (("lease_participant", "updated"),),
    "remove_participant": (("lease_participant", "deleted"),),
    "add_renewal_option": (("lease_renewal_option", "created"),),
    "update_renewal_option": (("lease_renewal_option", "updated"),),
    "decide_renewal_option": (("lease_renewal_option", "status_changed"),),
    "create_termination_case": (("lease_termination_case", "created"),),
    "add_termination_proposal": (
        ("lease_termination_proposal", "created"),
        ("lease_termination_case", "status_changed"),
    ),
    "accept_termination_proposal": (
        ("lease_termination_proposal", "accepted"),
        ("lease_termination_case", "accepted"),
    ),
    "transition_termination_case": (("lease_termination_case", "status_changed"),),
    "execute": (("lease", "executed"), ("space_occupancy", "created")),
    "early_move_out": (
        ("lease", "early_move_out"),
        ("space_occupancy", "ended"),
        ("space_occupancy", "created"),
    ),
    "correct_move_out": (("lease", "move_out_corrected"), ("space_occupancy", "corrected")),
    "correct_start_date": (("lease", "start_date_corrected"),),
    "ended": (("lease", "ended"), ("space_occupancy", "ended"), ("space_occupancy", "created")),
    "terminated": (
        ("lease", "terminated"),
        ("lease_termination_case", "completed"),
        ("space_occupancy", "ended"),
        ("space_occupancy", "created"),
    ),
    "complete_termination_case": (
        ("lease", "terminated"),
        ("lease_termination_case", "completed"),
        ("space_occupancy", "ended"),
        ("space_occupancy", "created"),
    ),
    "void": (("lease", "voided"), ("space_occupancy", "cancelled")),
}


_OPTIONAL_LEASE_AUDITS: dict[str, tuple[tuple[str, str], ...]] = {
    "patch": (("lease_participant", "updated"), ("lease_term", "updated")),
    "execute": (("space_occupancy", "superseded"), ("space_occupancy", "ended")),
    "add_termination_proposal": (("lease_termination_proposal", "countered"),),
    "transition_termination_case": (
        ("lease_termination_proposal", "withdrawn"),
        ("lease_termination_proposal", "rejected"),
        ("lease_termination_proposal", "superseded"),
        ("lease_termination_proposal", "expired"),
    ),
    "void": (
        ("space_occupancy", "reopened"),
        ("lease_termination_case", "status_changed"),
        ("lease_termination_proposal", "withdrawn"),
        ("lease_termination_proposal", "superseded"),
    ),
    "correct_start_date": (("lease_term", "updated"), ("lease_participant", "updated")),
    "correct_move_out": (("lease_termination_case", "move_out_corrected"),),
    "ended": (
        ("lease_termination_case", "status_changed"),
        ("lease_termination_proposal", "withdrawn"),
        ("lease_termination_proposal", "superseded"),
    ),
    "terminated": (
        ("lease_termination_case", "status_changed"),
        ("lease_termination_proposal", "withdrawn"),
        ("lease_termination_proposal", "superseded"),
    ),
    "complete_termination_case": (
        ("lease_termination_case", "status_changed"),
        ("lease_termination_proposal", "withdrawn"),
        ("lease_termination_proposal", "superseded"),
    ),
}


def lease_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    """Bind both payloads without putting private lease context in general activity."""
    return {
        key: value for key, value in row.items() if key not in {"request_json", "response_json"}
    }


def _rules(
    pairs: tuple[tuple[str, str], ...],
    *,
    optional: tuple[tuple[str, str], ...] = (),
) -> tuple[EventRule, ...]:
    return (
        EventRule("lease", "command_applied", role="chain_snapshot"),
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
            for entity_type, action in pairs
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
            for entity_type, action in optional
        ),
    )


def _is_draft_void(ctx: VariantContext) -> bool:
    return ctx.previous is not None and ctx.previous.get("status") == "draft"


def _has_early_move_out(ctx: VariantContext) -> bool:
    early_moves = ctx.extra.get("early_moves")
    return isinstance(early_moves, Mapping) and bool(early_moves.get(ctx.row["lease_id"]))


def _start_date_changed_occupancy(ctx: VariantContext) -> bool:
    return ctx.previous is not None and ctx.response.get("occupancyStartsOn") != ctx.previous.get(
        "occupancyStartsOn"
    )


def _variants_for(
    action: str,
    pairs: tuple[tuple[str, str], ...],
    optional: tuple[tuple[str, str], ...],
) -> tuple[CommandVariant, ...]:
    if action == "accept_termination_proposal":
        return (
            CommandVariant(
                name="replace_agreement",
                matcher=lambda ctx: ctx.response["id"] in ctx.extra.get("accepted_cases", set()),
                event_rules=(
                    *_rules(pairs),
                    EventRule(
                        "lease_termination_proposal", "countered", role="business", owned=False
                    ),
                ),
            ),
        )
    if action == "void":
        return (
            CommandVariant(
                name="draft_void",
                matcher=_is_draft_void,
                event_rules=_rules((("lease", "voided"),), optional=optional),
            ),
        )
    if action in {"ended", "terminated", "complete_termination_case"}:
        without_occupancy = tuple(pair for pair in pairs if pair[0] != "space_occupancy")
        return (
            CommandVariant(
                name="after_early_move_out",
                matcher=_has_early_move_out,
                event_rules=_rules(without_occupancy, optional=optional),
            ),
        )
    if action == "correct_start_date":
        return (
            CommandVariant(
                name="timeline_corrected",
                matcher=_start_date_changed_occupancy,
                event_rules=_rules((*pairs, ("space_occupancy", "corrected")), optional=optional),
            ),
        )
    return ()


LEASE_RECEIPT_ADAPTER = ReceiptAdapter.for_aggregate_field(
    operation_entity_type="lease_command_operation",
    aggregate_id_field="lease_id",
    revision_field="leaseRevision",
    idempotency_key_validator=lambda value: bounded_nonblank_key(
        value, max_length=200, require_trimmed=False
    ),
    marker_snapshot_fn=lease_receipt_marker,
    timestamp_canonical_strict=False,
)

LEASE_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        is_create=(action == "create"),
        noop_policy="never" if action == "create" else "allowed",
        noop_events="none" if action == "create" else "unchanged_chain_snapshot",
        strict_foreign_correlation=False,
        event_rules=_rules(pairs, optional=_OPTIONAL_LEASE_AUDITS.get(action, ())),
        variants=_variants_for(action, pairs, _OPTIONAL_LEASE_AUDITS.get(action, ())),
    )
    for action, pairs in _STANDARD_LEASE_AUDITS.items()
}
