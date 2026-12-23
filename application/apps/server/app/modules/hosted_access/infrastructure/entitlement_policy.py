"""Live hosted access policy reader."""

import sqlite3
from pathlib import Path
from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool
from app.modules.hosted_access.infrastructure.schema_validation import read_policy_snapshot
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
            snapshot = read_policy_snapshot(connection)
    except Exception as error:
        raise HostedEntitlementUnavailableError(
            "Hosted access policy is unavailable or invalid."
        ) from error
    if snapshot is None:
        raise HostedEntitlementUnavailableError("Hosted access policy is not initialized.")
    return HostedEffectivePolicy.from_snapshot(snapshot)
