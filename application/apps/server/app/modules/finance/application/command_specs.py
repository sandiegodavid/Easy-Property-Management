"""Declarative command specs for Finance core command history."""

from __future__ import annotations

from app.platform.command_history import CommandSpec, EventRule

_RENT_LEDGER_EVENTS: dict[str, tuple[EventRule, ...]] = {
    "synchronize_expectations": (
        EventRule("rent_expectation", "created", min_count=0, max_count=None, role="child"),
        EventRule("rent_coverage_extension", "recorded", min_count=0, max_count=None, role="child"),
    ),
    "ensure_rent_schedule": (
        EventRule("rent_expectation", "created", min_count=0, max_count=None, role="child"),
        EventRule("rent_coverage_extension", "recorded", min_count=0, max_count=None, role="child"),
    ),
    "record_receipt": (
        EventRule("rent_receipt", "created"),
        EventRule("rent_receipt_allocation", "created", min_count=1, max_count=None, role="child"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
    ),
    "void_receipt": (
        EventRule("rent_receipt", "voided"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
    ),
    "return_nsf": (
        EventRule("rent_receipt", "returned_nsf"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
        EventRule(
            "rent_expectation_adjustment", "created", min_count=0, max_count=None, role="child"
        ),
    ),
    "void_expectation": (EventRule("rent_expectation", "voided"),),
    "review_timeliness": (
        EventRule("rent_expectation_timeliness_review", "recorded"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=1, role="child"),
    ),
    "create_adjustment": (
        EventRule("rent_expectation_adjustment", "created"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=1, role="child"),
    ),
    "void_adjustment": (
        EventRule("rent_expectation_adjustment", "voided"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=1, role="child"),
    ),
    "apply_credit": (
        EventRule("rent_receipt", "created"),
        EventRule("rent_receipt_allocation", "created", min_count=1, max_count=None, role="child"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
    ),
    "create_prepaid_check": (
        EventRule("prepaid_check", "created"),
        EventRule("task", "created", min_count=0, max_count=1, role="child"),
        EventRule("task_reminder", "created", min_count=0, max_count=1, role="child"),
    ),
    "deposit_prepaid_check": (
        EventRule("prepaid_check", "deposited"),
        EventRule("rent_receipt", "created", min_count=0, max_count=1, role="child"),
        EventRule("rent_receipt_allocation", "created", min_count=0, max_count=None, role="child"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
        EventRule("task", "completed", min_count=0, max_count=1, role="child"),
        EventRule("task_reminder", "dismissed", min_count=0, max_count=1, role="child"),
    ),
    "return_prepaid_check": (
        EventRule("prepaid_check", "returned"),
        EventRule("rent_receipt", "voided", min_count=0, max_count=1, role="child"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
    ),
    "void_prepaid_check": (
        EventRule("prepaid_check", "voided"),
        EventRule("task", "cancelled", min_count=0, max_count=1, role="child"),
        EventRule("task_reminder", "dismissed", min_count=0, max_count=1, role="child"),
    ),
    "replace_prepaid_check": (
        EventRule("prepaid_check", "created"),
        EventRule("prepaid_check", "replaced", role="child"),
        EventRule("task", "created", min_count=0, max_count=1, role="child"),
        EventRule("task", "cancelled", min_count=0, max_count=1, role="child"),
        EventRule("task_reminder", "created", min_count=0, max_count=1, role="child"),
        EventRule("task_reminder", "dismissed", min_count=0, max_count=1, role="child"),
    ),
    "create_late_fee_policy": (
        EventRule("late_fee_policy_version", "created"),
        EventRule("late_fee_policy_version", "superseded", min_count=0, max_count=1, role="child"),
        EventRule("late_fee_policy_version", "voided", min_count=0, max_count=1, role="child"),
    ),
    "void_late_fee_policy": (EventRule("late_fee_policy_version", "voided"),),
    "assess_late_fee": (EventRule("late_fee_assessment", "created"),),
    "auto_assess_late_fees": (
        EventRule("late_fee_assessment", "created", min_count=0, max_count=None, role="child"),
    ),
    "waive_late_fee": (
        EventRule("late_fee_waiver", "created"),
        EventRule("late_fee_assessment", "updated", min_count=0, max_count=1, role="child"),
    ),
    "void_late_fee_assessment": (EventRule("late_fee_assessment", "voided"),),
    "create_lease_late_fee_waiver": (EventRule("late_fee_lease_waiver", "created"),),
    "revoke_lease_late_fee_waiver": (EventRule("late_fee_lease_waiver", "revoked"),),
    "record_late_fee_receipt": (
        EventRule("late_fee_receipt", "created"),
        EventRule(
            "late_fee_receipt_allocation", "created", min_count=1, max_count=None, role="child"
        ),
        EventRule("late_fee_assessment", "updated", min_count=0, max_count=None, role="child"),
    ),
    "record_combined_receipt": (
        EventRule("rent_receipt", "created", min_count=0, max_count=1, role="child"),
        EventRule("rent_receipt_allocation", "created", min_count=0, max_count=None, role="child"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
        EventRule("late_fee_receipt", "created", min_count=0, max_count=1, role="child"),
        EventRule(
            "late_fee_receipt_allocation", "created", min_count=0, max_count=None, role="child"
        ),
        EventRule("late_fee_assessment", "updated", min_count=0, max_count=None, role="child"),
    ),
    "void_late_fee_receipt": (
        EventRule("late_fee_receipt", "voided"),
        EventRule("late_fee_assessment", "updated", min_count=0, max_count=None, role="child"),
    ),
    "apply_provider_payment_outcome": (
        EventRule("rent_receipt", "created", min_count=0, max_count=None, role="child"),
        EventRule("rent_receipt_allocation", "created", min_count=0, max_count=None, role="child"),
        EventRule("rent_expectation", "updated", min_count=0, max_count=None, role="child"),
        EventRule("rent_receipt", "voided", min_count=0, max_count=None, role="child"),
        EventRule("rent_receipt", "returned_nsf", min_count=0, max_count=None, role="child"),
    ),
}

_EXPENSE_EVENTS: dict[str, tuple[EventRule, ...]] = {
    "record_expense": (EventRule("expense", "created"),),
    "patch_expense": (EventRule("expense", "updated"),),
    "void_expense": (EventRule("expense", "voided"),),
    "record_refund": (
        EventRule("expense_refund", "created"),
        EventRule("expense", "updated", min_count=0, max_count=1, role="child"),
    ),
    "void_refund": (
        EventRule("expense_refund", "voided"),
        EventRule("expense", "updated", min_count=0, max_count=1, role="child"),
    ),
}

_DEPOSIT_EVENTS: dict[str, tuple[EventRule, ...]] = {
    "create_account": (EventRule("security_deposit_account", "created"),),
    "record_receipt": (EventRule("security_deposit_receipt", "created"),),
    "void_receipt": (EventRule("security_deposit_receipt", "voided"),),
    "create_settlement": (
        EventRule("security_deposit_settlement", "created"),
        EventRule(
            "security_deposit_deduction", "created", min_count=0, max_count=None, role="child"
        ),
        EventRule("security_deposit_credit", "created", min_count=0, max_count=None, role="child"),
        EventRule(
            "security_deposit_deduction_source",
            "snapshotted",
            min_count=0,
            max_count=None,
            role="child",
        ),
    ),
    "patch_settlement": (EventRule("security_deposit_settlement", "updated"),),
    "add_deduction": (EventRule("security_deposit_deduction", "created"),),
    "update_deduction": (EventRule("security_deposit_deduction", "updated"),),
    "delete_deduction": (
        EventRule("security_deposit_deduction", "deleted"),
        EventRule(
            "security_deposit_deduction_source",
            "deleted",
            min_count=0,
            max_count=None,
            role="child",
        ),
    ),
    "add_credit": (EventRule("security_deposit_credit", "created"),),
    "update_credit": (EventRule("security_deposit_credit", "updated"),),
    "delete_credit": (EventRule("security_deposit_credit", "deleted"),),
    "add_deduction_source": (EventRule("security_deposit_deduction_source", "created"),),
    "delete_deduction_source": (EventRule("security_deposit_deduction_source", "deleted"),),
    "approve_settlement": (
        EventRule("security_deposit_settlement", "approved"),
        EventRule(
            "security_deposit_deduction_source",
            "snapshotted",
            min_count=0,
            max_count=None,
            role="child",
        ),
    ),
    "record_refund": (EventRule("security_deposit_refund", "created"),),
    "void_refund": (EventRule("security_deposit_refund", "voided"),),
    "complete_settlement": (EventRule("security_deposit_settlement", "completed"),),
    "void_settlement": (
        EventRule("security_deposit_settlement", "voided"),
        EventRule(
            "security_deposit_deduction_source",
            "reversed",
            min_count=0,
            max_count=None,
            role="child",
        ),
    ),
    "return_nsf_receipt": (EventRule("security_deposit_receipt", "returned_nsf"),),
    "carry_over_deposit": (
        EventRule("security_deposit_transfer", "created"),
        EventRule("security_deposit_account", "created", min_count=0, max_count=1, role="child"),
        EventRule("security_deposit_receipt", "created", min_count=0, max_count=1, role="child"),
    ),
    "sync_agreed_amount": (EventRule("security_deposit_account", "updated"),),
    "record_settlement_notice": (EventRule("security_deposit_settlement", "updated"),),
    "record_settlement_dispute": (EventRule("security_deposit_settlement", "updated"),),
    "update_refund_delivery": (EventRule("security_deposit_refund", "updated"),),
}


def _build_specs() -> dict[str, CommandSpec]:
    specs: dict[str, CommandSpec] = {}
    for scope_kind, mapping in (
        ("rent_ledger", _RENT_LEDGER_EVENTS),
        ("expense", _EXPENSE_EVENTS),
        ("deposit_account", _DEPOSIT_EVENTS),
    ):
        for action, rules in mapping.items():
            specs[f"{scope_kind}:{action}"] = CommandSpec(
                action=action,
                scope_kind=scope_kind,
                target_kind=scope_kind,
                is_create=action in {"record_expense", "create_account"},
                noop_policy="allowed",
                noop_events="none",
                event_rules=rules,
            )
    return specs


FINANCE_CORE_COMMAND_SPECS: dict[str, CommandSpec] = _build_specs()
