"""Hosted access.sqlite step-up verification, receipt & download grant adapter for DATA-004."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy import text

from app.modules.exports.application.authorization import (
    MAX_STEP_UP_VALIDITY_MS,
    AdmissionReceiptRecord,
    AuditDenialContext,
    ExportAuthError,
    ExportAuthPrincipal,
    ExportChallengeResult,
    ExportChallengeSpec,
    ExportRequestCredentials,
    ExportVerificationPurpose,
    VerifyAndAdmitRequest,
    compute_export_challenge_hash,
    security_revision_tag,
)
from app.modules.exports.domain.lifecycle import ExportActorKind, ExportOperationRecord
from app.modules.hosted_access.application.identity_setup import DAY
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.domain.capabilities import Capability, has_capability
from app.modules.hosted_access.domain.team import GoogleStepUpRequired
from app.modules.hosted_access.infrastructure.source_sessions import (
    SessionExpired,
    check_csrf,
    session_row,
)

GRACE_EXPORT_WINDOW_MS = 30 * DAY
REACTIVATION_EXPORT_WINDOW_MS = 90 * DAY


@dataclass(frozen=True)
class HostedExportAuthPolicy:
    """Explicit runtime policy callbacks for hosted CSV export authorization."""

    require_mfa: bool = False
    reactivation_deadline_reader: Callable[[], int | None] | None = None
    tier1_healthy_reader: Callable[[], bool] | None = None


def _check_subscription_window(
    meta,
    *,
    now_ms: int,
    reactivation_deadline_ms: int | None,
    audit_context: AuditDenialContext,
) -> int | None:
    effective_at = int(meta["subscription_effective_at"])
    lifecycle = str(meta["subscription_lifecycle"])
    expires_at = meta["subscription_expires_at"]
    if now_ms < effective_at or lifecycle == "cancelled":
        raise ExportAuthError(
            "subscription_export_denied",
            403,
            "Workspace subscription does not permit CSV export.",
            audit_context=audit_context,
        )
    if expires_at is None:
        if lifecycle in {"active", "trial", "grace"}:
            return None
        if reactivation_deadline_ms is not None and now_ms < reactivation_deadline_ms:
            return reactivation_deadline_ms
        raise ExportAuthError(
            "subscription_export_denied",
            403,
            "Workspace subscription requires verified reactivation before exporting.",
            audit_context=audit_context,
        )

    exp = int(expires_at)
    day_30 = exp + GRACE_EXPORT_WINDOW_MS
    day_90 = exp + REACTIVATION_EXPORT_WINDOW_MS
    if now_ms < exp and lifecycle in {"active", "trial", "grace"}:
        return day_30
    if now_ms < day_30:
        # Days 1-30 post-expiry: self-service read/export allowed, capped at Day 30.
        return day_30
    if now_ms < day_90:
        # Days 31-90 post-expiry: requires SUB-006 verified export-only reactivation.
        if reactivation_deadline_ms is not None and now_ms < reactivation_deadline_ms:
            return min(reactivation_deadline_ms, day_90)
        raise ExportAuthError(
            "subscription_export_denied",
            403,
            "Workspace subscription requires verified reactivation before exporting.",
            audit_context=audit_context,
        )
    raise ExportAuthError(
        "subscription_export_denied",
        403,
        "Workspace export window has ended under the retention policy.",
        audit_context=audit_context,
    )


def _cap_expiry(
    verified_at: int,
    *,
    session_expires_at: int,
    reactivation_deadline_ms: int | None,
) -> int:
    deadline = min(verified_at + MAX_STEP_UP_VALIDITY_MS, session_expires_at)
    if reactivation_deadline_ms is not None:
        deadline = min(deadline, reactivation_deadline_ms)
    return deadline


def _translate_hosted_error(exc: Exception) -> ExportAuthError:
    if isinstance(exc, ExportAuthError):
        return exc
    if isinstance(exc, SessionExpired):
        return ExportAuthError("session_expired", 401, "Your session has expired; sign in again.")
    if isinstance(exc, GoogleStepUpRequired):
        return ExportAuthError(
            "google_step_up_required",
            403,
            "Fresh Google reauthentication is required for CSV export.",
        )
    if isinstance(exc, ProviderUnavailable):
        return ExportAuthError("auth_unavailable", 503, "Authentication service is unavailable.")
    return ExportAuthError("verification_denied", 403, "Fresh verification failed or was denied.")


def _denial_context(meta, sess, member) -> AuditDenialContext:
    actor_kind = (
        ExportActorKind.PRIMARY
        if member is not None and str(member["role"]) == "primary"
        else ExportActorKind.MEMBER
    )
    return AuditDenialContext(
        workspace_id=str(meta["workspace_id"]),
        workspace_generation=int(meta["restore_generation"]),
        actor_kind=actor_kind,
        actor_id=str(sess["member_id"]),
        session_id=str(sess["session_id"]),
    )


class HostedExportAuthAdapter:
    """Destination-owned hosted authorization & step-up receipt backend using access.sqlite."""

    def __init__(self, sessions, *, policy: HostedExportAuthPolicy | None = None) -> None:
        self._sessions = sessions
        self._policy = policy or HostedExportAuthPolicy()

    def _check_runtime_health(self) -> None:
        if (
            self._policy.tier1_healthy_reader is not None
            and not self._policy.tier1_healthy_reader()
        ):
            raise ExportAuthError(
                "workspace_unavailable",
                503,
                "Workspace integrity checks failed; CSV export is unavailable.",
            )

    def _load_session_and_member(
        self,
        connection,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[dict, dict, dict]:
        self._check_runtime_health()
        if not credentials.cookie:
            raise ExportAuthError("session_expired", 401, "Authentication is required.")
        try:
            _, meta = self._sessions.destination._current(connection, enabled=True)
            if meta["maintenance_operation_id"] is not None:
                raise ExportAuthError(
                    "maintenance_in_progress",
                    503,
                    "Workspace maintenance is in progress; CSV export is temporarily unavailable.",
                )
            row = session_row(connection, credentials.cookie, meta, now_ms)
        except (SessionExpired, ProviderDenied, PermissionError) as exc:
            raise ExportAuthError(
                "session_expired", 401, "Your session has expired; sign in again."
            ) from exc
        except ProviderUnavailable as exc:
            raise _translate_hosted_error(exc) from exc

        member = (
            connection.execute(
                text(
                    "SELECT * FROM main.workspace_members WHERE member_id=:mid AND operator_id=:oid"
                ),
                {"mid": row["member_id"], "oid": meta["operator_id"]},
            )
            .mappings()
            .one_or_none()
        )
        if member is None or member["status"] != "active":
            raise ExportAuthError(
                "session_expired", 401, "Workspace membership is no longer active."
            )
        if row["member_session_generation"] != member["session_generation"]:
            raise ExportAuthError("session_expired", 401, "Session has been revoked.")
        return dict(meta), dict(row), dict(member)

    def _load_active_primary(
        self,
        connection,
        credentials: ExportRequestCredentials,
        *,
        require_csrf: bool,
        now_ms: int,
    ) -> tuple[dict, dict, dict, ExportAuthPrincipal]:
        meta, row, member = self._load_session_and_member(connection, credentials, now_ms=now_ms)
        audit_ctx = _denial_context(meta, row, member)
        if require_csrf:
            try:
                check_csrf(row, credentials.csrf or "")
            except (ProviderDenied, PermissionError) as exc:
                raise ExportAuthError(
                    "csrf_failed",
                    403,
                    "CSRF verification failed; refresh and retry.",
                    audit_context=audit_ctx,
                ) from exc
        if not has_capability(str(member["role"]), Capability.WORKSPACE_EXPORT_CSV):
            raise ExportAuthError(
                "insufficient_role",
                403,
                "Only the workspace Primary can export workspace records to CSV.",
                audit_context=audit_ctx,
            )

        reactivation = (
            self._policy.reactivation_deadline_reader()
            if self._policy.reactivation_deadline_reader is not None
            else None
        )
        deadline_cap = _check_subscription_window(
            meta,
            now_ms=now_ms,
            reactivation_deadline_ms=reactivation,
            audit_context=audit_ctx,
        )
        principal = ExportAuthPrincipal(
            mode="hosted",
            workspace_id=str(meta["workspace_id"]),
            workspace_generation=int(meta["restore_generation"]),
            member_id=str(member["member_id"]),
            role=str(member["role"]),
            authority_revision=int(member["revision"]),
            actor_kind=ExportActorKind.PRIMARY,
            session_id=str(row["session_id"]),
            access_epoch=int(meta["access_epoch"]),
            session_generation=int(meta["session_generation"]),
            member_session_generation=int(member["session_generation"]),
            reactivation_deadline_ms=deadline_cap,
        )
        return meta, row, member, principal

    def authenticate_primary(
        self,
        credentials: ExportRequestCredentials,
        *,
        require_csrf: bool,
        now_ms: int,
    ) -> ExportAuthPrincipal:
        with self._sessions.engine.connect() as conn, conn.begin():
            _, _, _, principal = self._load_active_primary(
                conn, credentials, require_csrf=require_csrf, now_ms=now_ms
            )
            return principal

    def begin_challenge(
        self,
        credentials: ExportRequestCredentials,
        spec: ExportChallengeSpec,
        *,
        now_ms: int,
    ) -> ExportChallengeResult:
        principal = self.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        request_hash = compute_export_challenge_hash(spec)
        try:
            challenge_id, deadline = self._sessions.begin_recent(
                credentials.cookie, credentials.csrf or "", request_hash
            )
        except (SessionExpired, ProviderDenied, ProviderUnavailable, PermissionError) as exc:
            raise _translate_hosted_error(exc) from exc
        if principal.reactivation_deadline_ms is not None:
            deadline = min(deadline, principal.reactivation_deadline_ms)
        if deadline <= now_ms:
            raise ExportAuthError(
                "subscription_export_denied",
                403,
                "Workspace export window has elapsed.",
            )
        return ExportChallengeResult(
            challenge_id=challenge_id,
            request_hash=request_hash,
            expires_at=deadline,
        )

    def find_admission_receipt(
        self,
        principal: ExportAuthPrincipal,
        request_key_fingerprint: str,
        *,
        now_ms: int,
    ) -> AdmissionReceiptRecord | None:
        with self._sessions.engine.connect() as conn, conn.begin():
            _, meta = self._sessions.destination._current(conn, enabled=True)
            row = (
                conn.execute(
                    text(
                        "SELECT er.*, s.revoked_at AS sess_revoked_at, "
                        "s.expires_at AS sess_expires_at "
                        "FROM main.export_admission_receipts er "
                        "JOIN main.access_sessions s ON s.session_id = er.session_id "
                        "WHERE er.operator_id=:oid AND er.workspace_generation=:gen "
                        "AND er.member_id=:mid AND er.request_key_fingerprint=:fp "
                        "ORDER BY er.verified_at DESC LIMIT 1"
                    ),
                    {
                        "oid": meta["operator_id"],
                        "gen": principal.workspace_generation,
                        "mid": principal.member_id,
                        "fp": request_key_fingerprint,
                    },
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                return None
            revoked = row["revoked_at"]
            session_dead = row["sess_revoked_at"] is not None or now_ms >= int(
                row["sess_expires_at"]
            )
            revision_superseded = (
                row["access_epoch"] != principal.access_epoch
                or row["session_generation"] != principal.session_generation
                or row["member_session_generation"] != principal.member_session_generation
            )
            if revoked is None and (session_dead or revision_superseded):
                revoked = max(now_ms, int(row["verified_at"]))
            return AdmissionReceiptRecord(
                receipt_id=str(row["receipt_id"]),
                workspace_generation=int(row["workspace_generation"]),
                member_id=str(row["member_id"]),
                session_id=str(row["session_id"]),
                request_key_fingerprint=str(row["request_key_fingerprint"]),
                selection_digest=str(row["selection_digest"]),
                accepted_version=str(row["accepted_version"]),
                verified_at=int(row["verified_at"]),
                expires_at=int(row["expires_at"]),
                revoked_at=None if revoked is None else int(revoked),
            )

    def _retire_prior_active_receipts(
        self,
        conn,
        operator_id: str,
        principal: ExportAuthPrincipal,
        request_key_fingerprint: str,
        now_ms: int,
    ) -> None:
        prior_ids = (
            conn.execute(
                text(
                    "SELECT receipt_id FROM main.export_admission_receipts "
                    "WHERE operator_id=:oid AND workspace_generation=:gen "
                    "AND member_id=:mid AND request_key_fingerprint=:fp AND revoked_at IS NULL"
                ),
                {
                    "oid": operator_id,
                    "gen": principal.workspace_generation,
                    "mid": principal.member_id,
                    "fp": request_key_fingerprint,
                },
            )
            .scalars()
            .all()
        )
        for rid in prior_ids:
            conn.execute(
                text(
                    "UPDATE main.export_download_grants SET revoked_at=MAX(:now, verified_at) "
                    "WHERE receipt_id=:rid AND revoked_at IS NULL"
                ),
                {"now": now_ms, "rid": rid},
            )
            conn.execute(
                text(
                    "UPDATE main.export_admission_receipts SET revoked_at=MAX(:now, verified_at) "
                    "WHERE receipt_id=:rid AND revoked_at IS NULL"
                ),
                {"now": now_ms, "rid": rid},
            )

    def verify_and_record_admission(
        self,
        principal: ExportAuthPrincipal,
        request: VerifyAndAdmitRequest,
        request_key_fingerprint: str,
        *,
        now_ms: int,
    ) -> AdmissionReceiptRecord:
        if not request.credentials.signed_grant:
            raise ExportAuthError(
                "verification_required",
                403,
                "Fresh step-up verification is required to prepare a CSV export.",
            )
        with self._sessions.mutation() as conn:
            meta, sess, _, current = self._load_active_primary(
                conn, request.credentials, require_csrf=True, now_ms=now_ms
            )
            spec = ExportChallengeSpec(
                workspace_generation=current.workspace_generation,
                member_id=current.member_id,
                session_id=str(sess["session_id"]),
                security_revision=security_revision_tag(current),
                purpose=ExportVerificationPurpose.GENERATE,
                target_key=request_key_fingerprint,
                selection_digest=request.plan.selection_digest,
                sensitive_acknowledged=request.sensitive_acknowledged,
                format_version=request.plan.format_version,
            )
            request_hash = compute_export_challenge_hash(spec)
            try:
                grant = self._sessions.consume_recent(
                    conn,
                    request.credentials.cookie,
                    request.credentials.csrf or "",
                    request_hash,
                    SecretStr(request.credentials.signed_grant),
                    require_google=True,
                    require_mfa=self._policy.require_mfa,
                )
            except (
                SessionExpired,
                GoogleStepUpRequired,
                ProviderDenied,
                ProviderUnavailable,
                PermissionError,
            ) as exc:
                raise _translate_hosted_error(exc) from exc

            expires_at = _cap_expiry(
                now_ms,
                session_expires_at=int(sess["expires_at"]),
                reactivation_deadline_ms=current.reactivation_deadline_ms,
            )
            if expires_at <= now_ms:
                raise ExportAuthError(
                    "verification_expired",
                    403,
                    "Session or reactivation window is too short for export verification.",
                )
            self._retire_prior_active_receipts(
                conn,
                str(meta["operator_id"]),
                current,
                request_key_fingerprint,
                now_ms,
            )
            receipt_id = str(uuid4())
            conn.execute(
                text(
                    "INSERT INTO main.export_admission_receipts ("
                    "receipt_id, operator_id, workspace_generation, member_id, session_id, "
                    "access_epoch, session_generation, member_session_generation, challenge_id, "
                    "request_key_fingerprint, selection_digest, accepted_version, verified_at, expires_at"
                    ") VALUES ("
                    ":rid, :oid, :gen, :mid, :sid, :ep, :sg, :mg, :cid, :fp, :sd, :ver, :now, :exp"
                    ")"
                ),
                {
                    "rid": receipt_id,
                    "oid": meta["operator_id"],
                    "gen": current.workspace_generation,
                    "mid": current.member_id,
                    "sid": sess["session_id"],
                    "ep": current.access_epoch,
                    "sg": current.session_generation,
                    "mg": current.member_session_generation,
                    "cid": grant.operation_id,
                    "fp": request_key_fingerprint,
                    "sd": request.plan.selection_digest,
                    "ver": request.plan.format_version,
                    "now": now_ms,
                    "exp": expires_at,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO main.export_download_grants ("
                    "grant_id, operator_id, workspace_generation, operation_id, receipt_id, "
                    "challenge_id, member_id, session_id, access_epoch, session_generation, "
                    "member_session_generation, verified_at, expires_at"
                    ") VALUES ("
                    ":gid, :oid, :gen, NULL, :rid, :cid, :mid, :sid, :ep, :sg, :mg, :now, :exp"
                    ")"
                ),
                {
                    "gid": str(uuid4()),
                    "oid": meta["operator_id"],
                    "gen": current.workspace_generation,
                    "rid": receipt_id,
                    "cid": grant.operation_id,
                    "mid": current.member_id,
                    "sid": sess["session_id"],
                    "ep": current.access_epoch,
                    "sg": current.session_generation,
                    "mg": current.member_session_generation,
                    "now": now_ms,
                    "exp": expires_at,
                },
            )
            return AdmissionReceiptRecord(
                receipt_id=receipt_id,
                workspace_generation=current.workspace_generation,
                member_id=current.member_id,
                session_id=str(sess["session_id"]),
                request_key_fingerprint=request_key_fingerprint,
                selection_digest=request.plan.selection_digest,
                accepted_version=request.plan.format_version,
                verified_at=now_ms,
                expires_at=expires_at,
                revoked_at=None,
            )

    def bind_receipt_operation(self, receipt_id: str, operation_id: str) -> None:
        with self._sessions.mutation() as conn:
            conn.execute(
                text(
                    "UPDATE main.export_download_grants SET operation_id=:op_id "
                    "WHERE receipt_id=:rid AND operation_id IS NULL"
                ),
                {"op_id": operation_id, "rid": receipt_id},
            )

    def verify_download_step_up(
        self,
        principal: ExportAuthPrincipal,
        operation: ExportOperationRecord,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[str, int]:
        if not credentials.signed_grant:
            raise ExportAuthError(
                "download_verification_required",
                403,
                "Fresh step-up verification is required to download this export.",
            )
        with self._sessions.mutation() as conn:
            meta, sess, _, current = self._load_active_primary(
                conn, credentials, require_csrf=True, now_ms=now_ms
            )
            spec = ExportChallengeSpec(
                workspace_generation=current.workspace_generation,
                member_id=current.member_id,
                session_id=str(sess["session_id"]),
                security_revision=security_revision_tag(current),
                purpose=ExportVerificationPurpose.DOWNLOAD,
                target_key=operation.operation_id,
                selection_digest=operation.selection_digest,
                sensitive_acknowledged=True,
                format_version=operation.accepted_version,
            )
            request_hash = compute_export_challenge_hash(spec)
            try:
                grant = self._sessions.consume_recent(
                    conn,
                    credentials.cookie,
                    credentials.csrf or "",
                    request_hash,
                    SecretStr(credentials.signed_grant),
                    require_google=True,
                    require_mfa=self._policy.require_mfa,
                )
            except (
                SessionExpired,
                GoogleStepUpRequired,
                ProviderDenied,
                ProviderUnavailable,
                PermissionError,
            ) as exc:
                raise _translate_hosted_error(exc) from exc

            expires_at = _cap_expiry(
                now_ms,
                session_expires_at=int(sess["expires_at"]),
                reactivation_deadline_ms=current.reactivation_deadline_ms,
            )
            if expires_at <= now_ms:
                raise ExportAuthError(
                    "download_verification_required",
                    403,
                    "Session or reactivation window is too short to authorize download.",
                )
            grant_id = str(uuid4())
            conn.execute(
                text(
                    "INSERT INTO main.export_download_grants ("
                    "grant_id, operator_id, workspace_generation, operation_id, receipt_id, "
                    "challenge_id, member_id, session_id, access_epoch, session_generation, "
                    "member_session_generation, verified_at, expires_at"
                    ") VALUES ("
                    ":gid, :oid, :gen, :op_id, NULL, :cid, :mid, :sid, :ep, :sg, :mg, :now, :exp"
                    ")"
                ),
                {
                    "gid": grant_id,
                    "oid": meta["operator_id"],
                    "gen": current.workspace_generation,
                    "op_id": operation.operation_id,
                    "cid": grant.operation_id,
                    "mid": current.member_id,
                    "sid": sess["session_id"],
                    "ep": current.access_epoch,
                    "sg": current.session_generation,
                    "mg": current.member_session_generation,
                    "now": now_ms,
                    "exp": expires_at,
                },
            )
            return grant_id, expires_at

    def check_download_grant(
        self,
        principal: ExportAuthPrincipal,
        operation: ExportOperationRecord,
        credentials: ExportRequestCredentials,
        *,
        now_ms: int,
    ) -> tuple[str | None, int]:
        unbound_receipt_id: str | None = None
        result: tuple[str, int] | None = None
        with self._sessions.engine.connect() as conn, conn.begin():
            meta, sess, _, current = self._load_active_primary(
                conn, credentials, require_csrf=True, now_ms=now_ms
            )
            params = {
                "oid": meta["operator_id"],
                "gen": current.workspace_generation,
                "op_id": operation.operation_id,
                "fp": operation.request_key_fingerprint,
                "mid": current.member_id,
                "sid": sess["session_id"],
                "ep": current.access_epoch,
                "sg": current.session_generation,
                "mg": current.member_session_generation,
                "now": now_ms,
            }
            row = (
                conn.execute(
                    text(
                        "SELECT grant_id, expires_at FROM main.export_download_grants "
                        "WHERE operator_id=:oid AND workspace_generation=:gen "
                        "AND operation_id=:op_id AND member_id=:mid AND session_id=:sid "
                        "AND access_epoch=:ep AND session_generation=:sg "
                        "AND member_session_generation=:mg AND revoked_at IS NULL "
                        "AND expires_at>:now ORDER BY expires_at DESC LIMIT 1"
                    ),
                    params,
                )
                .mappings()
                .one_or_none()
            )
            if row is not None:
                return str(row["grant_id"]), int(row["expires_at"])
            # Fallback reconciliation if a crash occurred between admit_operation and bind_receipt_operation.
            fallback = (
                conn.execute(
                    text(
                        "SELECT g.grant_id, g.expires_at, g.receipt_id "
                        "FROM main.export_download_grants g "
                        "JOIN main.export_admission_receipts r ON r.receipt_id = g.receipt_id "
                        "WHERE g.operator_id=:oid AND g.workspace_generation=:gen "
                        "AND g.operation_id IS NULL AND g.member_id=:mid AND g.session_id=:sid "
                        "AND g.access_epoch=:ep AND g.session_generation=:sg "
                        "AND g.member_session_generation=:mg AND g.revoked_at IS NULL "
                        "AND g.expires_at>:now AND r.revoked_at IS NULL "
                        "AND r.request_key_fingerprint=:fp "
                        "ORDER BY g.expires_at DESC LIMIT 1"
                    ),
                    params,
                )
                .mappings()
                .one_or_none()
            )
            if fallback is not None:
                unbound_receipt_id = str(fallback["receipt_id"])
                result = (str(fallback["grant_id"]), int(fallback["expires_at"]))
        if unbound_receipt_id is not None and result is not None:
            self.bind_receipt_operation(unbound_receipt_id, operation.operation_id)
            return result
        raise ExportAuthError(
            "download_verification_required",
            403,
            "Fresh step-up verification is required to download this export.",
        )

    def revoke_session_grants(self, session_id: str, *, now_ms: int) -> None:
        """Revoke all export download grants and unadmitted receipts for one signed-out session."""
        with self._sessions.mutation() as conn:
            conn.execute(
                text(
                    "UPDATE main.export_download_grants SET revoked_at=MAX(:now, verified_at) "
                    "WHERE session_id=:sid AND revoked_at IS NULL"
                ),
                {"now": now_ms, "sid": session_id},
            )
            conn.execute(
                text(
                    "UPDATE main.export_admission_receipts SET revoked_at=MAX(:now, verified_at) "
                    "WHERE session_id=:sid AND revoked_at IS NULL"
                ),
                {"now": now_ms, "sid": session_id},
            )

    def revoke_member_all(self, member_id: str, *, now_ms: int) -> None:
        """Revoke all export receipts and download grants for a member (authority loss/transfer)."""
        with self._sessions.mutation() as conn:
            conn.execute(
                text(
                    "UPDATE main.export_download_grants SET revoked_at=MAX(:now, verified_at) "
                    "WHERE member_id=:mid AND revoked_at IS NULL"
                ),
                {"now": now_ms, "mid": member_id},
            )
            conn.execute(
                text(
                    "UPDATE main.export_admission_receipts SET revoked_at=MAX(:now, verified_at) "
                    "WHERE member_id=:mid AND revoked_at IS NULL"
                ),
                {"now": now_ms, "mid": member_id},
            )

    def revoke_workspace_all(self, *, now_ms: int) -> None:
        """Revoke every export receipt and download grant on workspace restore/replacement/lock."""
        with self._sessions.mutation() as conn:
            conn.execute(
                text(
                    "UPDATE main.export_download_grants SET revoked_at=MAX(:now, verified_at) "
                    "WHERE revoked_at IS NULL"
                ),
                {"now": now_ms},
            )
            conn.execute(
                text(
                    "UPDATE main.export_admission_receipts SET revoked_at=MAX(:now, verified_at) "
                    "WHERE revoked_at IS NULL"
                ),
                {"now": now_ms},
            )
