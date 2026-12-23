"""Live hosted access policy reader."""

import sqlite3
from pathlib import Path
from sqlalchemy import Engine, text, create_engine
from sqlalchemy.pool import NullPool
from app.modules.hosted_access.application.source_contracts import AppliedPolicySnapshot
from app.modules.hosted_access.application.standalone_policy import (
    HostedEffectivePolicy,
    HostedEntitlementUnavailableError,
)


class LiveHostedPolicy:
    mode = "hosted"

    def __init__(self, engine):
        self.engine = engine

    @classmethod
    def from_path(cls, path: Path):
        uri = path.as_uri() + "?mode=ro"
        return cls(
            create_engine(
                "sqlite://", creator=lambda: sqlite3.connect(uri, uri=True), poolclass=NullPool
            )
        )

    def read(self) -> HostedEffectivePolicy:
        return resolve_hosted_effective_policy(self.engine)

    @property
    def plan_code(self):
        return self.read().plan_code

    @property
    def max_units(self):
        return self.read().max_units

    @property
    def storage_mode(self):
        return self.read().storage_mode

    @property
    def lifecycle(self):
        return self.read().lifecycle

    @property
    def policy_revision(self):
        return self.read().policy_revision

    @property
    def is_unlimited(self):
        return self.read().is_unlimited


def resolve_hosted_effective_policy(access_engine: Engine) -> HostedEffectivePolicy:
    """Read and validate the authoritative hosted policy from access_meta; fail closed on error."""
    try:
        with access_engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT effective_policy_id, plan_code, policy_version, max_units, "
                        "storage_mode, usable_bytes, subscription_lifecycle, "
                        "subscription_effective_at, subscription_expires_at, policy_revision "
                        "FROM main.access_meta WHERE id = 1"
                    )
                )
                .mappings()
                .one_or_none()
            )
    except Exception as error:
        raise HostedEntitlementUnavailableError(
            "Unable to read hosted entitlement policy."
        ) from error
    if row is None:
        raise HostedEntitlementUnavailableError("Hosted access policy is not initialized.")
    try:
        snapshot = AppliedPolicySnapshot(
            policy_id=row["effective_policy_id"],
            plan_code=row["plan_code"],
            policy_version=row["policy_version"],
            max_units=row["max_units"],
            storage_mode=row["storage_mode"],
            usable_bytes=row["usable_bytes"],
            subscription_lifecycle=row["subscription_lifecycle"],
            subscription_effective_at=row["subscription_effective_at"],
            subscription_expires_at=row["subscription_expires_at"],
            policy_revision=row["policy_revision"],
        )
    except Exception as error:
        raise HostedEntitlementUnavailableError(
            "Hosted access policy snapshot is invalid."
        ) from error
    return HostedEffectivePolicy.from_snapshot(snapshot)
