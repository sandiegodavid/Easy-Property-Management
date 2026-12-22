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

import argparse
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from typing import Literal

from app.modules.host_agent.infrastructure.blob_contracts import BlobProxyPolicy
from app.modules.host_agent.infrastructure.blob_metrics import (
    FairUseAlerts,
    ReloadablePolicyLoader,
    TransferMetricsStore,
)
from app.platform.sqlite_engine import create_sqlite_engine

R2_FREE_TIER_GB = 10
DEFAULT_R2_FORWARD_USD_PER_GB = Decimal("0.0185")
DEFAULT_WORKERS_PAID_USD = Decimal("5.00")
BUDGET_WARN_PERCENT = Decimal("80")
BUDGET_EXCEEDED_PERCENT = Decimal("100")
DEFAULT_MAX_INPUT_STALENESS_MS = 24 * 3600 * 1000

BudgetBadge = Literal["ok", "warning_80", "exceeded_100", "unavailable"]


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
    """Compute exact unrounded R2 monthly storage cost (ceil(total_GB) minus 10 GB free)."""
    if total_stored_gb <= 0:
        return Decimal("0")
    billed_units = max(0, math.ceil(total_stored_gb) - free_tier_gb)
    return Decimal(billed_units) * unit_price_usd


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


def _load_active_alert_keys(path: Path) -> set[tuple[str, str]]:
    if not path.is_file():
        return set()
    raw = json.loads(path.read_text(encoding="utf-8"))
    keys = raw.get("activeKeys", []) if isinstance(raw, dict) else []
    return {
        (str(item[0]), str(item[1])) for item in keys if isinstance(item, list) and len(item) == 2
    }


def _save_active_alert_keys(path: Path, active_keys: set[tuple[str, str]]) -> None:
    payload = {"activeKeys": sorted([scope, kind] for scope, kind in active_keys)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o640)
    tmp.replace(path)


def _append_notification_log(path: Path, event: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


class StorageBudgetAlertPublisher:
    """Periodic deduplicating publisher for per-operator R2 alerts and Admin budget badges."""

    def __init__(
        self,
        *,
        notify: Callable[[StorageOpsAlert], None] | None = None,
        notify_recovery: Callable[[tuple[str, str]], None] | None = None,
        badge_output_path: Path | None = None,
        state_path: Path | None = None,
    ):
        self._notify = notify
        self._notify_recovery = notify_recovery
        self._badge_output_path = badge_output_path
        self._state_path = state_path
        self._active_keys: set[tuple[str, str]] = (
            _load_active_alert_keys(state_path) if state_path is not None else set()
        )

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

        for emitter in inputs.metrics_store.stale_emitters(now_ms=inputs.now_ms):
            found.append(
                StorageOpsAlert(
                    f"emitter:{emitter}",
                    "telemetry_stale",
                    "warning",
                    f"Metrics emitter {emitter} heartbeat is stale (> 1 hour).",
                )
            )

        current = {alert.dedup_key: alert for alert in found}
        new_alerts = tuple(alert for key, alert in current.items() if key not in self._active_keys)
        recovered = tuple(sorted(key for key in self._active_keys if key not in current))
        self._active_keys = set(current)
        if self._state_path is not None:
            _save_active_alert_keys(self._state_path, self._active_keys)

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
        if self._notify_recovery is not None:
            for key in recovered:
                self._notify_recovery(key)
        return result


def load_storage_budget_badge(badge_path: Path) -> dict[str, object] | None:
    """Read the latest published Admin storage/budget badge JSON snapshot."""
    if not badge_path.is_file():
        return None
    return json.loads(badge_path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class StorageAlertRuntimeConfig:
    """File-backed inputs for one scheduled production storage & budget alert evaluation."""

    admin_db: Path
    deployment_id: str
    profile_ref: str
    metrics_db: Path
    operator_usage_path: Path
    billing_spend_path: Path
    badge_output_path: Path
    state_path: Path | None = None
    notify_log_path: Path | None = None
    policy_file: Path | None = None
    envelope_name: Literal["pilot_0", "growth_100"] = "pilot_0"
    as_of_utc_date: str | None = None
    now_ms: int | None = None
    max_input_staleness_ms: int = DEFAULT_MAX_INPUT_STALENESS_MS


def write_deployment_id_file(path: Path, deployment_id: str) -> None:
    """Atomically write root-only 0600 deployment-id file for systemd LoadCredential."""
    cleaned = deployment_id.strip()
    if not cleaned:
        raise ValueError("deployment_id must be non-empty.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(f"{cleaned}\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _atomic_write_json(
    path: Path,
    payload: dict[str, object],
    *,
    mode: int = 0o640,
    owner: tuple[int, int] | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, mode)
    if owner is not None:
        os.chown(tmp, owner[0], owner[1])
    tmp.replace(path)


def _sum_operator_r2_bytes(workspace_dir: Path) -> int:
    for rel in ("live/database/property-management.sqlite", "live/property-management.sqlite"):
        db_path = workspace_dir / rel
        if db_path.is_file():
            with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as conn:
                row = conn.execute(
                    "SELECT COALESCE(SUM(sz), 0) FROM ("
                    "  SELECT fr.content_sha256, MAX(fr.size_bytes) AS sz "
                    "  FROM file_records fr "
                    "  JOIN file_content_locations fcl ON fcl.file_id = fr.id "
                    "  WHERE fcl.storage_provider = 'r2' "
                    "  GROUP BY fr.content_sha256"
                    ")"
                ).fetchone()
                return int(row[0]) if row and row[0] is not None else 0
    return 0


def collect_operator_r2_usage(
    *,
    inventory_db: Path,
    data_root: Path,
    output_path: Path,
    now_ms: int | None = None,
    owner: tuple[int, int] | None = None,
) -> dict[str, object]:
    """Measure deduplicated R2 evidence bytes per active operator and write usage snapshot."""
    ts = int(time.time() * 1000) if now_ms is None else int(now_ms)
    operators: dict[str, int] = {}
    with closing(sqlite3.connect(inventory_db.as_uri() + "?mode=ro", uri=True)) as conn:
        rows = conn.execute(
            "SELECT rb.operator_id, rb.workspace_relative_ref "
            "FROM resource_bindings rb "
            "JOIN operator_principals op ON op.operator_id = rb.operator_id "
            "WHERE op.retired_at IS NULL AND rb.role = 'active'"
        ).fetchall()
    for op_id, ws_ref in rows:
        parts = str(ws_ref).split(":", 1)
        if len(parts) == 2 and parts[0] == "workspace" and parts[1]:
            operators[str(op_id)] = _sum_operator_r2_bytes(data_root / "workspace" / parts[1])
    payload: dict[str, object] = {"collected_at_ms": ts, "operators": operators}
    _atomic_write_json(output_path, payload, owner=owner)
    return payload


def write_gross_billing_snapshot(
    output_path: Path,
    *,
    spend: CombinedGrossSpendInput,
    collected_at_ms: int,
    source: str,
    owner: tuple[int, int] | None = None,
) -> dict[str, object]:
    """Write a timestamped measured cloud billing snapshot for storage alert evaluation."""
    payload: dict[str, object] = {
        "collected_at_ms": int(collected_at_ms),
        "source": source,
        "gcp_gross_usd": str(spend.gcp_gross_usd),
        "cloudflare_workers_usd": str(spend.cloudflare_workers_usd),
        "r2_total_stored_gb": str(spend.r2_total_stored_gb),
        "r2_unit_price_usd": str(spend.r2_unit_price_usd),
        "r2_ops_overage_usd": str(spend.r2_ops_overage_usd),
    }
    if spend.explicit_r2_storage_usd is not None:
        payload["explicit_r2_storage_usd"] = str(spend.explicit_r2_storage_usd)
    _atomic_write_json(output_path, payload, owner=owner)
    return payload


def _is_fresh_timestamp(raw: object, *, now_ms: int, max_staleness_ms: int) -> bool:
    if not isinstance(raw, int) or isinstance(raw, bool):
        return False
    return 0 <= (now_ms - raw) <= max_staleness_ms


def _load_gross_spend(
    path: Path, *, now_ms: int, max_staleness_ms: int
) -> tuple[CombinedGrossSpendInput | None, str | None]:
    if not path.is_file():
        return None, "billing_spend:missing"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not _is_fresh_timestamp(
            raw.get("collected_at_ms"), now_ms=now_ms, max_staleness_ms=max_staleness_ms
        ):
            return None, "billing_spend:stale"
        explicit_r2 = raw.get("explicit_r2_storage_usd")
        return (
            CombinedGrossSpendInput(
                gcp_gross_usd=Decimal(str(raw["gcp_gross_usd"])),
                cloudflare_workers_usd=Decimal(
                    str(raw.get("cloudflare_workers_usd", DEFAULT_WORKERS_PAID_USD))
                ),
                r2_total_stored_gb=Decimal(str(raw.get("r2_total_stored_gb", "0"))),
                r2_unit_price_usd=Decimal(
                    str(raw.get("r2_unit_price_usd", DEFAULT_R2_FORWARD_USD_PER_GB))
                ),
                r2_ops_overage_usd=Decimal(str(raw.get("r2_ops_overage_usd", "0.00"))),
                explicit_r2_storage_usd=(
                    Decimal(str(explicit_r2)) if explicit_r2 is not None else None
                ),
            ),
            None,
        )
    except OSError, ValueError, KeyError, TypeError:
        return None, "billing_spend:invalid"


def _load_operator_dedup_bytes(
    path: Path, *, now_ms: int, max_staleness_ms: int
) -> tuple[dict[str, int] | None, str | None]:
    if not path.is_file():
        return None, "operator_usage:missing"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not _is_fresh_timestamp(
            raw.get("collected_at_ms"), now_ms=now_ms, max_staleness_ms=max_staleness_ms
        ):
            return None, "operator_usage:stale"
        ops = raw.get("operators")
        if not isinstance(ops, dict):
            return None, "operator_usage:invalid"
        return {str(k): int(v) for k, v in ops.items()}, None
    except OSError, ValueError, TypeError:
        return None, "operator_usage:invalid"


def _publish_unavailable_inputs(
    config: StorageAlertRuntimeConfig,
    *,
    envelope: CombinedBudgetEnvelope,
    problems: list[str],
    callbacks: tuple[Callable[[StorageOpsAlert], None], Callable[[tuple[str, str]], None]],
) -> StorageBudgetPublishResult:
    emit_alert, emit_recovery = callbacks
    alert = StorageOpsAlert(
        "account",
        "storage_alert_inputs_unavailable",
        "warning",
        "Storage/billing alert inputs are missing or stale: " + ", ".join(problems),
    )
    active_keys = _load_active_alert_keys(config.state_path) if config.state_path else set()
    current = {alert.dedup_key: alert}
    new_alerts = tuple(a for k, a in current.items() if k not in active_keys)
    recovered = tuple(sorted(k for k in active_keys if k not in current))
    if config.state_path is not None:
        _save_active_alert_keys(config.state_path, set(current))
    budget = CombinedBudgetEvaluation(
        envelope_name=envelope.name,
        envelope_usd=envelope.total_monthly_usd,
        gcp_sub_budget_usd=envelope.gcp_sub_budget_usd,
        gcp_gross_usd=Decimal("0.00"),
        r2_storage_usd=Decimal("0.00"),
        cloudflare_total_usd=Decimal("0.00"),
        combined_total_usd=Decimal("0.00"),
        percent_of_envelope=Decimal("0.00"),
        badge="unavailable",
        gcp_sub_budget_badge="unavailable",
    )
    result = StorageBudgetPublishResult(
        budget=budget,
        operator_summaries=(),
        active_alerts=(alert,),
        new_alerts=new_alerts,
        recovered_keys=recovered,
    )
    payload = {
        "envelope": envelope.name,
        "badge": "unavailable",
        "gcpSubBudgetBadge": "unavailable",
        "inputsStatus": "unavailable",
        "missingOrStaleInputs": problems,
        "combinedTotalUsd": None,
        "envelopeUsd": str(envelope.total_monthly_usd),
        "gcpGrossUsd": None,
        "cloudflareTotalUsd": None,
        "activeAlerts": [
            {
                "scope": alert.scope,
                "kind": alert.kind,
                "severity": alert.severity,
                "summary": alert.summary,
            }
        ],
    }
    _atomic_write_json(config.badge_output_path, payload, mode=0o644)
    for item in new_alerts:
        emit_alert(item)
    for key in recovered:
        emit_recovery(key)
    return result


def run_scheduled_storage_alerts(
    config: StorageAlertRuntimeConfig,
    *,
    notify: Callable[[StorageOpsAlert], None] | None = None,
    notify_recovery: Callable[[tuple[str, str]], None] | None = None,
) -> StorageBudgetPublishResult:
    """Scheduled production caller wiring H07AlertTracker to real metrics, billing & badge file."""
    from app.modules.hosted_admin.infrastructure.h07_alerts import H07AlertTracker

    envelope = (
        GROWTH_100_BUDGET_ENVELOPE
        if config.envelope_name == "growth_100"
        else PILOT_0_BUDGET_ENVELOPE
    )
    now = int(time.time() * 1000) if config.now_ms is None else int(config.now_ms)

    def _emit_alert(alert: StorageOpsAlert) -> None:
        if config.notify_log_path is not None:
            _append_notification_log(
                config.notify_log_path,
                {
                    "event": "alert",
                    "at_ms": now,
                    "scope": alert.scope,
                    "kind": alert.kind,
                    "severity": alert.severity,
                    "summary": alert.summary,
                },
            )
        if notify is not None:
            notify(alert)

    def _emit_recovery(key: tuple[str, str]) -> None:
        if config.notify_log_path is not None:
            _append_notification_log(
                config.notify_log_path,
                {"event": "recovered", "at_ms": now, "scope": key[0], "kind": key[1]},
            )
        if notify_recovery is not None:
            notify_recovery(key)

    dedup_map, usage_err = _load_operator_dedup_bytes(
        config.operator_usage_path, now_ms=now, max_staleness_ms=config.max_input_staleness_ms
    )
    gross_spend, billing_err = _load_gross_spend(
        config.billing_spend_path, now_ms=now, max_staleness_ms=config.max_input_staleness_ms
    )
    problems = [err for err in (usage_err, billing_err) if err is not None]
    if problems or dedup_map is None or gross_spend is None:
        return _publish_unavailable_inputs(
            config,
            envelope=envelope,
            problems=problems,
            callbacks=(_emit_alert, _emit_recovery),
        )

    metrics_store = TransferMetricsStore(config.metrics_db)
    policy = ReloadablePolicyLoader(config.policy_file).get()
    publisher = StorageBudgetAlertPublisher(
        notify=_emit_alert,
        notify_recovery=_emit_recovery,
        badge_output_path=config.badge_output_path,
        state_path=config.state_path,
    )
    inputs = PeriodicStorageAlertInputs(
        metrics_store=metrics_store,
        operator_dedup_bytes=dedup_map,
        policy=policy,
        envelope=envelope,
        gross_spend=gross_spend,
        as_of_utc_date=config.as_of_utc_date,
        now_ms=now,
    )
    tracker = H07AlertTracker(
        storage_publisher=publisher,
        storage_inputs_provider=lambda: inputs,
    )
    engine = create_sqlite_engine(config.admin_db)
    try:
        tracker.evaluate(
            engine,
            deployment_id=config.deployment_id,
            profile=config.profile_ref,
            now=now,
        )
    finally:
        engine.dispose()
    assert tracker.last_storage_budget is not None
    return tracker.last_storage_budget


def _resolve_deployment_id(args: argparse.Namespace) -> str:
    if args.deployment_id:
        cleaned = str(args.deployment_id).strip()
        if cleaned:
            return cleaned
    if args.deployment_id_file is not None:
        cleaned = args.deployment_id_file.read_text(encoding="utf-8").strip()
        if cleaned:
            return cleaned
    creds_dir = os.environ.get("CREDENTIALS_DIRECTORY")
    if creds_dir:
        cred_path = Path(creds_dir) / "deployment-id"
        if cred_path.is_file():
            cleaned = cred_path.read_text(encoding="utf-8").strip()
            if cleaned:
                return cleaned
    raise ValueError(
        "A non-empty deployment_id is required via --deployment-id, --deployment-id-file, "
        "or $CREDENTIALS_DIRECTORY/deployment-id."
    )


def build_storage_alerts_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scheduled production evaluator for R2 fair-use & combined cloud budget alerts."
    )
    parser.add_argument("--admin-db", type=Path, required=True)
    dep_group = parser.add_mutually_exclusive_group(required=False)
    dep_group.add_argument("--deployment-id", default=None)
    dep_group.add_argument("--deployment-id-file", type=Path, default=None)
    parser.add_argument("--profile-ref", default="r2-sqlite-v1")
    parser.add_argument("--metrics-db", type=Path, required=True)
    parser.add_argument("--operator-usage", type=Path, required=True)
    parser.add_argument("--billing-spend", type=Path, required=True)
    parser.add_argument("--badge-output", type=Path, required=True)
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument("--notify-log", type=Path, default=None)
    parser.add_argument("--policy-file", type=Path, default=None)
    parser.add_argument("--envelope", choices=("pilot_0", "growth_100"), default="pilot_0")
    parser.add_argument("--as-of-utc-date", default=None)
    parser.add_argument("--now-ms", type=int, default=None)
    parser.add_argument(
        "--max-input-staleness-ms", type=int, default=DEFAULT_MAX_INPUT_STALENESS_MS
    )
    return parser


def run_storage_alerts_cli(argv: list[str] | None = None) -> int:
    args = build_storage_alerts_cli_parser().parse_args(argv)
    deployment_id = _resolve_deployment_id(args)
    emitted: list[dict[str, str]] = []
    recovered: list[list[str]] = []
    result = run_scheduled_storage_alerts(
        StorageAlertRuntimeConfig(
            admin_db=args.admin_db,
            deployment_id=deployment_id,
            profile_ref=args.profile_ref,
            metrics_db=args.metrics_db,
            operator_usage_path=args.operator_usage,
            billing_spend_path=args.billing_spend,
            badge_output_path=args.badge_output,
            state_path=args.state_file,
            notify_log_path=args.notify_log,
            policy_file=args.policy_file,
            envelope_name=args.envelope,
            as_of_utc_date=args.as_of_utc_date,
            now_ms=args.now_ms,
            max_input_staleness_ms=args.max_input_staleness_ms,
        ),
        notify=lambda a: emitted.append(
            {"scope": a.scope, "kind": a.kind, "severity": a.severity, "summary": a.summary}
        ),
        notify_recovery=lambda k: recovered.append([k[0], k[1]]),
    )
    print(
        json.dumps(
            {
                "badge": result.budget.badge,
                "combined_total_usd": (
                    None
                    if result.budget.badge == "unavailable"
                    else str(result.budget.combined_total_usd)
                ),
                "emitted_alerts": emitted,
                "recovered_keys": recovered,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(run_storage_alerts_cli())
