"""Bounded H07 provisioning/delivery alerting, deduplication, recovery notices, and metrics."""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.storage_alerts import (
    PeriodicStorageAlertInputs,
    StorageBudgetAlertPublisher,
    StorageBudgetPublishResult,
)


@dataclass(frozen=True)
class H07Alert:
    operation_id: str
    stage: str
    kind: str
    summary: str

    @property
    def dedup_key(self) -> tuple[str, str]:
        return (self.operation_id, self.stage)


@dataclass(frozen=True)
class H07RecoveryNotice:
    operation_id: str
    stage: str
    previous_kind: str


@dataclass(frozen=True)
class H07TimingMetric:
    operation_id: str
    time_to_readiness_ms: int | None
    time_waiting_for_claim_ms: int | None


@dataclass(frozen=True)
class H07AlertEvaluation:
    active: tuple[H07Alert, ...]
    new_alerts: tuple[H07Alert, ...]
    recovered: tuple[H07RecoveryNotice, ...]
    metrics: tuple[H07TimingMetric, ...]


@dataclass(frozen=True)
class AlertThresholds:
    stale_lease_grace_ms: int = 0
    max_queue_age_ms: int = 300_000
    repeated_failure_threshold: int = 2


def _collect_job_alerts(
    db,
    deployment_id: str,
    profile: str,
    now: int,
    thresholds: AlertThresholds,
) -> list[H07Alert]:
    rows = (
        db.execute(
            text("""SELECT operation_id, stage, state, attempt, lease_until, next_due_at, last_reason
            FROM provisioning_jobs
            WHERE deployment_id=:deployment AND profile=:profile AND state != 'succeeded'
            ORDER BY operation_id LIMIT 200"""),
            {"deployment": deployment_id, "profile": profile},
        )
        .mappings()
        .all()
    )
    alerts: list[H07Alert] = []
    for row in rows:
        alert = _classify_job(row, now, thresholds)
        if alert is not None:
            alerts.append(alert)
    return alerts


def _classify_job(row, now: int, thresholds: AlertThresholds) -> H07Alert | None:
    if row["last_reason"] == "ownership_mismatch":
        return H07Alert(
            row["operation_id"],
            row["stage"],
            "conflicting_receipt",
            "Provisioning paused on conflicting receipt or ownership.",
        )
    if (
        row["state"] == "running"
        and row["lease_until"] is not None
        and row["lease_until"] + thresholds.stale_lease_grace_ms <= now
    ):
        return H07Alert(
            row["operation_id"],
            row["stage"],
            "stale_worker",
            "Provisioning worker lease expired without heartbeat.",
        )
    if row["state"] == "needs_attention" or row["attempt"] >= thresholds.repeated_failure_threshold:
        return H07Alert(
            row["operation_id"],
            row["stage"],
            "repeated_failure",
            "Provisioning requires attention after failures.",
        )
    if (
        row["state"] == "pending"
        and row["next_due_at"] is not None
        and row["next_due_at"] <= now - thresholds.max_queue_age_ms
    ):
        return H07Alert(
            row["operation_id"],
            row["stage"],
            "queue_age",
            "Provisioning job waited past queue age threshold.",
        )
    return None


def _collect_delivery_alerts(db, *, deployment_id: str, profile: str) -> list[H07Alert]:
    rows = (
        db.execute(
            text("""SELECT b.operation_id, b.state, j.state AS job_state, r.protection_state
            FROM invitation_outbox b
            JOIN provisioning_jobs j ON j.operation_id=b.operation_id
            LEFT JOIN workspace_recovery_status r ON r.operator_id=j.operator_id
            WHERE j.deployment_id=:deployment AND j.profile=:profile
              AND (b.state='uncertain' OR (j.state='succeeded' AND coalesce(r.protection_state,'') NOT IN ('healthy','unchanged')))
            ORDER BY b.operation_id LIMIT 200"""),
            {"deployment": deployment_id, "profile": profile},
        )
        .mappings()
        .all()
    )
    alerts: list[H07Alert] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if row["state"] == "uncertain":
            key = (row["operation_id"], "delivery")
            if key not in seen:
                seen.add(key)
                alerts.append(
                    H07Alert(
                        row["operation_id"],
                        "delivery",
                        "uncertain_delivery",
                        "Invitation delivery outcome is uncertain.",
                    )
                )
        if row["job_state"] == "succeeded" and row["protection_state"] not in (
            "healthy",
            "unchanged",
        ):
            key = (row["operation_id"], "protection")
            if key not in seen:
                seen.add(key)
                alerts.append(
                    H07Alert(
                        row["operation_id"],
                        "protection",
                        "protection_gap",
                        "Ready workspace has a recovery protection gap.",
                    )
                )
    return alerts


def _collect_metrics(db, *, deployment_id: str, profile: str, now: int) -> list[H07TimingMetric]:
    rows = (
        db.execute(
            text("""SELECT j.operation_id, o.created_at,
                (SELECT max(pr.recorded_at) FROM provisioning_receipts pr
                 WHERE pr.operation_id=j.operation_id AND pr.stage='protect') AS ready_at,
                (SELECT min(i.claimed_at) FROM invitations i
                 JOIN invitation_outbox b ON b.invitation_id=i.invitation_id
                 WHERE b.operation_id=j.operation_id AND i.claimed_at IS NOT NULL) AS claimed_at
            FROM provisioning_jobs j
            JOIN operations o ON o.operation_id=j.operation_id
            WHERE j.deployment_id=:deployment AND j.profile=:profile
            ORDER BY o.created_at DESC LIMIT 200"""),
            {"deployment": deployment_id, "profile": profile},
        )
        .mappings()
        .all()
    )
    metrics: list[H07TimingMetric] = []
    for row in rows:
        ready_at = row["ready_at"]
        claimed_at = row["claimed_at"]
        to_ready = None if ready_at is None else max(0, int(ready_at) - int(row["created_at"]))
        waiting_claim = (
            None
            if ready_at is None
            else max(0, int(claimed_at if claimed_at is not None else now) - int(ready_at))
        )
        metrics.append(H07TimingMetric(row["operation_id"], to_ready, waiting_claim))
    return metrics


class H07AlertTracker:
    """Deduplicates H07 alerts by (operation_id, stage) and emits recovery notices."""

    def __init__(
        self,
        *,
        storage_publisher: StorageBudgetAlertPublisher | None = None,
        storage_inputs_provider: Callable[[], PeriodicStorageAlertInputs] | None = None,
    ):
        self._active: dict[tuple[str, str], H07Alert] = {}
        self._storage_publisher = storage_publisher
        self._storage_inputs_provider = storage_inputs_provider
        self.last_storage_budget: StorageBudgetPublishResult | None = None

    def evaluate(
        self,
        engine,
        *,
        deployment_id: str,
        profile: str,
        now: int,
        thresholds: AlertThresholds = AlertThresholds(),
    ) -> H07AlertEvaluation:
        with engine.connect() as db:
            found = _collect_job_alerts(
                db, deployment_id, profile, now, thresholds
            ) + _collect_delivery_alerts(db, deployment_id=deployment_id, profile=profile)
            metrics = _collect_metrics(db, deployment_id=deployment_id, profile=profile, now=now)
        if self._storage_publisher is not None and self._storage_inputs_provider is not None:
            self.last_storage_budget = self._storage_publisher.evaluate_and_publish(
                self._storage_inputs_provider()
            )
        current: dict[tuple[str, str], H07Alert] = {}
        for alert in found:
            current.setdefault(alert.dedup_key, alert)
        new_alerts = tuple(
            alert
            for key, alert in current.items()
            if key not in self._active or self._active[key].kind != alert.kind
        )
        recovered = tuple(
            H07RecoveryNotice(key[0], key[1], prev.kind)
            for key, prev in self._active.items()
            if key not in current
        )
        self._active = current
        return H07AlertEvaluation(
            active=tuple(current.values()),
            new_alerts=new_alerts,
            recovered=recovered,
            metrics=tuple(metrics),
        )
