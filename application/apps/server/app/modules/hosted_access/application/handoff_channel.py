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
    EmailKey,
    ReturnPath,
    SourceLoginAttemptState,
    Subject,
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
    invite_id: CanonicalId | None = None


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


RoutingRole = Literal["primary", "administrator", "editor", "reader"]
RoutingStatus = Literal["invited", "active", "removed"]


class ReserveMemberRouting(Contract):
    method: Literal["reserve_member_routing"] = "reserve_member_routing"
    binding: IdentityBinding
    invite_id: CanonicalId
    email_key: EmailKey
    role: Literal["administrator", "editor", "reader"]
    expires_at: EpochMillis
    source_revision: Revision


RoutingRejectionCode = Literal[
    "member_email_unavailable",
    "member_identity_unavailable",
    "invite_not_found",
]


class ReserveMemberRoutingReply(Contract):
    routing_id: CanonicalId | None = None
    reservation_expires_at: EpochMillis | None = None
    accepted: bool = True
    rejection_code: RoutingRejectionCode | None = None

    @model_validator(mode="after")
    def validate_outcome(self):
        if self.accepted:
            if self.routing_id is None or self.reservation_expires_at is None:
                raise ValueError("Accepted routing reservation requires id and expiry.")
            if self.rejection_code is not None:
                raise ValueError("Accepted routing reservation cannot carry rejection_code.")
        elif self.rejection_code is None:
            raise ValueError("Rejected routing reservation requires rejection_code.")
        return self


class ActivateMemberRouting(Contract):
    method: Literal["activate_member_routing"] = "activate_member_routing"
    binding: IdentityBinding
    invite_id: CanonicalId
    member_id: CanonicalId
    issuer: Annotated[str, Field(strict=True, min_length=1, max_length=254)]
    subject: Subject
    email_key: EmailKey
    role: Literal["administrator", "editor", "reader"]
    claimed_at: EpochMillis
    source_revision: Revision


class ActivateMemberRoutingReply(Contract):
    routing_id: CanonicalId | None = None
    activated: bool = True
    rejection_code: RoutingRejectionCode | None = None

    @model_validator(mode="after")
    def validate_outcome(self):
        if self.activated:
            if self.routing_id is None or self.rejection_code is not None:
                raise ValueError("Activated routing reply requires routing_id and no rejection.")
        elif self.rejection_code is None:
            raise ValueError("Rejected routing activation requires rejection_code.")
        return self


class SyncMemberRoutingEntry(Contract):
    invite_id: CanonicalId | None = None
    member_id: CanonicalId | None = None
    issuer: Annotated[str, Field(strict=True, min_length=1, max_length=254)]
    subject: Subject | None = None
    email_key: EmailKey
    role: RoutingRole
    status: RoutingStatus
    expires_at: EpochMillis | None = None
    claimed_at: EpochMillis | None = None
    revoke_sessions_before: EpochMillis | None = None
    source_revision: Revision


class SyncMemberRouting(Contract):
    method: Literal["sync_member_routing"] = "sync_member_routing"
    binding: IdentityBinding
    entries: tuple[SyncMemberRoutingEntry, ...] = ()
    vetoed_break_glass_id: CanonicalId | None = None
    primary_subject: Subject | None = None
    primary_email_key: EmailKey | None = None


class SyncMemberRoutingReply(Contract):
    synced: Literal[True] = True
    applied_count: Count = 0


class InspectExports(Contract):
    method: Literal["inspect_exports"] = "inspect_exports"
    binding: IdentityBinding
    support_reference: Annotated[str, Field(min_length=1, max_length=64)] | None = None


class ExportsIncidentStatus(Contract):
    binding: IdentityBinding
    status: dict[str, object]
    observed_at: EpochMillis


class ExecuteExportsIncidentAction(Contract):
    method: Literal["execute_exports_incident_action"] = "execute_exports_incident_action"
    binding: IdentityBinding
    action: Literal["cancel", "invalidate", "retry_cleanup", "suspend", "resume"]
    actor_id: Annotated[str, Field(min_length=1, max_length=128)]
    reason_code: Annotated[str, Field(min_length=3, max_length=64)]
    operation_id: CanonicalId | None = None


class ExportsIncidentActionReply(Contract):
    binding: IdentityBinding
    result: dict[str, object]
    observed_at: EpochMillis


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
    | ReserveMemberRouting
    | ActivateMemberRouting
    | SyncMemberRouting
    | InspectSource
    | InspectIntegrity
    | RecheckIntegrity
    | ExecuteIntegrityRemediation
    | InspectExports
    | ExecuteExportsIncidentAction,
    Field(discriminator="method"),
]


def _check_destination_observation(call, result) -> bool:
    return (
        isinstance(result, DestinationObservation)
        and result.binding == call.binding
        and result.attempt.attempt_id == call.attempt_id
        and result.attempt.access_epoch == call.binding.access_epoch
        and result.attempt.resource_generation == call.binding.resource_generation
        and result.attempt.renewal_session_id
        == (result.renewal.session_id if result.renewal is not None else None)
    )


def _check_remediation_reply(call, result) -> bool:
    return (
        isinstance(result, IntegrityRemediationReply)
        and result.binding == call.binding
        and result.action_id == call.action_id
        and result.target_id == call.target_id
    )


def _check_recent_observation(call, result) -> bool:
    return (
        isinstance(result, RecentChallengeObservation)
        and result.binding == call.binding
        and result.challenge_id == call.challenge_id
    )


_REPLY_CHECKERS = {
    InspectSource: lambda call, result: (
        isinstance(result, SourceInspection) and call.matches(result.binding)
    ),
    InspectIntegrity: lambda call, result: (
        isinstance(result, IntegrityInspection) and result.binding == call.binding
    ),
    RecheckIntegrity: lambda call, result: (
        isinstance(result, IntegrityInspection) and result.binding == call.binding
    ),
    ExecuteIntegrityRemediation: _check_remediation_reply,
    InspectExports: lambda call, result: (
        isinstance(result, ExportsIncidentStatus) and result.binding == call.binding
    ),
    ExecuteExportsIncidentAction: lambda call, result: (
        isinstance(result, ExportsIncidentActionReply) and result.binding == call.binding
    ),
    ObserveDestination: _check_destination_observation,
    LookupIssuance: lambda call, result: result is None or result == call.receipt,
    ReadContinuation: lambda call, result: (
        isinstance(result, ContinuationTarget) and result.binding == call.binding
    ),
    ObserveRecent: _check_recent_observation,
    RefreshStatus: lambda _call, result: isinstance(result, SignedStatus),
    ReserveMemberRouting: lambda _call, result: isinstance(result, ReserveMemberRoutingReply),
    ActivateMemberRouting: lambda _call, result: isinstance(result, ActivateMemberRoutingReply),
    SyncMemberRouting: lambda _call, result: isinstance(result, SyncMemberRoutingReply),
}


def check_reply(call, result):
    checker = _REPLY_CHECKERS.get(type(call))
    if checker is not None:
        return checker(call, result)
    return isinstance(result, HandoffAccepted)
