"""Canonical signed lease clause fields shared by commands and retained-store validation."""

from json import dumps

UTILITIES = frozenset(
    {
        "water",
        "sewer",
        "trash",
        "electricity",
        "gas",
        "internet",
        "cable",
        "lawn_care",
        "snow_removal",
        "hoa_dues",
    }
)
RESPONSIBILITIES = {"included_in_rent", "tenant_paid", "shared_or_other"}
POLICY_ENUMS = {
    "pet_policy": {"not_allowed", "allowed", "allowed_with_approval"},
    "smoking_policy": {"not_allowed", "outdoor_only", "allowed"},
    "subletting_policy": {"not_allowed", "with_written_consent", "allowed"},
    "short_stay_policy": {"not_allowed", "with_written_consent", "allowed"},
}
POLICY_NAMES = frozenset(
    {
        *POLICY_ENUMS,
        "utilities",
        "max_occupants",
        "renters_insurance_required",
        "renters_insurance_min_liability_minor",
        "early_termination_terms",
        "policy_notes",
    }
)
TERM_NAMES = frozenset(
    {
        "proration_method",
        "notice_clause",
        "end_of_term_behavior",
        "deposit_return_window_days",
        "deposit_interest_rate_basis_points",
        "deposit_rule_reference",
    }
)


def utility_json(value):
    if value is None:
        value = {}
    if not isinstance(value, dict) or any(
        key not in UTILITIES or not isinstance(item, str) or item not in RESPONSIBILITIES
        for key, item in value.items()
    ):
        raise ValueError("Choose a supported responsibility for each utility.")
    return dumps(value, sort_keys=True, separators=(",", ":"))


def camel_fields(names):
    return {
        parts[0] + "".join(part.title() for part in parts[1:]): name
        for name in sorted(names)
        for parts in [name.split("_")]
    }


def provided_clauses(payload, names):
    return {name: payload[key] for key, name in camel_fields(names).items() if key in payload}
