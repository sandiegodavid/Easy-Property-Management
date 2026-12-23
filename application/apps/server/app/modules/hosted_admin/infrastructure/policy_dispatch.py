"""Durable Admin-to-Hosted-Access policy dispatch and original-receipt reconciliation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Literal, Protocol
from uuid import uuid4

from pydantic import model_validator
from sqlalchemy import Connection, Engine, text

from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.application.source_contracts import (
    ApplyPolicy,
    SourceCommand,
    SourceResult,
    SubscriptionLifecycle,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_admin.application.pilot_contracts import AdminResult
from app.platform.hosted_contracts.authority import AdminAuthority, ServiceAuthority
from app.platform.hosted_contracts.operations import (
    CommandIntent,
    OperationOutcome,
    OperationReference,
    SemanticConflict,
)
from app.platform.hosted_contracts.semantic import SemanticRequest, semantic_hash
from app.platform.hosted_contracts.values import (
    CanonicalId,
    EpochMillis,
    IdempotencyKey,
    Reference,
    Revision,
    WorkspaceScope,
)
from app.platform.sqlite_engine import immediate_transaction

AuthorizationBasis = Literal[
    "pilot_grant",
    "trial_claim",
    "manual_paid",
    "complimentary",
    "promotion",
    "correction",
]
DispatchStatus = Literal["pending", "confirmed", "rejected", "checking"]


class PolicyDispatchError(RuntimeError):
    """Domain/validation error while recording or dispatching a policy change."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class PolicyMaintenanceDeferredError(PolicyDispatchError):
    """Raised when an active maintenance window defers policy dispatch."""

    def __init__(self) -> None:
        super().__init__(
            "maintenance_deferred",
            "Policy change deferred while workspace or deployment maintenance is active.",
        )


class TransportResponseLostError(RuntimeError):
    """Raised when a policy dispatch response is lost after delivery may have occurred."""


class PolicyDispatchRequest(SemanticRequest):
    """Durable Admin request to apply a target workspace policy to one operator."""

    operator_id: CanonicalId
    target_policy_id: CanonicalId
    lifecycle: SubscriptionLifecycle
    effective_at: EpochMillis
    expires_at: EpochMillis | None
    authorization_basis: AuthorizationBasis
    terms_ref: Reference | None = None
    operation_id: CanonicalId
    idempotency_key: IdempotencyKey
    expected_assignment_revision: Revision
    binding_id: CanonicalId
    resource_generation: Revision
    expected_source_revision: Revision

    @model_validator(mode="after")
    def valid_dates(self):
        if self.expires_at is not None and self.expires_at <= self.effective_at:
            raise ValueError("expires_at must be greater than effective_at.")
        return self


@dataclass(frozen=True)
class PolicyChangeRecord:
    operation_id: str
    idempotency_key: str
    operator_id: str
    workspace_id: str
    assignment_revision: int
    dispatch_status: DispatchStatus
    source_command: SourceCommand


@dataclass(frozen=True)
class PolicyDeliveryResult:
    operation_id: str
    dispatch_status: DispatchStatus
    deferred: bool = False
    receipt_ref: str | None = None
    effective_policy_revision: int | None = None
    error_code: str | None = None


class PolicyDispatchPort(Protocol):
    """Private control transport delivering apply_policy and looking up original receipts."""

    def apply_policy(
        self, actor: ServiceAuthority, command: SourceCommand
    ) -> OperationOutcome[SourceResult]: ...

    def original_receipt(
        self, actor: ServiceAuthority, reference: OperationReference
    ) -> OperationOutcome[SourceResult] | None: ...


class SourceLifecyclePolicyTransport:
    """In-process PolicyDispatchPort adapter over SourceLifecycle."""

    def __init__(self, lifecycle: SourceLifecycle) -> None:
        self._lifecycle = lifecycle

    def apply_policy(
        self, actor: ServiceAuthority, command: SourceCommand
    ) -> OperationOutcome[SourceResult]:
        return self._lifecycle.execute(actor, command)

    def original_receipt(
        self, actor: ServiceAuthority, reference: OperationReference
    ) -> OperationOutcome[SourceResult] | None:
        return self._lifecycle.original(actor, reference)


@dataclass(frozen=True)
class _LoadedDispatch:
    operation_id: str
    state: str
    operator_id: str
    workspace_id: str
    deployment_id: str
    source_command: SourceCommand
    dispatch_status: DispatchStatus
    effective_receipt_ref: str | None
    effective_policy_revision: int | None
    error_code: str | None


def _request_hash(req: PolicyDispatchRequest) -> str:
    canonical = req.model_copy(
        update={
            "operation_id": "00000000-0000-4000-8000-000000000000",
            "idempotency_key": "canonical",
        }
    )
    return semantic_hash(canonical)


def _has_active_maintenance(connection: Connection) -> bool:
    return (
        connection.execute(
            text(
                "SELECT 1 FROM main.operations "
                "WHERE kind = 'maintenance_release' AND state NOT IN ('succeeded', 'failed') "
                "LIMIT 1"
            )
        ).first()
        is not None
    )


def _lookup_existing_operation(
    connection: Connection, req: PolicyDispatchRequest, req_hash: str
) -> PolicyChangeRecord | None:
    rows = (
        connection.execute(
            text(
                "SELECT operation_id, operator_id, idempotency_key, request_hash, request_json "
                "FROM main.operations "
                "WHERE operation_id = :op_id "
                "OR (kind = 'apply_policy' AND idempotency_key = :key)"
            ),
            {"op_id": req.operation_id, "key": req.idempotency_key},
        )
        .mappings()
        .all()
    )
    if not rows:
        return None
    if len(rows) != 1:
        raise SemanticConflict()
    row = rows[0]
    if row["request_hash"] != req_hash or row["idempotency_key"] != req.idempotency_key:
        raise SemanticConflict()
    payload = json.loads(row["request_json"])
    cmd = SourceCommand.model_validate(payload["source_command"])
    sub = (
        connection.execute(
            text(
                "SELECT workspace_id, dispatch_status "
                "FROM main.workspace_subscriptions WHERE operator_id = :op"
            ),
            {"op": row["operator_id"]},
        )
        .mappings()
        .one()
    )
    return PolicyChangeRecord(
        operation_id=row["operation_id"],
        idempotency_key=row["idempotency_key"],
        operator_id=row["operator_id"],
        workspace_id=sub["workspace_id"],
        assignment_revision=cmd.intent.payload.policy_revision,
        dispatch_status=sub["dispatch_status"],
        source_command=cmd,
    )


def _build_source_command(
    *,
    deployment_id: str,
    operator_row: dict,
    policy_row: dict,
    req: PolicyDispatchRequest,
    next_assignment_revision: int,
) -> SourceCommand:
    scope = WorkspaceScope(
        operator_id=operator_row["operator_id"],
        workspace_id=operator_row["workspace_id"],
    )
    admission_hash = sha256(
        (
            f"{deployment_id}:{policy_row['policy_id']}:{policy_row['plan_code']}:"
            f"{policy_row['policy_version']}:{policy_row['max_units']}:"
            f"{req.binding_id}:{req.resource_generation}:{operator_row['access_epoch']}:"
            f"{next_assignment_revision}"
        ).encode()
    ).hexdigest()
    intent = CommandIntent[ApplyPolicy](
        deployment_id=deployment_id,
        scope=scope,
        kind="apply_policy",
        expected_revision=req.expected_source_revision,
        access_epoch=operator_row["access_epoch"],
        payload=ApplyPolicy(
            policy_id=policy_row["policy_id"],
            plan_code=policy_row["plan_code"],
            policy_version=policy_row["policy_version"],
            max_units=policy_row["max_units"],
            storage_mode=policy_row["storage_mode"],
            usable_bytes=policy_row["usable_bytes"],
            subscription_lifecycle=req.lifecycle,
            subscription_effective_at=req.effective_at,
            subscription_expires_at=req.expires_at,
            policy_revision=next_assignment_revision,
            admission_hash=admission_hash,
        ),
    )
    return SourceCommand(
        operation_id=req.operation_id,
        idempotency_key=req.idempotency_key,
        intent=intent,
        request_hash=semantic_hash(intent),
    )


def _append_event(connection: Connection, operation_id: str, code: str, summary: str, now: int):
    seq = (
        int(
            connection.execute(
                text(
                    "SELECT COALESCE(MAX(sequence), 0) FROM main.operation_events "
                    "WHERE operation_id = :op"
                ),
                {"op": operation_id},
            ).scalar_one()
        )
        + 1
    )
    connection.execute(
        text(
            "INSERT INTO main.operation_events "
            "(operation_id, sequence, event_code, safe_summary, recorded_at) "
            "VALUES (:op, :seq, :code, :summary, :now)"
        ),
        {"op": operation_id, "seq": seq, "code": code, "summary": summary, "now": now},
    )


@dataclass(frozen=True)
class _AuditEntry:
    actor_ref: str
    action: str
    operator_id: str
    operation_id: str
    now: int
    facts: dict


@dataclass(frozen=True)
class _DispatchIntent:
    actor: AdminAuthority
    request: PolicyDispatchRequest
    req_hash: str
    operator_row: dict
    next_rev: int
    source_cmd: SourceCommand
    now: int


def _append_audit(connection: Connection, entry: _AuditEntry) -> None:
    connection.execute(
        text(
            "INSERT INTO main.admin_audit "
            "(audit_id, actor_ref, action, operator_id, operation_id, recorded_at, safe_facts_json) "
            "VALUES (:id, :actor, :action, :op_id, :operation_id, :now, :facts)"
        ),
        {
            "id": str(uuid4()),
            "actor": entry.actor_ref,
            "action": entry.action,
            "op_id": entry.operator_id,
            "operation_id": entry.operation_id,
            "now": entry.now,
            "facts": json.dumps(entry.facts, sort_keys=True, separators=(",", ":")),
        },
    )


class AdminPolicyDispatcher:
    """Durable Admin policy change coordinator with crash-safe receipt reconciliation."""

    def __init__(self, engine: Engine, *, clock: Callable[[], int]) -> None:
        self.engine = engine
        self.clock = clock

    def request_policy_change(
        self,
        actor: AdminAuthority,
        request: PolicyDispatchRequest,
        *,
        allow_test_policies: bool = False,
    ) -> PolicyChangeRecord:
        """Persist a durable apply_policy operation and desired assignment atomically."""
        req_hash = _request_hash(request)
        with immediate_transaction(self.engine) as connection:
            # Resolve repeated operation IDs / keys BEFORE revision comparisons.
            existing = _lookup_existing_operation(connection, request, req_hash)
            if existing is not None:
                return existing

            if _has_active_maintenance(connection):
                raise PolicyMaintenanceDeferredError()

            dep_id = connection.execute(
                text("SELECT deployment_id FROM main.control_meta WHERE id = 1")
            ).scalar_one_or_none()
            if dep_id is None or dep_id != actor.deployment_id:
                raise PolicyDispatchError("deployment_mismatch", "Deployment binding mismatch.")

            operator_row, sub_row, policy_row = self._load_validated_targets(
                connection, request, allow_test_policies=allow_test_policies
            )
            next_rev = int(sub_row["desired_assignment_revision"]) + 1
            source_cmd = _build_source_command(
                deployment_id=dep_id,
                operator_row=operator_row,
                policy_row=policy_row,
                req=request,
                next_assignment_revision=next_rev,
            )
            now = self.clock()
            self._persist_dispatch_intent(
                connection,
                _DispatchIntent(
                    actor=actor,
                    request=request,
                    req_hash=req_hash,
                    operator_row=operator_row,
                    next_rev=next_rev,
                    source_cmd=source_cmd,
                    now=now,
                ),
            )
            return PolicyChangeRecord(
                operation_id=request.operation_id,
                idempotency_key=request.idempotency_key,
                operator_id=operator_row["operator_id"],
                workspace_id=operator_row["workspace_id"],
                assignment_revision=next_rev,
                dispatch_status="pending",
                source_command=source_cmd,
            )

    @staticmethod
    def _load_validated_targets(
        connection: Connection,
        request: PolicyDispatchRequest,
        *,
        allow_test_policies: bool,
    ) -> tuple[dict, dict, dict]:
        operator = (
            connection.execute(
                text(
                    "SELECT operator_id, workspace_id, setup_state, access_epoch "
                    "FROM main.operators WHERE operator_id = :op"
                ),
                {"op": request.operator_id},
            )
            .mappings()
            .one_or_none()
        )
        if operator is None or operator["setup_state"] == "retired":
            raise PolicyDispatchError("operator_unavailable", "Operator cannot accept policy.")
        sub = (
            connection.execute(
                text(
                    "SELECT desired_assignment_revision, dispatch_status "
                    "FROM main.workspace_subscriptions WHERE operator_id = :op"
                ),
                {"op": request.operator_id},
            )
            .mappings()
            .one_or_none()
        )
        if sub is None:
            raise PolicyDispatchError("subscription_missing", "Workspace subscription is missing.")
        if sub["desired_assignment_revision"] != request.expected_assignment_revision:
            raise PolicyDispatchError(
                "assignment_revision_conflict",
                "Subscription assignment revision changed; refresh before retrying.",
            )
        in_flight = connection.execute(
            text(
                "SELECT 1 FROM main.operations "
                "WHERE operator_id = :op AND kind = 'apply_policy' "
                "AND state NOT IN ('succeeded', 'failed') LIMIT 1"
            ),
            {"op": request.operator_id},
        ).first()
        if in_flight is not None:
            raise PolicyDispatchError(
                "policy_change_in_flight",
                "Another policy change is already pending for this workspace.",
            )
        policy = (
            connection.execute(
                text(
                    "SELECT policy_id, plan_code, policy_version, max_units, storage_mode, "
                    "usable_bytes, is_test_only "
                    "FROM main.workspace_policies WHERE policy_id = :pid"
                ),
                {"pid": request.target_policy_id},
            )
            .mappings()
            .one_or_none()
        )
        if policy is None or (policy["is_test_only"] != 0 and not allow_test_policies):
            raise PolicyDispatchError(
                "policy_not_found", "An enabled workspace policy is required."
            )
        return dict(operator), dict(sub), dict(policy)

    @staticmethod
    def _persist_dispatch_intent(connection: Connection, intent: _DispatchIntent) -> None:
        actor, request, req_hash = intent.actor, intent.request, intent.req_hash
        operator_row, next_rev, source_cmd, now = (
            intent.operator_row,
            intent.next_rev,
            intent.source_cmd,
            intent.now,
        )
        request_json = json.dumps(
            {
                "kind": "apply_policy",
                "scope": {
                    "kind": "workspace",
                    "operator_id": operator_row["operator_id"],
                    "workspace_id": operator_row["workspace_id"],
                },
                "binding_id": request.binding_id,
                "resource_generation": request.resource_generation,
                "source_command": source_cmd.model_dump(mode="json"),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        connection.execute(
            text(
                "INSERT INTO main.operations ("
                "operation_id, operator_id, component_deployment_id, kind, idempotency_key, "
                "request_hash, request_json, actor_principal_id, system_actor, "
                "expected_revision, access_epoch, state, effect_reference, result_json, "
                "error_code, created_at, updated_at, revision"
                ") VALUES ("
                ":op_id, :operator_id, NULL, 'apply_policy', :key, "
                ":hash, :req_json, :principal_id, NULL, "
                ":expected_rev, :epoch, 'pending', NULL, NULL, "
                "NULL, :now, :now, 1"
                ")"
            ),
            {
                "op_id": request.operation_id,
                "operator_id": operator_row["operator_id"],
                "key": request.idempotency_key,
                "hash": req_hash,
                "req_json": request_json,
                "principal_id": actor.principal_id,
                "expected_rev": request.expected_source_revision,
                "epoch": operator_row["access_epoch"],
                "now": now,
            },
        )
        connection.execute(
            text(
                "UPDATE main.operators SET desired_policy_id = :pid, updated_at = :now "
                "WHERE operator_id = :op"
            ),
            {"pid": request.target_policy_id, "now": now, "op": operator_row["operator_id"]},
        )
        connection.execute(
            text(
                "UPDATE main.workspace_subscriptions SET "
                "desired_policy_id = :pid, desired_lifecycle = :lifecycle, "
                "desired_effective_at = :eff, desired_expires_at = :exp, "
                "desired_assignment_revision = :next_rev, authorization_basis = :basis, "
                "terms_ref = :terms_ref, dispatch_status = 'pending', "
                "last_operation_id = :op_id, last_idempotency_key = :key, "
                "last_binding_id = :binding_id, last_resource_generation = :res_gen, "
                "last_access_epoch = :epoch, last_expected_revision = :exp_src_rev, "
                "updated_at = :now, revision = revision + 1 "
                "WHERE operator_id = :operator_id"
            ),
            {
                "pid": request.target_policy_id,
                "lifecycle": request.lifecycle,
                "eff": request.effective_at,
                "exp": request.expires_at,
                "next_rev": next_rev,
                "basis": request.authorization_basis,
                "terms_ref": request.terms_ref,
                "op_id": request.operation_id,
                "key": request.idempotency_key,
                "binding_id": request.binding_id,
                "res_gen": request.resource_generation,
                "epoch": operator_row["access_epoch"],
                "exp_src_rev": request.expected_source_revision,
                "now": now,
                "operator_id": operator_row["operator_id"],
            },
        )
        _append_event(
            connection,
            request.operation_id,
            "policy_change_requested",
            f"Queued policy revision {next_rev}.",
            now,
        )
        _append_audit(
            connection,
            _AuditEntry(
                actor_ref=f"admin:{actor.principal_id}",
                action="policy_change_requested",
                operator_id=operator_row["operator_id"],
                operation_id=request.operation_id,
                now=now,
                facts={"policy_id": request.target_policy_id, "assignment_revision": next_rev},
            ),
        )

    def _load_dispatch(self, operation_id: str) -> _LoadedDispatch:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT op.operation_id, op.state, op.operator_id, op.request_json, "
                        "op.error_code, cm.deployment_id, ws.workspace_id, ws.dispatch_status, "
                        "ws.effective_receipt_ref, ws.effective_policy_revision "
                        "FROM main.operations op "
                        "JOIN main.control_meta cm ON cm.id = 1 "
                        "JOIN main.workspace_subscriptions ws ON ws.operator_id = op.operator_id "
                        "WHERE op.operation_id = :op_id AND op.kind = 'apply_policy'"
                    ),
                    {"op_id": operation_id},
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise PolicyDispatchError("operation_not_found", "Policy operation was not found.")
        payload = json.loads(row["request_json"])
        return _LoadedDispatch(
            operation_id=row["operation_id"],
            state=row["state"],
            operator_id=row["operator_id"],
            workspace_id=row["workspace_id"],
            deployment_id=row["deployment_id"],
            source_command=SourceCommand.model_validate(payload["source_command"]),
            dispatch_status=row["dispatch_status"],
            effective_receipt_ref=row["effective_receipt_ref"],
            effective_policy_revision=row["effective_policy_revision"],
            error_code=row["error_code"],
        )

    @staticmethod
    def _service_actor(loaded: _LoadedDispatch) -> ServiceAuthority:
        return ServiceAuthority(
            deployment_id=loaded.deployment_id,
            scope=WorkspaceScope(
                operator_id=loaded.operator_id,
                workspace_id=loaded.workspace_id,
            ),
            service="admin",
            authenticated_channel_ref="admin:policy-dispatch",
        )

    def deliver_policy_change(
        self, operation_id: str, transport: PolicyDispatchPort
    ) -> PolicyDeliveryResult:
        """Deliver a queued apply_policy command outside any Admin SQLite transaction."""
        loaded = self._load_dispatch(operation_id)
        if loaded.state in {"succeeded", "failed"}:
            return PolicyDeliveryResult(
                operation_id=loaded.operation_id,
                dispatch_status=loaded.dispatch_status,
                receipt_ref=loaded.effective_receipt_ref,
                effective_policy_revision=loaded.effective_policy_revision,
                error_code=loaded.error_code,
            )
        with immediate_transaction(self.engine) as connection:
            if _has_active_maintenance(connection):
                return PolicyDeliveryResult(
                    operation_id=loaded.operation_id,
                    dispatch_status="pending",
                    deferred=True,
                )
            now = self.clock()
            connection.execute(
                text(
                    "UPDATE main.operations SET state = 'running', updated_at = :now, "
                    "revision = revision + 1 WHERE operation_id = :op_id"
                ),
                {"now": now, "op_id": loaded.operation_id},
            )
            connection.execute(
                text(
                    "UPDATE main.workspace_subscriptions SET dispatch_status = 'checking', "
                    "updated_at = :now, revision = revision + 1 WHERE operator_id = :op"
                ),
                {"now": now, "op": loaded.operator_id},
            )

        actor = self._service_actor(loaded)
        try:
            outcome = transport.apply_policy(actor, loaded.source_command)
        except ProviderDenied, SemanticConflict:
            return self._commit_rejected(loaded, error_code="policy_apply_rejected")
        except TransportResponseLostError, ProviderUnavailable, TimeoutError, OSError:
            return self._commit_unknown(loaded)
        return self._commit_confirmed(loaded, outcome)

    def reconcile_policy_change(
        self, operation_id: str, transport: PolicyDispatchPort
    ) -> PolicyDeliveryResult:
        """Look up the original source receipt after response loss and reconcile Admin state."""
        loaded = self._load_dispatch(operation_id)
        if loaded.state == "succeeded":
            return PolicyDeliveryResult(
                operation_id=loaded.operation_id,
                dispatch_status=loaded.dispatch_status,
                receipt_ref=loaded.effective_receipt_ref,
                effective_policy_revision=loaded.effective_policy_revision,
            )
        actor = self._service_actor(loaded)
        receipt = transport.original_receipt(actor, loaded.source_command.reference())
        if receipt is not None:
            return self._commit_confirmed(loaded, receipt)
        with immediate_transaction(self.engine) as connection:
            now = self.clock()
            connection.execute(
                text(
                    "UPDATE main.operations SET state = 'pending', updated_at = :now, "
                    "revision = revision + 1 WHERE operation_id = :op_id "
                    "AND state NOT IN ('succeeded', 'failed')"
                ),
                {"now": now, "op_id": loaded.operation_id},
            )
            connection.execute(
                text(
                    "UPDATE main.workspace_subscriptions SET dispatch_status = 'pending', "
                    "updated_at = :now, revision = revision + 1 "
                    "WHERE operator_id = :op AND last_operation_id = :op_id"
                ),
                {"now": now, "op": loaded.operator_id, "op_id": loaded.operation_id},
            )
            _append_event(
                connection,
                loaded.operation_id,
                "policy_receipt_absent",
                "Original source receipt not found; safe to retry delivery.",
                now,
            )
        return PolicyDeliveryResult(operation_id=loaded.operation_id, dispatch_status="pending")

    def _commit_confirmed(
        self, loaded: _LoadedDispatch, outcome: OperationOutcome[SourceResult]
    ) -> PolicyDeliveryResult:
        applied = outcome.result.applied_policy if outcome.result is not None else None
        if outcome.result is None or applied is None:
            return self._commit_unknown(loaded)
        now = self.clock()
        with immediate_transaction(self.engine) as connection:
            sub = (
                connection.execute(
                    text(
                        "SELECT desired_policy_id, desired_lifecycle, desired_effective_at, "
                        "desired_expires_at, desired_assignment_revision, "
                        "effective_policy_revision, effective_receipt_ref, dispatch_status "
                        "FROM main.workspace_subscriptions WHERE operator_id = :op"
                    ),
                    {"op": loaded.operator_id},
                )
                .mappings()
                .one()
            )
            admin_result = AdminResult(
                resource_id=loaded.operator_id,
                revision=applied.policy_revision,
                state="active",
            )
            connection.execute(
                text(
                    "UPDATE main.operations SET state = 'succeeded', "
                    "effect_reference = :receipt, result_json = :result_json, "
                    "error_code = NULL, updated_at = :now, revision = revision + 1 "
                    "WHERE operation_id = :op_id AND state NOT IN ('succeeded', 'failed')"
                ),
                {
                    "receipt": outcome.result.receipt_ref,
                    "result_json": admin_result.model_dump_json(),
                    "now": now,
                    "op_id": loaded.operation_id,
                },
            )
            current_eff_rev = sub["effective_policy_revision"]
            if current_eff_rev is not None and applied.policy_revision < current_eff_rev:
                # Never replace a newer confirmed revision with an older receipt.
                return PolicyDeliveryResult(
                    operation_id=loaded.operation_id,
                    dispatch_status=sub["dispatch_status"],
                    receipt_ref=sub["effective_receipt_ref"],
                    effective_policy_revision=current_eff_rev,
                )
            matches_desired = (
                applied.policy_id == sub["desired_policy_id"]
                and applied.policy_revision == sub["desired_assignment_revision"]
                and applied.subscription_lifecycle == sub["desired_lifecycle"]
                and applied.subscription_effective_at == sub["desired_effective_at"]
                and applied.subscription_expires_at == sub["desired_expires_at"]
            )
            next_status: DispatchStatus = "confirmed" if matches_desired else "pending"
            connection.execute(
                text(
                    "UPDATE main.workspace_subscriptions SET "
                    "dispatch_status = :status, effective_policy_id = :pid, "
                    "effective_plan_code = :plan, effective_policy_version = :ver, "
                    "effective_max_units = :max_u, effective_storage_mode = :mode, "
                    "effective_lifecycle = :lifecycle, effective_starts_at = :starts, "
                    "effective_expires_at = :expires, effective_policy_revision = :rev, "
                    "effective_receipt_ref = :receipt, effective_confirmed_at = :now, "
                    "updated_at = :now, revision = revision + 1 "
                    "WHERE operator_id = :op"
                ),
                {
                    "status": next_status,
                    "pid": applied.policy_id,
                    "plan": applied.plan_code,
                    "ver": applied.policy_version,
                    "max_u": applied.max_units,
                    "mode": applied.storage_mode,
                    "lifecycle": applied.subscription_lifecycle,
                    "starts": applied.subscription_effective_at,
                    "expires": applied.subscription_expires_at,
                    "rev": applied.policy_revision,
                    "receipt": outcome.result.receipt_ref,
                    "now": now,
                    "op": loaded.operator_id,
                },
            )
            _append_event(
                connection,
                loaded.operation_id,
                "policy_change_confirmed",
                f"Confirmed policy revision {applied.policy_revision}.",
                now,
            )
            _append_audit(
                connection,
                _AuditEntry(
                    actor_ref="admin:policy-dispatch",
                    action="policy_change_confirmed",
                    operator_id=loaded.operator_id,
                    operation_id=loaded.operation_id,
                    now=now,
                    facts={
                        "policy_id": applied.policy_id,
                        "policy_revision": applied.policy_revision,
                        "receipt_ref": outcome.result.receipt_ref,
                    },
                ),
            )
        return PolicyDeliveryResult(
            operation_id=loaded.operation_id,
            dispatch_status=next_status,
            receipt_ref=outcome.result.receipt_ref,
            effective_policy_revision=applied.policy_revision,
        )

    def _commit_rejected(self, loaded: _LoadedDispatch, *, error_code: str) -> PolicyDeliveryResult:
        now = self.clock()
        with immediate_transaction(self.engine) as connection:
            connection.execute(
                text(
                    "UPDATE main.operations SET state = 'failed', error_code = :err, "
                    "updated_at = :now, revision = revision + 1 "
                    "WHERE operation_id = :op_id AND state NOT IN ('succeeded', 'failed')"
                ),
                {"err": error_code, "now": now, "op_id": loaded.operation_id},
            )
            connection.execute(
                text(
                    "UPDATE main.workspace_subscriptions SET dispatch_status = 'rejected', "
                    "updated_at = :now, revision = revision + 1 "
                    "WHERE operator_id = :op AND last_operation_id = :op_id"
                ),
                {"now": now, "op": loaded.operator_id, "op_id": loaded.operation_id},
            )
            _append_event(
                connection,
                loaded.operation_id,
                "policy_change_rejected",
                "Source rejected policy application.",
                now,
            )
        return PolicyDeliveryResult(
            operation_id=loaded.operation_id,
            dispatch_status="rejected",
            error_code=error_code,
        )

    def _commit_unknown(self, loaded: _LoadedDispatch) -> PolicyDeliveryResult:
        now = self.clock()
        with immediate_transaction(self.engine) as connection:
            connection.execute(
                text(
                    "UPDATE main.operations SET state = 'unknown', updated_at = :now, "
                    "revision = revision + 1 "
                    "WHERE operation_id = :op_id AND state NOT IN ('succeeded', 'failed')"
                ),
                {"now": now, "op_id": loaded.operation_id},
            )
            connection.execute(
                text(
                    "UPDATE main.workspace_subscriptions SET dispatch_status = 'checking', "
                    "updated_at = :now, revision = revision + 1 "
                    "WHERE operator_id = :op AND last_operation_id = :op_id"
                ),
                {"now": now, "op": loaded.operator_id, "op_id": loaded.operation_id},
            )
            _append_event(
                connection,
                loaded.operation_id,
                "policy_change_uncertain",
                "Response lost; lookup original receipt before retrying.",
                now,
            )
        return PolicyDeliveryResult(
            operation_id=loaded.operation_id,
            dispatch_status="checking",
        )
