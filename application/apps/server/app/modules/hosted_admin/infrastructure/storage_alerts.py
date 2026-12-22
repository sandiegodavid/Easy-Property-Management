"""Internal R2 fair-use ops alerts, combined gross budget checks, and alert publication.

Implements Decision 6.3 of STORAGE-001:
- Per-operator R2 stored-volume alerts (`100 GB` soft / `500 GB` high) and rolling 30-UTC-day
  billable outbound transfer alerts (`250 GiB` soft / `1,000 GiB` high; `$0` R2 inbound reads
  excluded) plus `telemetry_stale` (> 1 hour emitter silence).
- Combined account-level gross monthly budget evaluation comparing exact unrounded gross amounts
  (GCP gross before credits + Cloudflare Workers Paid + ceil-rounded R2 storage) against both the
  combined envelope and GCP sub-budget before rounding display percentages.
- Periodic deduplicating publisher (`StorageBudgetAlertPublisher`) that emits notifications on
  state transitions and writes the Admin diagnostic badge snapshot atomically.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
import json
import math
import os
from pathlib import Path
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


@dataclass(frozen=True)
class OperatorStorageAlertRequest:
    """Inputs for evaluating one operator's internal fair-use and telemetry alerts."""

    operator_id: str
    dedup_bytes: int
    policy: BlobProxyPolicy
    as_of_utc_date: str | None = None
    now_ms: int | None = None
    stale_threshold_seconds: int = 3600


@dataclass(frozen=True)
class StorageOpsAlert:
    """Actionable internal ops alert for storage fair-use, telemetry, or cloud budget."""

    scope: str
    kind: str
    severity: Literal["warning", "high"]
    summary: str

    @property
    def dedup_key(self) -> tuple[str, str]:
        return (self.scope, self.kind)


@dataclass(frozen=True)
class PeriodicStorageAlertInputs:
    """Live host metrics and gross spend inputs for one periodic evaluation cycle."""

    metrics_store: TransferMetricsStore
    operator_dedup_bytes: Mapping[str, int]
    policy: BlobProxyPolicy
    envelope: CombinedBudgetEnvelope
    gross_spend: CombinedGrossSpendInput
    as_of_utc_date: str | None = None
    now_ms: int | None = None


@dataclass(frozen=True)
class StorageBudgetPublishResult:
    """Output of one periodic storage + budget evaluation and publication cycle."""

    budget: CombinedBudgetEvaluation
    operator_summaries: tuple[OperatorStorageAlertSummary, ...]
    active_alerts: tuple[StorageOpsAlert, ...]
    new_alerts: tuple[StorageOpsAlert, ...]
    recovered_keys: tuple[tuple[str, str], ...]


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


def _badge_for_amount(amount: Decimal, limit: Decimal) -> BudgetBadge:
    """Compare exact unrounded amounts against 80% and 100% thresholds (no rounding drift)."""
    if amount >= limit:
        return "exceeded_100"
    if amount * BUDGET_EXCEEDED_PERCENT >= limit * BUDGET_WARN_PERCENT:
        return "warning_80"
    return "ok"


def evaluate_combined_gross_budget(
    envelope: CombinedBudgetEnvelope,
    spend: CombinedGrossSpendInput,
) -> CombinedBudgetEvaluation:
    """Evaluate gross GCP + Cloudflare spend against both combined and GCP sub-budgets."""
    r2_usd = (
        spend.explicit_r2_storage_usd
        if spend.explicit_r2_storage_usd is not None
        else calculate_r2_storage_usd(
            spend.r2_total_stored_gb, unit_price_usd=spend.r2_unit_price_usd
        )
    )
    cf_total = spend.cloudflare_workers_usd + r2_usd + spend.r2_ops_overage_usd
    combined = spend.gcp_gross_usd + cf_total
    pct = ((combined / envelope.total_monthly_usd) * BUDGET_EXCEEDED_PERCENT).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return CombinedBudgetEvaluation(
        envelope_name=envelope.name,
        envelope_usd=envelope.total_monthly_usd,
        gcp_sub_budget_usd=envelope.gcp_sub_budget_usd,
        gcp_gross_usd=spend.gcp_gross_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        r2_storage_usd=r2_usd.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        cloudflare_total_usd=cf_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        combined_total_usd=combined.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        percent_of_envelope=pct,
        badge=_badge_for_amount(combined, envelope.total_monthly_usd),
        gcp_sub_budget_badge=_badge_for_amount(spend.gcp_gross_usd, envelope.gcp_sub_budget_usd),
    )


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


def _alerts_from_operator_summary(summary: OperatorStorageAlertSummary) -> list[StorageOpsAlert]:
    alerts: list[StorageOpsAlert] = []
    op = summary.operator_id
    if summary.fair_use.storage_alert == "high_500gb":
        alerts.append(
            StorageOpsAlert(op, "r2_storage_high_500gb", "high", "Operator R2 storage >= 500 GB.")
        )
    elif summary.fair_use.storage_alert == "soft_100gb":
        alerts.append(
            StorageOpsAlert(
                op, "r2_storage_soft_100gb", "warning", "Operator R2 storage >= 100 GB."
            )
        )
    if summary.fair_use.egress_30d_alert == "high_1000gib":
        alerts.append(
            StorageOpsAlert(
                op, "egress_30d_high_1000gib", "high", "30d outbound egress >= 1000 GiB."
            )
        )
    elif summary.fair_use.egress_30d_alert == "soft_250gib":
        alerts.append(
            StorageOpsAlert(
                op, "egress_30d_soft_250gib", "warning", "30d outbound egress >= 250 GiB."
            )
        )
    return alerts


def _alerts_from_budget(budget: CombinedBudgetEvaluation) -> list[StorageOpsAlert]:
    alerts: list[StorageOpsAlert] = []
    if budget.badge == "exceeded_100":
        alerts.append(
            StorageOpsAlert(
                "account",
                f"budget_exceeded_{budget.envelope_name}",
                "high",
                f"Combined gross spend ${budget.combined_total_usd} reached ${budget.envelope_usd}.",
            )
        )
    elif budget.badge == "warning_80":
        alerts.append(
            StorageOpsAlert(
                "account",
                f"budget_warning_{budget.envelope_name}",
                "warning",
                f"Combined gross spend ${budget.combined_total_usd} reached 80% of ${budget.envelope_usd}.",
            )
        )
    return alerts


def _write_badge_snapshot(path: Path, result: StorageBudgetPublishResult) -> None:
    payload = {
        "envelope": result.budget.envelope_name,
        "badge": result.budget.badge,
        "gcpSubBudgetBadge": result.budget.gcp_sub_budget_badge,
        "combinedTotalUsd": str(result.budget.combined_total_usd),
        "envelopeUsd": str(result.budget.envelope_usd),
        "gcpGrossUsd": str(result.budget.gcp_gross_usd),
        "cloudflareTotalUsd": str(result.budget.cloudflare_total_usd),
        "activeAlerts": [
            {"scope": a.scope, "kind": a.kind, "severity": a.severity, "summary": a.summary}
            for a in result.active_alerts
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(path)


class StorageBudgetAlertPublisher:
    """Periodic deduplicating publisher for per-operator R2 alerts and Admin budget badges."""

    def __init__(
        self,
        *,
        notify: Callable[[StorageOpsAlert], None] | None = None,
        badge_output_path: Path | None = None,
    ):
        self._notify = notify
        self._badge_output_path = badge_output_path
        self._active: dict[tuple[str, str], StorageOpsAlert] = {}

    def evaluate_and_publish(
        self, inputs: PeriodicStorageAlertInputs
    ) -> StorageBudgetPublishResult:
        """Evaluate live usage + gross spend, publish Admin badge snapshot, and notify new alerts."""
        budget = evaluate_combined_gross_budget(inputs.envelope, inputs.gross_spend)
        summaries: list[OperatorStorageAlertSummary] = []
        found: list[StorageOpsAlert] = _alerts_from_budget(budget)

        for op_id in sorted(inputs.operator_dedup_bytes):
            summary = evaluate_operator_storage_alerts(
                inputs.metrics_store,
                OperatorStorageAlertRequest(
                    operator_id=op_id,
                    dedup_bytes=inputs.operator_dedup_bytes[op_id],
                    policy=inputs.policy,
                    as_of_utc_date=inputs.as_of_utc_date,
                    now_ms=inputs.now_ms,
                ),
            )
            summaries.append(summary)
            found.extend(_alerts_from_operator_summary(summary))

        stale = inputs.metrics_store.stale_emitters(now_ms=inputs.now_ms)
        for emitter in stale:
            found.append(
                StorageOpsAlert(
                    f"emitter:{emitter}",
                    "telemetry_stale",
                    "warning",
                    f"Metrics emitter {emitter} heartbeat is stale (> 1 hour).",
                )
            )

        current = {alert.dedup_key: alert for alert in found}
        new_alerts = tuple(alert for key, alert in current.items() if key not in self._active)
        recovered = tuple(key for key in self._active if key not in current)
        self._active = current

        result = StorageBudgetPublishResult(
            budget=budget,
            operator_summaries=tuple(summaries),
            active_alerts=tuple(current.values()),
            new_alerts=new_alerts,
            recovered_keys=recovered,
        )
        if self._badge_output_path is not None:
            _write_badge_snapshot(self._badge_output_path, result)
        if self._notify is not None:
            for alert in new_alerts:
                self._notify(alert)
        return result
