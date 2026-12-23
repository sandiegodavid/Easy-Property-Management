"""Dedicated standalone unlimited entitlement policy vs strict hosted policy resolution.

Standalone local composition explicitly wires StandaloneUnlimitedPolicy.
Hosted composition must resolve HostedEffectivePolicy from a validated access_meta
snapshot and NEVER fall back to StandaloneUnlimitedPolicy on failed hosted validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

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
