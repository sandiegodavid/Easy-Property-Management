"""Admin read-only team routing roster and audited break-glass Primary transfer (SEC-002)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import Connection, text

from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.application.source_contracts import (
    BreakGlassPrimaryTransfer,
    CancelBreakGlassPrimaryTransfer,
    SourceCommand,
    StageBreakGlassPrimaryTransfer,
)
from app.modules.hosted_admin.application.errors import (
    AdminConflictError,
    AdminNotFoundError,
    AdminUnavailableError,
)
from app.modules.hosted_admin.application.pilot_contracts import AdminResult
from app.modules.hosted_admin.infrastructure.admin_control import (
    INVITATION_TTL_MS,
    AdminControlService,
    AuditEntry,
    _email_key,
    _op_state_from_setup,
    _token_hash,
    record_audit,
)
from app.platform.hosted_contracts.authority import AdminAuthority
from app.platform.hosted_contracts.operations import CommandIntent, SemanticConflict
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import (
    CanonicalId,
    EmailAddress,
    IdempotencyKey,
    Reference,
    WorkspaceScope,
)
from app.platform.sqlite_engine import immediate_transaction

BREAK_GLASS_COOLDOWN_MS = 7 * 24 * 60 * 60 * 1000
_CANONICAL_ID = TypeAdapter(CanonicalId)
_IDEMPOTENCY_KEY = TypeAdapter(IdempotencyKey)
_REFERENCE = TypeAdapter(Reference)
_EMAIL = TypeAdapter(EmailAddress)


@dataclass(frozen=True, slots=True, kw_only=True)
class StageBreakGlassInput:
    target_kind: Literal["promote_admin", "rebind_email"]
    target_member_id: str | None
    target_email: str | None
    reason_ref: str
    emergency_override: bool
    idempotency_key: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecuteBreakGlassInput:
    idempotency_key: str


@dataclass(frozen=True, slots=True, kw_only=True)
class CancelBreakGlassInput:
    idempotency_key: str
    reason_ref: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class _OperationWrite:
    operation_id: str
    operator_id: str
    component_deployment_id: str | None
    kind: str
    idempotency_key: str
    request_hash: str
    request_payload: dict[str, object]
    actor_principal_id: str
    expected_revision: int
    access_epoch: int
    effect_reference: str
    result_revision: int
    setup_state: str
    now: int


@dataclass(frozen=True, slots=True, kw_only=True)
class _StagedBreakGlassPlan:
    break_glass_id: str
    operation_id: str
    operator_id: str
    workspace_id: str
    component_deployment_id: str | None
    operator_revision: int
    access_epoch: int
    setup_state: str
    target_kind: Literal["promote_admin", "rebind_email"]
    target_member_id: str | None
    target_email_key: str | None
    reason_ref: str
    emergency_override: bool
    cooldown_ends_at: int
    idempotency_key: str
    request_hash: str
    now: int


@dataclass(frozen=True, slots=True, kw_only=True)
class _ExecuteBreakGlassPlan:
    break_glass_id: str
    operation_id: str
    operator_id: str
    workspace_id: str
    component_deployment_id: str | None
    operator_revision: int
    access_epoch: int
    setup_state: str
    target_kind: Literal["promote_admin", "rebind_email"]
    target_member_id: str | None
    target_email_key: str | None
    emergency_override: bool
    idempotency_key: str
    request_hash: str
    now: int


def _strip_issuer(issuer: str, value: str) -> str:
    prefix = issuer + ":"
    return value.removeprefix(prefix) if value.startswith(prefix) else value


def _canonical_hash(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(raw.encode("utf-8")).hexdigest()


def _format_transfer(row) -> dict[str, object]:
    return {
        "breakGlassId": row["break_glass_id"],
        "operatorId": row["operator_id"],
        "operationId": row["operation_id"],
        "targetKind": row["target_kind"],
        "targetMemberId": row["target_member_id"],
        "targetEmailKey": row["target_email_key"],
        "reasonRef": row["reason_ref"],
        "emergencyOverride": bool(row["emergency_override"]),
        "initiatedByAdminId": row["initiated_by_admin_id"],
        "cooldownEndsAt": int(row["cooldown_ends_at"]),
        "state": row["state"],
        "createdAt": int(row["created_at"]),
        "resolvedAt": int(row["resolved_at"]) if row["resolved_at"] is not None else None,
        "revision": int(row["revision"]),
    }


def _sweep_expired_routing(conn: Connection, now: int) -> None:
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


def _record_succeeded_operation(conn: Connection, entry: _OperationWrite) -> None:
    result = AdminResult(
        resource_id=entry.operator_id,
        revision=entry.result_revision,
        state=_op_state_from_setup(entry.setup_state),
    )
    conn.execute(
        text(
            "INSERT INTO main.operations ("
            "operation_id, operator_id, component_deployment_id, kind, idempotency_key, "
            "request_hash, request_json, actor_principal_id, system_actor, "
            "expected_revision, access_epoch, state, effect_reference, result_json, "
            "error_code, created_at, updated_at, revision"
            ") VALUES ("
            ":op_id, :operator_id, :cd_id, :kind, :key, "
            ":req_hash, :req_json, :principal_id, NULL, "
            ":expected_rev, :epoch, 'succeeded', :effect_ref, :res_json, "
            "NULL, :now, :now, 1)"
        ),
        {
            "op_id": entry.operation_id,
            "operator_id": entry.operator_id,
            "cd_id": entry.component_deployment_id,
            "kind": entry.kind,
            "key": entry.idempotency_key,
            "req_hash": entry.request_hash,
            "req_json": json.dumps(entry.request_payload, sort_keys=True, separators=(",", ":")),
            "principal_id": entry.actor_principal_id,
            "expected_rev": entry.expected_revision,
            "epoch": entry.access_epoch,
            "effect_ref": entry.effect_reference,
            "res_json": result.model_dump_json(),
            "now": entry.now,
        },
    )


def _lookup_existing_operation(conn: Connection, kind: str, idempotency_key: str, req_hash: str):
    row = (
        conn.execute(
            text(
                "SELECT operation_id, request_hash, effect_reference "
                "FROM main.operations WHERE kind=:kind AND idempotency_key=:key"
            ),
            {"kind": kind, "key": idempotency_key},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None
    if row["request_hash"] != req_hash:
        raise SemanticConflict("Idempotency key was already used for a different request.")
    return row


def _load_operator_with_deployment(conn: Connection, operator_id: str):
    row = (
        conn.execute(
            text(
                "SELECT o.*, "
                "(SELECT cd.component_deployment_id FROM main.component_deployments cd "
                " WHERE cd.operator_id=o.operator_id AND cd.component='operator' LIMIT 1) "
                "AS component_deployment_id "
                "FROM main.operators o WHERE o.operator_id=:id"
            ),
            {"id": operator_id},
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise AdminNotFoundError("operator_not_found", "Operator was not found.")
    return row


def _email_in_use(conn: Connection, email_key: str, *, operator_id: str) -> bool:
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


class AdminBreakGlassService:
    """Admin-side read-only team routing view and audited break-glass Primary custody."""

    def __init__(self, control: AdminControlService) -> None:
        self.control = control

    def read_operator_team(self, actor: AdminAuthority, operator_id: str) -> dict[str, object]:
        now = self.control.clock()
        with self.control.engine.connect() as conn:
            self.control.verify_actor(conn, actor, now=now, sensitive=False)
            op = (
                conn.execute(
                    text(
                        "SELECT o.*, "
                        "COALESCE(ws.effective_max_members, wp.max_members) AS max_members "
                        "FROM main.operators o "
                        "JOIN main.workspace_policies wp ON wp.policy_id=o.desired_policy_id "
                        "LEFT JOIN main.workspace_subscriptions ws "
                        "  ON ws.operator_id=o.operator_id "
                        "WHERE o.operator_id=:id"
                    ),
                    {"id": operator_id},
                )
                .mappings()
                .one_or_none()
            )
            if op is None:
                raise AdminNotFoundError("operator_not_found", "Operator was not found.")
            routing_rows = (
                conn.execute(
                    text(
                        "SELECT * FROM main.workspace_member_routing "
                        "WHERE operator_id=:id "
                        "ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'invited' THEN 1 "
                        "ELSE 2 END, CASE role WHEN 'primary' THEN 0 WHEN 'administrator' THEN 1 "
                        "WHEN 'editor' THEN 2 ELSE 3 END, routing_id ASC"
                    ),
                    {"id": operator_id},
                )
                .mappings()
                .all()
            )
            bg_rows = (
                conn.execute(
                    text(
                        "SELECT * FROM main.break_glass_primary_transfers "
                        "WHERE operator_id=:id ORDER BY created_at DESC, break_glass_id ASC LIMIT 20"
                    ),
                    {"id": operator_id},
                )
                .mappings()
                .all()
            )
        active_count = sum(1 for row in routing_rows if row["status"] == "active")
        pending_count = sum(
            1
            for row in routing_rows
            if row["status"] == "invited"
            and (row["expires_at"] is None or int(row["expires_at"]) > now)
            and (row["reservation_expires_at"] is None or int(row["reservation_expires_at"]) > now)
        )
        return {
            "operatorId": op["operator_id"],
            "workspaceId": op["workspace_id"],
            "primary": {
                "displayName": op["display_name"],
                "email": op["invited_email"],
                "emailKey": op["email_key"],
                "subjectPresent": op["subject"] is not None,
                "setupState": op["setup_state"],
                "accessEpoch": int(op["access_epoch"]),
            },
            "seats": {
                "activeCount": active_count,
                "pendingInviteCount": pending_count,
                "maxMembers": int(op["max_members"]),
            },
            "routingRoster": [
                {
                    "routingId": row["routing_id"],
                    "memberId": row["member_id"],
                    "inviteId": row["invite_id"],
                    "emailKey": row["email_key"],
                    "role": row["role"],
                    "status": row["status"],
                    "claimedAt": int(row["claimed_at"]) if row["claimed_at"] is not None else None,
                    "expiresAt": int(row["expires_at"]) if row["expires_at"] is not None else None,
                    "updatedAt": int(row["updated_at"]),
                    "sourceRevision": int(row["source_revision"]),
                }
                for row in routing_rows
            ],
            "breakGlassTransfers": [_format_transfer(row) for row in bg_rows],
        }

    def stage_break_glass(
        self, actor: AdminAuthority, operator_id: str, request: StageBreakGlassInput
    ) -> dict[str, object]:
        validated = self._validate_stage_request(request)
        req_hash = _canonical_hash(
            {
                "action": "stage_break_glass_primary_transfer",
                "operator_id": operator_id,
                "target_kind": validated["target_kind"],
                "target_member_id": validated["target_member_id"],
                "target_email_key": validated["target_email_key"],
                "reason_ref": validated["reason_ref"],
                "emergency_override": validated["emergency_override"],
            }
        )
        plan, replayed = self._prepare_stage_plan(actor, operator_id, validated, req_hash)
        if replayed is not None:
            return {**replayed, "replayed": True}
        assert plan is not None
        self._dispatch_stage_command(actor, plan)
        return self._commit_stage_plan(actor, plan)

    def _validate_stage_request(self, request: StageBreakGlassInput) -> dict[str, object]:
        idem = _IDEMPOTENCY_KEY.validate_python(request.idempotency_key)
        reason_ref = _REFERENCE.validate_python(request.reason_ref)
        if request.target_kind == "promote_admin":
            if not request.target_member_id or request.target_email is not None:
                raise AdminConflictError(
                    "invalid_break_glass_target",
                    "promote_admin requires targetMemberId and forbids targetEmail.",
                )
            return {
                "target_kind": "promote_admin",
                "target_member_id": _CANONICAL_ID.validate_python(request.target_member_id),
                "target_email_key": None,
                "reason_ref": reason_ref,
                "emergency_override": bool(request.emergency_override),
                "idempotency_key": idem,
            }
        if request.target_kind == "rebind_email":
            if not request.target_email or request.target_member_id is not None:
                raise AdminConflictError(
                    "invalid_break_glass_target",
                    "rebind_email requires targetEmail and forbids targetMemberId.",
                )
            clean_email = _EMAIL.validate_python(request.target_email.strip().lower())
            return {
                "target_kind": "rebind_email",
                "target_member_id": None,
                "target_email_key": _email_key(self.control.issuer, clean_email),
                "reason_ref": reason_ref,
                "emergency_override": bool(request.emergency_override),
                "idempotency_key": idem,
            }
        raise AdminConflictError("invalid_break_glass_target", "Unsupported break-glass target.")

    def _prepare_stage_plan(
        self, actor: AdminAuthority, operator_id: str, validated: dict[str, object], req_hash: str
    ) -> tuple[_StagedBreakGlassPlan | None, dict[str, object] | None]:
        now = self.control.clock()
        with immediate_transaction(self.control.engine) as conn:
            self.control.verify_actor(conn, actor, now=now, sensitive=True)
            existing = _lookup_existing_operation(
                conn,
                "stage_break_glass_primary_transfer",
                str(validated["idempotency_key"]),
                req_hash,
            )
            if existing is not None:
                bg = (
                    conn.execute(
                        text(
                            "SELECT * FROM main.break_glass_primary_transfers "
                            "WHERE operation_id=:op"
                        ),
                        {"op": existing["operation_id"]},
                    )
                    .mappings()
                    .one()
                )
                return None, _format_transfer(bg)
            op = _load_operator_with_deployment(conn, operator_id)
            if op["desired_access"] == "retired":
                raise AdminConflictError(
                    "operator_retired", "Cannot stage break-glass for a retired operator."
                )
            _sweep_expired_routing(conn, now)
            if (
                conn.execute(
                    text(
                        "SELECT 1 FROM main.break_glass_primary_transfers "
                        "WHERE operator_id=:op AND state IN ('cooldown_pending', 'pending_claim') "
                        "LIMIT 1"
                    ),
                    {"op": operator_id},
                ).first()
                is not None
            ):
                raise AdminConflictError(
                    "break_glass_already_open",
                    "A break-glass Primary transfer is already open for this workspace.",
                )
            self._validate_stage_routing_target(conn, operator_id, validated)
            cooldown = now if validated["emergency_override"] else now + BREAK_GLASS_COOLDOWN_MS
            return (
                _StagedBreakGlassPlan(
                    break_glass_id=str(uuid4()),
                    operation_id=str(uuid4()),
                    operator_id=operator_id,
                    workspace_id=str(op["workspace_id"]),
                    component_deployment_id=op["component_deployment_id"],
                    operator_revision=int(op["revision"]),
                    access_epoch=int(op["access_epoch"]),
                    setup_state=str(op["setup_state"]),
                    target_kind=validated["target_kind"],  # type: ignore[arg-type]
                    target_member_id=validated["target_member_id"],  # type: ignore[arg-type]
                    target_email_key=validated["target_email_key"],  # type: ignore[arg-type]
                    reason_ref=str(validated["reason_ref"]),
                    emergency_override=bool(validated["emergency_override"]),
                    cooldown_ends_at=cooldown,
                    idempotency_key=str(validated["idempotency_key"]),
                    request_hash=req_hash,
                    now=now,
                ),
                None,
            )

    @staticmethod
    def _validate_stage_routing_target(
        conn: Connection, operator_id: str, validated: dict[str, object]
    ) -> None:
        if validated["target_kind"] == "promote_admin":
            row = conn.execute(
                text(
                    "SELECT 1 FROM main.workspace_member_routing "
                    "WHERE operator_id=:op AND member_id=:mid "
                    "AND status='active' AND role='administrator' LIMIT 1"
                ),
                {"op": operator_id, "mid": validated["target_member_id"]},
            ).first()
            if row is None:
                raise AdminConflictError(
                    "invalid_break_glass_target",
                    "Target member must be an active Administrator of this workspace.",
                )
            return
        admin_count = conn.scalar(
            text(
                "SELECT count(*) FROM main.workspace_member_routing "
                "WHERE operator_id=:op AND status='active' AND role='administrator'"
            ),
            {"op": operator_id},
        )
        if admin_count > 0:
            raise AdminConflictError(
                "active_administrators_exist",
                "Use promote_admin when an active Administrator exists in the workspace.",
            )
        if _email_in_use(conn, str(validated["target_email_key"]), operator_id=operator_id):
            raise AdminConflictError(
                "member_email_unavailable",
                "Replacement Primary email is already assigned to another workspace.",
            )

    def _dispatch_stage_command(self, actor: AdminAuthority, plan: _StagedBreakGlassPlan) -> None:
        payload = StageBreakGlassPrimaryTransfer(
            break_glass_id=plan.break_glass_id,
            target_kind=plan.target_kind,
            target_member_id=plan.target_member_id,
            cooldown_ends_at=plan.cooldown_ends_at,
        )
        intent = CommandIntent[StageBreakGlassPrimaryTransfer](
            deployment_id=actor.deployment_id,
            scope=WorkspaceScope(operator_id=plan.operator_id, workspace_id=plan.workspace_id),
            kind="stage_break_glass_primary_transfer",
            expected_revision=plan.operator_revision,
            access_epoch=plan.access_epoch,
            payload=payload,
        )
        command = SourceCommand(
            operation_id=plan.operation_id,
            idempotency_key=f"bg-stage:{plan.break_glass_id}",
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        self._dispatch_source_command(command, rejected_code="break_glass_stage_rejected")

    def _commit_stage_plan(
        self, actor: AdminAuthority, plan: _StagedBreakGlassPlan
    ) -> dict[str, object]:
        with immediate_transaction(self.control.engine) as conn:
            _record_succeeded_operation(
                conn,
                _OperationWrite(
                    operation_id=plan.operation_id,
                    operator_id=plan.operator_id,
                    component_deployment_id=plan.component_deployment_id,
                    kind="stage_break_glass_primary_transfer",
                    idempotency_key=plan.idempotency_key,
                    request_hash=plan.request_hash,
                    request_payload={
                        "kind": "stage_break_glass_primary_transfer",
                        "scope": {
                            "kind": "workspace",
                            "operator_id": plan.operator_id,
                            "workspace_id": plan.workspace_id,
                        },
                        "break_glass_id": plan.break_glass_id,
                        "target_kind": plan.target_kind,
                        "target_member_id": plan.target_member_id,
                        "reason_ref": plan.reason_ref,
                        "emergency_override": plan.emergency_override,
                    },
                    actor_principal_id=actor.principal_id,
                    expected_revision=plan.operator_revision,
                    access_epoch=plan.access_epoch,
                    effect_reference=f"break-glass:{plan.break_glass_id}",
                    result_revision=plan.operator_revision,
                    setup_state=plan.setup_state,
                    now=plan.now,
                ),
            )
            conn.execute(
                text(
                    "INSERT INTO main.break_glass_primary_transfers ("
                    "break_glass_id, operator_id, operation_id, target_kind, target_member_id, "
                    "target_email_key, reason_ref, emergency_override, initiated_by_admin_id, "
                    "cooldown_ends_at, state, created_at, resolved_at, revision"
                    ") VALUES ("
                    ":bg, :op, :op_id, :kind, :mid, :ek, :reason, :override, :admin, "
                    ":cooldown, 'cooldown_pending', :now, NULL, 1)"
                ),
                {
                    "bg": plan.break_glass_id,
                    "op": plan.operator_id,
                    "op_id": plan.operation_id,
                    "kind": plan.target_kind,
                    "mid": plan.target_member_id,
                    "ek": plan.target_email_key,
                    "reason": plan.reason_ref,
                    "override": 1 if plan.emergency_override else 0,
                    "admin": actor.principal_id,
                    "cooldown": plan.cooldown_ends_at,
                    "now": plan.now,
                },
            )
            record_audit(
                conn,
                AuditEntry(
                    actor_ref=f"admin:{actor.principal_id}",
                    action="stage_break_glass_primary_transfer",
                    operator_id=plan.operator_id,
                    operation_id=plan.operation_id,
                    recorded_at=plan.now,
                    safe_facts={
                        "break_glass_id": plan.break_glass_id,
                        "target_kind": plan.target_kind,
                        "reason_ref": plan.reason_ref,
                        "emergency_override": plan.emergency_override,
                        "cooldown_ends_at": plan.cooldown_ends_at,
                    },
                ),
            )
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM main.break_glass_primary_transfers WHERE break_glass_id=:bg"
                    ),
                    {"bg": plan.break_glass_id},
                )
                .mappings()
                .one()
            )
        return {**_format_transfer(row), "replayed": False}

    def execute_break_glass(
        self,
        actor: AdminAuthority,
        operator_id: str,
        break_glass_id: str,
        request: ExecuteBreakGlassInput,
    ) -> dict[str, object]:
        idem = _IDEMPOTENCY_KEY.validate_python(request.idempotency_key)
        req_hash = _canonical_hash(
            {
                "action": "break_glass_primary_transfer",
                "operator_id": operator_id,
                "break_glass_id": break_glass_id,
            }
        )
        plan, replayed, auto_cancelled = self._prepare_execute_plan(
            actor, operator_id, break_glass_id, idem, req_hash
        )
        if auto_cancelled is not None:
            self._cancel_operator_notice_best_effort(actor, auto_cancelled)
            raise AdminConflictError(
                "break_glass_target_ineligible",
                "Target Administrator is no longer eligible; break-glass cancelled.",
            )
        if replayed is not None:
            return {**replayed, "replayed": True}
        assert plan is not None
        outcome = self._dispatch_execute_command(actor, plan)
        return self._commit_execute_plan(actor, plan, outcome)

    def _cancel_operator_notice_best_effort(
        self, actor: AdminAuthority, plan: _ExecuteBreakGlassPlan
    ) -> None:
        payload = CancelBreakGlassPrimaryTransfer(break_glass_id=plan.break_glass_id)
        intent = CommandIntent[CancelBreakGlassPrimaryTransfer](
            deployment_id=actor.deployment_id,
            scope=WorkspaceScope(operator_id=plan.operator_id, workspace_id=plan.workspace_id),
            kind="cancel_break_glass_primary_transfer",
            expected_revision=plan.operator_revision,
            access_epoch=plan.access_epoch,
            payload=payload,
        )
        command = SourceCommand(
            operation_id=str(uuid4()),
            idempotency_key=f"bg-cancel:{plan.break_glass_id}",
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        try:
            self._dispatch_source_command(command, rejected_code="break_glass_cancel_rejected")
        except AdminConflictError, AdminUnavailableError:
            pass

    def _prepare_execute_plan(
        self,
        actor: AdminAuthority,
        operator_id: str,
        break_glass_id: str,
        idem: str,
        req_hash: str,
    ) -> tuple[
        _ExecuteBreakGlassPlan | None,
        dict[str, object] | None,
        _ExecuteBreakGlassPlan | None,
    ]:
        now = self.control.clock()
        with immediate_transaction(self.control.engine) as conn:
            self.control.verify_actor(conn, actor, now=now, sensitive=True)
            existing = _lookup_existing_operation(
                conn, "break_glass_primary_transfer", idem, req_hash
            )
            if existing is not None:
                bg = (
                    conn.execute(
                        text(
                            "SELECT * FROM main.break_glass_primary_transfers "
                            "WHERE break_glass_id=:bg AND operator_id=:op"
                        ),
                        {"bg": break_glass_id, "op": operator_id},
                    )
                    .mappings()
                    .one()
                )
                return None, _format_transfer(bg) | {"token": None}, None
            bg = (
                conn.execute(
                    text(
                        "SELECT * FROM main.break_glass_primary_transfers "
                        "WHERE break_glass_id=:bg AND operator_id=:op"
                    ),
                    {"bg": break_glass_id, "op": operator_id},
                )
                .mappings()
                .one_or_none()
            )
            if bg is None:
                raise AdminNotFoundError(
                    "break_glass_not_found", "Break-glass transfer was not found."
                )
            if bg["state"] == "vetoed":
                raise AdminConflictError(
                    "break_glass_vetoed",
                    "This break-glass transfer was vetoed by the active Primary.",
                )
            if bg["state"] != "cooldown_pending":
                raise AdminConflictError(
                    "break_glass_not_pending",
                    "This break-glass transfer is no longer awaiting execution.",
                )
            if not bool(bg["emergency_override"]) and now < int(bg["cooldown_ends_at"]):
                raise AdminConflictError(
                    "break_glass_cooldown_active",
                    "The 7-day break-glass cooldown window has not elapsed yet.",
                )
            op = _load_operator_with_deployment(conn, operator_id)
            plan = _ExecuteBreakGlassPlan(
                break_glass_id=break_glass_id,
                operation_id=str(uuid4()),
                operator_id=operator_id,
                workspace_id=str(op["workspace_id"]),
                component_deployment_id=op["component_deployment_id"],
                operator_revision=int(op["revision"]),
                access_epoch=int(op["access_epoch"]),
                setup_state=str(op["setup_state"]),
                target_kind=bg["target_kind"],
                target_member_id=bg["target_member_id"],
                target_email_key=bg["target_email_key"],
                emergency_override=bool(bg["emergency_override"]),
                idempotency_key=idem,
                request_hash=req_hash,
                now=now,
            )
            if bg["target_kind"] == "promote_admin":
                still_admin = conn.execute(
                    text(
                        "SELECT 1 FROM main.workspace_member_routing "
                        "WHERE operator_id=:op AND member_id=:mid "
                        "AND status='active' AND role='administrator' LIMIT 1"
                    ),
                    {"op": operator_id, "mid": bg["target_member_id"]},
                ).first()
                if still_admin is None:
                    conn.execute(
                        text(
                            "UPDATE main.break_glass_primary_transfers "
                            "SET state='cancelled', resolved_at=:now, revision=revision+1 "
                            "WHERE break_glass_id=:bg"
                        ),
                        {"now": now, "bg": break_glass_id},
                    )
                    record_audit(
                        conn,
                        AuditEntry(
                            actor_ref=f"admin:{actor.principal_id}",
                            action="cancel_break_glass_primary_transfer",
                            operator_id=operator_id,
                            operation_id=None,
                            recorded_at=now,
                            safe_facts={
                                "break_glass_id": break_glass_id,
                                "reason": "target_no_longer_active_admin",
                            },
                        ),
                    )
                    return None, None, plan
            return plan, None, None

    def _dispatch_execute_command(self, actor: AdminAuthority, plan: _ExecuteBreakGlassPlan):
        payload = BreakGlassPrimaryTransfer(
            break_glass_id=plan.break_glass_id,
            target_kind=plan.target_kind,
            target_member_id=plan.target_member_id,
            target_email_key=plan.target_email_key,
            emergency_override=plan.emergency_override,
        )
        intent = CommandIntent[BreakGlassPrimaryTransfer](
            deployment_id=actor.deployment_id,
            scope=WorkspaceScope(operator_id=plan.operator_id, workspace_id=plan.workspace_id),
            kind="break_glass_primary_transfer",
            expected_revision=plan.operator_revision,
            access_epoch=plan.access_epoch,
            payload=payload,
        )
        command = SourceCommand(
            operation_id=plan.operation_id,
            idempotency_key=f"bg-exec:{plan.break_glass_id}",
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        return self._dispatch_source_command(
            command, rejected_code="break_glass_execution_rejected"
        )

    def _commit_execute_plan(
        self, actor: AdminAuthority, plan: _ExecuteBreakGlassPlan, outcome
    ) -> dict[str, object]:
        now = self.control.clock()
        source_rev = int(getattr(outcome, "revision", plan.operator_revision))
        new_epoch = int(outcome.result.access_epoch)
        invitation_info: dict[str, object] = {}
        with immediate_transaction(self.control.engine) as conn:
            if plan.target_kind == "promote_admin":
                result_rev = plan.operator_revision
                next_setup = plan.setup_state
                revoked_actor_subject = (
                    outcome.result.revocation.actor_subject
                    if outcome.result.revocation is not None
                    else None
                )
                self._apply_promote_admin_db(
                    conn,
                    plan,
                    source_rev,
                    now,
                    revoked_actor_subject=revoked_actor_subject,
                )
            else:
                result_rev = plan.operator_revision + 1
                next_setup = "ready_for_claim"
                invitation_info = self._apply_rebind_email_db(
                    conn, plan, new_epoch, result_rev, now
                )
            _record_succeeded_operation(
                conn,
                _OperationWrite(
                    operation_id=plan.operation_id,
                    operator_id=plan.operator_id,
                    component_deployment_id=plan.component_deployment_id,
                    kind="break_glass_primary_transfer",
                    idempotency_key=plan.idempotency_key,
                    request_hash=plan.request_hash,
                    request_payload={
                        "kind": "break_glass_primary_transfer",
                        "scope": {
                            "kind": "workspace",
                            "operator_id": plan.operator_id,
                            "workspace_id": plan.workspace_id,
                        },
                        "break_glass_id": plan.break_glass_id,
                        "target_kind": plan.target_kind,
                    },
                    actor_principal_id=actor.principal_id,
                    expected_revision=plan.operator_revision,
                    access_epoch=new_epoch,
                    effect_reference=f"break-glass:{plan.break_glass_id}",
                    result_revision=result_rev,
                    setup_state=next_setup,
                    now=now,
                ),
            )
            record_audit(
                conn,
                AuditEntry(
                    actor_ref=f"admin:{actor.principal_id}",
                    action="break_glass_primary_transfer",
                    operator_id=plan.operator_id,
                    operation_id=plan.operation_id,
                    recorded_at=now,
                    safe_facts={
                        "break_glass_id": plan.break_glass_id,
                        "target_kind": plan.target_kind,
                        "new_access_epoch": new_epoch,
                        "emergency_override": plan.emergency_override,
                    },
                ),
            )
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM main.break_glass_primary_transfers WHERE break_glass_id=:bg"
                    ),
                    {"bg": plan.break_glass_id},
                )
                .mappings()
                .one()
            )
        return {**_format_transfer(row), **invitation_info, "replayed": False}

    def _apply_promote_admin_db(
        self,
        conn: Connection,
        plan: _ExecuteBreakGlassPlan,
        source_rev: int,
        now: int,
        *,
        revoked_actor_subject: str | None = None,
    ) -> None:
        current_op = (
            conn.execute(
                text("SELECT issuer, subject FROM main.operators WHERE operator_id=:op"),
                {"op": plan.operator_id},
            )
            .mappings()
            .one()
        )
        target = (
            conn.execute(
                text(
                    "SELECT routing_id, email_key, subject FROM main.workspace_member_routing "
                    "WHERE operator_id=:op AND member_id=:mid AND status='active'"
                ),
                {"op": plan.operator_id, "mid": plan.target_member_id},
            )
            .mappings()
            .one()
        )
        old_primaries = (
            conn.execute(
                text(
                    "SELECT routing_id, issuer, subject FROM main.workspace_member_routing "
                    "WHERE operator_id=:op AND role='primary' AND status='active' "
                    "AND (member_id IS NULL OR member_id != :target_mid)"
                ),
                {"op": plan.operator_id, "target_mid": plan.target_member_id},
            )
            .mappings()
            .all()
        )
        subjects_to_revoke: set[tuple[str, str]] = set()
        for old in old_primaries:
            conn.execute(
                text(
                    "UPDATE main.workspace_member_routing "
                    "SET status='removed', updated_at=:now, "
                    "source_revision=max(source_revision, :rev) "
                    "WHERE routing_id=:rid"
                ),
                {"now": now, "rev": source_rev, "rid": old["routing_id"]},
            )
            if old["subject"]:
                subjects_to_revoke.add((str(old["issuer"]), str(old["subject"])))
        if current_op["subject"] and current_op["subject"] != target["subject"]:
            subjects_to_revoke.add((str(current_op["issuer"]), str(current_op["subject"])))
        if revoked_actor_subject and revoked_actor_subject != target["subject"]:
            subjects_to_revoke.add((str(current_op["issuer"]), revoked_actor_subject))
        for issuer, subject in subjects_to_revoke:
            conn.execute(
                text(
                    "UPDATE main.managed_identity_sessions "
                    "SET revoked_at=:now, revision=revision+1 "
                    "WHERE operator_id=:op AND issuer=:issuer AND subject=:sub "
                    "AND purpose='operator' AND revoked_at IS NULL"
                ),
                {"now": now, "op": plan.operator_id, "issuer": issuer, "sub": subject},
            )
        conn.execute(
            text(
                "UPDATE main.workspace_member_routing "
                "SET role='primary', updated_at=:now, source_revision=max(source_revision, :rev) "
                "WHERE routing_id=:rid"
            ),
            {"now": now, "rev": source_rev, "rid": target["routing_id"]},
        )
        conn.execute(
            text(
                "UPDATE main.operators "
                "SET email_key=:ek, invited_email=:email, subject=:sub, updated_at=:now "
                "WHERE operator_id=:op"
            ),
            {
                "ek": target["email_key"],
                "email": _strip_issuer(self.control.issuer, target["email_key"]),
                "sub": target["subject"],
                "now": now,
                "op": plan.operator_id,
            },
        )
        conn.execute(
            text(
                "UPDATE main.break_glass_primary_transfers "
                "SET state='completed', resolved_at=:now, revision=revision+1 "
                "WHERE break_glass_id=:bg"
            ),
            {"now": now, "bg": plan.break_glass_id},
        )

    def _apply_rebind_email_db(
        self,
        conn: Connection,
        plan: _ExecuteBreakGlassPlan,
        new_epoch: int,
        next_rev: int,
        now: int,
    ) -> dict[str, object]:
        assert plan.target_email_key is not None
        raw_email = _strip_issuer(self.control.issuer, plan.target_email_key)
        conn.execute(
            text(
                "UPDATE main.managed_identity_sessions "
                "SET revoked_at=:now, revision=revision+1 "
                "WHERE operator_id=:op AND purpose='operator' AND revoked_at IS NULL"
            ),
            {"now": now, "op": plan.operator_id},
        )
        conn.execute(
            text(
                "UPDATE main.operators "
                "SET access_epoch=:epoch, revision=:rev, email_key=:ek, "
                "invited_email=:email, subject=NULL, setup_state='ready_for_claim', "
                "updated_at=:now WHERE operator_id=:op"
            ),
            {
                "epoch": new_epoch,
                "rev": next_rev,
                "ek": plan.target_email_key,
                "email": raw_email,
                "now": now,
                "op": plan.operator_id,
            },
        )
        conn.execute(
            text(
                "UPDATE main.invitations SET state='revoked', revision=revision+1 "
                "WHERE operator_id=:op AND state IN ('pending_delivery', 'sent')"
            ),
            {"op": plan.operator_id},
        )
        invitation_id = str(uuid4())
        raw_token = token_urlsafe(32)
        expires_at = now + INVITATION_TTL_MS
        conn.execute(
            text(
                "INSERT INTO main.invitations ("
                "invitation_id, operator_id, token_hash, email_key, assignment_revision, "
                "access_epoch, state, expires_at, created_at, revision"
                ") VALUES ("
                ":iid, :op, :hash, :ek, :rev, :epoch, 'pending_delivery', :exp, :now, 1)"
            ),
            {
                "iid": invitation_id,
                "op": plan.operator_id,
                "hash": _token_hash(raw_token),
                "ek": plan.target_email_key,
                "rev": next_rev,
                "epoch": new_epoch,
                "exp": expires_at,
                "now": now,
            },
        )
        conn.execute(
            text(
                "UPDATE main.break_glass_primary_transfers "
                "SET state='pending_claim', revision=revision+1 "
                "WHERE break_glass_id=:bg"
            ),
            {"bg": plan.break_glass_id},
        )
        return {
            "accessEpoch": new_epoch,
            "invitationId": invitation_id,
            "token": raw_token,
            "expiresAt": expires_at,
        }

    def cancel_break_glass(
        self,
        actor: AdminAuthority,
        operator_id: str,
        break_glass_id: str,
        request: CancelBreakGlassInput,
    ) -> dict[str, object]:
        idem = _IDEMPOTENCY_KEY.validate_python(request.idempotency_key)
        reason_ref = (
            _REFERENCE.validate_python(request.reason_ref)
            if request.reason_ref is not None
            else None
        )
        req_hash = _canonical_hash(
            {
                "action": "cancel_break_glass_primary_transfer",
                "operator_id": operator_id,
                "break_glass_id": break_glass_id,
                "reason_ref": reason_ref,
            }
        )
        now = self.control.clock()
        with immediate_transaction(self.control.engine) as conn:
            self.control.verify_actor(conn, actor, now=now, sensitive=True)
            existing = _lookup_existing_operation(
                conn, "cancel_break_glass_primary_transfer", idem, req_hash
            )
            if existing is not None:
                bg = (
                    conn.execute(
                        text(
                            "SELECT * FROM main.break_glass_primary_transfers "
                            "WHERE break_glass_id=:bg AND operator_id=:op"
                        ),
                        {"bg": break_glass_id, "op": operator_id},
                    )
                    .mappings()
                    .one()
                )
                return {**_format_transfer(bg), "replayed": True}
            bg = (
                conn.execute(
                    text(
                        "SELECT * FROM main.break_glass_primary_transfers "
                        "WHERE break_glass_id=:bg AND operator_id=:op"
                    ),
                    {"bg": break_glass_id, "op": operator_id},
                )
                .mappings()
                .one_or_none()
            )
            if bg is None:
                raise AdminNotFoundError(
                    "break_glass_not_found", "Break-glass transfer was not found."
                )
            if bg["state"] not in {"cooldown_pending", "pending_claim"}:
                raise AdminConflictError(
                    "break_glass_not_cancellable",
                    "Only open break-glass transfers can be cancelled.",
                )
            op = _load_operator_with_deployment(conn, operator_id)
            state_before = str(bg["state"])
            op_id = str(uuid4())
            workspace_id = str(op["workspace_id"])
            cd_id = op["component_deployment_id"]
            op_rev = int(op["revision"])
            access_epoch = int(op["access_epoch"])
            setup_state = str(op["setup_state"])
        if state_before == "cooldown_pending":
            payload = CancelBreakGlassPrimaryTransfer(break_glass_id=break_glass_id)
            intent = CommandIntent[CancelBreakGlassPrimaryTransfer](
                deployment_id=actor.deployment_id,
                scope=WorkspaceScope(operator_id=operator_id, workspace_id=workspace_id),
                kind="cancel_break_glass_primary_transfer",
                expected_revision=op_rev,
                access_epoch=access_epoch,
                payload=payload,
            )
            command = SourceCommand(
                operation_id=op_id,
                idempotency_key=f"bg-cancel:{break_glass_id}",
                intent=intent,
                request_hash=semantic_hash(intent),
            )
            self._dispatch_source_command(command, rejected_code="break_glass_cancel_rejected")
        with immediate_transaction(self.control.engine) as conn:
            if state_before == "pending_claim":
                conn.execute(
                    text(
                        "UPDATE main.invitations SET state='revoked', revision=revision+1 "
                        "WHERE operator_id=:op AND state IN ('pending_delivery', 'sent')"
                    ),
                    {"op": operator_id},
                )
            conn.execute(
                text(
                    "UPDATE main.break_glass_primary_transfers "
                    "SET state='cancelled', resolved_at=:now, revision=revision+1 "
                    "WHERE break_glass_id=:bg"
                ),
                {"now": now, "bg": break_glass_id},
            )
            _record_succeeded_operation(
                conn,
                _OperationWrite(
                    operation_id=op_id,
                    operator_id=operator_id,
                    component_deployment_id=cd_id,
                    kind="cancel_break_glass_primary_transfer",
                    idempotency_key=idem,
                    request_hash=req_hash,
                    request_payload={
                        "kind": "cancel_break_glass_primary_transfer",
                        "scope": {
                            "kind": "workspace",
                            "operator_id": operator_id,
                            "workspace_id": workspace_id,
                        },
                        "break_glass_id": break_glass_id,
                        "reason_ref": reason_ref,
                    },
                    actor_principal_id=actor.principal_id,
                    expected_revision=op_rev,
                    access_epoch=access_epoch,
                    effect_reference=f"break-glass:{break_glass_id}",
                    result_revision=op_rev,
                    setup_state=setup_state,
                    now=now,
                ),
            )
            record_audit(
                conn,
                AuditEntry(
                    actor_ref=f"admin:{actor.principal_id}",
                    action="cancel_break_glass_primary_transfer",
                    operator_id=operator_id,
                    operation_id=op_id,
                    recorded_at=now,
                    safe_facts={"break_glass_id": break_glass_id, "reason_ref": reason_ref},
                ),
            )
            row = (
                conn.execute(
                    text(
                        "SELECT * FROM main.break_glass_primary_transfers WHERE break_glass_id=:bg"
                    ),
                    {"bg": break_glass_id},
                )
                .mappings()
                .one()
            )
        return {**_format_transfer(row), "replayed": False}

    def _dispatch_source_command(self, command: SourceCommand, *, rejected_code: str):
        executor = getattr(self.control, "source_command_executor", None)
        relay = getattr(self.control, "integrity_relay", None)
        try:
            if callable(executor):
                return executor(command)
            if relay is not None and hasattr(relay, "execute_control"):
                return relay.execute_control(command, None)
        except ProviderDenied as error:
            raise AdminConflictError(
                rejected_code, "Operator rejected the break-glass command."
            ) from error
        except (ProviderUnavailable, TimeoutError, OSError) as error:
            raise AdminUnavailableError(
                "break_glass_relay_unavailable",
                "Operator control relay is temporarily unavailable.",
            ) from error
        raise AdminUnavailableError(
            "break_glass_relay_unavailable",
            "Operator control relay is not configured.",
        )
