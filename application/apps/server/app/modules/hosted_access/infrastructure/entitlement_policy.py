"""Live hosted access policy reader."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from app.platform.workspace_guard import FileWorkspaceGuard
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
    def max_members(self):
        return self.read().max_members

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


def workspace_policy_guard(database: Path) -> FileWorkspaceGuard:
    return FileWorkspaceGuard(database.with_name("workspace.guard"))


@dataclass(frozen=True)
class SeedAuthority:
    engine: Engine
    workspace_id: str

    def eligible(self) -> bool:
        with self.engine.connect() as db:
            current = db.exec_driver_sql(
                "SELECT workspace_id FROM access_meta WHERE id=1 AND effective_access='disabled' "
                "AND subject IS NULL AND policy_revision=1 AND maintenance_operation_id IS NULL"
            ).scalar_one_or_none()
        return bool(current) and current == self.workspace_id

    def bind(self, app):
        if app.state.workspace_runtime.workspace_id != self.workspace_id or not self.eligible():
            raise HostedEntitlementUnavailableError("Seed requires its disabled workspace.")
        app.state.workspace_guard = workspace_policy_guard(Path(self.engine.url.database))
        app.state.entitlement_policy = LiveHostedPolicy(self.engine)
