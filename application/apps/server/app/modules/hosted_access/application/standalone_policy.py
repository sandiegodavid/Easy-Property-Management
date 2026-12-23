"""Dedicated standalone unlimited entitlement policy vs strict hosted policy resolution.

Standalone local composition explicitly wires StandaloneUnlimitedPolicy.
Hosted composition must resolve HostedEffectivePolicy from a validated access_meta
snapshot and NEVER fall back to StandaloneUnlimitedPolicy on failed hosted validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from sqlalchemy import Engine, text

from app.modules.hosted_access.application.source_contracts import (
    AppliedPolicySnapshot,
    PlanCode,
    StorageMode,
    SubscriptionLifecycle,
)


class HostedEntitlementUnavailableError(RuntimeError):
    """Raised when hosted effective policy is absent or invalid; never falls back to unlimited."""

    code = "hosted_entitlement_unavailable"


class WorkspaceEntitlementPolicy(Protocol):
    """Read-only entitlement authority exposed to application composition."""

    @property
    def mode(self) -> Literal["standalone", "hosted"]: ...

    @property
    def plan_code(self) -> str: ...

    @property
    def max_units(self) -> int | None: ...

    @property
    def is_unlimited(self) -> bool: ...

    @property
    def storage_mode(self) -> StorageMode: ...

    @property
    def lifecycle(self) -> SubscriptionLifecycle: ...

    @property
    def policy_revision(self) -> int: ...


@dataclass(frozen=True)
class StandaloneUnlimitedPolicy:
    """Dedicated unlimited policy for standalone local composition only."""

    mode: Literal["standalone"] = "standalone"
    plan_code: Literal["local"] = "local"
    max_units: None = None
    storage_mode: StorageMode = "unmetered_fair_use"
    lifecycle: SubscriptionLifecycle = "active"
    policy_revision: int = 1

    @property
    def is_unlimited(self) -> bool:
        return True


@dataclass(frozen=True)
class HostedEffectivePolicy:
    """Strict hosted policy derived solely from a validated access_meta snapshot."""

    policy_id: str
    plan_code: PlanCode
    policy_version: int
    max_units: int | None
    storage_mode: StorageMode
    lifecycle: SubscriptionLifecycle
    effective_at: int
    expires_at: int | None
    policy_revision: int
    mode: Literal["hosted"] = "hosted"

    @property
    def is_unlimited(self) -> bool:
        return self.plan_code == "pilot" and self.max_units is None

    @classmethod
    def from_snapshot(cls, snapshot: AppliedPolicySnapshot) -> HostedEffectivePolicy:
        return cls(
            policy_id=snapshot.policy_id,
            plan_code=snapshot.plan_code,
            policy_version=snapshot.policy_version,
            max_units=snapshot.max_units,
            storage_mode=snapshot.storage_mode,
            lifecycle=snapshot.subscription_lifecycle,
            effective_at=snapshot.subscription_effective_at,
            expires_at=snapshot.subscription_expires_at,
            policy_revision=snapshot.policy_revision,
        )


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
