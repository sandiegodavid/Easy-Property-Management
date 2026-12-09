"""Declarative command specs for lease commands."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, CommandVariant, EventRule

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


def _rules(pairs: tuple[tuple[str, str], ...]) -> tuple[EventRule, ...]:
    return (
        EventRule("lease", "command_applied", role="primary"),
        *(
            EventRule(entity_type, action, min_count=1, max_count=None, role="child")
            for entity_type, action in pairs
        ),
    )


LEASE_COMMAND_SPECS: dict[str, CommandSpec] = {
    action: CommandSpec(
        action=action,
        scope_kind="lease",
        target_kind="lease" if action != "create" else "space",
        is_create=(action == "create"),
        noop_policy="allowed",
        noop_events="unchanged_primary_snapshot",
        event_rules=_rules(pairs),
        variants=(
            (
                CommandVariant(
                    name="draft_void",
                    matcher=lambda _row, _req, res: (
                        res.get("status") == "void" and res.get("executedOn") is None
                    ),
                    event_rules=_rules((("lease", "voided"),)),
                ),
            )
            if action == "void"
            else ()
        ),
    )
    for action, pairs in _STANDARD_LEASE_AUDITS.items()
}
