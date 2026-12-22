"""Internal R2 fair-use ops alerts and combined GCP + Cloudflare gross budget checks.

Implements Decision 6.3 of STORAGE-001:
- Per-operator R2 stored-volume alerts (`100 GB` soft / `500 GB` high) and rolling 30-UTC-day
  billable outbound transfer alerts (`250 GiB` soft / `1,000 GiB` high; `$0` R2 inbound reads
  excluded) plus `telemetry_stale` (> 1 hour emitter silence).
- Combined account-level gross monthly budget evaluation combining gross GCP spend before credits
  plus separately billed Cloudflare gross spend (Workers Paid + ceil-rounded R2 storage),
  complementing GCP Cloud Billing sub-budgets that reserve non-GCP Cloudflare spend.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
import math
from typing import Literal

from app.modules.host_agent.infrastructure.blob_contracts import BlobProxyPolicy
from app.modules.host_agent.infrastructure.blob_metrics import FairUseAlerts, TransferMetricsStore

R2_FREE_TIER_GB = 10
DEFAULT_R2_FORWARD_USD_PER_GB = Decimal("0.0185")
DEFAULT_WORKERS_PAID_USD = Decimal("5.00")
BUDGET_WARN_PERCENT = Decimal("80")
BUDGET_EXCEEDED_PERCENT = Decimal("100")

BudgetBadge = Literal["ok", "warning_80", "exceeded_100"]


@dataclass(frozen=True)
class CombinedBudgetEnvelope:
    """Authorized gross monthly spend envelope and reserved non-GCP sub-budget."""

    name: str
    total_monthly_usd: Decimal
    non_gcp_reserve_usd: Decimal

    @property
    def gcp_sub_budget_usd(self) -> Decimal:
        """GCP Cloud Billing gross budget reserving separately billed Cloudflare spend."""
        return (self.total_monthly_usd - self.non_gcp_reserve_usd).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )


PILOT_0_BUDGET_ENVELOPE = CombinedBudgetEnvelope(
    name="pilot_0",
    total_monthly_usd=Decimal("250.00"),
    non_gcp_reserve_usd=Decimal("10.00"),
)
GROWTH_100_BUDGET_ENVELOPE = CombinedBudgetEnvelope(
    name="growth_100",
    total_monthly_usd=Decimal("300.00"),
    non_gcp_reserve_usd=Decimal("25.00"),
)


@dataclass(frozen=True)
class CombinedGrossSpendInput:
    """Gross before-credits monthly spend inputs across GCP and Cloudflare."""

    gcp_gross_usd: Decimal
    cloudflare_workers_usd: Decimal = DEFAULT_WORKERS_PAID_USD
    r2_total_stored_gb: Decimal = Decimal("0")
    r2_unit_price_usd: Decimal = DEFAULT_R2_FORWARD_USD_PER_GB
    r2_ops_overage_usd: Decimal = Decimal("0.00")
    explicit_r2_storage_usd: Decimal | None = None


@dataclass(frozen=True)
class CombinedBudgetEvaluation:
    """Evaluated gross monthly spend across GCP + Cloudflare vs. authorized envelope."""

    envelope_name: str
    envelope_usd: Decimal
    gcp_sub_budget_usd: Decimal
    gcp_gross_usd: Decimal
    r2_storage_usd: Decimal
    cloudflare_total_usd: Decimal
    combined_total_usd: Decimal
    percent_of_envelope: Decimal
    badge: BudgetBadge
    gcp_sub_budget_badge: BudgetBadge


@dataclass(frozen=True)
class OperatorStorageAlertSummary:
    """Internal Admin diagnostic alert summary for one operator."""

    operator_id: str
    fair_use: FairUseAlerts
    stale_emitters: tuple[str, ...]
    telemetry_stale: bool


def calculate_r2_storage_usd(
    total_stored_gb: Decimal,
    *,
    unit_price_usd: Decimal = DEFAULT_R2_FORWARD_USD_PER_GB,
    free_tier_gb: int = R2_FREE_TIER_GB,
) -> Decimal:
    """Compute R2 monthly storage bill using single ceil(total_GB) rounding minus 10 GB free."""
    if total_stored_gb <= 0:
        return Decimal("0.00")
    billed_units = max(0, math.ceil(total_stored_gb) - free_tier_gb)
    return (Decimal(billed_units) * unit_price_usd).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _badge_for_percent(pct: Decimal) -> BudgetBadge:
    if pct >= BUDGET_EXCEEDED_PERCENT:
        return "exceeded_100"
    if pct >= BUDGET_WARN_PERCENT:
        return "warning_80"
    return "ok"


def evaluate_combined_gross_budget(
    envelope: CombinedBudgetEnvelope,
    spend: CombinedGrossSpendInput,
) -> CombinedBudgetEvaluation:
    """Evaluate gross GCP + Cloudflare spend against both combined and GCP sub-budgets."""
    r2_usd = (
        spend.explicit_r2_storage_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if spend.explicit_r2_storage_usd is not None
        else calculate_r2_storage_usd(
            spend.r2_total_stored_gb, unit_price_usd=spend.r2_unit_price_usd
        )
    )
    cf_total = (spend.cloudflare_workers_usd + r2_usd + spend.r2_ops_overage_usd).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    combined = (spend.gcp_gross_usd + cf_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    pct = ((combined / envelope.total_monthly_usd) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    gcp_pct = ((spend.gcp_gross_usd / envelope.gcp_sub_budget_usd) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return CombinedBudgetEvaluation(
        envelope_name=envelope.name,
        envelope_usd=envelope.total_monthly_usd,
        gcp_sub_budget_usd=envelope.gcp_sub_budget_usd,
        gcp_gross_usd=spend.gcp_gross_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        r2_storage_usd=r2_usd,
        cloudflare_total_usd=cf_total,
        combined_total_usd=combined,
        percent_of_envelope=pct,
        badge=_badge_for_percent(pct),
        gcp_sub_budget_badge=_badge_for_percent(gcp_pct),
    )


@dataclass(frozen=True)
class OperatorStorageAlertRequest:
    """Inputs for evaluating one operator's internal fair-use and telemetry alerts."""

    operator_id: str
    dedup_bytes: int
    policy: BlobProxyPolicy
    as_of_utc_date: str | None = None
    now_ms: int | None = None
    stale_threshold_seconds: int = 3600


def evaluate_operator_storage_alerts(
    metrics_store: TransferMetricsStore,
    request: OperatorStorageAlertRequest,
) -> OperatorStorageAlertSummary:
    """Evaluate per-operator R2 storage, 30d outbound transfer, and emitter staleness alerts."""
    fair_use = metrics_store.evaluate_fair_use_alerts(
        request.operator_id,
        dedup_bytes=request.dedup_bytes,
        policy=request.policy,
        as_of_utc_date=request.as_of_utc_date,
    )
    stale = tuple(
        metrics_store.stale_emitters(
            now_ms=request.now_ms, max_age_seconds=request.stale_threshold_seconds
        )
    )
    return OperatorStorageAlertSummary(
        operator_id=request.operator_id,
        fair_use=fair_use,
        stale_emitters=stale,
        telemetry_stale=bool(stale),
    )
