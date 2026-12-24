"""Reconcile the switched business incarnation against independently held Access terms."""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.modules.portfolio.application.directory_ports import ActiveUnitCounter
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.modules.hosted_access.infrastructure.entitlement_policy import workspace_policy_guard


def _count(database, counter: ActiveUnitCounter):
    business = create_sqlite_engine(database, read_only=True)
    try:
        with business.connect() as snapshot:
            return counter(snapshot)
    finally:
        business.dispose()


def _overage_start(meta, units, prior, now, counter):
    if meta.max_units is None or units <= meta.max_units:
        return None
    if meta.overage_since is None:
        return now
    # Archiving may have resolved the previous overage between restores.
    try:
        if prior.is_file() and _count(prior, counter) <= meta.max_units:
            return now
    except OSError, SQLAlchemyError:
        # Recovery must also work when the previous incarnation is unreadable.
        pass
    return meta.overage_since


@dataclass(frozen=True, kw_only=True)
class RestoreSnapshots:
    target: Path
    prior: Path


def measure_restored_units(
    access, snapshots: RestoreSnapshots, operation_id, now, *, counter: ActiveUnitCounter
):
    with (
        workspace_policy_guard(Path(access.url.database)).acquire(),
        immediate_transaction(access) as db,
    ):
        meta = db.execute(
            text(
                "SELECT maintenance_operation_id, max_units, overage_since FROM access_meta JOIN usage_state USING(id) WHERE id=1"
            )
        ).one()
        if meta.maintenance_operation_id != operation_id:
            raise ValueError("Restore no longer owns the maintenance fence.")
        units = _count(snapshots.target, counter)
        since = _overage_start(meta, units, snapshots.prior, now, counter)
        changed = db.execute(
            text("""UPDATE usage_state SET restored_units=:units, restored_units_at=:now,
            overage_since=:since,
            revision=revision+1 WHERE id=1"""),
            dict(units=units, now=now, since=since),
        )
        if changed.rowcount != 1:
            raise ValueError("Missing workspace usage state.")
