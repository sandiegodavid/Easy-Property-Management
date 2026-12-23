"""Logical workspace storage accounting and durable usage reservations in access.sqlite."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.modules.hosted_access.application.source_contracts import subscription_access_allowed
from app.modules.hosted_access.application.managed_provider import ProviderUnavailable
from app.modules.portfolio.application.directory_ports import ActiveUnitCounter
from app.modules.hosted_access.application.ui_contracts import SubscriptionUsage

from app.modules.hosted_access.domain.models import HostedAccessError
from app.platform.hosted_contracts.operations import SemanticConflict
from app.platform.sqlite_engine import immediate_transaction

MEASUREMENT_VERSION = "logical-v1"


@dataclass(frozen=True)
class LogicalUsageMeasurement:
    committed_db_bytes: int
    retained_file_bytes: int
    business_revision: str
    r2_dedup_bytes: int = 0
    r2_object_count: int = 0

    @property
    def used_bytes(self) -> int:
        return self.committed_db_bytes + self.retained_file_bytes


@dataclass(frozen=True)
class UsageSnapshot:
    usable_bytes: int | None
    committed_db_bytes: int
    retained_file_bytes: int
    reserved_bytes: int
    observed_at: int
    business_revision: str
    measurement_version: str
    revision: int
    storage_mode: str = "unmetered_fair_use"
    plan_code: str = "pilot"
    policy_version: int = 1
    max_units: int | None = None
    subscription_lifecycle: str = "active"
    policy_revision: int = 1
    r2_dedup_bytes: int | None = None
    r2_object_count: int | None = None

    @property
    def used_bytes(self) -> int:
        return self.committed_db_bytes + self.retained_file_bytes

    @property
    def remaining_bytes(self) -> int | None:
        if self.usable_bytes is None:
            return None
        return max(0, self.usable_bytes - self.used_bytes - self.reserved_bytes)


@dataclass(frozen=True)
class UsageReservation:
    reservation_id: str
    operation_id: str
    request_hash: str
    reserved_bytes: int
    purpose: str
    source_epoch: int
    state: str


def _measure_r2_usage_on_connection(connection) -> tuple[int, int]:
    row = connection.execute(
        text(
            "SELECT COALESCE(SUM(blob_bytes), 0), COUNT(*) FROM ("
            "  SELECT fr.content_sha256, MAX(fr.size_bytes) AS blob_bytes "
            "  FROM main.file_records fr "
            "  JOIN main.file_content_locations fcl ON fcl.file_id = fr.id "
            "  WHERE fcl.storage_provider = 'r2' "
            "  GROUP BY fr.content_sha256"
            ")"
        )
    ).one()
    return int(row[0]), int(row[1])


def measure_r2_usage(business_engine: Engine) -> tuple[int | None, int | None]:
    """Measure deduplicated R2 evidence bytes and distinct object count from business SQLite."""
    try:
        with business_engine.connect() as connection:
            tables = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM main.sqlite_master WHERE type = 'table' "
                    "AND name IN ('file_records', 'file_content_locations')"
                ).all()
            }
            if tables != {"file_records", "file_content_locations"}:
                return 0, 0
            return _measure_r2_usage_on_connection(connection)
    except Exception:
        return None, None


def measure_logical_usage(business_engine: Engine) -> LogicalUsageMeasurement:
    """Measure live committed SQLite pages plus deduplicated retained local and R2 file bytes."""
    with business_engine.connect() as connection:
        page_count = int(connection.exec_driver_sql("PRAGMA main.page_count").scalar_one())
        freelist_count = int(connection.exec_driver_sql("PRAGMA main.freelist_count").scalar_one())
        page_size = int(connection.exec_driver_sql("PRAGMA main.page_size").scalar_one())
        data_version = int(connection.exec_driver_sql("PRAGMA main.data_version").scalar_one())
        committed_db_bytes = max(0, page_count - freelist_count) * page_size

        tables = {
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT name FROM main.sqlite_master WHERE type = 'table' "
                "AND name IN ('file_records', 'file_content_locations')"
            ).all()
        }
        if tables == {"file_records", "file_content_locations"}:
            retained_file_bytes = int(
                connection.execute(
                    text(
                        "SELECT COALESCE(SUM(blob_bytes), 0) FROM ("
                        "  SELECT fr.content_sha256, MAX(fr.size_bytes) AS blob_bytes "
                        "  FROM main.file_records fr "
                        "  JOIN main.file_content_locations fcl ON fcl.file_id = fr.id "
                        "  WHERE fcl.storage_provider = 'local' "
                        "    AND fcl.storage_state = 'available' "
                        "  GROUP BY fr.content_sha256"
                        ")"
                    )
                ).scalar_one()
            )
            r2_dedup_bytes, r2_object_count = _measure_r2_usage_on_connection(connection)
        else:
            retained_file_bytes = 0
            r2_dedup_bytes = 0
            r2_object_count = 0

    return LogicalUsageMeasurement(
        committed_db_bytes=committed_db_bytes,
        retained_file_bytes=retained_file_bytes,
        business_revision=f"sqlite:{data_version}:{page_count}:{freelist_count}",
        r2_dedup_bytes=r2_dedup_bytes,
        r2_object_count=r2_object_count,
    )


_ACCESS_POLICY_SELECT = text(
    "SELECT storage_mode, usable_bytes, plan_code, policy_version, "
    "max_units, subscription_lifecycle, policy_revision, subscription_effective_at, subscription_expires_at "
    "FROM main.access_meta WHERE id = 1"
)


def _read_access_policy(connection) -> dict | None:
    row = connection.execute(_ACCESS_POLICY_SELECT).mappings().one_or_none()
    return dict(row) if row is not None else None


@dataclass(frozen=True)
class _UsageMetrics:
    committed_db_bytes: int
    retained_file_bytes: int
    reserved_bytes: int
    observed_at: int
    business_revision: str
    measurement_version: str
    revision: int
    r2_dedup_bytes: int | None = None
    r2_object_count: int | None = None


def _snapshot_from_policy(meta: dict, metrics: _UsageMetrics) -> UsageSnapshot:
    return UsageSnapshot(
        usable_bytes=meta["usable_bytes"],
        storage_mode=meta["storage_mode"],
        plan_code=meta["plan_code"],
        policy_version=meta["policy_version"],
        max_units=meta["max_units"],
        subscription_lifecycle=meta["subscription_lifecycle"],
        policy_revision=meta["policy_revision"],
        committed_db_bytes=metrics.committed_db_bytes,
        retained_file_bytes=metrics.retained_file_bytes,
        reserved_bytes=metrics.reserved_bytes,
        observed_at=metrics.observed_at,
        business_revision=metrics.business_revision,
        measurement_version=metrics.measurement_version,
        revision=metrics.revision,
        r2_dedup_bytes=metrics.r2_dedup_bytes,
        r2_object_count=metrics.r2_object_count,
    )


def read_subscription_policy(access_engine: Engine, now: int) -> SubscriptionUsage | None:
    """Read the applied terms even when the business store cannot be opened."""
    with access_engine.connect() as connection:
        policy = _read_access_policy(connection)
    if policy is None:
        return None
    return SubscriptionUsage(
        access_allowed=subscription_access_allowed(
            policy["subscription_lifecycle"],
            policy["subscription_effective_at"],
            policy["subscription_expires_at"],
            now,
        ),
        plan=policy["plan_code"],
        lifecycle=policy["subscription_lifecycle"],
        policy_version=policy["policy_version"],
        policy_revision=policy["policy_revision"],
        max_units=policy["max_units"],
        active_units=None,
        measured_at=None,
    )


class UsageAccountingStore:
    """Durable logical storage admission and settlement backed by access.sqlite."""

    def __init__(
        self,
        access_engine: Engine,
        business_engine: Engine,
        *,
        clock: Callable[[], int],
        measurement_version: str = MEASUREMENT_VERSION,
    ) -> None:
        self.access_engine = access_engine
        self.business_engine = business_engine
        self.clock = clock
        self.measurement_version = measurement_version

    def read_subscription(self, counter: ActiveUnitCounter) -> SubscriptionUsage | None:
        now = self.clock()
        terms = read_subscription_policy(self.access_engine, now)
        if terms is None:
            return None
        try:
            with self.business_engine.connect() as connection:
                units = counter(connection)
                measured_at = now
        except SQLAlchemyError, OSError, ProviderUnavailable:
            return terms
        since = None
        if terms.max_units is not None and units > terms.max_units:
            with self.access_engine.connect() as db:
                since = db.scalar(text("SELECT overage_since FROM usage_state WHERE id=1"))
        return SubscriptionUsage(
            overage_since=since,
            **terms.model_dump(
                exclude_computed_fields=True,
                exclude={"active_units", "measured_at", "overage_since"},
            ),
            active_units=units,
            measured_at=measured_at,
        )

    def read_usage(self) -> UsageSnapshot | None:
        with self.access_engine.connect() as connection:
            meta = _read_access_policy(connection)
            state = (
                connection.execute(text("SELECT * FROM main.usage_state WHERE id = 1"))
                .mappings()
                .one_or_none()
            )
            if meta is None or state is None:
                return None
            reserved = int(
                connection.execute(
                    text(
                        "SELECT COALESCE(SUM(reserved_bytes), 0) "
                        "FROM main.usage_reservations "
                        "WHERE state IN ('held', 'unknown')"
                    )
                ).scalar_one()
            )
            r2_dedup_bytes, r2_object_count = measure_r2_usage(self.business_engine)
            return _snapshot_from_policy(
                meta,
                _UsageMetrics(
                    committed_db_bytes=state["committed_db_bytes"],
                    retained_file_bytes=state["retained_file_bytes"],
                    reserved_bytes=reserved,
                    observed_at=state["observed_at"],
                    business_revision=state["business_revision"],
                    measurement_version=state["measurement_version"],
                    revision=state["revision"],
                    r2_dedup_bytes=r2_dedup_bytes,
                    r2_object_count=r2_object_count,
                ),
            )

    def refresh_usage_state(self, *, business_revision: str | None = None) -> UsageSnapshot:
        """Re-measure business DB + retained files serialized under the access write lock."""
        with immediate_transaction(self.access_engine) as connection:
            measured = measure_logical_usage(self.business_engine)
            rev_label = business_revision or measured.business_revision
            now = self.clock()
            meta = _read_access_policy(connection)
            if meta is None:
                raise HostedAccessError(
                    "hosted_storage_unavailable",
                    "Workspace storage policy is not initialized.",
                    503,
                )
            existing = (
                connection.execute(text("SELECT revision FROM main.usage_state WHERE id = 1"))
                .mappings()
                .one_or_none()
            )
            next_rev = 1 if existing is None else existing["revision"] + 1
            params = {
                "business_revision": rev_label,
                "committed_db_bytes": measured.committed_db_bytes,
                "retained_file_bytes": measured.retained_file_bytes,
                "observed_at": now,
                "measurement_version": self.measurement_version,
                "revision": next_rev,
            }
            if existing is None:
                connection.execute(
                    text(
                        "INSERT INTO main.usage_state ("
                        "id, business_revision, committed_db_bytes, retained_file_bytes, "
                        "observed_at, measurement_version, revision"
                        ") VALUES ("
                        "1, :business_revision, :committed_db_bytes, :retained_file_bytes, "
                        ":observed_at, :measurement_version, :revision"
                        ")"
                    ),
                    params,
                )
            else:
                connection.execute(
                    text(
                        "UPDATE main.usage_state SET "
                        "business_revision = :business_revision, "
                        "committed_db_bytes = :committed_db_bytes, "
                        "retained_file_bytes = :retained_file_bytes, "
                        "observed_at = :observed_at, "
                        "measurement_version = :measurement_version, "
                        "revision = :revision "
                        "WHERE id = 1"
                    ),
                    params,
                )
            reserved = int(
                connection.execute(
                    text(
                        "SELECT COALESCE(SUM(reserved_bytes), 0) "
                        "FROM main.usage_reservations "
                        "WHERE state IN ('held', 'unknown')"
                    )
                ).scalar_one()
            )
            return _snapshot_from_policy(
                meta,
                _UsageMetrics(
                    committed_db_bytes=measured.committed_db_bytes,
                    retained_file_bytes=measured.retained_file_bytes,
                    reserved_bytes=reserved,
                    observed_at=now,
                    business_revision=rev_label,
                    measurement_version=self.measurement_version,
                    revision=next_rev,
                    r2_dedup_bytes=measured.r2_dedup_bytes,
                    r2_object_count=measured.r2_object_count,
                ),
            )

    def reserve(
        self,
        operation_id: str,
        request_hash: str,
        *,
        reserved_bytes: int,
        purpose: str,
        source_epoch: int,
    ) -> UsageReservation:
        """Atomically admit and record a logical storage reservation."""
        if type(reserved_bytes) is not int or reserved_bytes <= 0:
            raise HostedAccessError("hosted_storage_unavailable", "Invalid reservation size.", 503)
        with immediate_transaction(self.access_engine) as connection:
            existing = (
                connection.execute(
                    text(
                        "SELECT reservation_id, operation_id, request_hash, reserved_bytes, "
                        "purpose, source_epoch, state "
                        "FROM main.usage_reservations WHERE operation_id = :op_id"
                    ),
                    {"op_id": operation_id},
                )
                .mappings()
                .one_or_none()
            )
            if existing is not None:
                if existing["request_hash"] != request_hash:
                    raise SemanticConflict()
                return UsageReservation(**dict(existing))

            meta = (
                connection.execute(
                    text(
                        "SELECT storage_mode, usable_bytes, access_epoch "
                        "FROM main.access_meta WHERE id = 1"
                    )
                )
                .mappings()
                .one_or_none()
            )
            state = (
                connection.execute(
                    text(
                        "SELECT committed_db_bytes, retained_file_bytes "
                        "FROM main.usage_state WHERE id = 1"
                    )
                )
                .mappings()
                .one_or_none()
            )
            if meta is None or state is None:
                raise HostedAccessError(
                    "hosted_storage_unavailable",
                    "Workspace storage accounting is unavailable; contact the administrator.",
                    503,
                )
            if meta["access_epoch"] != source_epoch:
                raise HostedAccessError(
                    "hosted_session_expired", "Sign in again to this workspace.", 401
                )
            used = state["committed_db_bytes"] + state["retained_file_bytes"]
            active_reserved = int(
                connection.execute(
                    text(
                        "SELECT COALESCE(SUM(reserved_bytes), 0) "
                        "FROM main.usage_reservations "
                        "WHERE state IN ('held', 'unknown')"
                    )
                ).scalar_one()
            )
            if (
                meta["storage_mode"] != "unmetered_fair_use"
                and meta["usable_bytes"] is not None
                and used + active_reserved + reserved_bytes > meta["usable_bytes"]
            ):
                raise HostedAccessError(
                    "hosted_storage_quota_exceeded",
                    "Workspace storage limit would be exceeded. "
                    "Keep your input and contact the administrator.",
                    507,
                )
            now = self.clock()
            reservation_id = str(uuid4())
            connection.execute(
                text(
                    "INSERT INTO main.usage_reservations ("
                    "reservation_id, operation_id, request_hash, reserved_bytes, "
                    "purpose, source_epoch, state, created_at, updated_at, result_revision"
                    ") VALUES ("
                    ":res_id, :op_id, :req_hash, :bytes, :purpose, :epoch, "
                    "'held', :now, :now, NULL"
                    ")"
                ),
                {
                    "res_id": reservation_id,
                    "op_id": operation_id,
                    "req_hash": request_hash,
                    "bytes": reserved_bytes,
                    "purpose": purpose,
                    "epoch": source_epoch,
                    "now": now,
                },
            )
            return UsageReservation(
                reservation_id=reservation_id,
                operation_id=operation_id,
                request_hash=request_hash,
                reserved_bytes=reserved_bytes,
                purpose=purpose,
                source_epoch=source_epoch,
                state="held",
            )

    def settle_commit(
        self, reservation_id: str, *, result_revision: str | None = None
    ) -> UsageSnapshot:
        """Re-measure post-commit logical usage under the access lock and mark committed."""
        with immediate_transaction(self.access_engine) as connection:
            measured = measure_logical_usage(self.business_engine)
            rev_label = result_revision or measured.business_revision
            now = self.clock()
            meta = _read_access_policy(connection)
            if meta is None:
                raise HostedAccessError(
                    "hosted_storage_unavailable",
                    "Workspace storage policy is not initialized.",
                    503,
                )
            state_rev = connection.execute(
                text("SELECT revision FROM main.usage_state WHERE id = 1")
            ).scalar_one()
            next_rev = state_rev + 1
            connection.execute(
                text(
                    "UPDATE main.usage_state SET "
                    "business_revision = :business_revision, "
                    "committed_db_bytes = :committed_db_bytes, "
                    "retained_file_bytes = :retained_file_bytes, "
                    "observed_at = :observed_at, "
                    "measurement_version = :measurement_version, "
                    "revision = :revision "
                    "WHERE id = 1"
                ),
                {
                    "business_revision": rev_label,
                    "committed_db_bytes": measured.committed_db_bytes,
                    "retained_file_bytes": measured.retained_file_bytes,
                    "observed_at": now,
                    "measurement_version": self.measurement_version,
                    "revision": next_rev,
                },
            )
            connection.execute(
                text(
                    "UPDATE main.usage_reservations SET "
                    "state = 'committed', updated_at = MAX(created_at, :now), "
                    "result_revision = :rev "
                    "WHERE reservation_id = :res_id AND state IN ('held', 'unknown')"
                ),
                {"now": now, "rev": rev_label, "res_id": reservation_id},
            )
            reserved = int(
                connection.execute(
                    text(
                        "SELECT COALESCE(SUM(reserved_bytes), 0) "
                        "FROM main.usage_reservations "
                        "WHERE state IN ('held', 'unknown')"
                    )
                ).scalar_one()
            )
            return _snapshot_from_policy(
                meta,
                _UsageMetrics(
                    committed_db_bytes=measured.committed_db_bytes,
                    retained_file_bytes=measured.retained_file_bytes,
                    reserved_bytes=reserved,
                    observed_at=now,
                    business_revision=rev_label,
                    measurement_version=self.measurement_version,
                    revision=next_rev,
                    r2_dedup_bytes=measured.r2_dedup_bytes,
                    r2_object_count=measured.r2_object_count,
                ),
            )

    def release(self, reservation_id: str) -> None:
        with immediate_transaction(self.access_engine) as connection:
            connection.execute(
                text(
                    "UPDATE main.usage_reservations "
                    "SET state = 'released', updated_at = MAX(created_at, :now) "
                    "WHERE reservation_id = :res_id AND state = 'held'"
                ),
                {"now": self.clock(), "res_id": reservation_id},
            )

    def mark_unknown(self, reservation_id: str) -> None:
        with immediate_transaction(self.access_engine) as connection:
            connection.execute(
                text(
                    "UPDATE main.usage_reservations "
                    "SET state = 'unknown', updated_at = MAX(created_at, :now) "
                    "WHERE reservation_id = :res_id AND state = 'held'"
                ),
                {"now": self.clock(), "res_id": reservation_id},
            )

    def reconcile_unknown(self, *, include_held: bool = False) -> tuple[UsageSnapshot, int]:
        """Re-measure actual logical usage under the access lock and release safely."""
        target_states = "('held', 'unknown')" if include_held else "('unknown')"
        with immediate_transaction(self.access_engine) as connection:
            measured = measure_logical_usage(self.business_engine)
            now = self.clock()
            meta = _read_access_policy(connection)
            if meta is None:
                raise HostedAccessError(
                    "hosted_storage_unavailable",
                    "Workspace storage policy is not initialized.",
                    503,
                )
            state_rev = connection.execute(
                text("SELECT revision FROM main.usage_state WHERE id = 1")
            ).scalar_one()
            next_rev = state_rev + 1
            connection.execute(
                text(
                    "UPDATE main.usage_state SET "
                    "business_revision = :business_revision, "
                    "committed_db_bytes = :committed_db_bytes, "
                    "retained_file_bytes = :retained_file_bytes, "
                    "observed_at = :observed_at, "
                    "measurement_version = :measurement_version, "
                    "revision = :revision "
                    "WHERE id = 1"
                ),
                {
                    "business_revision": measured.business_revision,
                    "committed_db_bytes": measured.committed_db_bytes,
                    "retained_file_bytes": measured.retained_file_bytes,
                    "observed_at": now,
                    "measurement_version": self.measurement_version,
                    "revision": next_rev,
                },
            )
            updated = connection.execute(
                text(
                    "UPDATE main.usage_reservations "
                    "SET state = 'released', updated_at = MAX(created_at, :now) "
                    f"WHERE state IN {target_states}"
                ),
                {"now": now},
            )
            reserved = int(
                connection.execute(
                    text(
                        "SELECT COALESCE(SUM(reserved_bytes), 0) "
                        "FROM main.usage_reservations "
                        "WHERE state IN ('held', 'unknown')"
                    )
                ).scalar_one()
            )
            return (
                _snapshot_from_policy(
                    meta,
                    _UsageMetrics(
                        committed_db_bytes=measured.committed_db_bytes,
                        retained_file_bytes=measured.retained_file_bytes,
                        reserved_bytes=reserved,
                        observed_at=now,
                        business_revision=measured.business_revision,
                        measurement_version=self.measurement_version,
                        revision=next_rev,
                    ),
                ),
                updated.rowcount,
            )
