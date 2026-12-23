"""Admin-only projection of authenticated workspace measurements."""

from sqlalchemy import text
from app.modules.hosted_access.application.source_contracts import subscription_access_allowed
from app.modules.hosted_admin.application.ui_contracts import UnitObservation, UnitTotals

REFRESH_MS = 60_000
STALE_MS = 3 * REFRESH_MS

UNIT_COLUMNS = """obs.active_units,obs.unit_overage_since,obs.resource_generation,obs.unit_measured_at,
obs.applied_policy_revision,obs.unit_state,ws.effective_policy_revision,
ws.effective_starts_at,ws.effective_expires_at,ws.effective_plan_code,ws.effective_lifecycle,ws.effective_max_units, """


def observation(row, now):
    if row["unit_state"] is None:
        return UnitObservation()
    state = row["unit_state"]
    if state == "known" and (
        row["unit_measured_at"] <= now - STALE_MS
        or row["applied_policy_revision"] != row["effective_policy_revision"]
    ):
        state = "stale"
    return UnitObservation(
        expires_in_ms=row["unit_measured_at"] + STALE_MS - now if state == "known" else None,
        state=state,
        review_required=state == "known"
        and row["unit_overage_since"] is not None
        and now >= row["unit_overage_since"] + 30 * 86_400_000
        and subscription_access_allowed(
            row["effective_lifecycle"], row["effective_starts_at"], row["effective_expires_at"], now
        )
        and row["effective_max_units"] is not None
        and row["active_units"] > row["effective_max_units"],
        active_units=row["active_units"],
        resource_generation=row["resource_generation"],
        measured_at=row["unit_measured_at"],
        applied_policy_revision=row["applied_policy_revision"],
    )


def totals(db, selection, params, now):
    row = db.execute(
        text(f"""WITH matches AS (
      SELECT obs.active_units,obs.unit_measured_at,obs.unit_state='known' AND obs.unit_measured_at>:cutoff
      AND obs.applied_policy_revision=ws.effective_policy_revision AS fresh
      {selection})
      SELECT count(*) AS total,count(*) FILTER (WHERE fresh) AS known,
      count(*)-count(active_units) AS unavailable,
      min(unit_measured_at) FILTER (WHERE fresh) AS earliest,
      sum(active_units) FILTER (WHERE fresh) AS units FROM matches"""),
        params | dict(cutoff=now - STALE_MS),
    ).one()
    return row.total, UnitTotals(
        expires_in_ms=row.earliest + STALE_MS - now if row.earliest is not None else None,
        known=row.known,
        unavailable=row.unavailable,
        stale=row.total - row.known - row.unavailable,
        active_units=row.units,
    )


def observation_snapshot(db, operator_id):
    return db.execute(
        text(
            "SELECT revision, observed_at, resource_generation FROM operator_source_observations WHERE operator_id=:op"
        ),
        dict(op=operator_id),
    ).one_or_none()


def _conflicts(old, reading, report, epoch):
    if not old or old["access_epoch"] != epoch or old["resource_generation"] is None:
        return False
    if report is None:
        return True
    return report.resource_generation == old["resource_generation"] and (
        report.binding_id != old["unit_binding_id"]
        or (
            report.measured_at is not None
            and report.measured_at == old["unit_measured_at"]
            and reading.source_revision == old["unit_source_revision"]
            and report.active_units != old["active_units"]
        )
    )


def _ordered(old, reading, report, epoch):
    if not old or old["access_epoch"] != epoch:
        return True
    if old["resource_generation"] is None:
        return old["observed_at"] is None or reading.observed_at >= old["observed_at"]
    if report is None or report.resource_generation < old["resource_generation"]:
        return False
    if report.resource_generation > old["resource_generation"]:
        return reading.observed_at >= old["unit_reported_at"]
    return (
        report.binding_id == old["unit_binding_id"]
        and reading.source_revision >= old["unit_source_revision"]
        and reading.observed_at > old["unit_reported_at"]
        and report.policy_revision >= old["applied_policy_revision"]
        and (
            report.measured_at is None
            or old["unit_measured_at"] is None
            or report.measured_at >= old["unit_measured_at"]
        )
    )


def _matches(reading, target, scope, epoch, report):
    binding = getattr(reading, "binding", None)
    if binding is not None and (
        binding.scope != scope
        or binding.access_epoch != epoch
        or binding.deployment_id != target.deployment_id
    ):
        return False
    if report is None:
        return binding is None
    return (
        binding is not None
        and binding.binding_id == report.binding_id
        and binding.resource_generation == report.resource_generation
        and report.policy_revision == target.effective_policy_revision
        and "source-receipt:" + report.policy_receipt == target.effective_receipt_ref
        and (report.measured_at is None or report.measured_at <= reading.observed_at)
    )


def _unit_values(old, epoch, reading, report):
    same = old and old["access_epoch"] == epoch and old["unit_state"] is not None
    if report is None and not same:
        return dict.fromkeys(
            (
                "unit_overage_since",
                "unit_state",
                "unit_binding_id",
                "resource_generation",
                "applied_policy_revision",
                "unit_measured_at",
                "unit_reported_at",
                "unit_source_revision",
                "active_units",
            )
        )
    if report is None:
        return dict(
            unit_binding_id=old["unit_binding_id"],
            resource_generation=old["resource_generation"],
            applied_policy_revision=old["applied_policy_revision"],
            unit_measured_at=old["unit_measured_at"],
            unit_reported_at=old["unit_reported_at"],
            unit_source_revision=old["unit_source_revision"],
            active_units=old["active_units"],
            unit_state="stale" if old["active_units"] is not None else "unavailable",
        )
    count, measured = report.active_units, report.measured_at
    state = "known" if count is not None else "unavailable"
    if (
        count is None
        and same
        and old["resource_generation"] == report.resource_generation
        and old["active_units"] is not None
    ):
        count, measured, state = old["active_units"], old["unit_measured_at"], "stale"
    return dict(
        unit_overage_since=report.overage_since,
        unit_binding_id=report.binding_id,
        resource_generation=report.resource_generation,
        applied_policy_revision=report.policy_revision,
        active_units=count,
        unit_measured_at=measured,
        unit_reported_at=reading.observed_at,
        unit_source_revision=reading.source_revision,
        unit_state=state,
    )


def _replacement_status(row, epoch, prior):
    # Scheduled failures preserve the accepted report even when they advance revision.
    if (
        row
        and row["access_epoch"] == epoch
        and row["freshness_state"] == "known"
        and (
            prior is None
            or row["observed_at"] != prior.observed_at
            or row["resource_generation"] != prior.resource_generation
        )
    ):
        return "superseded"
    return "unavailable"


def save_observation(connection, *, scope, access_epoch, reading, window):
    prior, now = window
    target = connection.execute(
        text("""SELECT m.deployment_id,s.effective_policy_revision,s.effective_receipt_ref
        FROM operators o CROSS JOIN control_meta m LEFT JOIN workspace_subscriptions s USING(operator_id)
        WHERE o.operator_id=:op AND o.workspace_id=:ws AND o.access_epoch=:epoch AND o.setup_state!='retired'"""),
        dict(op=scope.operator_id, ws=scope.workspace_id, epoch=access_epoch),
    ).one_or_none()
    if target is None:
        return "conflict"
    old = (
        connection.execute(
            text("SELECT * FROM operator_source_observations WHERE operator_id=:op"),
            dict(op=scope.operator_id),
        )
        .mappings()
        .one_or_none()
    )
    report = getattr(reading, "units", None)
    if reading is not None and (
        reading.observed_at > now
        or not _matches(reading, target, scope, access_epoch, report)
        or _conflicts(old, reading, report, access_epoch)
    ):
        return "conflict"
    if reading is None:
        if (old["revision"] if old else None) != (prior.revision if prior else None):
            return _replacement_status(old, access_epoch, prior)
    elif not _ordered(old, reading, report, access_epoch):
        return "superseded"
    params = dict(
        operator_id=scope.operator_id,
        workspace_id=scope.workspace_id,
        access_epoch=access_epoch,
        effective_enabled=int(reading.effective_enabled) if reading else None,
        checked_at=now,
        freshness_state="known" if reading else "unavailable",
        revision=old["revision"] + 1 if old else 1,
    )
    for field in (
        "usage_bytes",
        "usable_bytes",
        "sqlite_bytes",
        "r2_dedup_bytes",
        "r2_object_count",
        "source_revision",
        "observed_at",
    ):
        params[field] = getattr(reading, field, None)
    params.update(_unit_values(old, access_epoch, reading, report))
    # All column names are fixed above. Only values come from the report.
    fields = ",".join(params)
    values = ",".join(":" + key for key in params)
    updates = ",".join(
        f"{key}=excluded.{key}" for key in params if key not in ("operator_id", "workspace_id")
    )
    connection.execute(
        text(f"""INSERT INTO operator_source_observations({fields}) VALUES({values})
        ON CONFLICT(operator_id) DO UPDATE SET {updates}"""),
        params,
    )
    return params["freshness_state"]
