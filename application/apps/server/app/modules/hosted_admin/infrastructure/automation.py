"""Read-only Add Operator qualification. No provider or host calls in Admin HTTP."""

from dataclasses import dataclass
from enum import StrEnum
import re
from typing import Literal, Protocol

from pydantic import field_validator
from sqlalchemy import Connection, text

from app.modules.host_agent.application.capacity import Commitment, Resources, plan_reservation
from app.modules.hosted_admin.infrastructure.capacity_store import StoredCapacityState
from app.platform.hosted_contracts.values import (
    Count,
    CanonicalId,
    Contract,
    Reference,
    RequestHash,
    Revision,
)


class Profile(StrEnum):
    HOSTED = "hosted"
    LOCAL = "local_docker"


PROFILE_DOMAINS: dict[Profile, str] = {
    Profile.HOSTED: "stedana.com",
    Profile.LOCAL: "epm.local",
}


DOMAIN_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


class Deployment(Contract):
    profile: Profile
    deployment_id: CanonicalId
    custom_domain: str | None = None

    @field_validator("custom_domain")
    @classmethod
    def _validate_custom_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not DOMAIN_PATTERN.fullmatch(value):
            raise ValueError("Custom domain must be a valid lowercase DNS hostname.")
        return value

    @property
    def domain(self):
        return self.custom_domain or PROFILE_DOMAINS[self.profile]


class Effect(Contract):
    deployment: Deployment
    effect_id: CanonicalId
    operation_id: CanonicalId
    host_id: CanonicalId
    operator_id: CanonicalId
    workspace_id: CanonicalId
    stage: Literal[
        "reserve",
        "prepare",
        "initialize",
        "verify",
        "protect",
        "ready",
        "protect_dispatch",
        "send",
        "claim",
        "activate",
    ]
    target_revision: Revision
    access_epoch: Revision
    fingerprint: RequestHash
    fence: Revision


class ProtectionProof(Contract):
    assignment: RequestHash
    profile: Profile
    operator_point: CanonicalId
    control_point: CanonicalId
    captured: Count
    control_captured: Count
    verified: Count
    usage: Count

    @property
    def reference(self):
        return f"recovery:{self.profile.value}:{self.assignment}:{self.operator_point}:{self.captured}:{self.control_point}:{self.control_captured}:{self.verified}:{self.usage}"


class Receipt(Contract):
    protection: ProtectionProof | None = None
    effect: Effect
    evidence_ref: Reference

    def matches(self, request: Effect) -> bool:
        return self.effect == request


class EffectAdapter(Protocol):
    """Private execution and reconciliation must use the same scoped intent."""

    deployment: Deployment

    def apply(self, request: Effect) -> Receipt: ...
    def inspect(self, request: Effect) -> Receipt | None: ...


@dataclass(frozen=True)
class Adapters:
    deployment: Deployment
    capacity: EffectAdapter
    runtime: EffectAdapter
    recovery: EffectAdapter
    delivery: EffectAdapter
    identity: EffectAdapter

    def __post_init__(self):
        for adapter in (self.capacity, self.runtime, self.recovery, self.delivery, self.identity):
            if adapter.deployment != self.deployment:
                raise ValueError("Provisioning adapter belongs to another deployment.")


def capacity_status(state: StoredCapacityState | None, now: int) -> str:
    if (
        state is None
        or now - state.snapshot.observed_at >= state.profile.maximum_observation_age_ms
    ):
        return "unavailable"
    proposal = Commitment(
        identity="h07-preview",
        state="pending",
        reserved=state.free_budget.reservation(),
        observed=Resources(),
    )
    decision = plan_reservation(
        state.profile, state.snapshot, proposal, now=now, expected_revision=state.snapshot.revision
    )
    return (
        "insufficient_memory" if "memory_bytes" in decision.limiting_resources else decision.status
    )


def inventory_checks(connection: Connection, deployment: Deployment):
    # Left join deliberately ignores operation state. Historical success is not ownership proof.
    return (
        connection.execute(
            text("""
        SELECT
          (SELECT count(*) FROM operations o LEFT JOIN provisioning_jobs j
             ON j.operation_id=o.operation_id
             WHERE o.kind='provision' AND j.operation_id IS NULL) AS legacy,
          (SELECT count(*) FROM operators o LEFT JOIN capacity_commitments c
             ON c.operator_id=o.operator_id AND c.workspace_id=o.workspace_id
             WHERE c.operator_id IS NULL) AS missing,
          EXISTS(SELECT 1 FROM provisioning_jobs WHERE deployment_id!=:deployment
             OR profile!=:profile) OR EXISTS(SELECT 1 FROM admission_attempts
             WHERE deployment_id!=:deployment OR profile!=:profile) AS mismatch
    """),
            {"deployment": deployment.deployment_id, "profile": deployment.profile.value},
        )
        .mappings()
        .one()
    )


def check_startup(connection: Connection, deployment: Deployment) -> None:
    bound = connection.scalar(text("SELECT deployment_id FROM control_meta WHERE id=1"))
    if bound != deployment.deployment_id or inventory_checks(connection, deployment).mismatch:
        raise ValueError("Provisioning store belongs to another deployment.")


@dataclass(frozen=True)
class SetupChecks:
    installed: bool
    qualified: bool = False
    qualification: Qualification | None = None


def _eligibility_status(deployment: Deployment, qualification: Qualification | None) -> dict:
    if deployment.profile is Profile.LOCAL:
        verified = bool(qualification and qualification.eligible_emails)
        return {
            "mode": "local_synthetic",
            "status": "verified" if verified else "unknown",
        }
    if qualification and qualification.eligible_emails:
        return {"mode": "test_user_restricted", "status": "verified"}
    return {"mode": "unknown", "status": "unknown"}


def _prerequisite_checks(qualification: Qualification | None) -> dict[str, str]:
    def flag(value: bool) -> str:
        return "verified" if value else "unverified"

    return {
        "worker": flag(bool(qualification and qualification.worker_verified)),
        "recovery": flag(bool(qualification and qualification.recovery_verified)),
        "delivery": flag(bool(qualification and qualification.delivery_verified)),
        "routes": flag(bool(qualification and qualification.routes_verified)),
        "rollout": flag(bool(qualification and qualification.rollout_verified)),
    }


def prerequisites(
    connection: Connection,
    deployment: Deployment,
    *,
    meta,
    defaults: SetupChecks,
    capacity,
):
    inventory = inventory_checks(connection, deployment)
    local = deployment.profile is Profile.LOCAL
    checks = _prerequisite_checks(defaults.qualification)
    blockers = []
    if inventory.mismatch or deployment.deployment_id != meta["deployment_id"]:
        blockers.append("Verify deployment ownership before restoring provisioning.")
    if (meta["public_base_domain"], meta["login_origin"]) != (
        deployment.domain,
        f"https://login.{deployment.domain}",
    ):
        blockers.append("Correct the registered deployment origins.")
    if inventory.legacy:
        blockers.append("Reconcile legacy provisioning with protected inventory and source access.")
    if inventory.missing:
        blockers.append("Verify missing capacity commitments before adding operators.")
    if not defaults.installed:
        blockers.append("Verify Free policy and install a qualified Operator release.")
    if capacity != "within_candidate_envelope":
        blockers.append(
            {
                "insufficient": "Insufficient capacity.",
                "insufficient_memory": "Insufficient memory.",
            }.get(capacity, "Refresh host capacity measurements.")
        )
    if not defaults.qualified:
        if local:
            blockers.extend(
                [
                    "Set up the Docker controller and verify the installed image and route slots.",
                    "Verify isolated local restore, test inbox and test issuer.",
                ]
            )
        else:
            blockers.extend(
                [
                    "Verify the repeat-use gate, Google audience and transactional sender budget.",
                    "Verify host agent, off-host recovery and preservation rehearsal.",
                ]
            )
        blockers.append("Verify gateway and callback routes, source receipts and worker health.")
    return dict(
        environment=deployment.profile.value,
        automationMode="disabled",
        workerHealth=checks["worker"],
        deliveryChannel="test_inbox" if local else "transactional_email",
        verificationScope="local_only" if local else "hosted",
        workspaceScheme="http" if local else "https",
        workspaceHostSuffix="localhost:18803" if local else deployment.domain,
        prerequisites=checks,
        eligibility=_eligibility_status(deployment, defaults.qualification),
        seedOptions=["empty"],
        legacyOperations=inventory.legacy,
        missingCommitments=inventory.missing,
        capacityStatus=capacity,
        blockers=blockers,
    )


class InstalledRelease(Contract):
    release_id: CanonicalId
    digest: RequestHash
    seed_digest: RequestHash | None = None
    seed_bytes: Revision | None = None


class Qualification(Contract):
    """Short-lived, verified input from trusted composition only. No HTTP configuration."""

    deployment: Deployment
    host_id: CanonicalId
    valid_until: Revision
    revision: Revision
    releases: tuple[InstalledRelease, ...]
    eligible_emails: tuple[str, ...]
    route_slots: Revision
    worker_verified: bool
    recovery_verified: bool
    delivery_verified: bool
    routes_verified: bool
    rollout_verified: bool

    reviewed_restore_id: CanonicalId | None = None

    def available(self, deployment, now, connection):
        last_restore = connection.scalar(
            text("""SELECT audit_id FROM admin_audit
            WHERE action='provisioning_restore_hold' ORDER BY rowid DESC LIMIT 1""")
        )
        return (
            self.reviewed_restore_id == last_restore
            and self.deployment == deployment
            and now < self.valid_until
            and all(
                (
                    self.worker_verified,
                    self.recovery_verified,
                    self.delivery_verified,
                    self.routes_verified,
                    self.rollout_verified,
                    self.releases,
                    self.eligible_emails,
                )
            )
        )
