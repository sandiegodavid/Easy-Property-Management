"""Reconcile the switched business incarnation against independently held Access terms."""

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.modules.portfolio.infrastructure.directory_reader import active_unit_count
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.modules.hosted_access.infrastructure.entitlement_policy import workspace_policy_guard


def _count(database):
    business = create_sqlite_engine(database, read_only=True)
    try:
        with business.connect() as snapshot:
            return active_unit_count(snapshot)
    finally:
        business.dispose()


def _overage_start(meta, units, prior, now):
    if meta.max_units is None or units <= meta.max_units:
        return None
    if meta.overage_since is None:
        return now
    # Archiving may have resolved the previous overage between restores.
    try:
        if prior.is_file() and _count(prior) <= meta.max_units:
            return now
    except OSError, SQLAlchemyError:
        # Recovery must also work when the previous incarnation is unreadable.
        pass
    return meta.overage_since


def measure_restored_units(access, database, operation_id, now, prior):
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
        units = _count(database)
        since = _overage_start(meta, units, prior, now)
        changed = db.execute(
            text("""UPDATE usage_state SET restored_units=:units, restored_units_at=:now,
            overage_since=:since,
            revision=revision+1 WHERE id=1"""),
            dict(units=units, now=now, since=since),
        )
        if changed.rowcount != 1:
            raise ValueError("Missing workspace usage state.")
