"""Set-based DATA-004 consolidated money/financial_activity.csv row extractors."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import text

from app.modules.exports.application.ports import SnapshotContext
from app.modules.exports.application.reader_helpers import (
    assert_modules_readable,
    local_day_iso,
    parse_as_of_utc,
)
from app.modules.exports.domain.formatting import (
    derive_last_included_on,
    format_usd_cents,
)


@dataclass
class AccountDepositTotals:
    """Per-account security deposit totals reconciled individually against Finance."""

    receipts: int = 0
    refunds: int = 0
    credits: int = 0
    deductions: int = 0
    obligation: int = 0


@dataclass
class MoneyExportAccumulator:
    """Exact-cents totals and structural invariants collected from exported Money rows."""

    row_count: int = 0
    seen_keys: set[tuple[str, str, str]] = field(default_factory=set)
    duplicate_key_detected: bool = False
    min_business_date: str | None = None
    max_business_date: str | None = None

    rent_received_cents: int = 0
    rent_received_count: int = 0
    fee_received_recorded_cents: int = 0
    fee_received_external_cents: int = 0
    fee_received_internal_cents: int = 0
    fee_received_count: int = 0
    expenses_paid_cents: int = 0
    expenses_paid_count: int = 0
    expense_refunds_cents: int = 0
    expense_refunds_count: int = 0

    rent_due_outstanding_cents: int = 0
    rent_due_open_count: int = 0
    fee_assessed_outstanding_cents: int = 0
    fee_assessed_open_count: int = 0
    future_scheduled_rent_cents: int = 0
    unapplied_rent_credit_cents: int = 0
    unapplied_fee_credit_cents: int = 0
    scheduled_check_cents: int = 0

    deposit_receipts_cents: int = 0
    deposit_receipts_count: int = 0
    deposit_refunds_cents: int = 0
    deposit_refunds_count: int = 0
    deposit_credits_cents: int = 0
    deposit_credits_count: int = 0
    deposit_deductions_cents: int = 0
    deposit_deductions_count: int = 0
    transfer_source_obligation_cents: int = 0
    transfer_dest_obligation_cents: int = 0
    account_totals: dict[str, AccountDepositTotals] = field(default_factory=dict)

    total_money_in_cents: int = 0
    total_money_out_cents: int = 0
    total_net_movement_cents: int = 0
    has_coverage_annotations: bool = False

    def note_date(self, day: str | None) -> None:
        if not day:
            return
        if self.min_business_date is None or day < self.min_business_date:
            self.min_business_date = day
        if self.max_business_date is None or day > self.max_business_date:
            self.max_business_date = day

    def record_key(self, record_type: str, record_id: str, activity_type: str) -> None:
        key = (record_type, record_id, activity_type)
        self.row_count += 1
        if key in self.seen_keys:
            self.duplicate_key_detected = True
        else:
            self.seen_keys.add(key)

    def add_cash_movement(self, *, money_in: int = 0, money_out: int = 0) -> None:
        self.total_money_in_cents += money_in
        self.total_money_out_cents += money_out
        self.total_net_movement_cents += money_in - money_out

    def _account(self, account_id: str) -> AccountDepositTotals:
        acct = self.account_totals.get(account_id)
        if acct is None:
            acct = AccountDepositTotals()
            self.account_totals[account_id] = acct
        return acct

    def add_deposit_receipt(self, account_id: str, amount_cents: int) -> None:
        acct = self._account(account_id)
        acct.receipts += amount_cents
        acct.obligation += amount_cents

    def add_deposit_refund(self, account_id: str, amount_cents: int) -> None:
        acct = self._account(account_id)
        acct.refunds += amount_cents
        acct.obligation -= amount_cents

    def add_deposit_credit(self, account_id: str, amount_cents: int) -> None:
        acct = self._account(account_id)
        acct.credits += amount_cents
        acct.obligation += amount_cents

    def add_deposit_deduction(self, account_id: str, amount_cents: int) -> None:
        acct = self._account(account_id)
        acct.deductions += amount_cents
        acct.obligation -= amount_cents

    def add_deposit_transfer(
        self, from_account_id: str, to_account_id: str, amount_cents: int
    ) -> None:
        self._account(from_account_id).obligation -= amount_cents
        self._account(to_account_id).obligation += amount_cents


def _blank_row() -> dict[str, object]:
    return {
        "record_type": None,
        "record_id": None,
        "activity_type": None,
        "status": None,
        "activity_on": None,
        "due_on": None,
        "period_starts_on": None,
        "period_last_included_on": None,
        "time_zone": None,
        "local_date_at_export": None,
        "property_id": None,
        "property_name": None,
        "space_id": None,
        "space_name": None,
        "lease_id": None,
        "lease_label": None,
        "category_id": None,
        "category_name": None,
        "description": None,
        "payer_kind": None,
        "payer_party_id": None,
        "payer_name": None,
        "recipient_kind": None,
        "recipient_party_id": None,
        "recipient_name": None,
        "provider_party_id": None,
        "provider_name": None,
        "reported_by_owner_party_id": None,
        "source_kind": None,
        "source_id": None,
        "funding_source": None,
        "payment_batch_id": None,
        "payment_method": None,
        "masked_reference": None,
        "deposit_account_id": None,
        "destination_account_id": None,
        "destination_lease_id": None,
        "currency_code": None,
        "money_in": None,
        "money_out": None,
        "net_movement": None,
        "recorded_receipt_amount": None,
        "outstanding": None,
        "unapplied_credit": None,
        "noncash_amount": None,
        "scheduled_amount": None,
        "deposit_obligation": None,
        "destination_deposit_obligation": None,
        "coverage_status": None,
        "notes": None,
    }


@dataclass(frozen=True)
class _ContextMaps:
    as_of_dt: datetime
    parties_blocked: bool
    coverage_by_space_area: Mapping[tuple[str, str], str]
    local_days: dict[str, str]
    warning_row_ids: set[tuple[str, str, str]]

    def local_day(self, time_zone: str) -> str:
        cached = self.local_days.get(time_zone)
        if cached is None:
            cached = local_day_iso(self.as_of_dt, time_zone)
            self.local_days[time_zone] = cached
        return cached

    def resolve_party_name(
        self,
        party_id: str | None,
        joined_name: object,
        row_key: tuple[str, str, str],
        fallback: object = None,
    ) -> str | None:
        if party_id is None:
            return None
        if self.parties_blocked:
            self.warning_row_ids.add(row_key)
            return None
        if joined_name is not None:
            return str(joined_name)
        return str(fallback) if fallback is not None else None

    def coverage_for(self, space_id: str | None, area: str) -> str | None:
        if space_id is None:
            return None
        return self.coverage_by_space_area.get((space_id, area))


def _lease_label(space_name: object, contract_starts_on: object) -> str | None:
    if space_name is None or contract_starts_on is None:
        return None
    return f"{space_name} ({contract_starts_on})"


def _load_context_maps(connection, context: SnapshotContext) -> _ContextMaps:
    as_of_dt = parse_as_of_utc(context.as_of_utc)
    parties_blocked = "parties" in context.read_blocked_modules
    coverage: dict[tuple[str, str], str] = {}
    if (
        "operator" not in context.read_blocked_modules
        and "operator_coverage" not in context.read_blocked_modules
    ):
        cov_rows = connection.execute(
            text(
                "SELECT subject_id, area, basis FROM operator_coverage_reviews "
                "WHERE subject_kind = 'space' AND area IN ('rent', 'deposit') "
                "ORDER BY created_at ASC, id ASC"
            )
        ).all()
        for row in cov_rows:
            coverage[(str(row[0]), str(row[1]))] = str(row[2])
    return _ContextMaps(
        as_of_dt=as_of_dt,
        parties_blocked=parties_blocked,
        coverage_by_space_area=coverage,
        local_days={},
        warning_row_ids=set(),
    )


def _extract_rent_due(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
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
    adj_by_exp: dict[str, list[Mapping[str, object]]] = {}
    for adj in adj_rows:
        adj_by_exp.setdefault(str(adj["expectation_id"]), []).append(adj)

    stmt = text(
        "SELECT e.id, e.lease_id, e.period_starts_on, e.period_ends_on, e.due_on, "
        "e.expected_amount_minor, e.currency_code, "
        "COALESCE(alloc.allocated_minor, 0) AS allocated_minor, "
        "l.space_id, l.contract_starts_on, s.display_name AS space_name, "
        "s.property_id, p.display_name AS property_name, p.time_zone "
        "FROM rent_expectations e "
        "JOIN leases l ON l.id = e.lease_id "
        "JOIN spaces s ON s.id = l.space_id "
        "JOIN properties p ON p.id = s.property_id "
        "LEFT JOIN ("
        "SELECT a.expectation_id, SUM(a.amount_minor) AS allocated_minor "
        "FROM rent_receipt_allocations a "
        "JOIN rent_receipts r ON r.id = a.receipt_id "
        "WHERE r.voided_at IS NULL GROUP BY a.expectation_id"
        ") alloc ON alloc.expectation_id = e.id "
        "WHERE e.voided_at IS NULL"
    )
    out: list[dict[str, object]] = []
    for row in connection.execute(stmt).mappings().all():
        exp_id = str(row["id"])
        tz = str(row["time_zone"])
        today = ctx.local_day(tz)
        net_adj = sum(
            int(a["amount_minor"])
            if str(a["adjustment_kind"]) == "charge"
            else -int(a["amount_minor"])
            for a in adj_by_exp.get(exp_id, ())
            if str(a["effective_on"]) <= today
        )
        remaining = max(
            0, int(row["expected_amount_minor"]) + net_adj - int(row["allocated_minor"])
        )
        due_on = str(row["due_on"])
        is_future = due_on > today
        cov = ctx.coverage_for(str(row["space_id"]), "rent")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "rent_expectation",
                "record_id": exp_id,
                "activity_type": "rent_due",
                "status": (
                    "settled"
                    if remaining == 0
                    else ("scheduled" if is_future else ("overdue" if due_on < today else "due"))
                ),
                "due_on": due_on,
                "period_starts_on": str(row["period_starts_on"]),
                "period_last_included_on": str(row["period_ends_on"]),
                "time_zone": tz,
                "local_date_at_export": today,
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "currency_code": str(row["currency_code"]),
                "outstanding": None if is_future else format_usd_cents(remaining),
                "scheduled_amount": format_usd_cents(remaining) if is_future else None,
                "coverage_status": cov,
            }
        )
        acc.record_key("rent_expectation", exp_id, "rent_due")
        if is_future:
            acc.future_scheduled_rent_cents += remaining
        elif remaining > 0:
            acc.rent_due_outstanding_cents += remaining
            acc.rent_due_open_count += 1
        out.append(item)
    return out


def _extract_fee_assessed(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    stmt = text(
        "SELECT a.id, a.lease_id, a.rent_expectation_id, a.as_of_date, "
        "a.accrual_starts_on, a.accrual_ends_on, a.assessed_amount_minor, "
        "a.currency_code, a.internal_notes, "
        "COALESCE(w.waived_minor, 0) AS waived_minor, "
        "COALESCE(p.paid_minor, 0) AS paid_minor, "
        "l.space_id, l.contract_starts_on, s.display_name AS space_name, "
        "s.property_id, pr.display_name AS property_name, pr.time_zone "
        "FROM late_fee_assessments a "
        "JOIN leases l ON l.id = a.lease_id "
        "JOIN spaces s ON s.id = l.space_id "
        "JOIN properties pr ON pr.id = s.property_id "
        "LEFT JOIN ("
        "SELECT assessment_id, SUM(waived_amount_minor) AS waived_minor "
        "FROM late_fee_waivers GROUP BY assessment_id"
        ") w ON w.assessment_id = a.id "
        "LEFT JOIN ("
        "SELECT al.assessment_id, SUM(al.amount_minor) AS paid_minor "
        "FROM late_fee_receipt_allocations al "
        "JOIN late_fee_receipts r ON r.id = al.receipt_id "
        "WHERE r.voided_at IS NULL GROUP BY al.assessment_id"
        ") p ON p.assessment_id = a.id "
        "WHERE a.voided_at IS NULL"
    )
    out: list[dict[str, object]] = []
    for row in connection.execute(stmt).mappings().all():
        aid = str(row["id"])
        tz = str(row["time_zone"])
        remaining = max(
            0, int(row["assessed_amount_minor"]) - int(row["waived_minor"]) - int(row["paid_minor"])
        )
        cov = ctx.coverage_for(str(row["space_id"]), "rent")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "late_fee_assessment",
                "record_id": aid,
                "activity_type": "fee_assessed",
                "status": "settled" if remaining == 0 else "due",
                "activity_on": str(row["as_of_date"]),
                "period_starts_on": str(row["accrual_starts_on"]),
                "period_last_included_on": str(row["accrual_ends_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "source_kind": "rent_expectation",
                "source_id": str(row["rent_expectation_id"]),
                "currency_code": str(row["currency_code"]),
                "outstanding": format_usd_cents(remaining),
                "coverage_status": cov,
                "notes": row["internal_notes"],
            }
        )
        acc.record_key("late_fee_assessment", aid, "fee_assessed")
        if remaining > 0:
            acc.fee_assessed_outstanding_cents += remaining
            acc.fee_assessed_open_count += 1
        out.append(item)
    return out


def _extract_rent_received(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    rp_col = (
        "NULL AS recipient_name" if ctx.parties_blocked else "rp.display_name AS recipient_name"
    )
    rp_join = (
        "" if ctx.parties_blocked else " LEFT JOIN parties rp ON rp.id = r.received_by_party_id"
    )
    stmt = text(
        f"SELECT r.id, r.lease_id, r.payment_batch_id, r.received_on, r.amount_minor, "
        f"r.currency_code, r.payment_method_kind, r.masked_reference, r.received_by_party_id, "
        f"{rp_col}, r.notes, COALESCE(al.allocated_minor, 0) AS allocated_minor, "
        "orr.id AS owner_report_id, orr.owner_party_id AS reported_by_owner_party_id, "
        "pc.id AS prepaid_check_id, "
        "l.space_id, l.contract_starts_on, s.display_name AS space_name, "
        "s.property_id, p.display_name AS property_name, p.time_zone "
        "FROM rent_receipts r "
        "JOIN leases l ON l.id = r.lease_id "
        "JOIN spaces s ON s.id = l.space_id "
        "JOIN properties p ON p.id = s.property_id"
        f"{rp_join} "
        "LEFT JOIN ("
        "SELECT receipt_id, SUM(amount_minor) AS allocated_minor "
        "FROM rent_receipt_allocations GROUP BY receipt_id"
        ") al ON al.receipt_id = r.id "
        "LEFT JOIN owner_rent_reports orr "
        "ON orr.verified_receipt_id = r.id AND orr.status = 'verified' "
        "LEFT JOIN prepaid_checks pc "
        "ON pc.receipt_id = r.id AND pc.status = 'deposited' "
        "WHERE r.voided_at IS NULL"
    )
    out: list[dict[str, object]] = []
    for row in connection.execute(stmt).mappings().all():
        rid = str(row["id"])
        row_key = ("rent_receipt", rid, "rent_received")
        amount = int(row["amount_minor"])
        unapplied = max(0, amount - int(row["allocated_minor"]))
        tz = str(row["time_zone"])
        recip_id = str(row["received_by_party_id"]) if row["received_by_party_id"] else None
        source_kind: str | None = None
        source_id: str | None = None
        if row["owner_report_id"] is not None:
            source_kind, source_id = "owner_rent_report", str(row["owner_report_id"])
        elif row["prepaid_check_id"] is not None:
            source_kind, source_id = "prepaid_check", str(row["prepaid_check_id"])
        cov = ctx.coverage_for(str(row["space_id"]), "rent")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "rent_receipt",
                "record_id": rid,
                "activity_type": "rent_received",
                "status": "active",
                "activity_on": str(row["received_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "recipient_kind": "party" if recip_id is not None else None,
                "recipient_party_id": recip_id,
                "recipient_name": ctx.resolve_party_name(recip_id, row["recipient_name"], row_key),
                "reported_by_owner_party_id": row["reported_by_owner_party_id"],
                "source_kind": source_kind,
                "source_id": source_id,
                "funding_source": "external",
                "payment_batch_id": row["payment_batch_id"],
                "payment_method": str(row["payment_method_kind"]),
                "masked_reference": row["masked_reference"],
                "currency_code": str(row["currency_code"]),
                "money_in": format_usd_cents(amount),
                "net_movement": format_usd_cents(amount),
                "recorded_receipt_amount": format_usd_cents(amount),
                "unapplied_credit": format_usd_cents(unapplied),
                "coverage_status": cov,
                "notes": row["notes"],
            }
        )
        acc.record_key(*row_key)
        acc.note_date(str(row["received_on"]))
        acc.rent_received_cents += amount
        acc.rent_received_count += 1
        acc.unapplied_rent_credit_cents += unapplied
        acc.add_cash_movement(money_in=amount)
        out.append(item)
    return out


def _extract_fee_received(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    rp_col = (
        "NULL AS recipient_name" if ctx.parties_blocked else "rp.display_name AS recipient_name"
    )
    rp_join = (
        "" if ctx.parties_blocked else " LEFT JOIN parties rp ON rp.id = r.received_by_party_id"
    )
    stmt = text(
        f"SELECT r.id, r.lease_id, r.payment_batch_id, r.received_on, r.amount_minor, "
        f"r.currency_code, r.payment_method_kind, r.masked_reference, r.received_by_party_id, "
        f"{rp_col}, r.notes, COALESCE(al.allocated_minor, 0) AS allocated_minor, "
        "dep.deduction_id, dep.account_id AS deposit_account_id, "
        "l.space_id, l.contract_starts_on, s.display_name AS space_name, "
        "s.property_id, p.display_name AS property_name, p.time_zone "
        "FROM late_fee_receipts r "
        "JOIN leases l ON l.id = r.lease_id "
        "JOIN spaces s ON s.id = l.space_id "
        "JOIN properties p ON p.id = s.property_id"
        f"{rp_join} "
        "LEFT JOIN ("
        "SELECT receipt_id, SUM(amount_minor) AS allocated_minor "
        "FROM late_fee_receipt_allocations GROUP BY receipt_id"
        ") al ON al.receipt_id = r.id "
        "LEFT JOIN ("
        "SELECT sds.applied_late_fee_receipt_id AS receipt_id, "
        "MIN(sds.deduction_id) AS deduction_id, MIN(st.account_id) AS account_id "
        "FROM security_deposit_deduction_sources sds "
        "JOIN security_deposit_deductions dd ON dd.id = sds.deduction_id "
        "JOIN security_deposit_settlements st ON st.id = dd.settlement_id "
        "WHERE sds.applied_late_fee_receipt_id IS NOT NULL "
        "AND sds.application_status = 'applied' "
        "AND st.status IN ('approved', 'completed') "
        "GROUP BY sds.applied_late_fee_receipt_id"
        ") dep ON dep.receipt_id = r.id "
        "WHERE r.voided_at IS NULL"
    )
    out: list[dict[str, object]] = []
    for row in connection.execute(stmt).mappings().all():
        rid = str(row["id"])
        row_key = ("late_fee_receipt", rid, "fee_received")
        amount = int(row["amount_minor"])
        unapplied = max(0, amount - int(row["allocated_minor"]))
        is_internal = row["deduction_id"] is not None
        tz = str(row["time_zone"])
        recip_id = str(row["received_by_party_id"]) if row["received_by_party_id"] else None
        cov = ctx.coverage_for(str(row["space_id"]), "rent")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "late_fee_receipt",
                "record_id": rid,
                "activity_type": "fee_received",
                "status": "active",
                "activity_on": str(row["received_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "recipient_kind": "party" if recip_id is not None else None,
                "recipient_party_id": recip_id,
                "recipient_name": ctx.resolve_party_name(recip_id, row["recipient_name"], row_key),
                "source_kind": "security_deposit_deduction" if is_internal else None,
                "source_id": str(row["deduction_id"]) if is_internal else None,
                "funding_source": "deposit_deduction" if is_internal else "external",
                "payment_batch_id": row["payment_batch_id"],
                "payment_method": str(row["payment_method_kind"]),
                "masked_reference": row["masked_reference"],
                "deposit_account_id": str(row["deposit_account_id"]) if is_internal else None,
                "currency_code": str(row["currency_code"]),
                "money_in": None if is_internal else format_usd_cents(amount),
                "net_movement": None if is_internal else format_usd_cents(amount),
                "recorded_receipt_amount": format_usd_cents(amount),
                "unapplied_credit": format_usd_cents(unapplied),
                "coverage_status": cov,
                "notes": row["notes"],
            }
        )
        acc.record_key(*row_key)
        acc.note_date(str(row["received_on"]))
        acc.fee_received_recorded_cents += amount
        acc.fee_received_count += 1
        acc.unapplied_fee_credit_cents += unapplied
        if is_internal:
            acc.fee_received_internal_cents += amount
        else:
            acc.fee_received_external_cents += amount
            acc.add_cash_movement(money_in=amount)
        out.append(item)
    return out


def _extract_scheduled_checks(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    pp_col = "NULL AS payer_name" if ctx.parties_blocked else "pp.display_name AS payer_name"
    pp_join = "" if ctx.parties_blocked else " LEFT JOIN parties pp ON pp.id = c.payer_party_id"
    stmt = text(
        f"SELECT c.id, c.expectation_id, c.lease_id, c.payer_party_id, {pp_col}, c.received_on, "
        "c.check_dated_on, c.amount_minor, c.currency_code, c.masked_reference, "
        "l.space_id, l.contract_starts_on, s.display_name AS space_name, "
        "s.property_id, p.display_name AS property_name, p.time_zone "
        "FROM prepaid_checks c "
        "JOIN leases l ON l.id = c.lease_id "
        "JOIN spaces s ON s.id = l.space_id "
        "JOIN properties p ON p.id = s.property_id"
        f"{pp_join} "
        "WHERE c.status = 'scheduled'"
    )
    out: list[dict[str, object]] = []
    for row in connection.execute(stmt).mappings().all():
        cid = str(row["id"])
        row_key = ("prepaid_check", cid, "scheduled_check")
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        payer_id = str(row["payer_party_id"])
        item = _blank_row()
        item.update(
            {
                "record_type": "prepaid_check",
                "record_id": cid,
                "activity_type": "scheduled_check",
                "status": "scheduled",
                "activity_on": str(row["received_on"]),
                "due_on": str(row["check_dated_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "payer_kind": "party",
                "payer_party_id": payer_id,
                "payer_name": ctx.resolve_party_name(payer_id, row["payer_name"], row_key),
                "source_kind": "rent_expectation",
                "source_id": str(row["expectation_id"]),
                "payment_method": "check",
                "masked_reference": row["masked_reference"],
                "currency_code": str(row["currency_code"]),
                "scheduled_amount": format_usd_cents(amount),
            }
        )
        acc.record_key(*row_key)
        acc.scheduled_check_cents += amount
        out.append(item)
    return out


def _extract_expenses_and_refunds(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    party_cols = (
        "NULL AS payer_name, NULL AS provider_name"
        if ctx.parties_blocked
        else "payp.display_name AS payer_name, provp.display_name AS provider_name"
    )
    party_joins = (
        ""
        if ctx.parties_blocked
        else (
            " LEFT JOIN parties payp ON payp.id = e.paid_by_party_id"
            " LEFT JOIN parties provp ON provp.id = e.provider_party_id"
        )
    )
    exp_stmt = text(
        "SELECT e.id, e.property_id, p.display_name AS property_name, p.time_zone, "
        "e.space_id, s.display_name AS space_name, e.category_id, "
        "ec.display_name AS category_name, e.provider_party_id, e.payee_name, "
        f"e.paid_by_kind, e.paid_by_party_id, {party_cols}, e.paid_on, e.amount_minor, "
        "e.currency_code, e.description, e.notes "
        "FROM expenses e "
        "JOIN properties p ON p.id = e.property_id "
        "JOIN expense_categories ec ON ec.id = e.category_id "
        "LEFT JOIN spaces s ON s.id = e.space_id"
        f"{party_joins} "
        "WHERE e.voided_at IS NULL"
    )
    for row in connection.execute(exp_stmt).mappings().all():
        eid = str(row["id"])
        row_key = ("expense", eid, "expense_paid")
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        payer_id = str(row["paid_by_party_id"]) if row["paid_by_party_id"] else None
        prov_id = str(row["provider_party_id"]) if row["provider_party_id"] else None
        item = _blank_row()
        item.update(
            {
                "record_type": "expense",
                "record_id": eid,
                "activity_type": "expense_paid",
                "status": "active",
                "activity_on": str(row["paid_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": row["space_id"],
                "space_name": row["space_name"],
                "category_id": str(row["category_id"]),
                "category_name": str(row["category_name"]),
                "description": row["description"],
                "payer_kind": str(row["paid_by_kind"]),
                "payer_party_id": payer_id,
                "payer_name": ctx.resolve_party_name(payer_id, row["payer_name"], row_key),
                "recipient_kind": "provider" if prov_id is not None else "payee",
                "recipient_name": str(row["payee_name"]),
                "provider_party_id": prov_id,
                "provider_name": ctx.resolve_party_name(prov_id, row["provider_name"], row_key),
                "funding_source": str(row["paid_by_kind"]),
                "currency_code": str(row["currency_code"]),
                "money_out": format_usd_cents(amount),
                "net_movement": format_usd_cents(-amount),
                "notes": row["notes"],
            }
        )
        acc.record_key(*row_key)
        acc.note_date(str(row["paid_on"]))
        acc.expenses_paid_cents += amount
        acc.expenses_paid_count += 1
        acc.add_cash_movement(money_out=amount)
        out.append(item)

    ref_prov_col = (
        "NULL AS provider_name" if ctx.parties_blocked else "provp.display_name AS provider_name"
    )
    ref_prov_join = (
        "" if ctx.parties_blocked else " LEFT JOIN parties provp ON provp.id = e.provider_party_id"
    )
    ref_stmt = text(
        "SELECT f.id, f.expense_id, f.received_on, f.amount_minor, f.currency_code, f.notes, "
        "e.property_id, p.display_name AS property_name, p.time_zone, "
        "e.space_id, s.display_name AS space_name, e.category_id, "
        f"ec.display_name AS category_name, e.provider_party_id, {ref_prov_col} "
        "FROM expense_refunds f "
        "JOIN expenses e ON e.id = f.expense_id "
        "JOIN properties p ON p.id = e.property_id "
        "JOIN expense_categories ec ON ec.id = e.category_id "
        "LEFT JOIN spaces s ON s.id = e.space_id"
        f"{ref_prov_join} "
        "WHERE f.voided_at IS NULL AND e.voided_at IS NULL"
    )
    for row in connection.execute(ref_stmt).mappings().all():
        fid = str(row["id"])
        row_key = ("expense_refund", fid, "expense_refunded")
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        prov_id = str(row["provider_party_id"]) if row["provider_party_id"] else None
        item = _blank_row()
        item.update(
            {
                "record_type": "expense_refund",
                "record_id": fid,
                "activity_type": "expense_refunded",
                "status": "active",
                "activity_on": str(row["received_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": row["space_id"],
                "space_name": row["space_name"],
                "category_id": str(row["category_id"]),
                "category_name": str(row["category_name"]),
                "provider_party_id": prov_id,
                "provider_name": ctx.resolve_party_name(prov_id, row["provider_name"], row_key),
                "source_kind": "expense",
                "source_id": str(row["expense_id"]),
                "funding_source": "external",
                "currency_code": str(row["currency_code"]),
                "money_in": format_usd_cents(amount),
                "net_movement": format_usd_cents(amount),
                "notes": row["notes"],
            }
        )
        acc.record_key(*row_key)
        acc.note_date(str(row["received_on"]))
        acc.expense_refunds_cents += amount
        acc.expense_refunds_count += 1
        acc.add_cash_movement(money_in=amount)
        out.append(item)
    return out


def _extract_deposit_cash_events(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    rec_party_cols = (
        "NULL AS payer_party_name, NULL AS recip_party_name"
        if ctx.parties_blocked
        else "fp.display_name AS payer_party_name, rp.display_name AS recip_party_name"
    )
    rec_party_joins = (
        ""
        if ctx.parties_blocked
        else (
            " LEFT JOIN parties fp ON fp.id = dr.received_from_party_id"
            " LEFT JOIN parties rp ON rp.id = dr.received_by_party_id"
        )
    )
    rec_stmt = text(
        "SELECT dr.id, dr.account_id, dr.received_on, dr.amount_minor, dr.currency_code, "
        "dr.received_from_party_id, dr.received_from_name, dr.received_by_kind, "
        f"dr.received_by_party_id, dr.received_by_name, {rec_party_cols}, dr.notes, "
        "a.lease_id, a.property_id, a.space_id, l.contract_starts_on, "
        "s.display_name AS space_name, p.display_name AS property_name, p.time_zone "
        "FROM security_deposit_receipts dr "
        "JOIN security_deposit_accounts a ON a.id = dr.account_id "
        "JOIN leases l ON l.id = a.lease_id "
        "JOIN spaces s ON s.id = a.space_id "
        "JOIN properties p ON p.id = a.property_id"
        f"{rec_party_joins} "
        "WHERE dr.voided_at IS NULL"
    )
    for row in connection.execute(rec_stmt).mappings().all():
        rid = str(row["id"])
        row_key = ("security_deposit_receipt", rid, "deposit_received")
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        payer_id = str(row["received_from_party_id"]) if row["received_from_party_id"] else None
        recip_id = str(row["received_by_party_id"]) if row["received_by_party_id"] else None
        cov = ctx.coverage_for(str(row["space_id"]), "deposit")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "security_deposit_receipt",
                "record_id": rid,
                "activity_type": "deposit_received",
                "status": "active",
                "activity_on": str(row["received_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "payer_kind": "party" if payer_id is not None else None,
                "payer_party_id": payer_id,
                "payer_name": ctx.resolve_party_name(
                    payer_id, row["payer_party_name"], row_key, fallback=row["received_from_name"]
                ),
                "recipient_kind": str(row["received_by_kind"]),
                "recipient_party_id": recip_id,
                "recipient_name": ctx.resolve_party_name(
                    recip_id, row["recip_party_name"], row_key, fallback=row["received_by_name"]
                ),
                "funding_source": "external",
                "deposit_account_id": str(row["account_id"]),
                "currency_code": str(row["currency_code"]),
                "money_in": format_usd_cents(amount),
                "net_movement": format_usd_cents(amount),
                "deposit_obligation": format_usd_cents(amount),
                "coverage_status": cov,
                "notes": row["notes"],
            }
        )
        acc.record_key(*row_key)
        acc.note_date(str(row["received_on"]))
        acc.deposit_receipts_cents += amount
        acc.deposit_receipts_count += 1
        acc.add_cash_movement(money_in=amount)
        acc.add_deposit_receipt(str(row["account_id"]), amount)
        out.append(item)

    ref_rp_col = (
        "NULL AS recip_party_name" if ctx.parties_blocked else "rp.display_name AS recip_party_name"
    )
    ref_rp_join = (
        "" if ctx.parties_blocked else " LEFT JOIN parties rp ON rp.id = df.recipient_party_id"
    )
    ref_stmt = text(
        "SELECT df.id, df.account_id, df.authorized_by_settlement_id, df.recipient_party_id, "
        f"df.recipient_name, {ref_rp_col}, df.paid_on, df.amount_minor, df.currency_code, "
        "df.delivery_status, df.notes, a.lease_id, a.property_id, a.space_id, l.contract_starts_on, "
        "s.display_name AS space_name, p.display_name AS property_name, p.time_zone "
        "FROM security_deposit_refunds df "
        "JOIN security_deposit_accounts a ON a.id = df.account_id "
        "JOIN leases l ON l.id = a.lease_id "
        "JOIN spaces s ON s.id = a.space_id "
        "JOIN properties p ON p.id = a.property_id"
        f"{ref_rp_join} "
        "WHERE df.voided_at IS NULL"
    )
    for row in connection.execute(ref_stmt).mappings().all():
        fid = str(row["id"])
        row_key = ("security_deposit_refund", fid, "deposit_refunded")
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        recip_id = str(row["recipient_party_id"])
        cov = ctx.coverage_for(str(row["space_id"]), "deposit")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "security_deposit_refund",
                "record_id": fid,
                "activity_type": "deposit_refunded",
                "status": str(row["delivery_status"]),
                "activity_on": str(row["paid_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "recipient_kind": "party",
                "recipient_party_id": recip_id,
                "recipient_name": ctx.resolve_party_name(
                    recip_id, row["recip_party_name"], row_key, fallback=row["recipient_name"]
                ),
                "source_kind": "security_deposit_settlement",
                "source_id": str(row["authorized_by_settlement_id"]),
                "funding_source": "deposit_account",
                "deposit_account_id": str(row["account_id"]),
                "currency_code": str(row["currency_code"]),
                "money_out": format_usd_cents(amount),
                "net_movement": format_usd_cents(-amount),
                "deposit_obligation": format_usd_cents(-amount),
                "coverage_status": cov,
                "notes": row["notes"],
            }
        )
        acc.record_key(*row_key)
        acc.note_date(str(row["paid_on"]))
        acc.deposit_refunds_cents += amount
        acc.deposit_refunds_count += 1
        acc.add_cash_movement(money_out=amount)
        acc.add_deposit_refund(str(row["account_id"]), amount)
        out.append(item)
    return out


def _extract_deposit_settlement_and_transfers(
    connection, ctx: _ContextMaps, acc: MoneyExportAccumulator
) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    cred_stmt = text(
        "SELECT cr.id, cr.settlement_id, cr.amount_minor, cr.description, cr.starts_on, cr.ends_on, "
        "st.status, st.approved_at, st.account_id, a.lease_id, a.property_id, a.space_id, "
        "a.currency_code, l.contract_starts_on, s.display_name AS space_name, "
        "p.display_name AS property_name, p.time_zone "
        "FROM security_deposit_credits cr "
        "JOIN security_deposit_settlements st ON st.id = cr.settlement_id "
        "JOIN security_deposit_accounts a ON a.id = st.account_id "
        "JOIN leases l ON l.id = a.lease_id "
        "JOIN spaces s ON s.id = a.space_id "
        "JOIN properties p ON p.id = a.property_id "
        "WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL"
    )
    for row in connection.execute(cred_stmt).mappings().all():
        cid = str(row["id"])
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        approved_day = local_day_iso(parse_as_of_utc(str(row["approved_at"])), tz)
        cov = ctx.coverage_for(str(row["space_id"]), "deposit")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "security_deposit_credit",
                "record_id": cid,
                "activity_type": "deposit_credit",
                "status": str(row["status"]),
                "activity_on": approved_day,
                "period_starts_on": row["starts_on"],
                "period_last_included_on": derive_last_included_on(
                    str(row["ends_on"]) if row["ends_on"] is not None else None
                ),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "description": row["description"],
                "source_kind": "security_deposit_settlement",
                "source_id": str(row["settlement_id"]),
                "funding_source": "deposit_account",
                "deposit_account_id": str(row["account_id"]),
                "currency_code": str(row["currency_code"]),
                "noncash_amount": format_usd_cents(amount),
                "deposit_obligation": format_usd_cents(amount),
                "coverage_status": cov,
            }
        )
        acc.record_key("security_deposit_credit", cid, "deposit_credit")
        acc.note_date(approved_day)
        acc.deposit_credits_cents += amount
        acc.deposit_credits_count += 1
        acc.add_deposit_credit(str(row["account_id"]), amount)
        out.append(item)

    ded_stmt = text(
        "SELECT dd.id, dd.settlement_id, dd.category, dd.amount_minor, dd.description, dd.rationale, "
        "st.status, st.approved_at, st.account_id, a.lease_id, a.property_id, a.space_id, "
        "a.currency_code, l.contract_starts_on, s.display_name AS space_name, "
        "p.display_name AS property_name, p.time_zone "
        "FROM security_deposit_deductions dd "
        "JOIN security_deposit_settlements st ON st.id = dd.settlement_id "
        "JOIN security_deposit_accounts a ON a.id = st.account_id "
        "JOIN leases l ON l.id = a.lease_id "
        "JOIN spaces s ON s.id = a.space_id "
        "JOIN properties p ON p.id = a.property_id "
        "WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL"
    )
    for row in connection.execute(ded_stmt).mappings().all():
        did = str(row["id"])
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        approved_day = local_day_iso(parse_as_of_utc(str(row["approved_at"])), tz)
        cov = ctx.coverage_for(str(row["space_id"]), "deposit")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "security_deposit_deduction",
                "record_id": did,
                "activity_type": "deposit_deduction",
                "status": str(row["status"]),
                "activity_on": approved_day,
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "category_name": str(row["category"]),
                "description": row["description"],
                "source_kind": "security_deposit_settlement",
                "source_id": str(row["settlement_id"]),
                "funding_source": "deposit_account",
                "deposit_account_id": str(row["account_id"]),
                "currency_code": str(row["currency_code"]),
                "noncash_amount": format_usd_cents(amount),
                "deposit_obligation": format_usd_cents(-amount),
                "coverage_status": cov,
                "notes": row["rationale"],
            }
        )
        acc.record_key("security_deposit_deduction", did, "deposit_deduction")
        acc.note_date(approved_day)
        acc.deposit_deductions_cents += amount
        acc.deposit_deductions_count += 1
        acc.add_deposit_deduction(str(row["account_id"]), amount)
        out.append(item)

    tr_stmt = text(
        "SELECT tr.id, tr.from_account_id, tr.to_account_id, tr.from_lease_id, tr.to_lease_id, "
        "tr.amount_minor, tr.currency_code, tr.transferred_on, tr.notes, "
        "fa.property_id, fa.space_id, l.contract_starts_on, "
        "s.display_name AS space_name, p.display_name AS property_name, p.time_zone "
        "FROM security_deposit_transfers tr "
        "JOIN security_deposit_accounts fa ON fa.id = tr.from_account_id "
        "JOIN leases l ON l.id = tr.from_lease_id "
        "JOIN spaces s ON s.id = fa.space_id "
        "JOIN properties p ON p.id = fa.property_id "
        "WHERE tr.voided_at IS NULL"
    )
    for row in connection.execute(tr_stmt).mappings().all():
        tid = str(row["id"])
        amount = int(row["amount_minor"])
        tz = str(row["time_zone"])
        cov = ctx.coverage_for(str(row["space_id"]), "deposit")
        if cov is not None:
            acc.has_coverage_annotations = True
        item = _blank_row()
        item.update(
            {
                "record_type": "security_deposit_transfer",
                "record_id": tid,
                "activity_type": "deposit_transfer",
                "status": "active",
                "activity_on": str(row["transferred_on"]),
                "time_zone": tz,
                "local_date_at_export": ctx.local_day(tz),
                "property_id": str(row["property_id"]),
                "property_name": str(row["property_name"]),
                "space_id": str(row["space_id"]),
                "space_name": str(row["space_name"]),
                "lease_id": str(row["from_lease_id"]),
                "lease_label": _lease_label(row["space_name"], row["contract_starts_on"]),
                "funding_source": "deposit_transfer",
                "deposit_account_id": str(row["from_account_id"]),
                "destination_account_id": str(row["to_account_id"]),
                "destination_lease_id": str(row["to_lease_id"]),
                "currency_code": str(row["currency_code"]),
                "noncash_amount": format_usd_cents(amount),
                "deposit_obligation": format_usd_cents(-amount),
                "destination_deposit_obligation": format_usd_cents(amount),
                "coverage_status": cov,
                "notes": row["notes"],
            }
        )
        acc.record_key("security_deposit_transfer", tid, "deposit_transfer")
        acc.note_date(str(row["transferred_on"]))
        acc.transfer_source_obligation_cents -= amount
        acc.transfer_dest_obligation_cents += amount
        acc.add_deposit_transfer(str(row["from_account_id"]), str(row["to_account_id"]), amount)
        out.append(item)
    return out


def _sort_key(row: Mapping[str, object]) -> tuple[object, ...]:
    act = str(row["activity_on"]) if row["activity_on"] is not None else None
    due = str(row["due_on"]) if row["due_on"] is not None else None
    primary = act or due
    return (
        primary is None,
        primary or "",
        act is None,
        act or "",
        due is None,
        due or "",
        str(row["record_type"]),
        str(row["record_id"]),
        str(row["activity_type"]),
    )


def extract_financial_activity_rows(
    connection,
    context: SnapshotContext,
) -> tuple[list[dict[str, object]], set[tuple[str, str, str]], MoneyExportAccumulator]:
    """Extract all effective Money rows on one pinned snapshot in deterministic order."""
    assert_modules_readable(context, ("finance", "owner_accounting", "portfolio", "leases"))
    ctx = _load_context_maps(connection, context)
    acc = MoneyExportAccumulator()
    rows: list[dict[str, object]] = []
    rows.extend(_extract_rent_due(connection, ctx, acc))
    rows.extend(_extract_fee_assessed(connection, ctx, acc))
    rows.extend(_extract_rent_received(connection, ctx, acc))
    rows.extend(_extract_fee_received(connection, ctx, acc))
    rows.extend(_extract_scheduled_checks(connection, ctx, acc))
    rows.extend(_extract_expenses_and_refunds(connection, ctx, acc))
    rows.extend(_extract_deposit_cash_events(connection, ctx, acc))
    rows.extend(_extract_deposit_settlement_and_transfers(connection, ctx, acc))
    rows.sort(key=_sort_key)
    return rows, ctx.warning_row_ids, acc
