"""Application-layer provisioning assignment contract shared across host_agent and hosted_admin."""

from hashlib import sha256

from app.modules.hosted_access.application.source_contracts import (
    PlanCode,
    Positive,
    StorageMode,
    SubscriptionLifecycle,
)
from app.platform.hosted_contracts.values import (
    CanonicalId,
    Contract,
    EmailAddress,
    EpochMillis,
    PublicSlug,
    Reference,
    RequestHash,
    Revision,
)


class Assignment(Contract):
    deployment_id: CanonicalId
    operator_id: CanonicalId
    workspace_id: CanonicalId
    operation_id: CanonicalId
    component_deployment_id: CanonicalId
    policy_id: CanonicalId
    plan_code: PlanCode = "pilot"
    policy_version: Positive = 1
    max_units: Positive | None = None
    storage_mode: StorageMode = "unmetered_fair_use"
    subscription_lifecycle: SubscriptionLifecycle = "active"
    subscription_effective_at: EpochMillis = 1
    subscription_expires_at: EpochMillis | None = None
    release_id: CanonicalId
    artifact_digest: RequestHash
    seed_digest: RequestHash | None
    access_epoch: Revision
    workspace_slug: PublicSlug
    issuer: Reference
    support_contact: EmailAddress
    email_key: str
    domain: str
    reservation_digest: RequestHash

    @property
    def public_origin(self):
        return f"https://{self.workspace_slug}.{self.domain}"

    @property
    def prefix(self):
        return f"deployments/{self.deployment_id}/operators/{self.operator_id}/"

    @property
    def digest(self):
        return sha256(self.model_dump_json().encode()).hexdigest()

    @classmethod
    def from_registry(cls, row, domain):
        return cls(
            domain=domain,
            reservation_digest=sha256(row["reserved_json"].encode()).hexdigest(),
            **{
                key: row[key]
                for key in cls.model_fields
                if key not in ("domain", "reservation_digest")
            },
        )
