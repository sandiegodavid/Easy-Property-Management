"""Closed request and result shapes for browser-authentication owner calls."""

from typing import Annotated, Literal

from pydantic import Field, SecretStr

from app.modules.hosted_access.application.identity_evidence import (
    HandoffEvidence,
    IdentityBinding,
    RenewalLineage,
    SessionReceipt,
)
from app.modules.hosted_access.application.identity_states import (
    ReturnPath,
    SourceLoginAttemptState,
)
from app.modules.hosted_access.application.source_contracts import (
    SourceCommand,
    AppliedPolicySnapshot,
)
from pydantic import model_validator
from app.platform.hosted_contracts.values import (
    CanonicalId,
    Contract,
    Count,
    EpochMillis,
    RequestHash,
    Revision,
)


class InspectSource(Contract):
    policy_control: bool = False
    method: Literal["inspect_source"] = "inspect_source"
    binding: IdentityBinding

    def matches(self, live: IdentityBinding) -> bool:
        # Disable advances Admin's revision while Access retains the claim revision.
        expected = self.binding
        if self.policy_control:
            expected = expected.model_copy(update={"assignment_revision": live.assignment_revision})
        return expected == live


class UnitReport(Contract):
    binding_id: CanonicalId
    resource_generation: Revision
    policy_revision: Revision
    policy_receipt: CanonicalId
    active_units: Count | None
    measured_at: EpochMillis | None
    overage_since: EpochMillis | None = None

    @model_validator(mode="after")
    def paired_count(self):
        if (self.active_units is None) != (self.measured_at is None):
            raise ValueError("A count requires its measurement time.")
        if self.overage_since is not None and (
            self.measured_at is None or self.overage_since > self.measured_at
        ):
            raise ValueError("Overage requires a current measurement.")
        return self


class SourceInspection(Contract):
    units: UnitReport | None = None
    applied_policy: AppliedPolicySnapshot
    policy_receipt: CanonicalId | None
    binding: IdentityBinding
    effective_enabled: bool
    usage_bytes: Count
    usable_bytes: Count | None = None
    sqlite_bytes: Count | None = None
    r2_dedup_bytes: Count | None = None
    r2_object_count: Count | None = None
    source_revision: Revision
    observed_at: EpochMillis

    @model_validator(mode="after")
    def verify_units(self):
        report = self.units
        if report is not None and (
            report.binding_id != self.binding.binding_id
            or report.resource_generation != self.binding.resource_generation
            or report.policy_revision != self.applied_policy.policy_revision
            or report.policy_receipt != self.policy_receipt
            or (report.measured_at is not None and report.measured_at > self.observed_at)
        ):
            raise ValueError("Unit measurement differs from the source observation.")
        return self


class InspectIntegrity(Contract):
    method: Literal["inspect_integrity"] = "inspect_integrity"
    binding: IdentityBinding


class RecheckIntegrity(Contract):
    method: Literal["recheck_integrity"] = "recheck_integrity"
    binding: IdentityBinding
    modules: tuple[str, ...] | None = None


class IntegrityInspection(Contract):
    binding: IdentityBinding
    status: Literal["ok", "degraded"]
    degraded_modules: tuple[dict[str, object], ...] = ()
    backup_ready: bool
    last_point_id: str | None = None
    last_verified_at: EpochMillis | None = None
    dirty_since: EpochMillis | None = None
    observed_at: EpochMillis


class ExecuteIntegrityRemediation(Contract):
    method: Literal["execute_integrity_remediation"] = "execute_integrity_remediation"
    binding: IdentityBinding
    action_id: Annotated[str, Field(min_length=1, max_length=120)]
    target_id: CanonicalId
    expected_target_revision: Revision
    expected_finding_digest: RequestHash
    approval_reason: Annotated[str, Field(min_length=1, max_length=500)]
    consent_reference: Annotated[str, Field(min_length=1, max_length=200)]
    principal_id: Annotated[str, Field(min_length=1, max_length=200)]
    admin_operation_id: CanonicalId
    idempotency_key: CanonicalId


class IntegrityRemediationReply(Contract):
    binding: IdentityBinding
    applied: bool
    code: str | None = None
    message: str | None = None
    action_id: str
    target_id: CanonicalId
    replayed: bool = False
    recheck_cleared: bool = False
    pre_remediation_backup_ref: str | None = None
    remaining_degraded_modules: tuple[dict[str, object], ...] = ()
    observed_at: EpochMillis


class ObserveDestination(Contract):
    method: Literal["observe_destination"] = "observe_destination"
    binding: IdentityBinding
    attempt_id: CanonicalId


class DestinationObservation(Contract):
    binding: IdentityBinding
    attempt: SourceLoginAttemptState
    renewal: RenewalLineage | None = None


class LookupIssuance(Contract):
    method: Literal["lookup_issuance"] = "lookup_issuance"
    receipt: SessionReceipt

    @property
    def binding(self):
        return self.receipt.binding


class ReadContinuation(Contract):
    method: Literal["read_continuation"] = "read_continuation"
    binding: IdentityBinding
    continuation_id: CanonicalId


class ContinuationTarget(Contract):
    binding: IdentityBinding
    return_path: ReturnPath
    remembered: bool
    expires_at: EpochMillis
    renewal: RenewalLineage | None = None


class ReserveHandoff(Contract):
    method: Literal["reserve_handoff"] = "reserve_handoff"
    grant: HandoffEvidence
    token: Annotated[SecretStr, Field(min_length=1, max_length=12000)]

    @property
    def binding(self):
        return self.grant.binding


class AcknowledgeIssuance(Contract):
    method: Literal["acknowledge_issuance"] = "acknowledge_issuance"
    receipt: SessionReceipt

    @property
    def binding(self):
        return self.receipt.binding


class HandoffAccepted(Contract):
    accepted: Literal[True] = True


class ObserveRecent(Contract):
    method: Literal["observe_recent"] = "observe_recent"
    binding: IdentityBinding
    challenge_id: CanonicalId


class RecentChallengeObservation(Contract):
    binding: IdentityBinding
    challenge_id: CanonicalId
    session_id: CanonicalId
    managed_session_id: CanonicalId
    request_hash: RequestHash
    created_at: EpochMillis
    expires_at: EpochMillis


class RequestUnitRefresh(Contract):
    method: Literal["request_unit_refresh"] = "request_unit_refresh"
    binding: IdentityBinding


class RefreshStatus(Contract):
    method: Literal["refresh_status"] = "refresh_status"
    binding: IdentityBinding
    session_id: CanonicalId
    managed_session_id: CanonicalId


class SignedStatus(Contract):
    signed: Annotated[SecretStr, Field(min_length=1, max_length=12000)]


class ReconcileRevocation(Contract):
    method: Literal["reconcile_revocation"] = "reconcile_revocation"
    binding: IdentityBinding
    command: SourceCommand

    @model_validator(mode="after")
    def exact_source(self):
        intent = self.command.intent
        if (
            intent.kind != "revoke"
            or intent.deployment_id != self.binding.deployment_id
            or intent.scope != self.binding.scope
            or intent.access_epoch != self.binding.access_epoch
        ):
            raise ValueError("Revocation requires the original exact source command.")
        return self


HandoffRequest = Annotated[
    ObserveDestination
    | LookupIssuance
    | ReadContinuation
    | ReserveHandoff
    | AcknowledgeIssuance
    | ObserveRecent
    | RequestUnitRefresh
    | RefreshStatus
    | ReconcileRevocation
    | InspectSource
    | InspectIntegrity
    | RecheckIntegrity
    | ExecuteIntegrityRemediation,
    Field(discriminator="method"),
]


def check_reply(call, result):
    if isinstance(call, InspectSource):
        return isinstance(result, SourceInspection) and call.matches(result.binding)
    if isinstance(call, (InspectIntegrity, RecheckIntegrity)):
        return isinstance(result, IntegrityInspection) and result.binding == call.binding
    if isinstance(call, ExecuteIntegrityRemediation):
        return (
            isinstance(result, IntegrityRemediationReply)
            and result.binding == call.binding
            and result.action_id == call.action_id
            and result.target_id == call.target_id
        )
    if isinstance(call, ObserveDestination):
        return (
            isinstance(result, DestinationObservation)
            and result.binding == call.binding
            and result.attempt.attempt_id == call.attempt_id
            and result.attempt.access_epoch == call.binding.access_epoch
            and result.attempt.resource_generation == call.binding.resource_generation
            and result.attempt.renewal_session_id
            == (result.renewal.session_id if result.renewal is not None else None)
        )
    if isinstance(call, LookupIssuance):
        return result is None or result == call.receipt
    if isinstance(call, ReadContinuation):
        return isinstance(result, ContinuationTarget) and result.binding == call.binding
    if isinstance(call, ObserveRecent):
        return (
            isinstance(result, RecentChallengeObservation)
            and result.binding == call.binding
            and result.challenge_id == call.challenge_id
        )
    if isinstance(call, RefreshStatus):
        return isinstance(result, SignedStatus)
    return isinstance(result, HandoffAccepted)
