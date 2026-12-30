"""DATA-004 authorization, step-up binding, cross-store admission and download gating."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
import json
from typing import Literal, Protocol

from app.modules.exports.application.store_ports import (
    AdmitOperationRequest,
    AdmitOperationResult,
    ExportActor,
    ExportsStorePort,
    SecurityAuditEventRequest,
)
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportActorKind,
    ExportEventType,
    ExportOperationRecord,
    ExportStoreError,
    RECENT_OPERATIONS_LIMIT,
    fingerprint_request_key,
)
from app.modules.exports.domain.models import FORMAT_VERSION, NormalizedExportPlan

MAX_STEP_UP_VALIDITY_MS = 5 * 60 * 1000


class ExportVerificationPurpose(StrEnum):
    GENERATE = "export_csv_generate"
    DOWNLOAD = "export_csv_download"


class ExportAuthError(PermissionError):
    """Safe non-PII authorization/verification error mapped cleanly to HTTP status codes."""

    def __init__(self, code: str, status_code: int, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.status_code = status_code
        self.message = message


@dataclass(frozen=True)
class ExportAuthPrincipal:
    """Server-resolved authoritative caller identity; never constructed from client input."""

    mode: Literal["hosted", "standalone"]
    workspace_id: str
    workspace_generation: int
    member_id: str
    role: str
    authority_revision: int
    actor_kind: ExportActorKind
    session_id: str | None = None
    access_epoch: int | None = None
    session_generation: int | None = None
    member_session_generation: int | None = None
    reactivation_deadline_ms: int | None = None


@dataclass(frozen=True)
class ExportChallengeSpec:
    """All 9 fields bound into a one-use DATA-004 step-up challenge hash."""

    workspace_generation: int
    member_id: str
    session_id: str
    security_revision: str
    purpose: ExportVerificationPurpose
    target_key: str
    selection_digest: str
    sensitive_acknowledged: bool
    format_version: str = FORMAT_VERSION


@dataclass(frozen=True)
class ExportChallengeResult:
    challenge_id: str
    request_hash: str
    expires_at: int


@dataclass(frozen=True)
class AdmissionReceiptRecord:
    receipt_id: str
    workspace_generation: int
    member_id: str
    session_id: str | None
    request_key_fingerprint: str
    selection_digest: str
    accepted_version: str
    verified_at: int
    expires_at: int
    revoked_at: int | None


@dataclass(frozen=True)
class DownloadAuthorizationResult:
    operation: ExportOperationRecord
    grant_id: str | None
    authorized_until: int


@dataclass(frozen=True)
class ExportRequestCredentials:
    """Transport credentials supplied by the HTTP boundary (never self-asserted authority)."""

    cookie: str | None = None
    csrf: str | None = None
    signed_grant: str | None = None
    local_confirmed: bool = False


@dataclass(frozen=True)
class VerifyAndAdmitRequest:
    raw_request_key: str
    plan: NormalizedExportPlan
    sensitive_acknowledged: bool
    reserved_bytes: int
    credentials: ExportRequestCredentials


def compute_export_challenge_hash(spec: ExportChallengeSpec) -> str:
    """Compute canonical SHA-256 request_hash binding all 9 DATA-004 verification inputs."""
    payload = {
        "purpose": spec.purpose.value,
        "workspace_generation": spec.workspace_generation,
        "member_id": spec.member_id,
        "session_id": spec.session_id,
        "security_revision": spec.security_revision,
        "target_key": spec.target_key,
        "selection_digest": spec.selection_digest,
        "sensitive_acknowledged": spec.sensitive_acknowledged,
        "format_version": spec.format_version,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def security_revision_tag(principal: ExportAuthPrincipal) -> str:
    return (
        f"ep{principal.access_epoch or 0}"
        f":sg{principal.session_generation or 0}"
        f":mg{principal.member_session_generation or 0}"
        f":ar{principal.authority_revision}"
    )


class ExportAuthPort(Protocol):
    """Mode-specific authority and verification backend (hosted access.sqlite or standalone)."""

    def authenticate_primary(
        self,
        credentials: ExportRequestCredentials,
        *,
        require_csrf: bool,
        now_ms: int,
    ) -> ExportAuthPrincipal: ...

    def begin_challenge(
        self,
        credentials: ExportRequestCredentials,
        spec: ExportChallengeSpec,
        *,
        now_ms: int,
    ) -> ExportChallengeResult: ...

    def find_admission_receipt(
        self,
        principal: ExportAuthPrincipal,
        request_key_fingerprint: str,
    ) -> AdmissionReceiptRecord | None: ...

    def verify_and_record_admission(
        self,
        principal: ExportAuthPrincipal,
        request: VerifyAndAdmitRequest,
        request_key_fingerprint: str,
        *,
        now_ms: int,
    ) -> AdmissionReceiptRecord: ...

    def bind_receipt_operation(
        self,
        receipt_id: str,
        operation_id: str,
    ) -> None: ...

    def verify_download_step_up(
        self,
        principal: ExportAuthPrincipal,
        operation: ExportOperationRecord,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[str, int]: ...

    def check_download_grant(
        self,
        principal: ExportAuthPrincipal,
        operation: ExportOperationRecord,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[str | None, int]: ...


def _require_sensitive_acknowledgement(
    plan: NormalizedExportPlan,
    sensitive_acknowledged: bool,
) -> None:
    if plan.disclosures.any_enabled() and not sensitive_acknowledged:
        raise ExportAuthError(
            "sensitive_acknowledgement_required",
            422,
            "Sensitive disclosure options require explicit acknowledgement.",
        )


def _check_existing_receipt(
    receipt: AdmissionReceiptRecord,
    request: VerifyAndAdmitRequest,
    *,
    now_ms: int,
) -> None:
    if (
        receipt.selection_digest != request.plan.selection_digest
        or receipt.accepted_version != request.plan.format_version
    ):
        raise ExportAuthError(
            "request_key_conflict",
            409,
            "Request key was already verified with different export inputs.",
        )
    if receipt.revoked_at is not None or now_ms >= receipt.expires_at:
        raise ExportAuthError(
            "verification_required",
            403,
            "Previous verification receipt expired; complete fresh verification.",
        )


class ExportAuthorizationService:
    """Coordinates authority checks, step-up verification, cross-store admission & downloads."""

    def __init__(self, auth: ExportAuthPort, store: ExportsStorePort) -> None:
        self._auth = auth
        self._store = store

    def _audit_denial(
        self,
        principal: ExportAuthPrincipal,
        *,
        event_type: ExportEventType,
        operation_id: str | None,
        reason_code: str,
        now_ms: int,
    ) -> None:
        self._store.record_security_event(
            SecurityAuditEventRequest(
                workspace_id=principal.workspace_id,
                workspace_generation=principal.workspace_generation,
                operation_id=operation_id,
                event_type=event_type,
                actor_kind=principal.actor_kind,
                actor_id=principal.member_id,
                session_id=principal.session_id,
                correlation_id=f"deny:{operation_id or 'none'}:{now_ms}",
                reason_code=reason_code,
            ),
            now_ms=now_ms,
        )

    def begin_generation_challenge(
        self,
        request: VerifyAndAdmitRequest,
        *,
        now_ms: int,
    ) -> ExportChallengeResult:
        _require_sensitive_acknowledgement(request.plan, request.sensitive_acknowledged)
        principal = self._auth.authenticate_primary(
            request.credentials, require_csrf=True, now_ms=now_ms
        )
        key_fp = fingerprint_request_key(
            workspace_id=principal.workspace_id,
            workspace_generation=principal.workspace_generation,
            initiating_member_id=principal.member_id,
            raw_request_key=request.raw_request_key,
        )
        spec = ExportChallengeSpec(
            workspace_generation=principal.workspace_generation,
            member_id=principal.member_id,
            session_id=principal.session_id or "standalone",
            security_revision=security_revision_tag(principal),
            purpose=ExportVerificationPurpose.GENERATE,
            target_key=key_fp,
            selection_digest=request.plan.selection_digest,
            sensitive_acknowledged=request.sensitive_acknowledged,
            format_version=request.plan.format_version,
        )
        return self._auth.begin_challenge(request.credentials, spec, now_ms=now_ms)

    def admit_verified_export(
        self,
        request: VerifyAndAdmitRequest,
        *,
        now_ms: int,
    ) -> AdmitOperationResult:
        """Cross-store idempotent admission: check operation -> resume receipt -> verify fresh."""
        _require_sensitive_acknowledgement(request.plan, request.sensitive_acknowledged)
        principal = self._auth.authenticate_primary(
            request.credentials, require_csrf=True, now_ms=now_ms
        )
        key_fp = fingerprint_request_key(
            workspace_id=principal.workspace_id,
            workspace_generation=principal.workspace_generation,
            initiating_member_id=principal.member_id,
            raw_request_key=request.raw_request_key,
        )

        # Step 1: On lost responses, look up existing operation in exports.sqlite first.
        existing = self._store.get_by_request_key(
            principal.workspace_id,
            workspace_generation=principal.workspace_generation,
            initiating_member_id=principal.member_id,
            raw_request_key=request.raw_request_key,
            now_ms=now_ms,
        )
        if existing is not None:
            if (
                existing.selection_digest != request.plan.selection_digest
                or existing.accepted_version != request.plan.format_version
            ):
                raise ExportAuthError(
                    "request_key_conflict",
                    409,
                    "Request key was already used with different export inputs.",
                )
            receipt = self._auth.find_admission_receipt(principal, key_fp)
            if receipt is not None:
                self._auth.bind_receipt_operation(receipt.receipt_id, existing.operation_id)
            return AdmitOperationResult(operation=existing, replayed=True)

        # Step 2: Check for an already-persisted bounded admission receipt in access.sqlite.
        receipt = self._auth.find_admission_receipt(principal, key_fp)
        if receipt is not None:
            _check_existing_receipt(receipt, request, now_ms=now_ms)
        else:
            # Step 3: Fresh step-up verification & atomic receipt persistence in access.sqlite.
            try:
                receipt = self._auth.verify_and_record_admission(
                    principal, request, key_fp, now_ms=now_ms
                )
            except ExportAuthError as exc:
                self._audit_denial(
                    principal,
                    event_type=ExportEventType.VERIFICATION_FAILED,
                    operation_id=None,
                    reason_code=exc.code,
                    now_ms=now_ms,
                )
                raise
            self._store.record_security_event(
                SecurityAuditEventRequest(
                    workspace_id=principal.workspace_id,
                    workspace_generation=principal.workspace_generation,
                    event_type=ExportEventType.VERIFICATION_SUCCEEDED,
                    actor_kind=principal.actor_kind,
                    actor_id=principal.member_id,
                    session_id=principal.session_id,
                    correlation_id=f"ver:{receipt.receipt_id}",
                    reason_code="generation_verified",
                ),
                now_ms=now_ms,
            )

        # Step 4: Idempotent admission in exports.sqlite + bind initial narrow download grant.
        admitted = self._store.admit_operation(
            AdmitOperationRequest(
                workspace_id=principal.workspace_id,
                workspace_generation=principal.workspace_generation,
                initiating_member_id=principal.member_id,
                authority_revision=principal.authority_revision,
                raw_request_key=request.raw_request_key,
                plan=request.plan,
                reserved_bytes=request.reserved_bytes,
                actor_kind=principal.actor_kind,
                session_id=principal.session_id,
                correlation_id=f"adm:{receipt.receipt_id}",
            ),
            now_ms=now_ms,
        )
        self._auth.bind_receipt_operation(receipt.receipt_id, admitted.operation.operation_id)
        return admitted

    def _require_owned_operation(
        self,
        principal: ExportAuthPrincipal,
        operation_id: str,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        op = self._store.get_operation(principal.workspace_id, operation_id, now_ms=now_ms)
        if op is None or op.initiating_member_id != principal.member_id:
            raise ExportAuthError("operation_not_found", 404, "Export operation not found.")
        return op

    def get_operation(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        principal = self._auth.authenticate_primary(credentials, require_csrf=False, now_ms=now_ms)
        return self._require_owned_operation(principal, operation_id, now_ms=now_ms)

    def get_by_request_key(
        self,
        raw_request_key: str,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        principal = self._auth.authenticate_primary(credentials, require_csrf=False, now_ms=now_ms)
        op = self._store.get_by_request_key(
            principal.workspace_id,
            workspace_generation=principal.workspace_generation,
            initiating_member_id=principal.member_id,
            raw_request_key=raw_request_key,
            now_ms=now_ms,
        )
        if op is None:
            raise ExportAuthError("operation_not_found", 404, "Export operation not found.")
        return op

    def list_recent(
        self,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
        limit: int = RECENT_OPERATIONS_LIMIT,
    ) -> tuple[ExportOperationRecord, ...]:
        principal = self._auth.authenticate_primary(credentials, require_csrf=False, now_ms=now_ms)
        return self._store.list_recent_for_member(
            principal.workspace_id,
            principal.member_id,
            now_ms=now_ms,
            limit=limit,
        )

    def cancel_operation(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        principal = self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        self._require_owned_operation(principal, operation_id, now_ms=now_ms)
        return self._store.request_cancel(
            principal.workspace_id,
            operation_id,
            actor=ExportActor(principal.actor_kind, principal.member_id, principal.session_id),
            now_ms=now_ms,
        )

    def delete_artifact(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> ExportOperationRecord:
        principal = self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        self._require_owned_operation(principal, operation_id, now_ms=now_ms)
        return self._store.delete_artifact(
            principal.workspace_id,
            operation_id,
            actor=ExportActor(principal.actor_kind, principal.member_id, principal.session_id),
            now_ms=now_ms,
        )

    def begin_download_challenge(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> ExportChallengeResult:
        principal = self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        op = self._require_owned_operation(principal, operation_id, now_ms=now_ms)
        if op.artifact_state != ArtifactState.AVAILABLE:
            raise ExportAuthError(
                "artifact_unavailable", 410, "Export archive is no longer available."
            )
        spec = ExportChallengeSpec(
            workspace_generation=principal.workspace_generation,
            member_id=principal.member_id,
            session_id=principal.session_id or "standalone",
            security_revision=security_revision_tag(principal),
            purpose=ExportVerificationPurpose.DOWNLOAD,
            target_key=op.operation_id,
            selection_digest=op.selection_digest,
            sensitive_acknowledged=True,
            format_version=op.accepted_version,
        )
        return self._auth.begin_challenge(credentials, spec, now_ms=now_ms)

    def authorize_download(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> DownloadAuthorizationResult:
        """Check Primary authority, owner, generation, artifact availability & 5-min grant."""
        principal = self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        op = self._require_owned_operation(principal, operation_id, now_ms=now_ms)
        if op.workspace_generation != principal.workspace_generation:
            self._audit_denial(
                principal,
                event_type=ExportEventType.DOWNLOAD_DENIED,
                operation_id=op.operation_id,
                reason_code="stale_workspace_generation",
                now_ms=now_ms,
            )
            raise ExportAuthError("artifact_unavailable", 410, "Export archive was invalidated.")
        if op.artifact_state != ArtifactState.AVAILABLE or op.expires_at is None:
            self._audit_denial(
                principal,
                event_type=ExportEventType.DOWNLOAD_DENIED,
                operation_id=op.operation_id,
                reason_code=f"artifact_{op.artifact_state.value}",
                now_ms=now_ms,
            )
            raise ExportAuthError(
                "artifact_unavailable", 410, "Export archive is no longer available."
            )

        try:
            if credentials.signed_grant is not None:
                grant_id, grant_until = self._auth.verify_download_step_up(
                    principal, op, credentials, now_ms=now_ms
                )
            else:
                grant_id, grant_until = self._auth.check_download_grant(
                    principal, op, credentials, now_ms=now_ms
                )
        except ExportAuthError as exc:
            self._audit_denial(
                principal,
                event_type=ExportEventType.DOWNLOAD_DENIED,
                operation_id=op.operation_id,
                reason_code=exc.code,
                now_ms=now_ms,
            )
            raise

        authorized_until = min(grant_until, op.expires_at)
        if principal.reactivation_deadline_ms is not None:
            authorized_until = min(authorized_until, principal.reactivation_deadline_ms)
        if now_ms >= authorized_until:
            self._audit_denial(
                principal,
                event_type=ExportEventType.DOWNLOAD_DENIED,
                operation_id=op.operation_id,
                reason_code="download_window_elapsed",
                now_ms=now_ms,
            )
            raise ExportAuthError("artifact_unavailable", 410, "Export download window elapsed.")

        self._store.record_security_event(
            SecurityAuditEventRequest(
                workspace_id=principal.workspace_id,
                workspace_generation=principal.workspace_generation,
                operation_id=op.operation_id,
                event_type=ExportEventType.DOWNLOAD_AUTHORIZED,
                actor_kind=principal.actor_kind,
                actor_id=principal.member_id,
                session_id=principal.session_id,
                correlation_id=f"dl:{op.operation_id}:{now_ms}",
            ),
            now_ms=now_ms,
        )
        return DownloadAuthorizationResult(
            operation=op,
            grant_id=grant_id,
            authorized_until=authorized_until,
        )


def map_store_error_status(error: ExportStoreError) -> int:
    mapping = {
        "operation_not_found": 404,
        "request_key_conflict": 409,
        "active_operation_exists": 409,
        "archive_slots_full": 409,
        "stale_workspace_generation": 409,
        "no_runnable_selected_datasets": 422,
        "quota_exceeded": 429,
        "exports_suspended": 503,
    }
    return mapping.get(error.code, 500)
