"""Declarative command specs and brownfield receipt adapter for Finance core."""

from __future__ import annotations

from collections.abc import Mapping

from app.platform.command_history import CommandSpec, CommandVariant, EventRule, ReceiptAdapter


def _biz(
    entity_type: str,
    action: str,
    *,
    min_count: int = 1,
    max_count: int | None = 1,
    owned: bool = True,
) -> EventRule:
    return EventRule(
        entity_type=entity_type,
        action=action,
        min_count=min_count,
        max_count=max_count,
        role="business",
        match_scope="correlated",
        owned=owned,
    )


def _scope_rules(*business_rules: EventRule) -> tuple[EventRule, ...]:
    return (
        EventRule("finance_command_scope", "command_applied", role="chain_snapshot"),
        *business_rules,
    )


def finance_receipt_marker(row: Mapping[str, object]) -> dict[str, object]:
    return {
        key: value
        for key, value in row.items()
        if key not in {"request_json", "response_json", "sequence"}
    }


FINANCE_RECEIPT_ADAPTER = ReceiptAdapter(
    operation_entity_type="finance_command_operation",
    aggregate_key=lambda row: (str(row["scope_kind"]), str(row["scope_id"])),
    aggregate_entity_id=lambda row: str(row["scope_id"]),
    action_key=lambda row: f"{row['scope_kind']}:{row['action']}",
    revision_field="revision",
    marker_snapshot_fn=finance_receipt_marker,
    allow_any_initial=True,
)

# Each entry maps action -> (noop_allowed, business_event_rules).
_RENT_LEDGER_SPECS: dict[str, tuple[bool, tuple[EventRule, ...]]] = {
    "synchronize_expectations": (
        True,
        (
            _biz("rent_expectation", "created", min_count=0, max_count=None),
            _biz("rent_coverage_extension", "created", min_count=0, max_count=None),
        ),
    ),
    "ensure_rent_schedule": (
        True,
        (
            _biz("rent_expectation", "created", min_count=0, max_count=None),
            _biz("rent_coverage_extension", "created", min_count=0, max_count=None),
        ),
    ),
    "record_receipt": (
        False,
        (
            _biz("rent_receipt", "recorded"),
            _biz("rent_receipt_allocation", "created", min_count=1, max_count=None),
        ),
    ),
    "deposit_settlement_ledger_change": (False, ()),
    "void_receipt": (False, (_biz("rent_receipt", "voided"),)),
    "return_nsf": (False, (_biz("rent_receipt", "returned_nsf"),)),
    "void_expectation": (False, (_biz("rent_expectation", "voided"),)),
    "review_timeliness": (False, (_biz("rent_expectation_timeliness_review", "recorded"),)),
    "create_adjustment": (False, (_biz("rent_expectation_adjustment", "created"),)),
    "void_adjustment": (False, (_biz("rent_expectation_adjustment", "voided"),)),
    "apply_credit": (
        False,
        (_biz("rent_receipt_allocation", "created", min_count=1, max_count=None),),
    ),
    "create_prepaid_check": (
        False,
        (
            _biz("prepaid_check", "created"),
            _biz("task", "created", owned=False),
            _biz("task_reminder", "created", owned=False),
        ),
    ),
    "deposit_prepaid_check": (
        False,
        (
            _biz("prepaid_check", "deposited"),
            _biz("rent_receipt", "recorded", min_count=0, max_count=1),
            _biz("rent_receipt_allocation", "created", min_count=0, max_count=None),
            _biz("task", "status_changed", min_count=0, max_count=1, owned=False),
            _biz("task", "task_waiting_cleared", min_count=0, max_count=1, owned=False),
            _biz("task_reminder", "dismissed", min_count=0, max_count=None, owned=False),
        ),
    ),
    "return_prepaid_check": (
        False,
        (
            _biz("prepaid_check", "returned"),
            _biz("rent_receipt", "voided"),
            _biz("task", "status_changed", min_count=0, max_count=1, owned=False),
            _biz("task", "task_waiting_cleared", min_count=0, max_count=1, owned=False),
            _biz("task_reminder", "dismissed", min_count=0, max_count=None, owned=False),
        ),
    ),
    "void_prepaid_check": (
        False,
        (
            _biz("prepaid_check", "voided"),
            _biz("task", "status_changed", min_count=0, max_count=1, owned=False),
            _biz("task", "task_waiting_cleared", min_count=0, max_count=1, owned=False),
            _biz("task_reminder", "dismissed", min_count=0, max_count=None, owned=False),
        ),
    ),
    "replace_prepaid_check": (
        False,
        (
            _biz("prepaid_check", "created"),
            _biz("prepaid_check", "replaced"),
            _biz("task", "created", owned=False),
            _biz("task_reminder", "created", owned=False),
        ),
    ),
    "create_late_fee_policy": (
        False,
        (
            _biz("late_fee_policy_version", "created"),
            _biz("late_fee_policy_version", "superseded", min_count=0, max_count=1),
            _biz("late_fee_policy_version", "voided", min_count=0, max_count=1),
        ),
    ),
    "void_late_fee_policy": (False, (_biz("late_fee_policy_version", "voided"),)),
    "assess_late_fee": (False, (_biz("late_fee_assessment", "assessed"),)),
    "auto_assess_late_fees": (
        True,
        (_biz("late_fee_assessment", "auto_assessed", min_count=1, max_count=None),),
    ),
    "waive_late_fee": (False, (_biz("late_fee_waiver", "recorded"),)),
    "void_late_fee_assessment": (False, (_biz("late_fee_assessment", "voided"),)),
    "create_lease_late_fee_waiver": (
        False,
        (
            _biz("late_fee_lease_waiver", "created"),
            _biz("late_fee_waiver", "recorded", min_count=0, max_count=None),
        ),
    ),
    "revoke_lease_late_fee_waiver": (False, (_biz("late_fee_lease_waiver", "revoked"),)),
    "record_late_fee_receipt": (
        False,
        (
            _biz("late_fee_receipt", "recorded"),
            _biz("late_fee_receipt_allocation", "created", min_count=1, max_count=None),
        ),
    ),
    "record_combined_receipt": (
        False,
        (
            _biz("rent_receipt", "recorded"),
            _biz("rent_receipt_allocation", "created", min_count=1, max_count=None),
            _biz("late_fee_receipt", "recorded"),
            _biz("late_fee_receipt_allocation", "created", min_count=1, max_count=None),
        ),
    ),
    "void_late_fee_receipt": (False, (_biz("late_fee_receipt", "voided"),)),
    "apply_provider_payment_outcome": (
        True,
        (
            _biz("rent_receipt", "recorded", min_count=0, max_count=None),
            _biz("rent_receipt_allocation", "created", min_count=0, max_count=None),
            _biz("rent_receipt", "voided", min_count=0, max_count=None),
            _biz("rent_receipt", "returned_nsf", min_count=0, max_count=None),
            _biz("late_fee_receipt", "recorded", min_count=0, max_count=None),
            _biz("late_fee_receipt_allocation", "created", min_count=0, max_count=None),
            _biz("late_fee_receipt", "voided", min_count=0, max_count=None),
        ),
    ),
}

_EXPENSE_SPECS: dict[str, tuple[bool, tuple[EventRule, ...]]] = {
    "record_expense": (False, (_biz("expense", "recorded"),)),
    "patch_expense": (True, (_biz("expense", "updated"),)),
    "void_expense": (False, (_biz("expense", "voided"),)),
    "record_refund": (False, (_biz("expense_refund", "recorded"),)),
    "void_refund": (False, (_biz("expense_refund", "voided"),)),
}

_DEPOSIT_SPECS: dict[str, tuple[bool, tuple[EventRule, ...]]] = {
    "create_account": (False, (_biz("security_deposit_account", "created"),)),
    "record_receipt": (False, (_biz("security_deposit_receipt", "recorded"),)),
    "void_receipt": (False, (_biz("security_deposit_receipt", "voided"),)),
    "create_settlement": (
        False,
        (
            _biz("security_deposit_settlement", "draft_created"),
            _biz("security_deposit_deduction", "created", min_count=0, max_count=None),
            _biz("security_deposit_credit", "created", min_count=0, max_count=None),
            _biz("security_deposit_deduction_source", "created", min_count=0, max_count=None),
        ),
    ),
    "patch_settlement": (True, (_biz("security_deposit_settlement", "updated"),)),
    "add_deduction": (False, (_biz("security_deposit_deduction", "created"),)),
    "update_deduction": (True, (_biz("security_deposit_deduction", "updated"),)),
    "delete_deduction": (
        False,
        (
            _biz("security_deposit_deduction", "deleted"),
            _biz("security_deposit_deduction_source", "deleted", min_count=0, max_count=None),
        ),
    ),
    "add_credit": (False, (_biz("security_deposit_credit", "created"),)),
    "update_credit": (True, (_biz("security_deposit_credit", "updated"),)),
    "delete_credit": (False, (_biz("security_deposit_credit", "deleted"),)),
    "add_deduction_source": (False, (_biz("security_deposit_deduction_source", "created"),)),
    "delete_deduction_source": (False, (_biz("security_deposit_deduction_source", "deleted"),)),
    "approve_settlement": (
        False,
        (
            _biz("security_deposit_settlement", "approved"),
            _biz("security_deposit_deduction_source", "snapshotted", min_count=0, max_count=None),
        ),
    ),
    "record_refund": (False, (_biz("security_deposit_refund", "recorded"),)),
    "void_refund": (False, (_biz("security_deposit_refund", "voided"),)),
    "complete_settlement": (False, (_biz("security_deposit_settlement", "completed"),)),
    "void_settlement": (
        False,
        (
            _biz("security_deposit_settlement", "voided"),
            _biz("security_deposit_deduction_source", "reversed", min_count=0, max_count=None),
        ),
    ),
    "return_nsf_receipt": (False, (_biz("security_deposit_receipt", "returned_nsf"),)),
    "advance_carryover_predecessor": (False, ()),
    "void_deposit_transfer": (False, (_biz("security_deposit_transfer", "voided"),)),
    "carry_over_deposit": (False, (_biz("security_deposit_transfer", "created"),)),
    "sync_agreed_amount": (True, (_biz("security_deposit_account", "agreed_amount_synced"),)),
    "record_settlement_notice": (
        True,
        (_biz("security_deposit_settlement", "notice_recorded"),),
    ),
    "record_settlement_dispute": (
        True,
        (_biz("security_deposit_settlement", "dispute_updated"),),
    ),
    "update_refund_delivery": (True, (_biz("security_deposit_refund", "delivery_updated"),)),
}


def _build_specs() -> dict[str, CommandSpec]:
    specs: dict[str, CommandSpec] = {}
    for scope_kind, mapping in (
        ("rent_ledger", _RENT_LEDGER_SPECS),
        ("expense", _EXPENSE_SPECS),
        ("deposit_account", _DEPOSIT_SPECS),
    ):
        for action, (noop_allowed, rules) in mapping.items():
            specs[f"{scope_kind}:{action}"] = CommandSpec(
                action=action,
                is_create=action in {"record_expense", "create_account"},
                noop_policy="allowed" if noop_allowed else "never",
                noop_events="unchanged_chain_snapshot" if noop_allowed else "none",
                event_rules=_scope_rules(*rules),
                variants=(
                    CommandVariant(
                        name="fully_unapplied_receipt",
                        matcher=lambda ctx: (
                            ctx.request["payload"].get("allow_unapplied_credit") is True
                            and not ctx.request["payload"].get("allocations")
                        ),
                        event_rules=_scope_rules(_biz("rent_receipt", "recorded")),
                    ),
                )
                if action == "record_receipt"
                else (),
            )
    return specs


FINANCE_CORE_COMMAND_SPECS: dict[str, CommandSpec] = _build_specs()
FINANCE_SCOPE_ACTIONS: dict[str, frozenset[str]] = {
    "rent_ledger": frozenset(_RENT_LEDGER_SPECS),
    "expense": frozenset(_EXPENSE_SPECS),
    "deposit_account": frozenset(_DEPOSIT_SPECS),
}
FINANCE_TRACKED_ENTITY_TYPES: tuple[str, ...] = tuple(
    sorted(
        {
            rule.entity_type
            for spec in FINANCE_CORE_COMMAND_SPECS.values()
            for rule in spec.all_event_rules()
        }
    )
)
