"""Independent same-snapshot Money reconciliation against MoneySummaryService."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select, text

from app.modules.audit.infrastructure.read_marker import SQLiteAuditReadMarker
from app.modules.exports.application.ports import SnapshotContext
from app.modules.exports.application.reader_helpers import (
    assert_modules_readable,
    chunked_ids,
    local_day_iso,
    parse_as_of_utc,
)
from app.modules.exports.domain.formatting import ExportSerializationError, format_usd_cents
from app.modules.exports.domain.package_docs import FinancialSummarySection
from app.modules.finance.application.money_models import Metric, MoneyQuery
from app.modules.finance.application.money_snapshot import summary_on_snapshot
from app.modules.finance.infrastructure.export_money_rows import (
    AccountDepositTotals,
    MoneyExportAccumulator,
)
from app.modules.finance.infrastructure.money_unit_of_work import (
    SQLiteMoneyReadTransaction,
    _local_date,
)
from app.modules.leases.infrastructure.location_relation import SQLiteLeaseLocationRelation
from app.modules.portfolio.infrastructure.location_relations import (
    SQLitePortfolioLocationRelations,
)

MAX_WINDOW_INCLUSIVE_DAYS = 3660
MAX_PROPERTIES_PER_BATCH = 100


def _money_str_to_cents(value: str) -> int:
    return int((Decimal(value) * Decimal(100)).to_integral_exact())


def register_property_local_date(connection) -> None:
    """Register Finance's deterministic property_local_date SQLite UDF on the pinned handle."""
    dbapi = getattr(connection, "connection", None)
    raw = getattr(dbapi, "driver_connection", dbapi)
    if raw is not None and hasattr(raw, "create_function"):
        raw.create_function("property_local_date", 2, _local_date, deterministic=True)


def build_date_windows(
    min_day: str | None,
    max_day: str | None,
    *,
    fallback_day: str,
) -> list[tuple[str, str]]:
    """Partition [min_day, max_day] into disjoint inclusive windows of <= 3,660 days."""
    if min_day is None or max_day is None:
        return [(fallback_day, fallback_day)]
    start = date.fromisoformat(min_day)
    end = date.fromisoformat(max_day)
    if end < start:
        raise ExportSerializationError(
            "money_reconciliation_failed",
            "Retained financial activity date bounds are inverted.",
        )
    windows: list[tuple[str, str]] = []
    cursor = start
    step = timedelta(days=MAX_WINDOW_INCLUSIVE_DAYS - 1)
    while cursor <= end:
        window_end = min(end, cursor + step)
        windows.append((cursor.isoformat(), window_end.isoformat()))
        cursor = window_end + timedelta(days=1)
    return windows


@dataclass
class _FinanceTotals:
    rent_received_cents: int = 0
    rent_received_count: int = 0
    late_fees_received_cents: int = 0
    late_fee_receipt_count: int = 0
    operating_receipts_cents: int = 0
    expenses_paid_cents: int = 0
    expense_count: int = 0
    expense_refunds_cents: int = 0
    expense_refund_count: int = 0
    net_expenses_cents: int = 0
    operating_remainder_cents: int = 0
    operating_receipts_less_net_expenses_cents: int = 0
    period_deposit_receipts_cents: int = 0
    period_deposit_refunds_cents: int = 0
    period_settlement_credits_cents: int = 0
    period_settlement_deductions_cents: int = 0
    current_deposit_receipts_cents: int = 0
    current_deposit_refunds_cents: int = 0
    current_deposit_credits_cents: int = 0
    current_deposit_deductions_cents: int = 0
    positive_obligations_cents: int = 0
    negative_obligations_cents: int = 0
    net_obligation_cents: int = 0
    negative_account_count: int = 0
    unresolved_account_count: int = 0
    outstanding_rent_cents: int = 0
    outstanding_rent_count: int = 0
    outstanding_fees_cents: int = 0
    outstanding_fees_count: int = 0
    accounts: dict[str, AccountDepositTotals] = field(default_factory=dict)


def _accumulate_period_summary(target: _FinanceTotals, summary) -> None:
    op = summary.operating
    act = summary.deposit_activity
    target.rent_received_cents += _money_str_to_cents(op.rent_received)
    target.rent_received_count += op.rent_receipt_count
    target.late_fees_received_cents += _money_str_to_cents(op.late_fees_received)
    target.late_fee_receipt_count += op.late_fee_receipt_count
    target.operating_receipts_cents += _money_str_to_cents(op.operating_receipts)
    target.expenses_paid_cents += _money_str_to_cents(op.expenses_paid)
    target.expense_count += op.expense_count
    target.expense_refunds_cents += _money_str_to_cents(op.expense_refunds_received)
    target.expense_refund_count += op.expense_refund_count
    target.net_expenses_cents += _money_str_to_cents(op.net_recorded_expenses)
    target.operating_remainder_cents += _money_str_to_cents(op.operating_remainder)
    target.operating_receipts_less_net_expenses_cents += _money_str_to_cents(
        op.operating_receipts_less_net_expenses
    )
    target.period_deposit_receipts_cents += _money_str_to_cents(act.deposit_receipts)
    target.period_deposit_refunds_cents += _money_str_to_cents(act.deposit_refunds)
    target.period_settlement_credits_cents += _money_str_to_cents(act.settlement_credits)
    target.period_settlement_deductions_cents += _money_str_to_cents(act.settlement_deductions)


def _accumulate_point_in_time(
    target: _FinanceTotals,
    summary,
    tx: SQLiteMoneyReadTransaction,
    batch_query: MoneyQuery,
    as_of_iso: str,
) -> None:
    obs = summary.deposit_obligations
    metrics_by_key = {item.metric: item.amount for item in summary.metrics}
    target.positive_obligations_cents += _money_str_to_cents(obs.positive_obligations)
    target.negative_obligations_cents += _money_str_to_cents(obs.negative_reconciliation_amount)
    target.net_obligation_cents += _money_str_to_cents(obs.net_recorded_obligation)
    target.negative_account_count += obs.negative_account_count
    target.unresolved_account_count += obs.unresolved_account_count
    target.current_deposit_receipts_cents += _money_str_to_cents(
        metrics_by_key[Metric.CURRENT_RECEIPTS]
    )
    target.current_deposit_refunds_cents += _money_str_to_cents(
        metrics_by_key[Metric.CURRENT_REFUNDS]
    )
    target.current_deposit_credits_cents += _money_str_to_cents(
        metrics_by_key[Metric.CURRENT_CREDITS]
    )
    target.current_deposit_deductions_cents += _money_str_to_cents(
        metrics_by_key[Metric.CURRENT_DEDUCTIONS]
    )

    out = tx.outstanding_totals(batch_query, as_of_iso)
    target.outstanding_rent_cents += out["rent"].amount_minor
    target.outstanding_rent_count += out["rent"].record_count
    target.outstanding_fees_cents += out["fees"].amount_minor
    target.outstanding_fees_count += out["fees"].record_count

    acct_cte = tx._accounts(batch_query)
    acct_rows = tx.connection.execute(
        select(
            acct_cte.c.account_id,
            acct_cte.c.receipts,
            acct_cte.c.refunds,
            acct_cte.c.credits,
            acct_cte.c.deductions,
            acct_cte.c.obligation,
        )
    ).mappings()
    for row in acct_rows:
        target.accounts[str(row["account_id"])] = AccountDepositTotals(
            receipts=int(row["receipts"] or 0),
            refunds=int(row["refunds"] or 0),
            credits=int(row["credits"] or 0),
            deductions=int(row["deductions"] or 0),
            obligation=int(row["obligation"] or 0),
        )


def _discover_retained_date_bounds(connection) -> tuple[str | None, str | None]:
    row = connection.execute(
        text(
            "SELECT MIN(d), MAX(d) FROM ("
            "SELECT received_on AS d FROM rent_receipts WHERE voided_at IS NULL "
            "UNION ALL SELECT received_on FROM late_fee_receipts WHERE voided_at IS NULL "
            "UNION ALL SELECT paid_on FROM expenses WHERE voided_at IS NULL "
            "UNION ALL SELECT f.received_on FROM expense_refunds f "
            "JOIN expenses e ON e.id = f.expense_id WHERE f.voided_at IS NULL AND e.voided_at IS NULL "
            "UNION ALL SELECT received_on FROM security_deposit_receipts WHERE voided_at IS NULL "
            "UNION ALL SELECT paid_on FROM security_deposit_refunds WHERE voided_at IS NULL "
            "UNION ALL SELECT property_local_date(st.approved_at, p.time_zone) "
            "FROM security_deposit_settlements st "
            "JOIN security_deposit_accounts a ON a.id = st.account_id "
            "JOIN properties p ON p.id = a.property_id "
            "WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL "
            "UNION ALL SELECT transferred_on FROM security_deposit_transfers WHERE voided_at IS NULL"
            ")"
        )
    ).one()
    return (
        str(row[0]) if row[0] is not None else None,
        str(row[1]) if row[1] is not None else None,
    )


def _assert_extended_financial_integrity(connection) -> None:
    """Fail closed on orphan/non-USD sources outside MoneySummaryService and inconsistent deposit funding."""
    orphan_or_currency = connection.execute(
        text(
            "SELECT id FROM ("
            "SELECT e.id FROM rent_expectations e "
            "LEFT JOIN leases l ON l.id = e.lease_id "
            "LEFT JOIN spaces s ON s.id = l.space_id "
            "LEFT JOIN properties p ON p.id = s.property_id "
            "WHERE e.voided_at IS NULL AND (p.id IS NULL OR e.currency_code != 'USD') "
            "UNION ALL "
            "SELECT a.id FROM late_fee_assessments a "
            "LEFT JOIN rent_expectations e ON e.id = a.rent_expectation_id "
            "LEFT JOIN leases l ON l.id = a.lease_id "
            "LEFT JOIN spaces s ON s.id = l.space_id "
            "LEFT JOIN properties p ON p.id = s.property_id "
            "WHERE a.voided_at IS NULL AND (p.id IS NULL OR e.id IS NULL OR a.currency_code != 'USD') "
            "UNION ALL "
            "SELECT c.id FROM prepaid_checks c "
            "LEFT JOIN rent_expectations e ON e.id = c.expectation_id "
            "LEFT JOIN leases l ON l.id = c.lease_id "
            "LEFT JOIN spaces s ON s.id = l.space_id "
            "LEFT JOIN properties p ON p.id = s.property_id "
            "WHERE c.status = 'scheduled' AND (p.id IS NULL OR e.id IS NULL OR c.currency_code != 'USD') "
            "UNION ALL "
            "SELECT tr.id FROM security_deposit_transfers tr "
            "LEFT JOIN security_deposit_accounts fa ON fa.id = tr.from_account_id "
            "LEFT JOIN properties fp ON fp.id = fa.property_id "
            "LEFT JOIN security_deposit_accounts ta ON ta.id = tr.to_account_id "
            "LEFT JOIN properties tp ON tp.id = ta.property_id "
            "WHERE tr.voided_at IS NULL AND ("
            "fp.id IS NULL OR tp.id IS NULL OR tr.from_account_id = tr.to_account_id "
            "OR tr.currency_code != 'USD')"
            ") LIMIT 1"
        )
    ).first()
    if orphan_or_currency is not None:
        raise ExportSerializationError(
            "money_reconciliation_failed",
            "Active financial source has an orphan reference or unsupported currency.",
        )

    funding_defect = connection.execute(
        text(
            "SELECT id FROM ("
            "SELECT sds.id FROM security_deposit_deduction_sources sds "
            "JOIN security_deposit_deductions dd ON dd.id = sds.deduction_id "
            "JOIN security_deposit_settlements st ON st.id = dd.settlement_id "
            "LEFT JOIN late_fee_receipts r ON r.id = sds.applied_late_fee_receipt_id "
            "WHERE sds.applied_late_fee_receipt_id IS NOT NULL AND ("
            "(st.status IN ('approved', 'completed') AND sds.application_status = 'applied' "
            "AND (r.id IS NULL OR r.voided_at IS NOT NULL OR r.amount_minor > dd.amount_minor)) "
            "OR (st.status IN ('draft', 'voided') AND r.id IS NOT NULL AND r.voided_at IS NULL)) "
            "UNION ALL "
            "SELECT sds.id FROM security_deposit_deduction_sources sds "
            "JOIN security_deposit_deductions dd ON dd.id = sds.deduction_id "
            "JOIN security_deposit_settlements st ON st.id = dd.settlement_id "
            "LEFT JOIN rent_expectation_adjustments adj ON adj.id = sds.applied_rent_adjustment_id "
            "WHERE sds.applied_rent_adjustment_id IS NOT NULL AND ("
            "(st.status IN ('approved', 'completed') AND sds.application_status = 'applied' "
            "AND (adj.id IS NULL OR adj.voided_at IS NOT NULL OR adj.amount_minor > dd.amount_minor)) "
            "OR (st.status IN ('draft', 'voided') AND adj.id IS NOT NULL AND adj.voided_at IS NULL)) "
            "UNION ALL "
            "SELECT MIN(id) AS id FROM security_deposit_deduction_sources "
            "WHERE applied_late_fee_receipt_id IS NOT NULL "
            "GROUP BY applied_late_fee_receipt_id HAVING COUNT(*) > 1 "
            "UNION ALL "
            "SELECT MIN(id) AS id FROM security_deposit_deduction_sources "
            "WHERE applied_rent_adjustment_id IS NOT NULL "
            "GROUP BY applied_rent_adjustment_id HAVING COUNT(*) > 1"
            ") LIMIT 1"
        )
    ).first()
    if funding_defect is not None:
        raise ExportSerializationError(
            "money_reconciliation_failed",
            "Inconsistent security deposit ledger funding detected.",
        )


def _independent_auxiliary_checks(
    connection,
    as_of_dt: datetime,
) -> tuple[int, int, int, int, int, int, int]:
    """Verify internal fee funding, unapplied credits, scheduled rent & checks independently."""
    internal_fees = int(
        connection.execute(
            text(
                "SELECT COALESCE(SUM(r.amount_minor), 0) FROM late_fee_receipts r "
                "WHERE r.voided_at IS NULL AND EXISTS ("
                "SELECT 1 FROM security_deposit_deduction_sources sds "
                "JOIN security_deposit_deductions dd ON dd.id = sds.deduction_id "
                "JOIN security_deposit_settlements st ON st.id = dd.settlement_id "
                "WHERE sds.applied_late_fee_receipt_id = r.id "
                "AND sds.application_status = 'applied' "
                "AND st.status IN ('approved', 'completed'))"
            )
        ).scalar_one()
    )
    unapplied_rent = int(
        connection.execute(
            text(
                "SELECT COALESCE(SUM(MAX(0, r.amount_minor - COALESCE(al.used, 0))), 0) "
                "FROM rent_receipts r "
                "LEFT JOIN (SELECT receipt_id, SUM(amount_minor) AS used "
                "FROM rent_receipt_allocations GROUP BY receipt_id) al ON al.receipt_id = r.id "
                "WHERE r.voided_at IS NULL"
            )
        ).scalar_one()
    )
    unapplied_fees = int(
        connection.execute(
            text(
                "SELECT COALESCE(SUM(MAX(0, r.amount_minor - COALESCE(al.used, 0))), 0) "
                "FROM late_fee_receipts r "
                "LEFT JOIN (SELECT receipt_id, SUM(amount_minor) AS used "
                "FROM late_fee_receipt_allocations GROUP BY receipt_id) al ON al.receipt_id = r.id "
                "WHERE r.voided_at IS NULL"
            )
        ).scalar_one()
    )
    scheduled_checks = int(
        connection.execute(
            text(
                "SELECT COALESCE(SUM(amount_minor), 0) FROM prepaid_checks WHERE status = 'scheduled'"
            )
        ).scalar_one()
    )
    # Future scheduled rent remaining (exact property-local day check in Python)
    future_rent = 0
    exp_rows = (
        connection.execute(
            text(
                "SELECT e.id, e.due_on, e.expected_amount_minor, p.time_zone, "
                "COALESCE(al.used, 0) AS used "
                "FROM rent_expectations e "
                "JOIN leases l ON l.id = e.lease_id "
                "JOIN spaces s ON s.id = l.space_id "
                "JOIN properties p ON p.id = s.property_id "
                "LEFT JOIN (SELECT a.expectation_id, SUM(a.amount_minor) AS used "
                "FROM rent_receipt_allocations a JOIN rent_receipts r ON r.id = a.receipt_id "
                "WHERE r.voided_at IS NULL GROUP BY a.expectation_id) al ON al.expectation_id = e.id "
                "WHERE e.voided_at IS NULL"
            )
        )
        .mappings()
        .all()
    )
    if exp_rows:
        adj_rows = (
            connection.execute(
                text(
                    "SELECT expectation_id, adjustment_kind, amount_minor, effective_on "
                    "FROM rent_expectation_adjustments WHERE voided_at IS NULL"
                )
            )
            .mappings()
            .all()
        )
        adj_map: dict[str, list] = {}
        for adj in adj_rows:
            adj_map.setdefault(str(adj["expectation_id"]), []).append(adj)
        tz_days: dict[str, str] = {}
        for exp in exp_rows:
            tz = str(exp["time_zone"])
            today = tz_days.setdefault(tz, local_day_iso(as_of_dt, tz))
            if str(exp["due_on"]) <= today:
                continue
            net_adj = sum(
                int(a["amount_minor"])
                if str(a["adjustment_kind"]) == "charge"
                else -int(a["amount_minor"])
                for a in adj_map.get(str(exp["id"]), ())
                if str(a["effective_on"]) <= today
            )
            future_rent += max(0, int(exp["expected_amount_minor"]) + net_adj - int(exp["used"]))

    credit_items = int(
        connection.execute(
            text(
                "SELECT COUNT(*) FROM security_deposit_credits cr "
                "JOIN security_deposit_settlements st ON st.id = cr.settlement_id "
                "WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL"
            )
        ).scalar_one()
    )
    deduction_items = int(
        connection.execute(
            text(
                "SELECT COUNT(*) FROM security_deposit_deductions dd "
                "JOIN security_deposit_settlements st ON st.id = dd.settlement_id "
                "WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL"
            )
        ).scalar_one()
    )
    return (
        internal_fees,
        unapplied_rent,
        unapplied_fees,
        scheduled_checks,
        future_rent,
        credit_items,
        deduction_items,
    )


def _assert_eq(label: str, exported_val: int, finance_val: int) -> None:
    if exported_val != finance_val:
        raise ExportSerializationError(
            "money_reconciliation_failed",
            f"Financial reconciliation mismatch for {label}.",
        )


def _verify_all_invariants(
    exported: MoneyExportAccumulator,
    finance: _FinanceTotals,
    aux: tuple[int, int, int, int, int, int, int],
) -> None:
    if exported.duplicate_key_detected or exported.row_count != len(exported.seen_keys):
        raise ExportSerializationError(
            "money_reconciliation_failed",
            "Duplicate financial activity keys detected during export reconciliation.",
        )
    (
        internal_fees,
        unapplied_rent,
        unapplied_fees,
        scheduled_checks,
        future_rent,
        credit_items,
        deduction_items,
    ) = aux

    # Operating receipts, expenses & external vs internal fee funding
    _assert_eq("rent_received", exported.rent_received_cents, finance.rent_received_cents)
    _assert_eq("rent_received_count", exported.rent_received_count, finance.rent_received_count)
    _assert_eq(
        "fee_received", exported.fee_received_recorded_cents, finance.late_fees_received_cents
    )
    _assert_eq("fee_received_count", exported.fee_received_count, finance.late_fee_receipt_count)
    _assert_eq(
        "operating_receipts",
        exported.rent_received_cents + exported.fee_received_recorded_cents,
        finance.operating_receipts_cents,
    )
    _assert_eq("expenses_paid", exported.expenses_paid_cents, finance.expenses_paid_cents)
    _assert_eq("expenses_paid_count", exported.expenses_paid_count, finance.expense_count)
    _assert_eq("expense_refunds", exported.expense_refunds_cents, finance.expense_refunds_cents)
    _assert_eq(
        "expense_refunds_count", exported.expense_refunds_count, finance.expense_refund_count
    )
    net_exp = exported.expenses_paid_cents - exported.expense_refunds_cents
    _assert_eq("net_expenses", net_exp, finance.net_expenses_cents)
    _assert_eq(
        "rent_less_net_expenses",
        exported.rent_received_cents - net_exp,
        finance.operating_remainder_cents,
    )
    _assert_eq(
        "operating_receipts_less_net_expenses",
        exported.rent_received_cents + exported.fee_received_recorded_cents - net_exp,
        finance.operating_receipts_less_net_expenses_cents,
    )
    _assert_eq("internal_funded_fees", exported.fee_received_internal_cents, internal_fees)
    _assert_eq(
        "fee_external_plus_internal",
        exported.fee_received_external_cents + exported.fee_received_internal_cents,
        exported.fee_received_recorded_cents,
    )
    _assert_eq(
        "net_cash_movement",
        exported.total_net_movement_cents,
        exported.total_money_in_cents - exported.total_money_out_cents,
    )

    # Outstanding receivables, scheduled rent, unapplied credits & scheduled checks
    _assert_eq(
        "outstanding_rent", exported.rent_due_outstanding_cents, finance.outstanding_rent_cents
    )
    _assert_eq(
        "outstanding_rent_count", exported.rent_due_open_count, finance.outstanding_rent_count
    )
    _assert_eq(
        "outstanding_fees", exported.fee_assessed_outstanding_cents, finance.outstanding_fees_cents
    )
    _assert_eq(
        "outstanding_fees_count", exported.fee_assessed_open_count, finance.outstanding_fees_count
    )
    _assert_eq("future_scheduled_rent", exported.future_scheduled_rent_cents, future_rent)
    _assert_eq("unapplied_rent_credit", exported.unapplied_rent_credit_cents, unapplied_rent)
    _assert_eq("unapplied_fee_credit", exported.unapplied_fee_credit_cents, unapplied_fees)
    _assert_eq("scheduled_checks", exported.scheduled_check_cents, scheduled_checks)

    # Security deposits & transfer cancellation (portfolio-wide and per-account)
    _assert_eq(
        "deposit_receipts", exported.deposit_receipts_cents, finance.current_deposit_receipts_cents
    )
    _assert_eq(
        "deposit_receipts_period",
        exported.deposit_receipts_cents,
        finance.period_deposit_receipts_cents,
    )
    _assert_eq(
        "deposit_refunds", exported.deposit_refunds_cents, finance.current_deposit_refunds_cents
    )
    _assert_eq(
        "deposit_refunds_period",
        exported.deposit_refunds_cents,
        finance.period_deposit_refunds_cents,
    )
    _assert_eq(
        "deposit_credits", exported.deposit_credits_cents, finance.current_deposit_credits_cents
    )
    _assert_eq(
        "deposit_credits_period",
        exported.deposit_credits_cents,
        finance.period_settlement_credits_cents,
    )
    _assert_eq("deposit_credit_items", exported.deposit_credits_count, credit_items)
    _assert_eq(
        "deposit_deductions",
        exported.deposit_deductions_cents,
        finance.current_deposit_deductions_cents,
    )
    _assert_eq(
        "deposit_deductions_period",
        exported.deposit_deductions_cents,
        finance.period_settlement_deductions_cents,
    )
    _assert_eq("deposit_deduction_items", exported.deposit_deductions_count, deduction_items)
    _assert_eq(
        "transfer_portfolio_cancellation",
        exported.transfer_source_obligation_cents + exported.transfer_dest_obligation_cents,
        0,
    )
    _verify_per_account_deposits(exported, finance)
    pos_exported = sum(v.obligation for v in exported.account_totals.values() if v.obligation > 0)
    neg_exported = sum(v.obligation for v in exported.account_totals.values() if v.obligation < 0)
    net_exported = sum(v.obligation for v in exported.account_totals.values())
    _assert_eq("deposit_positive_obligations", pos_exported, finance.positive_obligations_cents)
    _assert_eq("deposit_negative_obligations", neg_exported, finance.negative_obligations_cents)
    _assert_eq("deposit_net_obligation", net_exported, finance.net_obligation_cents)


def _verify_per_account_deposits(
    exported: MoneyExportAccumulator,
    finance: _FinanceTotals,
) -> None:
    zero = AccountDepositTotals()
    for account_id in sorted(set(exported.account_totals) | set(finance.accounts)):
        exp_acct = exported.account_totals.get(account_id, zero)
        fin_acct = finance.accounts.get(account_id, zero)
        _assert_eq("account_deposit_receipts", exp_acct.receipts, fin_acct.receipts)
        _assert_eq("account_deposit_refunds", exp_acct.refunds, fin_acct.refunds)
        _assert_eq("account_deposit_credits", exp_acct.credits, fin_acct.credits)
        _assert_eq("account_deposit_deductions", exp_acct.deductions, fin_acct.deductions)
        _assert_eq("account_deposit_obligation", exp_acct.obligation, fin_acct.obligation)


def _build_financial_summary(
    exported: MoneyExportAccumulator,
    finance: _FinanceTotals,
    *,
    date_start: str | None,
    date_end: str | None,
    as_of_utc: str,
) -> FinancialSummarySection:
    caveats: list[str] = [
        "Point-in-time balances reflect the snapshot timestamp above; zero deposit obligation "
        "does not by itself confirm settlement completion."
    ]
    if finance.negative_account_count > 0:
        caveats.append(
            f"{finance.negative_account_count} deposit account(s) have a negative obligation "
            "requiring review; positive and negative totals are shown separately."
        )
    if exported.has_coverage_annotations:
        caveats.append(
            "One or more spaces carry operator coverage review notes; coverage gaps are shown "
            "in coverage_status without synthesizing missing records."
        )
    metrics = {
        "Rent received": format_usd_cents(finance.rent_received_cents),
        "Late fees received (recorded)": format_usd_cents(finance.late_fees_received_cents),
        "Late fees received (external)": format_usd_cents(exported.fee_received_external_cents),
        "Late fees received (deposit-funded)": format_usd_cents(
            exported.fee_received_internal_cents
        ),
        "Operating receipts": format_usd_cents(finance.operating_receipts_cents),
        "Expenses paid": format_usd_cents(finance.expenses_paid_cents),
        "Expense refunds received": format_usd_cents(finance.expense_refunds_cents),
        "Net recorded expenses": format_usd_cents(finance.net_expenses_cents),
        "Rent less net expenses": format_usd_cents(finance.operating_remainder_cents),
        "Operating receipts less net expenses": format_usd_cents(
            finance.operating_receipts_less_net_expenses_cents
        ),
        "Current rent outstanding (due/overdue)": format_usd_cents(finance.outstanding_rent_cents),
        "Current assessed late fees outstanding": format_usd_cents(finance.outstanding_fees_cents),
        "Future scheduled rent remaining": format_usd_cents(exported.future_scheduled_rent_cents),
        "Unapplied receipt credits": format_usd_cents(
            exported.unapplied_rent_credit_cents + exported.unapplied_fee_credit_cents
        ),
        "Scheduled undeposited checks": format_usd_cents(exported.scheduled_check_cents),
        "Deposit receipts": format_usd_cents(finance.current_deposit_receipts_cents),
        "Deposit refunds": format_usd_cents(finance.current_deposit_refunds_cents),
        "Approved deposit credits": format_usd_cents(finance.current_deposit_credits_cents),
        "Approved deposit deductions": format_usd_cents(finance.current_deposit_deductions_cents),
        "Deposit obligations (positive accounts)": format_usd_cents(
            finance.positive_obligations_cents
        ),
        "Deposit obligations (negative accounts)": format_usd_cents(
            finance.negative_obligations_cents
        ),
        "Net recorded deposit obligation": format_usd_cents(finance.net_obligation_cents),
    }
    return FinancialSummarySection(
        date_coverage_start=date_start,
        date_coverage_end=date_end,
        as_of_utc=as_of_utc,
        metrics=metrics,
        caveats=tuple(caveats),
    )


def reconcile_money_export(
    connection,
    context: SnapshotContext,
    exported: MoneyExportAccumulator,
) -> FinancialSummarySection:
    """Independently reconcile exported Money rows against Finance on the same snapshot."""
    assert_modules_readable(context, ("finance", "owner_accounting", "portfolio", "leases"))
    as_of_dt = parse_as_of_utc(context.as_of_utc)
    register_property_local_date(connection)

    portfolio_rel = SQLitePortfolioLocationRelations()
    lease_rel = SQLiteLeaseLocationRelation(portfolio_rel)
    tx = SQLiteMoneyReadTransaction(connection, portfolio_rel, lease_rel, SQLiteAuditReadMarker())

    min_day, max_day = _discover_retained_date_bounds(connection)
    fallback_day = as_of_dt.date().isoformat()
    windows = build_date_windows(min_day, max_day, fallback_day=fallback_day)

    all_property_ids = [
        str(row[0])
        for row in connection.execute(text("SELECT id FROM properties ORDER BY id ASC")).all()
    ]
    property_batches: list[tuple[str, ...]] = (
        [tuple(chunk) for chunk in chunked_ids(all_property_ids, MAX_PROPERTIES_PER_BATCH)]
        if all_property_ids
        else [()]
    )

    finance = _FinanceTotals()
    identity = (context.workspace_id, context.workspace_id)
    as_of_iso = as_of_dt.isoformat()
    try:
        for prop_batch in property_batches:
            for win_idx, (win_start, win_end) in enumerate(windows):
                query = MoneyQuery(
                    from_on=win_start,
                    through_on=win_end,
                    property_state="all",
                    property_ids=prop_batch,
                )
                summary = summary_on_snapshot(tx, query, as_of=as_of_dt, identity=identity)
                _accumulate_period_summary(finance, summary)
                if win_idx == 0:
                    # Point-in-time balances are reconciled ONCE per property batch (never per window).
                    _accumulate_point_in_time(finance, summary, tx, query, as_of_iso)
    except ExportSerializationError:
        raise
    except Exception as exc:
        raise ExportSerializationError(
            "money_reconciliation_failed",
            "Finance same-snapshot reconciliation failed integrity or summary checks.",
        ) from exc

    _assert_extended_financial_integrity(connection)
    aux = _independent_auxiliary_checks(connection, as_of_dt)
    _verify_all_invariants(exported, finance, aux)
    return _build_financial_summary(
        exported,
        finance,
        date_start=min_day,
        date_end=max_day,
        as_of_utc=context.as_of_utc,
    )
