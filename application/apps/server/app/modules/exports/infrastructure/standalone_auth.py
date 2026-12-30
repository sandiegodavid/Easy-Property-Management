"""Explicit standalone dev/test/demo owner authorization adapter for DATA-004.

Never mounted on a hosted destination and never accepts a caller-selected mode or actor.
"""

from __future__ import annotations

from uuid import uuid4

from app.modules.exports.application.authorization import (
    MAX_STEP_UP_VALIDITY_MS,
    AdmissionReceiptRecord,
    ExportAuthError,
    ExportAuthPrincipal,
    ExportChallengeResult,
    ExportChallengeSpec,
    ExportRequestCredentials,
    VerifyAndAdmitRequest,
    compute_export_challenge_hash,
)
from app.modules.exports.domain.lifecycle import ExportActorKind, ExportOperationRecord
from app.modules.hosted_access.domain.capabilities import (
    Capability,
    StandaloneFullCapabilityActor,
)

STANDALONE_OWNER_MEMBER_ID = "00000000-0000-4000-8000-000000000001"


class StandaloneExportAuthAdapter:
    """Local owner export authority with explicit local confirmation; forbidden on hosted."""

    def __init__(
        self,
        *,
        workspace_id: str,
        workspace_generation: int = 1,
        hosted_destination_active: bool = False,
    ) -> None:
        if hosted_destination_active:
            raise RuntimeError(
                "StandaloneExportAuthAdapter cannot be mounted on a hosted destination."
            )
        actor = StandaloneFullCapabilityActor()
        if not actor.has(Capability.WORKSPACE_EXPORT_CSV):
            raise RuntimeError("Standalone actor missing workspace.export.csv capability.")
        self._workspace_id = workspace_id
        self._workspace_generation = workspace_generation
        self._receipts: dict[str, AdmissionReceiptRecord] = {}

    def authenticate_primary(
        self,
        credentials: ExportRequestCredentials,
        *,
        require_csrf: bool,
        now_ms: int,
    ) -> ExportAuthPrincipal:
        return ExportAuthPrincipal(
            mode="standalone",
            workspace_id=self._workspace_id,
            workspace_generation=self._workspace_generation,
            member_id=STANDALONE_OWNER_MEMBER_ID,
            role="standalone_owner",
            authority_revision=1,
            actor_kind=ExportActorKind.STANDALONE_OWNER,
            session_id="standalone",
        )

    def begin_challenge(
        self,
        credentials: ExportRequestCredentials,
        spec: ExportChallengeSpec,
        *,
        now_ms: int,
    ) -> ExportChallengeResult:
        return ExportChallengeResult(
            challenge_id=str(uuid4()),
            request_hash=compute_export_challenge_hash(spec),
            expires_at=now_ms + MAX_STEP_UP_VALIDITY_MS,
        )

    def find_admission_receipt(
        self,
        principal: ExportAuthPrincipal,
        request_key_fingerprint: str,
        *,
        now_ms: int,
    ) -> AdmissionReceiptRecord | None:
        return self._receipts.get(request_key_fingerprint)

    def verify_and_record_admission(
        self,
        principal: ExportAuthPrincipal,
        request: VerifyAndAdmitRequest,
        request_key_fingerprint: str,
        *,
        now_ms: int,
    ) -> AdmissionReceiptRecord:
        if not request.credentials.local_confirmed:
            raise ExportAuthError(
                "local_confirmation_required",
                403,
                "Explicit local confirmation is required to prepare a CSV export.",
            )
        receipt = AdmissionReceiptRecord(
            receipt_id=str(uuid4()),
            workspace_generation=principal.workspace_generation,
            member_id=principal.member_id,
            session_id="standalone",
            request_key_fingerprint=request_key_fingerprint,
            selection_digest=request.plan.selection_digest,
            accepted_version=request.plan.format_version,
            verified_at=now_ms,
            expires_at=now_ms + MAX_STEP_UP_VALIDITY_MS,
            revoked_at=None,
        )
        self._receipts[request_key_fingerprint] = receipt
        return receipt

    def bind_receipt_operation(self, receipt_id: str, operation_id: str) -> None:
        return None

    def verify_download_step_up(
        self,
        principal: ExportAuthPrincipal,
        operation: ExportOperationRecord,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[str, int]:
        if not credentials.local_confirmed:
            raise ExportAuthError(
                "local_confirmation_required",
                403,
                "Explicit local confirmation is required to download this export.",
            )
        return str(uuid4()), now_ms + MAX_STEP_UP_VALIDITY_MS

    def check_download_grant(
        self,
        principal: ExportAuthPrincipal,
        operation: ExportOperationRecord,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[str | None, int]:
        if not credentials.local_confirmed:
            raise ExportAuthError(
                "local_confirmation_required",
                403,
                "Explicit local confirmation is required to download this export.",
            )
        return None, now_ms + MAX_STEP_UP_VALIDITY_MS
