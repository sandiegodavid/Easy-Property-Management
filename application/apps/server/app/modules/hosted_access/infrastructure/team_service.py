"""Workspace team lifecycle, invite issuance, removal & two-step Primary transfer."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from threading import Event
from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.modules.hosted_access.application.handoff_channel import SyncMemberRoutingEntry
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.identity_setup import DAY, HOUR
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
    email_key,
)
from app.modules.hosted_access.domain.capabilities import (
    can_manage_target_role,
    capabilities_for_role,
)
from app.modules.hosted_access.domain.team import TeamError, sanitize_display_name
from app.modules.hosted_access.infrastructure.central_attempts import digest
from app.modules.hosted_access.infrastructure.source_sessions import (
    AuthorizedMember,
    InsufficientRoleError,
    SourceSessions,
)
from app.platform.actor_context import OperatorActor, operator_actor_scope
from app.platform.sqlite_engine import immediate_transaction, workspace_mutation_scope

logger = logging.getLogger(__name__)

INVITE_TTL_MS = 7 * DAY
TRANSFER_TTL_MS = 72 * HOUR
ASSIGNABLE_ROLES = frozenset({"administrator", "editor", "reader"})


@dataclass(frozen=True, slots=True, kw_only=True)
class TeamServiceInputs:
    engine: Engine
    mutation: Callable
    binding: Callable[[], IdentityBinding]
    clock: Callable[[], int]
    sessions: SourceSessions
    lifecycle: object
    central: object
    source_origin: str
    central_origin: str
    business_bridge: BusinessTeamBridge | None = None
    on_member_authority_changed: Callable[[str, str], None] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InitiateTransferInput:
    to_member_id: str
    challenge_id: str
    recent_auth_grant: SecretStr
    idempotency_key: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AcceptTransferInput:
    transfer_id: str
    challenge_id: str
    recent_auth_grant: SecretStr
    revoke_outgoing_other_sessions: bool
    idempotency_key: str


@dataclass(frozen=True, slots=True, kw_only=True)
class VetoBreakGlassInput:
    break_glass_id: str
    challenge_id: str
    recent_auth_grant: SecretStr
    idempotency_key: str


@dataclass(frozen=True, slots=True, kw_only=True)
class _ReceiptWrite:
    kind: str
    idempotency_key: str
    request_hash: str
    actor_id: str
    result: dict
    audit_facts: dict


@dataclass(frozen=True, slots=True, kw_only=True)
class BusinessBridgeInputs:
    access_engine: Engine
    binding: Callable[[], IdentityBinding]
    operator_service: object
    database: Path
    namespaces: object
    lock: object


@dataclass(frozen=True, slots=True, kw_only=True)
class _OverviewData:
    can_manage: bool
    members: list
    invites: list
    transfer: object
    bg: object


class BusinessTeamBridge:
    """Source-fenced bridge for Phase 2 business DB profile & draft cleanup."""

    def __init__(self, inputs: BusinessBridgeInputs) -> None:
        self.access_engine = inputs.access_engine
        self.binding = inputs.binding
        self.operator_service = inputs.operator_service
        self.database = inputs.database
        self.namespaces = inputs.namespaces
        self.lock = inputs.lock

    def _admit_write(self):
        binding = self.binding()

        @contextmanager
        def guard():
            with self.lock, immediate_transaction(self.access_engine) as conn:
                row = conn.execute(
                    text(
                        "SELECT 1 FROM main.access_meta WHERE id=1 "
                        "AND deployment_id=:dep AND operator_id=:op "
                        "AND workspace_id=:ws AND maintenance_operation_id IS NULL"
                    ),
                    {
                        "dep": binding.deployment_id,
                        "op": binding.scope.operator_id,
                        "ws": binding.scope.workspace_id,
                    },
                ).scalar_one_or_none()
                if row is None:
                    raise ProviderUnavailable()
                yield lambda: None

        return guard

    def _actor(self, actor_member_id: str) -> OperatorActor:
        binding = self.binding()
        return OperatorActor(
            reference=actor_member_id,
            workspace_id=binding.scope.workspace_id,
            member_id=actor_member_id,
            role="primary",
            capabilities=frozenset(c.value for c in capabilities_for_role("primary")),
        )

    def sync_profile(
        self, actor_member_id: str, member_id: str, display_name: str, status_label: str
    ) -> None:
        try:
            with (
                operator_actor_scope(self._actor(actor_member_id)),
                workspace_mutation_scope(
                    self.database,
                    self._admit_write(),
                    namespaces=self.namespaces,
                    prepared_form=None,
                ),
            ):
                self.operator_service.sync_member_profile(member_id, display_name, status_label)
        except Exception:
            logger.warning("Deferred workspace_member_profiles sync for member %s", member_id)

    def removed_members_with_active_drafts(self, removed_member_ids: tuple[str, ...]) -> list[str]:
        """Read-only pre-check avoiding writer locks when removed members have no active drafts."""
        if not removed_member_ids or not self.database.is_file():
            return []
        placeholders = ",".join("?" for _ in removed_member_ids)
        uri = f"{self.database.resolve().as_uri()}?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True)) as conn:
                rows = conn.execute(
                    f"SELECT DISTINCT owner_member_id FROM operator_recovery_records "
                    f"WHERE status = 'active' AND owner_member_id IN ({placeholders})",
                    removed_member_ids,
                ).fetchall()
            return [str(r[0]) for r in rows if r[0]]
        except sqlite3.Error:
            return []

    def discard_removed_member_drafts(self, actor_member_id: str, removed_member_id: str) -> int:
        try:
            with (
                operator_actor_scope(self._actor(actor_member_id)),
                workspace_mutation_scope(
                    self.database,
                    self._admit_write(),
                    namespaces=self.namespaces,
                    prepared_form=None,
                ),
            ):
                return self.operator_service.discard_active_recovery_for_removed_member(
                    removed_member_id
                )
        except Exception:
            logger.warning("Deferred active-draft discard for removed member %s", removed_member_id)
            return 0


def _iso(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def _strip_email(issuer: str, value: str) -> str:
    prefix = issuer + ":"
    return value.removeprefix(prefix) if value.startswith(prefix) else value


def _canonical_hash(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(raw.encode("utf-8")).hexdigest()


def _transfer_initiate_hash(operator_id: str, to_member_id: str) -> str:
    return _canonical_hash(
        {
            "action": "initiate_primary_transfer",
            "operator_id": operator_id,
            "to_member_id": to_member_id,
        }
    )


def _transfer_complete_hash(operator_id: str, transfer_id: str) -> str:
    return _canonical_hash(
        {
            "action": "complete_primary_transfer",
            "operator_id": operator_id,
            "transfer_id": transfer_id,
        }
    )


def _break_glass_veto_hash(operator_id: str, break_glass_id: str) -> str:
    return _canonical_hash(
        {
            "action": "veto_break_glass_transfer",
            "operator_id": operator_id,
            "break_glass_id": break_glass_id,
        }
    )


def _read_receipt(conn, kind: str, idempotency_key: str, req_hash: str) -> dict | None:
    row = (
        conn.execute(
            text(
                "SELECT request_hash, result_json FROM main.access_receipts "
                "WHERE kind=:kind AND idempotency_key=:key"
            ),
            {"kind": kind, "key": idempotency_key},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    if row["request_hash"] != req_hash:
        raise TeamError(
            "idempotency_conflict",
            "This idempotency key was already used for a different request.",
            409,
        )
    return json.loads(row["result_json"])


def _write_receipt_and_audit(conn, meta, record: _ReceiptWrite, now: int) -> int:
    next_rev = meta["revision"] + 1
    op_id = str(uuid4())
    conn.execute(text("UPDATE main.access_meta SET revision=:rev WHERE id=1"), {"rev": next_rev})
    conn.execute(
        text(
            "INSERT INTO main.access_receipts ("
            "operation_id, request_hash, kind, access_epoch, source_revision, "
            "result_json, recorded_at, idempotency_key"
            ") VALUES (:op, :hash, :kind, :epoch, :rev, :result, :now, :key)"
        ),
        {
            "op": op_id,
            "hash": record.request_hash,
            "kind": record.kind,
            "epoch": meta["access_epoch"],
            "rev": next_rev,
            "result": json.dumps(record.result, sort_keys=True, separators=(",", ":")),
            "now": now,
            "key": record.idempotency_key,
        },
    )
    conn.execute(
        text(
            "INSERT INTO main.access_audit ("
            "audit_id, operation_id, action, actor_ref, recorded_at, safe_facts_json"
            ") VALUES (:audit, :op, :action, :actor, :now, :facts)"
        ),
        {
            "audit": str(uuid4()),
            "op": op_id,
            "action": record.kind,
            "actor": record.actor_id,
            "now": now,
            "facts": json.dumps(record.audit_facts, sort_keys=True, separators=(",", ":")),
        },
    )
    return next_rev


def _revoke_member_export_tokens(conn, member_id: str, now: int) -> None:
    conn.execute(
        text(
            "UPDATE main.export_download_grants SET revoked_at=MAX(:now, verified_at) "
            "WHERE member_id=:mid AND revoked_at IS NULL"
        ),
        {"mid": member_id, "now": now},
    )
    conn.execute(
        text(
            "UPDATE main.export_admission_receipts SET revoked_at=MAX(:now, verified_at) "
            "WHERE member_id=:mid AND revoked_at IS NULL"
        ),
        {"mid": member_id, "now": now},
    )


def _member_entry(row, source_revision: int) -> SyncMemberRoutingEntry:
    return SyncMemberRoutingEntry(
        member_id=row["member_id"],
        issuer=row["issuer"],
        subject=row["subject"],
        email_key=row["email_key"],
        role=row["role"],
        status="active" if row["status"] == "active" else "removed",
        claimed_at=row["joined_at"],
        source_revision=source_revision,
    )


def _invite_entry(row, issuer: str, source_revision: int, *, status: str) -> SyncMemberRoutingEntry:
    return SyncMemberRoutingEntry(
        invite_id=row["invite_id"],
        issuer=issuer,
        email_key=row["email_key"],
        role=row["role"],
        status=status,
        expires_at=row["expires_at"] if status == "invited" else None,
        source_revision=source_revision,
    )


class TeamService:
    """Authoritative team lifecycle controller backed by Operator access.sqlite."""

    def __init__(self, inputs: TeamServiceInputs) -> None:
        self.engine = inputs.engine
        self.mutation = inputs.mutation
        self.binding = inputs.binding
        self.clock = inputs.clock
        self.sessions = inputs.sessions
        self.lifecycle = inputs.lifecycle
        self.central = inputs.central
        self.source_origin = inputs.source_origin
        self.central_origin = inputs.central_origin
        self.business_bridge = inputs.business_bridge
        self.on_member_authority_changed = inputs.on_member_authority_changed
        self.sync_needed = Event()

    def _notify_member_authority_changed(self, member_id: str, reason_code: str) -> None:
        if self.on_member_authority_changed is not None:
            self.on_member_authority_changed(member_id, reason_code)

    def _current(self, conn):
        row = (
            conn.execute(text("SELECT * FROM main.access_meta WHERE id=1")).mappings().one_or_none()
        )
        binding = self.binding()
        if (
            row is None
            or row["effective_access"] != "enabled"
            or row["maintenance_operation_id"] is not None
            or row["operator_id"] != binding.scope.operator_id
            or row["access_epoch"] != binding.access_epoch
        ):
            raise ProviderDenied()
        return binding, row

    def _sync_best_effort(
        self,
        entries: tuple[SyncMemberRoutingEntry, ...],
        *,
        primary_subject: str | None = None,
        primary_email_key: str | None = None,
        vetoed_break_glass_id: str | None = None,
    ) -> bool:
        try:
            self.central.sync_member_routing(
                entries=entries,
                primary_subject=primary_subject,
                primary_email_key=primary_email_key,
                vetoed_break_glass_id=vetoed_break_glass_id,
            )
            return True
        except Exception:
            self.sync_needed.set()
            logger.warning("Deferred SyncMemberRouting push; will converge on retry/startup.")
            return False

    def overview(self, actor: AuthorizedMember) -> dict:
        now = self.clock()
        can_manage = actor.role in {"primary", "administrator"}
        with self.engine.connect() as conn:
            binding, meta = self._current(conn)
            op_id = meta["operator_id"]
            members = (
                conn.execute(
                    text(
                        "SELECT m.*, "
                        "(SELECT max(s.last_seen_at) FROM main.access_sessions s "
                        " WHERE s.member_id=m.member_id AND s.revoked_at IS NULL) AS last_active "
                        "FROM main.workspace_members m "
                        "WHERE m.operator_id=:op AND m.status='active' "
                        "ORDER BY CASE m.role "
                        "WHEN 'primary' THEN 0 WHEN 'administrator' THEN 1 "
                        "WHEN 'editor' THEN 2 ELSE 3 END, m.joined_at ASC"
                    ),
                    {"op": op_id},
                )
                .mappings()
                .all()
            )
            invites = (
                conn.execute(
                    text(
                        "SELECT i.*, inviter.display_name AS invited_by_name "
                        "FROM main.workspace_member_invites i "
                        "LEFT JOIN main.workspace_members inviter "
                        "  ON inviter.member_id=i.invited_by_member_id "
                        "WHERE i.operator_id=:op AND i.state='pending' AND i.expires_at>:now "
                        "ORDER BY i.created_at DESC"
                    ),
                    {"op": op_id, "now": now},
                )
                .mappings()
                .all()
            )
            transfer = (
                conn.execute(
                    text(
                        "SELECT t.*, f.display_name AS from_name, r.display_name AS to_name "
                        "FROM main.primary_transfer_requests t "
                        "JOIN main.workspace_members f ON f.member_id=t.from_member_id "
                        "JOIN main.workspace_members r ON r.member_id=t.to_member_id "
                        "WHERE t.operator_id=:op AND t.state='pending' AND t.expires_at>:now "
                        "LIMIT 1"
                    ),
                    {"op": op_id, "now": now},
                )
                .mappings()
                .one_or_none()
            )
            bg = (
                conn.execute(
                    text(
                        "SELECT break_glass_id, target_kind, cooldown_ends_at "
                        "FROM main.access_break_glass_notices "
                        "WHERE operator_id=:op AND state='cooldown_pending' LIMIT 1"
                    ),
                    {"op": op_id},
                )
                .mappings()
                .one_or_none()
                if actor.role == "primary"
                else None
            )
        return self._format_overview(
            actor,
            meta,
            binding.issuer,
            _OverviewData(
                can_manage=can_manage,
                members=members,
                invites=invites,
                transfer=transfer,
                bg=bg,
            ),
        )

    @staticmethod
    def _format_overview(actor, meta, issuer, data: _OverviewData):
        can_manage = data.can_manage
        members = data.members
        invites = data.invites
        transfer = data.transfer
        bg = data.bg
        active_count = len(members)
        pending_count = len(invites)
        max_members = int(meta["max_members"])
        member_items = []
        for row in members:
            is_self = row["member_id"] == actor.member_id
            manageable = (not is_self) and can_manage_target_role(actor.role, row["role"])
            item = {
                "memberId": row["member_id"],
                "displayName": row["display_name"],
                "role": row["role"],
                "isCurrentUser": is_self,
                "canEditDisplayName": is_self or manageable,
            }
            if can_manage:
                item.update(
                    {
                        "email": _strip_email(issuer, row["email_key"]),
                        "joinedAt": _iso(row["joined_at"]),
                        "lastActiveAt": _iso(row["last_active"]),
                        "canChangeRole": manageable,
                        "canRemove": manageable,
                        "canSignOutDevices": manageable,
                    }
                )
            member_items.append(item)
        invite_items = (
            [
                {
                    "inviteId": row["invite_id"],
                    "email": _strip_email(issuer, row["email_key"]),
                    "displayName": row["initial_display_name"],
                    "role": row["role"],
                    "invitedByMemberId": row["invited_by_member_id"],
                    "invitedByName": row["invited_by_name"] or "Workspace Member",
                    "createdAt": _iso(row["created_at"]),
                    "expiresAt": _iso(row["expires_at"]),
                    "deliveryMode": row["delivery_mode"],
                    "canRevoke": can_manage_target_role(actor.role, row["role"]),
                    "canReissue": can_manage_target_role(actor.role, row["role"]),
                }
                for row in invites
            ]
            if can_manage
            else []
        )
        transfer_view = None
        if transfer is not None and (can_manage or transfer["to_member_id"] == actor.member_id):
            transfer_view = {
                "transferId": transfer["transfer_id"],
                "fromMemberId": transfer["from_member_id"],
                "fromMemberName": transfer["from_name"],
                "toMemberId": transfer["to_member_id"],
                "toMemberName": transfer["to_name"],
                "expiresAt": _iso(transfer["expires_at"]),
                "canCancel": actor.role == "primary",
                "canRespond": transfer["to_member_id"] == actor.member_id,
            }
        bg_view = (
            {
                "breakGlassId": bg["break_glass_id"],
                "targetKind": bg["target_kind"],
                "cooldownEndsAt": _iso(bg["cooldown_ends_at"]),
            }
            if bg is not None
            else None
        )
        return {
            "seats": {
                "activeCount": active_count,
                "pendingInviteCount": pending_count,
                "totalCount": active_count + pending_count,
                "maxMembers": max_members,
                "overSeatLimit": active_count > max_members,
            },
            "currentMember": {"memberId": actor.member_id, "role": actor.role},
            "members": member_items,
            "pendingInvites": invite_items,
            "pendingPrimaryTransfer": transfer_view,
            "pendingBreakGlass": bg_view,
        }

    def create_invite(
        self,
        actor: AuthorizedMember,
        *,
        email: str,
        role: str,
        display_name: str | None,
        idempotency_key: str,
    ) -> dict:
        if role not in ASSIGNABLE_ROLES or not can_manage_target_role(actor.role, role):
            raise InsufficientRoleError()
        safe_name = sanitize_display_name(
            display_name, strict=display_name is not None and bool(display_name.strip())
        )
        binding = self.binding()
        try:
            ek = email_key(binding.issuer, email)
        except Exception as error:
            raise TeamError("invalid_email", "Enter a valid email address.", 400) from error
        req_hash = _canonical_hash(
            {
                "action": "create_member_invite",
                "email_key": ek,
                "role": role,
                "display_name": safe_name,
            }
        )
        now = self.clock()
        with self.engine.connect() as conn:
            _, meta = self._current(conn)
            replay = _read_receipt(conn, "create_member_invite", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "inviteUrl": None, "replayed": True}
            self._check_invite_admission(conn, meta, actor.role, ek)
            expected_rev = meta["revision"] + 1
        invite_id = str(uuid4())
        raw_token = token_urlsafe(32)
        expires_at = now + INVITE_TTL_MS
        self._reserve_routing(invite_id, ek, role, expires_at, expected_rev)
        result, entry = self._commit_invite(
            actor,
            invite_id=invite_id,
            ek=ek,
            role=role,
            display_name=safe_name,
            token_hash=digest(raw_token),
            expires_at=expires_at,
            idempotency_key=idempotency_key,
            req_hash=req_hash,
        )
        if result.get("replayed"):
            return result
        self._sync_best_effort((entry,))
        return {
            **result,
            "inviteUrl": f"{self.source_origin}/auth/invite?token={raw_token}",
            "replayed": False,
        }

    def _check_invite_admission(self, conn, meta, actor_role: str, ek: str) -> None:
        now = self.clock()
        op_id = meta["operator_id"]
        existing_invite = (
            conn.execute(
                text(
                    "SELECT role FROM main.workspace_member_invites "
                    "WHERE operator_id=:op AND email_key=:ek AND state='pending' "
                    "AND expires_at>:now LIMIT 1"
                ),
                {"op": op_id, "ek": ek, "now": now},
            )
            .mappings()
            .one_or_none()
        )
        if existing_invite is not None and not can_manage_target_role(
            actor_role, existing_invite["role"]
        ):
            raise InsufficientRoleError()
        if (
            conn.execute(
                text(
                    "SELECT 1 FROM main.workspace_members "
                    "WHERE operator_id=:op AND email_key=:ek AND status='active' LIMIT 1"
                ),
                {"op": op_id, "ek": ek},
            ).first()
            is not None
        ):
            raise TeamError(
                "member_already_active",
                "This email already belongs to an active member of this workspace.",
                409,
            )
        active_count = conn.scalar(
            text(
                "SELECT count(*) FROM main.workspace_members "
                "WHERE operator_id=:op AND status='active'"
            ),
            {"op": op_id},
        )
        other_pending = conn.scalar(
            text(
                "SELECT count(*) FROM main.workspace_member_invites "
                "WHERE operator_id=:op AND state='pending' AND expires_at>:now "
                "AND email_key!=:ek"
            ),
            {"op": op_id, "now": now, "ek": ek},
        )
        if active_count + other_pending >= meta["max_members"]:
            raise TeamError(
                "seat_limit_reached",
                "Team seat limit reached. Remove a member or upgrade before inviting.",
                409,
            )

    def _reserve_routing(
        self, invite_id: str, ek: str, role: str, expires_at: int, source_revision: int
    ) -> None:
        try:
            reply = self.central.reserve_member_routing(
                invite_id=invite_id,
                email_key=ek,
                role=role,
                expires_at=expires_at,
                source_revision=source_revision,
            )
        except (ProviderUnavailable, TimeoutError) as error:
            raise TeamError(
                "identity_routing_unavailable",
                "Central identity routing is temporarily unavailable; retry shortly.",
                503,
            ) from error
        if not reply.accepted:
            raise TeamError(
                "member_email_unavailable",
                "This email address cannot be invited right now.",
                409,
            )

    def _commit_invite(self, actor: AuthorizedMember, **params):
        now = self.clock()
        with self.mutation() as conn:
            binding, meta = self._current(conn)
            replay = _read_receipt(
                conn, "create_member_invite", params["idempotency_key"], params["req_hash"]
            )
            if replay is not None:
                return {**replay, "inviteUrl": None, "replayed": True}, None
            self._check_invite_admission(conn, meta, actor.role, params["ek"])
            op_id = meta["operator_id"]
            conn.execute(
                text(
                    "UPDATE main.workspace_member_invites SET state='expired', revision=revision+1 "
                    "WHERE operator_id=:op AND state='pending' AND expires_at<=:now"
                ),
                {"op": op_id, "now": now},
            )
            conn.execute(
                text(
                    "UPDATE main.workspace_member_invites "
                    "SET state='revoked', revoked_at=:now, revision=revision+1 "
                    "WHERE operator_id=:op AND email_key=:ek AND state='pending'"
                ),
                {"op": op_id, "ek": params["ek"], "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO main.workspace_member_invites ("
                    "invite_id, operator_id, email_key, initial_display_name, role, token_hash, "
                    "state, invited_by_member_id, claimed_member_id, created_at, expires_at, "
                    "claimed_at, revoked_at, delivery_mode, revision"
                    ") VALUES ("
                    ":iid, :op, :ek, :name, :role, :hash, 'pending', :by, NULL, :now, :exp, "
                    "NULL, NULL, 'link_only', 1)"
                ),
                {
                    "iid": params["invite_id"],
                    "op": op_id,
                    "ek": params["ek"],
                    "name": params["display_name"],
                    "role": params["role"],
                    "hash": params["token_hash"],
                    "by": actor.member_id,
                    "now": now,
                    "exp": params["expires_at"],
                },
            )
            result = {
                "inviteId": params["invite_id"],
                "email": _strip_email(binding.issuer, params["ek"]),
                "displayName": params["display_name"],
                "role": params["role"],
                "expiresAt": _iso(params["expires_at"]),
                "deliveryMode": "link_only",
            }
            next_rev = _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="create_member_invite",
                    idempotency_key=params["idempotency_key"],
                    request_hash=params["req_hash"],
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"invite_id": params["invite_id"], "role": params["role"]},
                ),
                now,
            )
            entry = SyncMemberRoutingEntry(
                invite_id=params["invite_id"],
                issuer=binding.issuer,
                email_key=params["ek"],
                role=params["role"],
                status="invited",
                expires_at=params["expires_at"],
                source_revision=next_rev,
            )
            return result, entry

    def reissue_invite(
        self, actor: AuthorizedMember, invite_id: str, *, idempotency_key: str
    ) -> dict:
        with self.engine.connect() as conn:
            binding, meta = self._current(conn)
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM main.workspace_member_invites "
                        "WHERE operator_id=:op AND invite_id=:iid"
                    ),
                    {"op": meta["operator_id"], "iid": invite_id},
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise TeamError("invite_not_found", "Invitation was not found.", 404)
        if not can_manage_target_role(actor.role, row["role"]):
            raise InsufficientRoleError()
        if row["state"] == "claimed":
            raise TeamError("invite_already_claimed", "Invitation was already claimed.", 409)
        return self.create_invite(
            actor,
            email=_strip_email(binding.issuer, row["email_key"]),
            role=row["role"],
            display_name=row["initial_display_name"],
            idempotency_key=idempotency_key,
        )

    def revoke_invite(
        self, actor: AuthorizedMember, invite_id: str, *, idempotency_key: str
    ) -> dict:
        req_hash = _canonical_hash({"action": "revoke_member_invite", "invite_id": invite_id})
        now = self.clock()
        with self.mutation() as conn:
            binding, meta = self._current(conn)
            replay = _read_receipt(conn, "revoke_member_invite", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "replayed": True}
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM main.workspace_member_invites "
                        "WHERE operator_id=:op AND invite_id=:iid"
                    ),
                    {"op": meta["operator_id"], "iid": invite_id},
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise TeamError("invite_not_found", "Invitation was not found.", 404)
            if not can_manage_target_role(actor.role, row["role"]):
                raise InsufficientRoleError()
            if row["state"] != "pending":
                raise TeamError(
                    "invite_not_pending", "Only pending invitations can be revoked.", 409
                )
            conn.execute(
                text(
                    "UPDATE main.workspace_member_invites "
                    "SET state='revoked', revoked_at=:now, revision=revision+1 "
                    "WHERE invite_id=:iid"
                ),
                {"now": now, "iid": invite_id},
            )
            result = {"inviteId": invite_id, "state": "revoked"}
            next_rev = _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="revoke_member_invite",
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"invite_id": invite_id},
                ),
                now,
            )
            entry = _invite_entry(row, binding.issuer, next_rev, status="removed")
        self._sync_best_effort((entry,))
        return {**result, "replayed": False}

    def change_member_role(
        self, actor: AuthorizedMember, target_member_id: str, *, role: str, idempotency_key: str
    ) -> dict:
        if role not in ASSIGNABLE_ROLES:
            raise TeamError("invalid_role", "Role must be administrator, editor, or reader.", 400)
        req_hash = _canonical_hash(
            {"action": "change_member_role", "member_id": target_member_id, "role": role}
        )
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            replay = _read_receipt(conn, "change_member_role", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "replayed": True}
            target = self._active_member(conn, meta["operator_id"], target_member_id)
            if target_member_id == actor.member_id:
                raise TeamError("cannot_change_own_role", "You cannot change your own role.", 409)
            if not can_manage_target_role(actor.role, target["role"]) or not can_manage_target_role(
                actor.role, role
            ):
                raise InsufficientRoleError()
            conn.execute(
                text(
                    "UPDATE main.workspace_members SET role=:role, revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {"role": role, "mid": target_member_id},
            )
            if target["role"] == "administrator" and role != "administrator":
                other_admins = conn.scalar(
                    text(
                        "SELECT count(*) FROM main.workspace_members "
                        "WHERE operator_id=:op AND status='active' AND role='administrator'"
                    ),
                    {"op": meta["operator_id"]},
                )
                if other_admins > 0:
                    conn.execute(
                        text(
                            "UPDATE main.primary_transfer_requests "
                            "SET state='cancelled', resolved_at=:now, revision=revision+1 "
                            "WHERE operator_id=:op AND to_member_id=:mid AND state='pending'"
                        ),
                        {"now": now, "op": meta["operator_id"], "mid": target_member_id},
                    )
            result = {
                "memberId": target_member_id,
                "role": role,
                "previousRole": target["role"],
            }
            next_rev = _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="change_member_role",
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={
                        "member_id": target_member_id,
                        "previous_role": target["role"],
                        "role": role,
                    },
                ),
                now,
            )
            updated_row = {**dict(target), "role": role}
            entry = _member_entry(updated_row, next_rev)
        self._sync_best_effort((entry,))
        return {**result, "replayed": False}

    def update_member_display_name(
        self, actor: AuthorizedMember, target_member_id: str, *, display_name: str
    ) -> dict:
        safe_name = sanitize_display_name(display_name, strict=True)
        with self.mutation() as conn:
            _, meta = self._current(conn)
            target = self._active_member(conn, meta["operator_id"], target_member_id)
            if target_member_id != actor.member_id and not can_manage_target_role(
                actor.role, target["role"]
            ):
                raise InsufficientRoleError()
            conn.execute(
                text(
                    "UPDATE main.workspace_members SET display_name=:name, revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {"name": safe_name, "mid": target_member_id},
            )
        if self.business_bridge is not None:
            self.business_bridge.sync_profile(
                actor.member_id, target_member_id, safe_name, "active"
            )
        return {"memberId": target_member_id, "displayName": safe_name}

    def revoke_member_sessions(
        self, actor: AuthorizedMember, target_member_id: str, *, idempotency_key: str
    ) -> dict:
        req_hash = _canonical_hash(
            {"action": "revoke_member_sessions", "member_id": target_member_id}
        )
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            replay = _read_receipt(conn, "revoke_member_sessions", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "replayed": True}
            target = self._active_member(conn, meta["operator_id"], target_member_id)
            if target_member_id != actor.member_id and not can_manage_target_role(
                actor.role, target["role"]
            ):
                raise InsufficientRoleError()
            conn.execute(
                text(
                    "UPDATE main.workspace_members "
                    "SET session_generation=session_generation+1, revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {"mid": target_member_id},
            )
            conn.execute(
                text(
                    "UPDATE main.access_sessions SET revoked_at=coalesce(revoked_at, :now) "
                    "WHERE member_id=:mid AND revoked_at IS NULL"
                ),
                {"now": now, "mid": target_member_id},
            )
            conn.execute(
                text(
                    "DELETE FROM main.draft_leases WHERE session_hash IN ("
                    "SELECT session_hash FROM main.access_sessions WHERE member_id=:mid)"
                ),
                {"mid": target_member_id},
            )
            _revoke_member_export_tokens(conn, target_member_id, now)
            result = {"memberId": target_member_id, "revoked": True}
            next_rev = _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="revoke_member_sessions",
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"member_id": target_member_id},
                ),
                now,
            )
            entry = _member_entry(target, next_rev).model_copy(
                update={"revoke_sessions_before": now + 1}
            )
        self._notify_member_authority_changed(target_member_id, "revoke_member_sessions")
        self._sync_best_effort((entry,))
        return {**result, "replayed": False}

    def leave_workspace(self, actor: AuthorizedMember, *, idempotency_key: str) -> dict:
        if actor.role == "primary":
            raise TeamError(
                "primary_cannot_leave",
                "Transfer Primary ownership before leaving the workspace.",
                409,
            )
        return self.remove_member(actor, actor.member_id, idempotency_key=idempotency_key)

    def remove_member(
        self, actor: AuthorizedMember, target_member_id: str, *, idempotency_key: str
    ) -> dict:
        req_hash = _canonical_hash({"action": "remove_member", "member_id": target_member_id})
        now = self.clock()
        self_leave = target_member_id == actor.member_id
        with self.mutation() as conn:
            _, meta = self._current(conn)
            replay = _read_receipt(conn, "remove_member", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "replayed": True}
            target = self._active_member(conn, meta["operator_id"], target_member_id)
            if target["role"] == "primary":
                raise TeamError(
                    "primary_cannot_leave" if self_leave else "primary_cannot_be_removed",
                    "Transfer Primary ownership before removing the Primary member.",
                    409,
                )
            if not self_leave and not can_manage_target_role(actor.role, target["role"]):
                raise InsufficientRoleError()
            conn.execute(
                text(
                    "UPDATE main.workspace_members "
                    "SET status='removed', session_generation=session_generation+1, "
                    "removed_at=:now, removed_by_member_id=:by, revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {"now": now, "by": actor.member_id, "mid": target_member_id},
            )
            conn.execute(
                text(
                    "UPDATE main.access_sessions SET revoked_at=coalesce(revoked_at, :now) "
                    "WHERE member_id=:mid AND revoked_at IS NULL"
                ),
                {"now": now, "mid": target_member_id},
            )
            conn.execute(
                text(
                    "DELETE FROM main.draft_leases WHERE session_hash IN ("
                    "SELECT session_hash FROM main.access_sessions WHERE member_id=:mid)"
                ),
                {"mid": target_member_id},
            )
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests "
                    "SET state='cancelled', resolved_at=:now, revision=revision+1 "
                    "WHERE operator_id=:op AND state='pending' "
                    "AND (from_member_id=:mid OR to_member_id=:mid)"
                ),
                {"now": now, "op": meta["operator_id"], "mid": target_member_id},
            )
            _revoke_member_export_tokens(conn, target_member_id, now)
            result = {
                "memberId": target_member_id,
                "status": "removed",
                "selfLeave": self_leave,
            }
            next_rev = _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="remove_member",
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"member_id": target_member_id, "self_leave": self_leave},
                ),
                now,
            )
            removed_row = {**dict(target), "status": "removed"}
            entry = _member_entry(removed_row, next_rev)
            display_name = target["display_name"]
        self._notify_member_authority_changed(target_member_id, "member_removed")
        # Phase 2: crash-safe active-draft discard + profile archive via OperatorService
        if self.business_bridge is not None:
            self.business_bridge.discard_removed_member_drafts(actor.member_id, target_member_id)
            self.business_bridge.sync_profile(
                actor.member_id, target_member_id, display_name, "former"
            )
        self._sync_best_effort((entry,))
        return {**result, "replayed": False}

    def begin_initiate_primary_transfer(
        self, actor: AuthorizedMember, cookie: str, csrf: str, *, to_member_id: str
    ) -> dict:
        if actor.role != "primary":
            raise InsufficientRoleError()
        with self.engine.connect() as conn:
            _, meta = self._current(conn)
            self._validate_transfer_target(conn, meta["operator_id"], actor.member_id, to_member_id)
            req_hash = _transfer_initiate_hash(meta["operator_id"], to_member_id)
        challenge_id, deadline = self.sessions.begin_recent(cookie, csrf, req_hash)
        return {
            "challengeId": challenge_id,
            "expiresAt": _iso(deadline),
            "stepUpUrl": (
                f"{self.source_origin}/auth/start?"
                f"recent_challenge={challenge_id}&return_to=/settings"
            ),
        }

    def initiate_primary_transfer(
        self,
        actor: AuthorizedMember,
        cookie: str,
        csrf: str,
        request: InitiateTransferInput,
    ) -> dict:
        if actor.role != "primary":
            raise InsufficientRoleError()
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            op_id = meta["operator_id"]
            req_hash = _transfer_initiate_hash(op_id, request.to_member_id)
            replay = _read_receipt(
                conn, "initiate_primary_transfer", request.idempotency_key, req_hash
            )
            if replay is not None:
                return {**replay, "replayed": True}
            grant = self.sessions.consume_recent(
                conn, cookie, csrf, req_hash, request.recent_auth_grant, require_google=True
            )
            if grant.operation_id != request.challenge_id:
                raise ProviderDenied()
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests "
                    "SET state='expired', resolved_at=:now, revision=revision+1 "
                    "WHERE operator_id=:op AND state='pending' AND expires_at<=:now"
                ),
                {"now": now, "op": op_id},
            )
            if (
                conn.execute(
                    text(
                        "SELECT 1 FROM main.primary_transfer_requests "
                        "WHERE operator_id=:op AND state='pending' LIMIT 1"
                    ),
                    {"op": op_id},
                ).first()
                is not None
            ):
                raise TeamError(
                    "transfer_already_pending",
                    "A Primary ownership transfer is already pending.",
                    409,
                )
            self._validate_transfer_target(conn, op_id, actor.member_id, request.to_member_id)
            transfer_id = str(uuid4())
            expires_at = now + TRANSFER_TTL_MS
            conn.execute(
                text(
                    "INSERT INTO main.primary_transfer_requests ("
                    "transfer_id, operator_id, from_member_id, to_member_id, state, "
                    "initiated_challenge_id, accepted_challenge_id, created_at, expires_at, "
                    "resolved_at, revision"
                    ") VALUES ("
                    ":tid, :op, :frm, :to, 'pending', :cid, NULL, :now, :exp, NULL, 1)"
                ),
                {
                    "tid": transfer_id,
                    "op": op_id,
                    "frm": actor.member_id,
                    "to": request.to_member_id,
                    "cid": request.challenge_id,
                    "now": now,
                    "exp": expires_at,
                },
            )
            result = {
                "transferId": transfer_id,
                "fromMemberId": actor.member_id,
                "toMemberId": request.to_member_id,
                "state": "pending",
                "expiresAt": _iso(expires_at),
            }
            _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="initiate_primary_transfer",
                    idempotency_key=request.idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={
                        "transfer_id": transfer_id,
                        "to_member_id": request.to_member_id,
                    },
                ),
                now,
            )
        return {**result, "replayed": False}

    def cancel_primary_transfer(
        self, actor: AuthorizedMember, transfer_id: str, *, idempotency_key: str
    ) -> dict:
        if actor.role != "primary":
            raise InsufficientRoleError()
        req_hash = _canonical_hash(
            {"action": "cancel_primary_transfer", "transfer_id": transfer_id}
        )
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            replay = _read_receipt(conn, "cancel_primary_transfer", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "replayed": True}
            row = self._pending_transfer(conn, meta["operator_id"], transfer_id, now)
            if row["from_member_id"] != actor.member_id:
                raise InsufficientRoleError()
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests "
                    "SET state='cancelled', resolved_at=:now, revision=revision+1 "
                    "WHERE transfer_id=:tid"
                ),
                {"now": now, "tid": transfer_id},
            )
            result = {"transferId": transfer_id, "state": "cancelled"}
            _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="cancel_primary_transfer",
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"transfer_id": transfer_id},
                ),
                now,
            )
        return {**result, "replayed": False}

    def begin_accept_primary_transfer(
        self, actor: AuthorizedMember, cookie: str, csrf: str, transfer_id: str
    ) -> dict:
        now = self.clock()
        with self.engine.connect() as conn:
            _, meta = self._current(conn)
            row = self._pending_transfer(conn, meta["operator_id"], transfer_id, now)
            if row["to_member_id"] != actor.member_id:
                raise InsufficientRoleError()
            req_hash = _transfer_complete_hash(meta["operator_id"], transfer_id)
        challenge_id, deadline = self.sessions.begin_recent(cookie, csrf, req_hash)
        return {
            "challengeId": challenge_id,
            "expiresAt": _iso(deadline),
            "stepUpUrl": (
                f"{self.source_origin}/auth/start?"
                f"recent_challenge={challenge_id}&return_to=/settings"
            ),
        }

    def accept_primary_transfer(
        self,
        actor: AuthorizedMember,
        cookie: str,
        csrf: str,
        request: AcceptTransferInput,
    ) -> dict:
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            op_id = meta["operator_id"]
            req_hash = _transfer_complete_hash(op_id, request.transfer_id)
            replay = _read_receipt(
                conn, "complete_primary_transfer", request.idempotency_key, req_hash
            )
            if replay is not None:
                return {**replay, "replayed": True}
            grant = self.sessions.consume_recent(
                conn, cookie, csrf, req_hash, request.recent_auth_grant, require_google=True
            )
            if grant.operation_id != request.challenge_id:
                raise ProviderDenied()
            transfer = self._pending_transfer(conn, op_id, request.transfer_id, now)
            if transfer["to_member_id"] != actor.member_id:
                raise InsufficientRoleError()
            outgoing = self._active_member(conn, op_id, transfer["from_member_id"])
            incoming = self._active_member(conn, op_id, transfer["to_member_id"])
            if outgoing["role"] != "primary":
                raise TeamError(
                    "transfer_no_longer_valid",
                    "The initiating member is no longer the workspace Primary.",
                    409,
                )
            # Atomic swap: demote outgoing FIRST to preserve UNIQUE(operator_id) WHERE role='primary'
            conn.execute(
                text(
                    "UPDATE main.workspace_members "
                    "SET role='administrator', "
                    "session_generation=session_generation + :bump, revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {
                    "bump": 1 if request.revoke_outgoing_other_sessions else 0,
                    "mid": outgoing["member_id"],
                },
            )
            if request.revoke_outgoing_other_sessions:
                conn.execute(
                    text(
                        "UPDATE main.access_sessions SET revoked_at=coalesce(revoked_at, :now) "
                        "WHERE member_id=:mid AND revoked_at IS NULL"
                    ),
                    {"now": now, "mid": outgoing["member_id"]},
                )
                conn.execute(
                    text(
                        "DELETE FROM main.draft_leases WHERE session_hash IN ("
                        "SELECT session_hash FROM main.access_sessions WHERE member_id=:mid)"
                    ),
                    {"mid": outgoing["member_id"]},
                )
            conn.execute(
                text(
                    "UPDATE main.workspace_members SET role='primary', revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {"mid": incoming["member_id"]},
            )
            # Update Primary projection WITHOUT advancing claim_assignment_revision or access_epoch
            conn.execute(
                text("UPDATE main.access_meta SET email_key=:ek, subject=:sub WHERE id=1"),
                {"ek": incoming["email_key"], "sub": incoming["subject"]},
            )
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests "
                    "SET state='completed', accepted_challenge_id=:cid, "
                    "resolved_at=:now, revision=revision+1 "
                    "WHERE transfer_id=:tid"
                ),
                {"cid": request.challenge_id, "now": now, "tid": request.transfer_id},
            )
            _revoke_member_export_tokens(conn, outgoing["member_id"], now)
            result = {
                "transferId": request.transfer_id,
                "state": "completed",
                "newPrimaryMemberId": incoming["member_id"],
                "previousPrimaryMemberId": outgoing["member_id"],
            }
            next_rev = _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="complete_primary_transfer",
                    idempotency_key=request.idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={
                        "transfer_id": request.transfer_id,
                        "from_member_id": outgoing["member_id"],
                        "to_member_id": incoming["member_id"],
                        "revoked_outgoing_sessions": request.revoke_outgoing_other_sessions,
                    },
                ),
                now,
            )
            outgoing_entry = _member_entry({**dict(outgoing), "role": "administrator"}, next_rev)
            if request.revoke_outgoing_other_sessions:
                outgoing_entry = outgoing_entry.model_copy(
                    update={"revoke_sessions_before": now + 1}
                )
            entries = (
                outgoing_entry,
                _member_entry({**dict(incoming), "role": "primary"}, next_rev),
            )
            new_primary_subject = incoming["subject"]
            new_primary_email_key = incoming["email_key"]
            outgoing_member_id = outgoing["member_id"]
        self._notify_member_authority_changed(outgoing_member_id, "primary_transferred")
        self._sync_best_effort(
            entries,
            primary_subject=new_primary_subject,
            primary_email_key=new_primary_email_key,
        )
        return {**result, "replayed": False}

    def decline_primary_transfer(
        self, actor: AuthorizedMember, transfer_id: str, *, idempotency_key: str
    ) -> dict:
        req_hash = _canonical_hash(
            {"action": "decline_primary_transfer", "transfer_id": transfer_id}
        )
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            replay = _read_receipt(conn, "decline_primary_transfer", idempotency_key, req_hash)
            if replay is not None:
                return {**replay, "replayed": True}
            row = self._pending_transfer(conn, meta["operator_id"], transfer_id, now)
            if row["to_member_id"] != actor.member_id:
                raise InsufficientRoleError()
            conn.execute(
                text(
                    "UPDATE main.primary_transfer_requests "
                    "SET state='declined', resolved_at=:now, revision=revision+1 "
                    "WHERE transfer_id=:tid"
                ),
                {"now": now, "tid": transfer_id},
            )
            result = {"transferId": transfer_id, "state": "declined"}
            _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="decline_primary_transfer",
                    idempotency_key=idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"transfer_id": transfer_id},
                ),
                now,
            )
        return {**result, "replayed": False}

    def begin_veto_break_glass(
        self, actor: AuthorizedMember, cookie: str, csrf: str, break_glass_id: str
    ) -> dict:
        if actor.role != "primary":
            raise InsufficientRoleError()
        with self.engine.connect() as conn:
            _, meta = self._current(conn)
            self._pending_break_glass(conn, meta["operator_id"], break_glass_id)
            req_hash = _break_glass_veto_hash(meta["operator_id"], break_glass_id)
        challenge_id, deadline = self.sessions.begin_recent(cookie, csrf, req_hash)
        return {
            "challengeId": challenge_id,
            "expiresAt": _iso(deadline),
            "stepUpUrl": (
                f"{self.source_origin}/auth/start?"
                f"recent_challenge={challenge_id}&return_to=/settings"
            ),
        }

    def veto_break_glass(
        self,
        actor: AuthorizedMember,
        cookie: str,
        csrf: str,
        request: VetoBreakGlassInput,
    ) -> dict:
        if actor.role != "primary":
            raise InsufficientRoleError()
        now = self.clock()
        with self.mutation() as conn:
            _, meta = self._current(conn)
            op_id = meta["operator_id"]
            req_hash = _break_glass_veto_hash(op_id, request.break_glass_id)
            replay = _read_receipt(
                conn, "veto_break_glass_transfer", request.idempotency_key, req_hash
            )
            if replay is not None:
                return {**replay, "replayed": True}
            grant = self.sessions.consume_recent(
                conn, cookie, csrf, req_hash, request.recent_auth_grant, require_google=True
            )
            if grant.operation_id != request.challenge_id:
                raise ProviderDenied()
            self._pending_break_glass(conn, op_id, request.break_glass_id)
            conn.execute(
                text(
                    "UPDATE main.access_break_glass_notices "
                    "SET state='vetoed', veto_challenge_id=:cid, "
                    "resolved_at=:now, revision=revision+1 "
                    "WHERE break_glass_id=:bg"
                ),
                {"cid": request.challenge_id, "now": now, "bg": request.break_glass_id},
            )
            result = {
                "breakGlassId": request.break_glass_id,
                "state": "vetoed",
                "resolvedAt": _iso(now),
            }
            _write_receipt_and_audit(
                conn,
                meta,
                _ReceiptWrite(
                    kind="veto_break_glass_transfer",
                    idempotency_key=request.idempotency_key,
                    request_hash=req_hash,
                    actor_id=actor.member_id,
                    result=result,
                    audit_facts={"break_glass_id": request.break_glass_id},
                ),
                now,
            )
        self._sync_best_effort((), vetoed_break_glass_id=request.break_glass_id)
        return {**result, "replayed": False}

    def sweep_removed_member_drafts(self) -> int:
        """Crash-recovery sweep discarding active drafts owned by removed members."""
        if self.business_bridge is None:
            return 0
        with self.engine.connect() as conn:
            meta = (
                conn.execute(text("SELECT operator_id FROM main.access_meta WHERE id=1"))
                .mappings()
                .one_or_none()
            )
            if meta is None:
                return 0
            op_id = meta["operator_id"]
            primary_id = conn.scalar(
                text(
                    "SELECT member_id FROM main.workspace_members "
                    "WHERE operator_id=:op AND role='primary' AND status='active' LIMIT 1"
                ),
                {"op": op_id},
            )
            removed_ids = list(
                conn.execute(
                    text(
                        "SELECT member_id FROM main.workspace_members "
                        "WHERE operator_id=:op AND status='removed'"
                    ),
                    {"op": op_id},
                ).scalars()
            )
        if not removed_ids:
            return 0
        dirty_ids = self.business_bridge.removed_members_with_active_drafts(tuple(removed_ids))
        if not dirty_ids:
            return 0
        actor_id = primary_id or op_id
        total = 0
        for mid in dirty_ids:
            total += self.business_bridge.discard_removed_member_drafts(actor_id, mid)
        return total

    def reconcile_workspace_team(self) -> dict:
        """Startup/post-restore sync: profiles, removed-member drafts, and routing table."""
        now = self.clock()
        profiles_synced = 0
        with self.engine.connect() as conn:
            meta = (
                conn.execute(text("SELECT * FROM main.access_meta WHERE id=1"))
                .mappings()
                .one_or_none()
            )
            if meta is None:
                return {"profilesSynced": 0, "draftsDiscarded": 0, "routingSynced": False}
            op_id = meta["operator_id"]
            members = (
                conn.execute(
                    text("SELECT * FROM main.workspace_members WHERE operator_id=:op"),
                    {"op": op_id},
                )
                .mappings()
                .all()
            )
            invites = (
                conn.execute(
                    text(
                        "SELECT * FROM main.workspace_member_invites "
                        "WHERE operator_id=:op AND state IN ('pending', 'revoked', 'expired')"
                    ),
                    {"op": op_id},
                )
                .mappings()
                .all()
            )
            vetoed_bg_ids = list(
                conn.execute(
                    text(
                        "SELECT break_glass_id FROM main.access_break_glass_notices "
                        "WHERE operator_id=:op AND state='vetoed' "
                        "ORDER BY resolved_at DESC LIMIT 5"
                    ),
                    {"op": op_id},
                ).scalars()
            )
        primary = next(
            (m for m in members if m["role"] == "primary" and m["status"] == "active"), None
        )
        actor_id = primary["member_id"] if primary is not None else op_id
        if self.business_bridge is not None:
            has_op_row = any(m["member_id"] == op_id for m in members)
            for row in members:
                label = "active" if row["status"] == "active" else "former"
                self.business_bridge.sync_profile(
                    actor_id, row["member_id"], sanitize_display_name(row["display_name"]), label
                )
                profiles_synced += 1
            if not has_op_row and primary is not None:
                self.business_bridge.sync_profile(
                    actor_id,
                    op_id,
                    sanitize_display_name(primary["display_name"]),
                    "legacy_operator",
                )
                profiles_synced += 1
        drafts_discarded = self.sweep_removed_member_drafts()
        rev = int(meta["revision"])
        entries = tuple(_member_entry(row, rev) for row in members) + tuple(
            _invite_entry(
                row,
                meta["issuer"],
                rev,
                status=(
                    "invited"
                    if row["state"] == "pending" and row["expires_at"] > now
                    else "removed"
                ),
            )
            for row in invites
        )
        routing_synced = self._sync_best_effort(
            entries,
            primary_subject=primary["subject"] if primary is not None else None,
            primary_email_key=primary["email_key"] if primary is not None else None,
            vetoed_break_glass_id=vetoed_bg_ids[0] if vetoed_bg_ids else None,
        )
        for extra_veto in vetoed_bg_ids[1:]:
            routing_synced = (
                self._sync_best_effort((), vetoed_break_glass_id=extra_veto) and routing_synced
            )
        if routing_synced:
            self.sync_needed.clear()
        else:
            self.sync_needed.set()
        return {
            "profilesSynced": profiles_synced,
            "draftsDiscarded": drafts_discarded,
            "routingSynced": routing_synced,
        }

    @staticmethod
    def _active_member(conn, operator_id: str, member_id: str):
        row = (
            conn.execute(
                text(
                    "SELECT * FROM main.workspace_members "
                    "WHERE operator_id=:op AND member_id=:mid AND status='active'"
                ),
                {"op": operator_id, "mid": member_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise TeamError("member_not_found", "Active workspace member was not found.", 404)
        return row

    def _validate_transfer_target(
        self, conn, operator_id: str, primary_id: str, to_member_id: str
    ) -> None:
        if to_member_id == primary_id:
            raise TeamError(
                "invalid_transfer_target",
                "Cannot transfer Primary ownership to yourself.",
                409,
            )
        target = self._active_member(conn, operator_id, to_member_id)
        admin_count = conn.scalar(
            text(
                "SELECT count(*) FROM main.workspace_members "
                "WHERE operator_id=:op AND status='active' AND role='administrator'"
            ),
            {"op": operator_id},
        )
        if admin_count > 0 and target["role"] != "administrator":
            raise TeamError(
                "transfer_target_must_be_administrator",
                "Primary ownership must be transferred to an existing Administrator.",
                409,
            )

    @staticmethod
    def _pending_break_glass(conn, operator_id: str, break_glass_id: str):
        row = (
            conn.execute(
                text(
                    "SELECT * FROM main.access_break_glass_notices "
                    "WHERE operator_id=:op AND break_glass_id=:bg"
                ),
                {"op": operator_id, "bg": break_glass_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise TeamError("break_glass_not_found", "Break-glass notice was not found.", 404)
        if row["state"] != "cooldown_pending":
            raise TeamError(
                "break_glass_not_pending",
                "This break-glass transfer notice is no longer pending.",
                409,
            )
        return row

    @staticmethod
    def _pending_transfer(conn, operator_id: str, transfer_id: str, now: int):
        row = (
            conn.execute(
                text(
                    "SELECT * FROM main.primary_transfer_requests "
                    "WHERE operator_id=:op AND transfer_id=:tid"
                ),
                {"op": operator_id, "tid": transfer_id},
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise TeamError("transfer_not_found", "Primary transfer request was not found.", 404)
        if row["state"] != "pending" or row["expires_at"] <= now:
            raise TeamError(
                "transfer_not_pending",
                "This Primary transfer request is no longer active.",
                409,
            )
        return row
