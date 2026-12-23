"""Advisory and staged inventory decisions. Authentication and domain checks are external."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from pydantic import computed_field
from app.modules.hosted_access.application.source_contracts import subscription_access_allowed
from app.modules.hosted_access.application.standalone_policy import (
    HostedEffectivePolicy,
    HostedEntitlementUnavailableError,
    StandaloneUnlimitedPolicy,
    WorkspaceEntitlementPolicy,
)
from app.platform.hosted_contracts.values import Contract, Count, Revision

Reason = Literal["unit_limit_exceeded", "subscription_restricted", "hosted_entitlement_unavailable"]


def available_units(current: int, limit: int | None) -> int | None:
    return None if limit is None else max(0, limit - current)


def excess_units(count: int, limit: int | None) -> int:
    return 0 if limit is None else max(0, count - limit)


class UnitDecision(Contract):
    current: Count
    delta: int
    resulting: Count
    required: Count
    limit: Revision | None
    available: Count | None
    excess: Count | None
    policy_revision: Revision | None
    reason: Reason | None

    @computed_field
    @property
    def allowed(self) -> bool:
        return self.reason is None


def _access_reason(
    policy: HostedEffectivePolicy | StandaloneUnlimitedPolicy | None, now: int
) -> Reason | None:
    if policy is None:
        return "hosted_entitlement_unavailable"
    if policy.lifecycle in ("expired", "cancelled"):
        return "subscription_restricted"
    if isinstance(policy, HostedEffectivePolicy):
        if not subscription_access_allowed(
            policy.lifecycle, policy.effective_at, policy.expires_at, now
        ):
            return "subscription_restricted"
    if policy.lifecycle not in ("active", "trial", "grace") or policy.is_unlimited != (
        policy.max_units is None
    ):
        return "hosted_entitlement_unavailable"
    return None


@dataclass(frozen=True)
class CapacitySnapshot:
    """Capture once before staging. A preview must never authorize a later write."""

    current: int
    policy: HostedEffectivePolicy | StandaloneUnlimitedPolicy | None

    @classmethod
    def capture(
        cls, source: WorkspaceEntitlementPolicy | None, count: Callable[[], int]
    ) -> "CapacitySnapshot":
        try:
            policy = source.read() if source is not None else None
        except HostedEntitlementUnavailableError:
            policy = None
        return cls(count(), policy)

    def preview(self, delta: int, *, now: int) -> UnitDecision:
        if type(delta) is not int:
            raise ValueError("A whole unit change is required.")
        return self.evaluate(self.current + delta, now=now)

    def evaluate(self, resulting: int, *, now: int) -> UnitDecision:
        """Use the actual post-change count on the owning transaction before commit."""
        if type(resulting) is not int or resulting < 0:
            raise ValueError("The resulting unit count cannot be negative.")
        reason = _access_reason(self.policy, now)
        policy = self.policy if reason != "hosted_entitlement_unavailable" else None
        limit = policy.max_units if policy else None
        if reason is None and limit is not None and resulting > max(self.current, limit):
            reason = "unit_limit_exceeded"
        delta = resulting - self.current
        return UnitDecision(
            current=self.current,
            delta=delta,
            resulting=resulting,
            required=max(0, delta),
            limit=limit,
            available=available_units(self.current, limit),
            excess=excess_units(resulting, limit) if policy else None,
            policy_revision=policy.policy_revision if policy else None,
            reason=reason,
        )
