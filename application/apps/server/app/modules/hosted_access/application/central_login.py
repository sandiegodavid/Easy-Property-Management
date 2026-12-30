"""Owning source observations required by central login composition."""

from pydantic import model_validator

from app.modules.hosted_access.application.identity_evidence import RenewalLineage
from app.modules.hosted_access.application.identity_setup import HttpsOrigin
from app.modules.hosted_access.application.identity_states import ReturnPath
from app.platform.hosted_contracts.values import (
    CanonicalId,
    Contract,
    EpochMillis,
    RequestHash,
    Revision,
    Reference,
)


class SourceLoginContext(Contract):
    """Returned after authenticating the source owner and its current browser attempt."""

    operator_id: CanonicalId
    assignment_revision: Revision
    access_epoch: Revision
    target_origin: HttpsOrigin
    source_attempt_id: CanonicalId
    source_browser_hash: RequestHash
    return_path: ReturnPath
    expires_at: EpochMillis
    invitation_id: CanonicalId | None = None
    invitation_hash: RequestHash | None = None
    renewal: RenewalLineage | None = None

    @model_validator(mode="after")
    def invitation_proof(self):
        if (self.invitation_id is None) != (self.invitation_hash is None):
            raise ValueError("Invitation proof requires both its ID and verified capability hash.")
        return self


class UnavailableClaimReadiness:
    def ready(self, operator_id: str, access_epoch: int) -> bool:
        return False


class ClaimSourceReceipt(Contract):
    operation_id: CanonicalId
    operator_id: CanonicalId
    access_epoch: Revision
    receipt_ref: Reference
    member_id: CanonicalId | None = None


class UnavailableSourceClaim:
    def claim(self, **values):
        from app.modules.hosted_access.application.managed_provider import ProviderUnavailable

        raise ProviderUnavailable()

    def original(self, operation_id):
        from app.modules.hosted_access.application.managed_provider import ProviderUnavailable

        raise ProviderUnavailable()
