"""Admin-side Central Login routing index service for SEC-002 multi-user access."""

from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

from sqlalchemy import Engine, text

from app.modules.hosted_access.application.handoff_channel import (
    ActivateMemberRouting,
    ActivateMemberRoutingReply,
    ReserveMemberRouting,
    ReserveMemberRoutingReply,
    SyncMemberRouting,
    SyncMemberRoutingEntry,
    SyncMemberRoutingReply,
)
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.platform.sqlite_engine import immediate_transaction

RESERVATION_LEASE_MS = 60_000


class MemberRoutingService:
    """Own workspace_member_routing in admin.sqlite without becoming role authority."""

    def __init__(self, engine: Engine, *, clock: Callable[[], int]) -> None:
        self.engine = engine
        self.clock = clock

    def reserve(self, request: ReserveMemberRouting) -> ReserveMemberRoutingReply:
        now = self.clock()
        op_id = request.binding.scope.operator_id
        with immediate_transaction(self.engine) as conn:
            self._require_operator(conn, request.binding)
            self._sweep_expired(conn, now)
            existing = self._by_invite(conn, op_id, request.invite_id)
            if existing is not None:
                return self._replay_reservation(conn, existing, request, now)
            self._supersede_workspace_invites(conn, op_id, request, now)
            if self._email_taken(conn, request.email_key, operator_id=op_id):
                return ReserveMemberRoutingReply(
                    accepted=False, rejection_code="member_email_unavailable"
                )
            routing_id = str(uuid4())
            lease_until = min(now + RESERVATION_LEASE_MS, request.expires_at)
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_routing ("
                    "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                    "email_key, role, status, expires_at, reservation_expires_at, "
                    "claimed_at, updated_at, source_revision"
                    ") VALUES ("
                    ":rid, :op, :iid, NULL, :issuer, NULL, :ek, :role, 'invited', "
                    ":exp, :lease, NULL, :now, :rev)"
                ),
                {
                    "rid": routing_id,
                    "op": op_id,
                    "iid": request.invite_id,
                    "issuer": request.binding.issuer,
                    "ek": request.email_key,
                    "role": request.role,
                    "exp": request.expires_at,
                    "lease": lease_until,
                    "now": now,
                    "rev": request.source_revision,
                },
            )
            return ReserveMemberRoutingReply(
                routing_id=routing_id, reservation_expires_at=lease_until
            )

    def activate(self, request: ActivateMemberRouting) -> ActivateMemberRoutingReply:
        now = self.clock()
        op_id = request.binding.scope.operator_id
        with immediate_transaction(self.engine) as conn:
            self._require_operator(conn, request.binding)
            self._sweep_expired(conn, now)
            row = self._by_invite(conn, op_id, request.invite_id)
            if row is None:
                return ActivateMemberRoutingReply(
                    activated=False, rejection_code="invite_not_found"
                )
            if row["status"] == "active":
                return self._replay_activation(row, request)
            if (
                row["status"] != "invited"
                or row["email_key"] != request.email_key
                or row["issuer"] != request.issuer
                or (row["expires_at"] is not None and row["expires_at"] <= now)
            ):
                return ActivateMemberRoutingReply(
                    activated=False, rejection_code="invite_not_found"
                )
            if self._subject_active_elsewhere(conn, request):
                return ActivateMemberRoutingReply(
                    activated=False, rejection_code="member_identity_unavailable"
                )
            conn.execute(
                text(
                    "UPDATE main.workspace_member_routing "
                    "SET member_id=:mid, subject=:sub, role=:role, status='active', "
                    "expires_at=NULL, reservation_expires_at=NULL, claimed_at=:claimed, "
                    "updated_at=:now, source_revision=max(source_revision, :rev) "
                    "WHERE routing_id=:rid"
                ),
                {
                    "mid": request.member_id,
                    "sub": request.subject,
                    "role": request.role,
                    "claimed": request.claimed_at,
                    "now": now,
                    "rev": request.source_revision,
                    "rid": row["routing_id"],
                },
            )
            return ActivateMemberRoutingReply(routing_id=row["routing_id"])

    def sync(self, request: SyncMemberRouting) -> SyncMemberRoutingReply:
        now = self.clock()
        op_id = request.binding.scope.operator_id
        applied = 0
        with immediate_transaction(self.engine) as conn:
            self._require_operator(
                conn, request.binding, allow_primary_subject=request.primary_subject
            )
            self._sweep_expired(conn, now)
            for entry in request.entries:
                if self._apply_sync_entry(conn, op_id, entry, now):
                    applied += 1
            if request.primary_subject is not None and request.primary_email_key is not None:
                self._sync_primary_projection(conn, op_id, request)
                applied += 1
            if request.vetoed_break_glass_id is not None:
                applied += self._apply_break_glass_veto(
                    conn, op_id, request.vetoed_break_glass_id, now
                )
        return SyncMemberRoutingReply(applied_count=applied)

    def _require_operator(self, conn, binding, *, allow_primary_subject: str | None = None) -> None:
        row = (
            conn.execute(
                text("SELECT * FROM main.operators WHERE operator_id=:id"),
                {"id": binding.scope.operator_id},
            )
            .mappings()
            .one_or_none()
        )
        valid_subjects = {None, binding.subject}
        if allow_primary_subject is not None:
            valid_subjects.add(allow_primary_subject)
        if (
            row is None
            or row["desired_access"] == "retired"
            or row["workspace_id"] != binding.scope.workspace_id
            or row["access_epoch"] != binding.access_epoch
            or row["issuer"] != binding.issuer
            or (allow_primary_subject is None and row["subject"] not in valid_subjects)
        ):
            raise ProviderDenied()

    @staticmethod
    def _sweep_expired(conn, now: int) -> None:
        conn.execute(
            text(
                "UPDATE main.workspace_member_routing "
                "SET status='removed', reservation_expires_at=NULL, updated_at=:now "
                "WHERE status='invited' AND ("
                "expires_at<=:now OR (reservation_expires_at IS NOT NULL "
                "AND reservation_expires_at<=:now))"
            ),
            {"now": now},
        )

    @staticmethod
    def _by_invite(conn, operator_id: str, invite_id: str):
        return (
            conn.execute(
                text(
                    "SELECT * FROM main.workspace_member_routing "
                    "WHERE operator_id=:op AND invite_id=:iid"
                ),
                {"op": operator_id, "iid": invite_id},
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _replay_reservation(
        conn, existing, request: ReserveMemberRouting, now: int
    ) -> ReserveMemberRoutingReply:
        if (
            existing["status"] != "invited"
            or existing["email_key"] != request.email_key
            or existing["role"] != request.role
        ):
            raise ProviderDenied()
        lease_until = existing["reservation_expires_at"]
        if lease_until is not None:
            lease_until = min(now + RESERVATION_LEASE_MS, request.expires_at)
            conn.execute(
                text(
                    "UPDATE main.workspace_member_routing "
                    "SET reservation_expires_at=:lease, updated_at=:now "
                    "WHERE routing_id=:rid"
                ),
                {"lease": lease_until, "now": now, "rid": existing["routing_id"]},
            )
        else:
            lease_until = existing["expires_at"]
        return ReserveMemberRoutingReply(
            routing_id=existing["routing_id"], reservation_expires_at=lease_until
        )

    @staticmethod
    def _supersede_workspace_invites(
        conn, operator_id: str, request: ReserveMemberRouting, now: int
    ) -> None:
        conn.execute(
            text(
                "UPDATE main.workspace_member_routing "
                "SET status='removed', reservation_expires_at=NULL, updated_at=:now, "
                "source_revision=max(source_revision, :rev) "
                "WHERE operator_id=:op AND email_key=:ek AND status='invited'"
            ),
            {
                "op": operator_id,
                "ek": request.email_key,
                "now": now,
                "rev": request.source_revision,
            },
        )

    @staticmethod
    def _email_taken(conn, email_key: str, *, operator_id: str) -> bool:
        in_routing = (
            conn.execute(
                text(
                    "SELECT 1 FROM main.workspace_member_routing "
                    "WHERE email_key=:ek AND status IN ('active', 'invited') LIMIT 1"
                ),
                {"ek": email_key},
            ).first()
            is not None
        )
        if in_routing:
            return True
        return (
            conn.execute(
                text(
                    "SELECT 1 FROM main.operators "
                    "WHERE email_key=:ek AND operator_id!=:op "
                    "AND desired_access!='retired' LIMIT 1"
                ),
                {"ek": email_key, "op": operator_id},
            ).first()
            is not None
        )

    @staticmethod
    def _replay_activation(row, request: ActivateMemberRouting) -> ActivateMemberRoutingReply:
        if (
            row["member_id"] == request.member_id
            and row["issuer"] == request.issuer
            and row["subject"] == request.subject
            and row["email_key"] == request.email_key
        ):
            return ActivateMemberRoutingReply(routing_id=row["routing_id"])
        return ActivateMemberRoutingReply(
            activated=False, rejection_code="member_identity_unavailable"
        )

    @staticmethod
    def _subject_active_elsewhere(conn, request: ActivateMemberRouting) -> bool:
        in_routing = (
            conn.execute(
                text(
                    "SELECT 1 FROM main.workspace_member_routing "
                    "WHERE issuer=:issuer AND subject=:sub AND status='active' LIMIT 1"
                ),
                {"issuer": request.issuer, "sub": request.subject},
            ).first()
            is not None
        )
        if in_routing:
            return True
        return (
            conn.execute(
                text(
                    "SELECT 1 FROM main.operators "
                    "WHERE issuer=:issuer AND subject=:sub "
                    "AND operator_id!=:op AND desired_access!='retired' LIMIT 1"
                ),
                {
                    "issuer": request.issuer,
                    "sub": request.subject,
                    "op": request.binding.scope.operator_id,
                },
            ).first()
            is not None
        )

    def _apply_sync_entry(
        self, conn, operator_id: str, entry: SyncMemberRoutingEntry, now: int
    ) -> bool:
        existing = self._locate_sync_row(conn, operator_id, entry)
        if existing is not None:
            if existing["status"] == "removed":
                if entry.status == "removed":
                    self._revoke_removed_central_sessions(conn, operator_id, entry, now)
                return False
            if existing["source_revision"] > entry.source_revision:
                return False
            if (
                existing["source_revision"] == entry.source_revision
                and existing["status"] == entry.status
                and existing["role"] == entry.role
                and existing["reservation_expires_at"] is None
                and entry.revoke_sessions_before is None
            ):
                return False
            conn.execute(
                text(
                    "UPDATE main.workspace_member_routing "
                    "SET member_id=coalesce(:mid, member_id), "
                    "subject=coalesce(:sub, subject), role=:role, status=:status, "
                    "expires_at=:exp, reservation_expires_at=NULL, "
                    "claimed_at=coalesce(:claimed, claimed_at), "
                    "updated_at=:now, source_revision=:rev "
                    "WHERE routing_id=:rid"
                ),
                {
                    "mid": entry.member_id,
                    "sub": entry.subject,
                    "role": entry.role,
                    "status": entry.status,
                    "exp": entry.expires_at if entry.status == "invited" else None,
                    "claimed": entry.claimed_at,
                    "now": now,
                    "rev": entry.source_revision,
                    "rid": existing["routing_id"],
                },
            )
            self._revoke_removed_central_sessions(conn, operator_id, entry, now)
            return True
        if entry.status == "removed" and entry.member_id is None:
            return False
        conn.execute(
            text(
                "INSERT INTO main.workspace_member_routing ("
                "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                "email_key, role, status, expires_at, reservation_expires_at, "
                "claimed_at, updated_at, source_revision"
                ") VALUES ("
                ":rid, :op, :iid, :mid, :issuer, :sub, :ek, :role, :status, "
                ":exp, NULL, :claimed, :now, :rev)"
            ),
            {
                "rid": str(uuid4()),
                "op": operator_id,
                "iid": entry.invite_id,
                "mid": entry.member_id,
                "issuer": entry.issuer,
                "sub": entry.subject,
                "ek": entry.email_key,
                "role": entry.role,
                "status": entry.status,
                "exp": entry.expires_at if entry.status == "invited" else None,
                "claimed": entry.claimed_at,
                "now": now,
                "rev": entry.source_revision,
            },
        )
        self._revoke_removed_central_sessions(conn, operator_id, entry, now)
        return True

    @staticmethod
    def _revoke_removed_central_sessions(
        conn, operator_id: str, entry: SyncMemberRoutingEntry, now: int
    ) -> None:
        if not entry.subject:
            return
        if entry.status == "removed" and entry.member_id is not None:
            conn.execute(
                text(
                    "UPDATE main.managed_identity_sessions "
                    "SET revoked_at=:now, revision=revision+1 "
                    "WHERE operator_id=:op AND issuer=:issuer AND subject=:sub "
                    "AND purpose='operator' AND revoked_at IS NULL"
                ),
                {
                    "now": now,
                    "op": operator_id,
                    "issuer": entry.issuer,
                    "sub": entry.subject,
                },
            )
            return
        if entry.revoke_sessions_before is not None:
            conn.execute(
                text(
                    "UPDATE main.managed_identity_sessions "
                    "SET revoked_at=:now, revision=revision+1 "
                    "WHERE operator_id=:op AND issuer=:issuer AND subject=:sub "
                    "AND purpose='operator' AND revoked_at IS NULL "
                    "AND authenticated_at<:fence"
                ),
                {
                    "now": now,
                    "op": operator_id,
                    "issuer": entry.issuer,
                    "sub": entry.subject,
                    "fence": entry.revoke_sessions_before,
                },
            )

    @staticmethod
    def _locate_sync_row(conn, operator_id: str, entry: SyncMemberRoutingEntry):
        if entry.member_id is not None:
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM main.workspace_member_routing "
                        "WHERE operator_id=:op AND member_id=:mid"
                    ),
                    {"op": operator_id, "mid": entry.member_id},
                )
                .mappings()
                .one_or_none()
            )
            if row is not None:
                return row
        if entry.invite_id is not None:
            return (
                conn.execute(
                    text(
                        "SELECT * FROM main.workspace_member_routing "
                        "WHERE operator_id=:op AND invite_id=:iid"
                    ),
                    {"op": operator_id, "iid": entry.invite_id},
                )
                .mappings()
                .one_or_none()
            )
        return None

    @staticmethod
    def _sync_primary_projection(conn, operator_id: str, request: SyncMemberRouting) -> None:
        # Update Primary projection WITHOUT incrementing operators.revision (preserves assignment_revision).
        conn.execute(
            text("UPDATE main.operators SET email_key=:ek, subject=:sub WHERE operator_id=:op"),
            {
                "ek": request.primary_email_key,
                "sub": request.primary_subject,
                "op": operator_id,
            },
        )

    @staticmethod
    def _apply_break_glass_veto(conn, operator_id: str, break_glass_id: str, now: int) -> int:
        changed = conn.execute(
            text(
                "UPDATE main.break_glass_primary_transfers "
                "SET state='vetoed', resolved_at=:now, revision=revision+1 "
                "WHERE break_glass_id=:bg AND operator_id=:op AND state='cooldown_pending'"
            ),
            {"bg": break_glass_id, "op": operator_id, "now": now},
        ).rowcount
        if changed:
            conn.execute(
                text(
                    "INSERT INTO main.admin_audit "
                    "(audit_id, actor_ref, action, operator_id, recorded_at, safe_facts_json) "
                    "VALUES (:aid, 'primary-veto', 'veto_break_glass_primary_transfer', "
                    ":op, :now, json_object('break_glass_id', :bg))"
                ),
                {"aid": str(uuid4()), "op": operator_id, "now": now, "bg": break_glass_id},
            )
        return int(changed)
