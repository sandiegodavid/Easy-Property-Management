"""Fenced source access commands and immutable, scoped original outcomes."""

from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from typing import TypedDict, Unpack
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.application.source_contracts import (
    PolicyMaintenanceDeferred,
    AppliedPolicySnapshot,
    SourceResult,
    SourceRevocation,
    require_invocation,
)
from app.modules.hosted_access.infrastructure.source_sessions import (
    check_csrf,
    session_hash,
    session_row,
)
from app.platform.hosted_contracts.operations import (
    OperationOutcome,
    OperationState,
    SemanticConflict,
)
from app.platform.hosted_contracts.values import CanonicalId
from app.platform.keyword_inputs import validate_keywords
from app.platform.workspace_guard import WorkspaceGuard, WorkspaceGuardUnavailableError

RECEIPT_KINDS = {
    "initialize_disabled": "initialize_binding",
    "apply_policy": "apply_policy",
    "claim": "claim",
    "enable": "enable",
    "disable": "disable",
    "rebind": "rebind",
    "revoke": "revoke_sessions",
    "maintenance_fence": "maintenance_fence",
    "drain": "drain",
    "verify_restore_binding": "restore_binding",
}
UNMETERED_STORAGE_MODE = "unmetered_fair_use"
UNMETERED_USABLE_BYTES = None


class LifecycleOptions(TypedDict, total=False):
    proof_owner: object
    workspace_guard: WorkspaceGuard | None
    active_unit_count: Callable[[], int] | None


class LifecycleAuthorization(TypedDict, total=False):
    cookie: str | None
    csrf: str | None
    other_device: bool
    email_key: str | None


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _LogoutProof:
    cookie: str | None
    csrf: str | None
    previous: object


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _LifecycleCommit:
    ref: object
    meta: Mapping
    mutation: dict
    now: int


@dataclass(frozen=True)
class LifecycleProof:
    binding: IdentityBinding
    request_hash: str
    expires_at: int
    email_key: str
    assignment_revision: int | None = None


def source_meta(connection):
    row = (
        connection.execute(text("SELECT * FROM main.access_meta WHERE id=1"))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise ProviderDenied()
    return row


class SourceLifecycle:
    def __init__(self, engine, *, mutation, binding, clock, **options: Unpack[LifecycleOptions]):
        validate_keywords(LifecycleOptions, options)
        self.engine, self.mutation = engine, mutation
        self.binding, self.clock = binding, clock
        self.proof_owner = options.get("proof_owner")
        self.workspace_guard = options.get("workspace_guard")
        self.active_unit_count = options.get("active_unit_count")

    @staticmethod
    def _scope(meta, actor, ref):
        if (
            actor.service not in {"admin", "source", "operator_recovery"}
            or actor.deployment_id != ref.deployment_id
            or actor.scope != ref.scope
            or ref.scope.kind != "workspace"
            or (meta["deployment_id"], meta["operator_id"], meta["workspace_id"])
            != (ref.deployment_id, ref.scope.operator_id, ref.scope.workspace_id)
            or ref.kind not in RECEIPT_KINDS
            or (actor.service == "operator_recovery" and ref.kind != "verify_restore_binding")
            or (
                actor.service == "source"
                and ref.kind not in {"revoke", "maintenance_fence", "drain"}
            )
            or (actor.service == "admin" and ref.kind == "verify_restore_binding")
        ):
            raise ProviderDenied()

    @staticmethod
    def _retained(connection, reference):
        kind = RECEIPT_KINDS[reference.kind]
        rows = (
            connection.execute(
                text("""
            SELECT * FROM main.access_receipts
            WHERE operation_id=:id OR (kind=:kind AND idempotency_key=:key)
        """),
                {"id": reference.operation_id, "kind": kind, "key": reference.idempotency_key},
            )
            .mappings()
            .all()
        )
        if not rows:
            return None
        if len(rows) != 1:
            raise SemanticConflict()
        row = rows[0]
        if (row["kind"], row["idempotency_key"], row["request_hash"]) != (
            kind,
            reference.idempotency_key,
            reference.request_hash,
        ):
            raise SemanticConflict()
        return OperationOutcome[SourceResult](
            operation=reference.model_copy(update={"operation_id": row["operation_id"]}),
            state=OperationState.SUCCEEDED,
            revision=row["source_revision"],
            observed_at=row["recorded_at"],
            result=SourceResult.model_validate_json(row["result_json"]),
        )

    def original(self, actor, reference):
        # Serialize an absent claim result with any in-flight binding transaction.
        context = self.mutation() if reference.kind == "claim" else self.engine.connect()
        with context as connection:
            if reference.kind == "initialize_disabled":
                if (
                    actor.service != "admin"
                    or actor.deployment_id != reference.deployment_id
                    or actor.scope != reference.scope
                    or reference.scope.kind != "workspace"
                ):
                    raise ProviderDenied()
                meta = (
                    connection.execute(text("SELECT * FROM main.access_meta WHERE id=1"))
                    .mappings()
                    .one_or_none()
                )
                if meta is None:
                    return None
                self._scope(meta, actor, reference)
                return self._retained(connection, reference)
            self._scope(source_meta(connection), actor, reference)
            return self._retained(connection, reference)

    def execute(self, actor, command, **options: Unpack[LifecycleAuthorization]):
        validate_keywords(LifecycleAuthorization, options)
        require_invocation(actor, command)
        ref = command.reference()
        intent = command.intent
        previous = (
            self.original(actor, ref)
            if (
                actor.service in {"admin", "operator_recovery"}
                or intent.kind in {"maintenance_fence", "drain"}
            )
            else None
        )
        if previous is not None:
            return previous
        binding = self.binding()
        if intent.kind == "initialize_disabled":
            return self._initialize_disabled(
                actor, command, binding, email_key=options.get("email_key")
            )
        proof = self._lifecycle_proof(binding, command, intent)
        if intent.kind == "apply_policy" and self.workspace_guard is None:
            raise WorkspaceGuardUnavailableError(
                "Policy changes require a shared crash-released workspace guard."
            )
        guard_cm = (
            self.workspace_guard.acquire()
            if intent.kind == "apply_policy" and self.workspace_guard is not None
            else nullcontext()
        )
        with guard_cm, self.mutation() as connection:
            meta = source_meta(connection)
            self._scope(meta, actor, ref)
            previous = self._retained(connection, ref)
            actor_member_id = None
            if actor.service == "source" and intent.kind == "revoke":
                actor_member_id = self._logout_actor(
                    connection,
                    meta,
                    command,
                    _LogoutProof(
                        cookie=options.get("cookie"), csrf=options.get("csrf"), previous=previous
                    ),
                    other_device=options.get("other_device", False),
                )
            if previous is not None:
                return previous
            self._require_current_binding(binding, intent, meta)
            now = self.clock()
            if proof is not None and (
                proof.binding != binding
                or proof.request_hash != ref.request_hash
                or proof.expires_at <= now
                or not 1 <= len(proof.email_key) <= 254
                or not proof.email_key.startswith(binding.issuer + ":")
                or (intent.kind != "rebind" and proof.email_key != meta["email_key"])
            ):
                raise ProviderDenied()
            if intent.kind == "revoke":
                _require_revoke_binding(binding, intent, meta)
                mutation, revocation = self._revoke(
                    connection,
                    meta,
                    intent.payload,
                    now,
                    actor_member_id=actor_member_id,
                )
            elif intent.kind == "drain":
                mutation, revocation = self._drain(connection, meta, intent, binding, now)
            elif intent.kind == "verify_restore_binding":
                mutation, revocation = self._verify_restore_binding(
                    connection, meta, intent, binding, now
                )
            else:
                mutation, revocation = self._changes(meta, intent, binding, now), None
                _apply_proof(mutation, proof, intent.kind)
            return self._commit(
                connection,
                _LifecycleCommit(ref=ref, meta=meta, mutation=mutation, now=now),
                revocation=revocation,
            )

    def _initialize_disabled(self, actor, command, binding, *, email_key):
        ref = command.reference()
        intent = command.intent
        payload = intent.payload
        resolved_email = email_key
        proof: LifecycleProof | None = None
        if resolved_email is None and self.proof_owner is not None:
            proof = self.proof_owner.verify(command, binding)
            if not isinstance(proof, LifecycleProof) or proof.request_hash != ref.request_hash:
                raise ProviderDenied()
            resolved_email = proof.email_key
        with self.mutation() as connection:
            previous = self._retained(connection, ref)
            if previous is not None:
                return previous
            existing = connection.execute(
                text("SELECT id FROM main.access_meta WHERE id=1")
            ).first()
            now = self.clock()
            if (
                existing is not None
                or self.binding() != binding
                or (proof is not None and (proof.binding != binding or proof.expires_at <= now))
                or intent.expected_revision != 1
                or intent.access_epoch != binding.access_epoch
                or binding.deployment_id != intent.deployment_id
                or binding.scope != intent.scope
                or binding.binding_id != payload.binding_id
                or payload.policy.storage_mode != UNMETERED_STORAGE_MODE
                or payload.policy.usable_bytes is not None
                or not isinstance(resolved_email, str)
                or not 1 <= len(resolved_email) <= 254
                or not resolved_email.startswith(binding.issuer + ":")
            ):
                raise ProviderDenied()
            connection.execute(
                text("""
                INSERT INTO main.access_meta (
                    id, deployment_id, operator_id, workspace_id, binding_id,
                    resource_generation, issuer, subject, email_key, effective_access,
                    access_epoch, session_generation, not_before, effective_policy_id,
                    plan_code, policy_version, max_units, max_members, storage_mode, usable_bytes,
                    subscription_lifecycle, subscription_effective_at, subscription_expires_at,
                    policy_revision, maintenance_operation_id, restore_generation, revision
                ) VALUES (
                    1, :deployment_id, :operator_id, :workspace_id, :binding_id,
                    :resource_generation, :issuer, NULL, :email_key, 'disabled',
                    :access_epoch, 1, :now, :policy_id,
                    :plan_code, :policy_version, :max_units, :max_members, :storage_mode, :usable_bytes,
                    :subscription_lifecycle, :subscription_effective_at, :subscription_expires_at,
                    :policy_revision, NULL, 1, 1
                )
            """),
                {
                    "deployment_id": intent.deployment_id,
                    "operator_id": intent.scope.operator_id,
                    "workspace_id": intent.scope.workspace_id,
                    "binding_id": binding.binding_id,
                    "resource_generation": binding.resource_generation,
                    "issuer": binding.issuer,
                    "email_key": resolved_email,
                    "access_epoch": intent.access_epoch,
                    "now": now,
                    "policy_id": payload.policy.policy_id,
                    "plan_code": payload.policy.plan_code,
                    "policy_version": payload.policy.policy_version,
                    "max_units": payload.policy.max_units,
                    "max_members": payload.policy.max_members,
                    "storage_mode": payload.policy.storage_mode,
                    "usable_bytes": payload.policy.usable_bytes,
                    "subscription_lifecycle": payload.policy.subscription_lifecycle,
                    "subscription_effective_at": payload.policy.subscription_effective_at,
                    "subscription_expires_at": payload.policy.subscription_expires_at,
                    "policy_revision": payload.policy.policy_revision,
                },
            )
            connection.execute(
                text("""
                INSERT INTO main.usage_state (
                    id, business_revision, committed_db_bytes, retained_file_bytes,
                    observed_at, measurement_version, revision
                ) VALUES (1, 'initial', 0, 0, :now, 'logical-v1', 1)
            """),
                {"now": now},
            )
            result = SourceResult(
                access_epoch=intent.access_epoch,
                effective_enabled=False,
                receipt_ref="source-receipt:" + ref.operation_id,
                revocation=None,
                applied_policy=AppliedPolicySnapshot(
                    policy_id=payload.policy.policy_id,
                    plan_code=payload.policy.plan_code,
                    policy_version=payload.policy.policy_version,
                    max_units=payload.policy.max_units,
                    max_members=payload.policy.max_members,
                    storage_mode=payload.policy.storage_mode,
                    usable_bytes=payload.policy.usable_bytes,
                    subscription_lifecycle=payload.policy.subscription_lifecycle,
                    subscription_effective_at=payload.policy.subscription_effective_at,
                    subscription_expires_at=payload.policy.subscription_expires_at,
                    policy_revision=payload.policy.policy_revision,
                ),
            )
            connection.execute(
                text("""
                INSERT INTO main.access_receipts
                    (operation_id, idempotency_key, request_hash, kind, access_epoch,
                     source_revision, result_json, recorded_at)
                VALUES (:id, :key, :hash, 'initialize_binding', :epoch, 1, :result, :now)
            """),
                {
                    "id": ref.operation_id,
                    "key": ref.idempotency_key,
                    "hash": ref.request_hash,
                    "epoch": intent.access_epoch,
                    "result": result.model_dump_json(),
                    "now": now,
                },
            )
            connection.execute(
                text("""
                INSERT INTO main.access_audit
                    (audit_id, operation_id, action, actor_ref, recorded_at, safe_facts_json)
                VALUES (:audit, :id, 'initialize_binding', 'identity-control', :now, '{}')
            """),
                {"audit": str(uuid4()), "id": ref.operation_id, "now": now},
            )
            return OperationOutcome[SourceResult](
                operation=ref,
                state=OperationState.SUCCEEDED,
                revision=1,
                observed_at=now,
                result=result,
            )

    def _logout_actor(self, connection, meta, command, context: _LogoutProof, *, other_device):

        if context.previous is None:
            row = session_row(
                connection, context.cookie, meta, self.clock(), lineage=not other_device
            )
        else:
            row = (
                connection.execute(
                    text("SELECT * FROM main.access_sessions WHERE session_hash=:hash"),
                    {"hash": session_hash(context.cookie)},
                )
                .mappings()
                .one_or_none()
            )
            if row is None or row["access_epoch"] != command.intent.access_epoch:
                raise ProviderDenied()
        check_csrf(row, context.csrf)
        payload = command.intent.payload
        if payload.member_id is not None and payload.member_id != row["member_id"]:
            raise ProviderDenied()
        if other_device and (payload.all_devices or payload.session_reference == row["session_id"]):
            raise ProviderDenied()
        if (
            not other_device
            and not payload.all_devices
            and payload.session_reference != row["session_id"]
        ):
            raise ProviderDenied()
        return row["member_id"]

    def _require_policy_fit(self, limit):
        if limit is None:
            return
        if self.active_unit_count is None:
            raise ProviderUnavailable()
        try:
            count = self.active_unit_count()
        except SQLAlchemyError as error:
            raise ProviderUnavailable() from error
        if type(count) is not int or count < 0:
            raise ProviderUnavailable()
        if count > limit:
            raise ProviderDenied()

    def _changes(self, meta, intent, binding, now):
        kind, epoch, change = intent.kind, intent.access_epoch, intent.payload
        current = meta["access_epoch"]
        if epoch < current or (epoch > current and kind not in {"disable", "rebind"}):
            raise ProviderDenied()
        same_resource = (meta["binding_id"], meta["resource_generation"], meta["issuer"]) == (
            binding.binding_id,
            binding.resource_generation,
            binding.issuer,
        )
        if kind != "rebind" and not same_resource:
            raise ProviderDenied()
        if kind == "apply_policy":
            if (
                epoch != current
                or change.binding_id != meta["binding_id"]
                or change.resource_generation != meta["resource_generation"]
                or change.policy_revision <= meta["policy_revision"]
            ):
                raise ProviderDenied()
            self._require_policy_fit(change.max_units)
            return {
                "effective_policy_id": change.policy_id,
                "plan_code": change.plan_code,
                "policy_version": change.policy_version,
                "max_units": change.max_units,
                "max_members": change.max_members,
                "storage_mode": change.storage_mode,
                "usable_bytes": change.usable_bytes,
                "subscription_lifecycle": change.subscription_lifecycle,
                "subscription_effective_at": change.subscription_effective_at,
                "subscription_expires_at": change.subscription_expires_at,
                "policy_revision": change.policy_revision,
            }
        if kind == "disable":
            return self._fence(meta, now, epoch) | {"effective_access": "disabled"}
        if kind == "rebind":
            if (
                epoch <= current
                or meta["effective_access"] != "disabled"
                or meta["maintenance_operation_id"] is not None
                or change.expected_session_generation != meta["session_generation"]
                or change.assignment_revision != binding.assignment_revision
            ):
                raise ProviderDenied()
            return self._fence(meta, now, epoch) | {
                "binding_id": binding.binding_id,
                "resource_generation": binding.resource_generation,
                "issuer": binding.issuer,
                "subject": binding.subject,
            }
        return _activation_changes(binding, intent, meta)

    @staticmethod
    def _fence(meta, now, epoch):
        return {
            "access_epoch": epoch,
            "session_generation": meta["session_generation"] + 1,
            "not_before": max(meta["not_before"], now + 1),
        }

    @staticmethod
    def _revoke_live_sessions(connection, meta, now):
        connection.execute(
            text("""
            UPDATE main.access_sessions SET revoked_at=:now
            WHERE generation=:generation AND access_epoch=:epoch
                AND revoked_at IS NULL AND issued_at<=:now AND expires_at>:now
        """),
            {
                "now": now,
                "generation": meta["session_generation"],
                "epoch": meta["access_epoch"],
            },
        )

    def _drain(self, connection, meta, intent, binding, now):
        same_resource = (meta["binding_id"], meta["resource_generation"], meta["issuer"]) == (
            binding.binding_id,
            binding.resource_generation,
            binding.issuer,
        )
        if (
            not same_resource
            or intent.access_epoch != meta["access_epoch"]
            or meta["maintenance_operation_id"] != intent.payload.maintenance_id
        ):
            raise ProviderDenied()
        self._revoke_live_sessions(connection, meta, now)
        fence = self._fence(meta, now, meta["access_epoch"])
        return fence, SourceRevocation(managed_session_id=None, not_before=fence["not_before"])

    def _verify_restore_binding(self, connection, meta, intent, binding, now):
        same_resource = (meta["binding_id"], meta["resource_generation"], meta["issuer"]) == (
            binding.binding_id,
            binding.resource_generation,
            binding.issuer,
        )
        if (
            not same_resource
            or intent.access_epoch <= meta["access_epoch"]
            or meta["maintenance_operation_id"] != intent.payload.restore_operation_id
        ):
            raise ProviderDenied()
        self._revoke_live_sessions(connection, meta, now)
        fence = self._fence(meta, now, intent.access_epoch)
        mutation = fence | {
            "restore_generation": meta["restore_generation"] + 1,
            "maintenance_operation_id": None,
        }
        return mutation, SourceRevocation(managed_session_id=None, not_before=fence["not_before"])

    def _revoke_member(self, connection, meta, change, now, target_member_id: str):
        member = (
            connection.execute(
                text(
                    "SELECT member_id, subject, status FROM main.workspace_members "
                    "WHERE operator_id=:op AND member_id=:mid"
                ),
                {"op": meta["operator_id"], "mid": target_member_id},
            )
            .mappings()
            .one_or_none()
        )
        if member is None:
            raise ProviderDenied()
        if change.all_devices:
            connection.execute(
                text("""
                UPDATE main.access_sessions SET revoked_at=:now
                WHERE member_id=:mid AND generation=:generation AND access_epoch=:epoch
                    AND revoked_at IS NULL AND issued_at<=:now AND expires_at>:now
            """),
                {
                    "mid": target_member_id,
                    "now": now,
                    "generation": meta["session_generation"],
                    "epoch": meta["access_epoch"],
                },
            )
            if member["status"] == "active":
                connection.execute(
                    text(
                        "UPDATE main.workspace_members "
                        "SET session_generation=session_generation+1, revision=revision+1 "
                        "WHERE member_id=:mid"
                    ),
                    {"mid": target_member_id},
                )
            return {}, SourceRevocation(
                managed_session_id=None,
                not_before=now + 1,
                member_id=target_member_id,
                actor_subject=member["subject"],
            )
        session_id = TypeAdapter(CanonicalId).validate_python(change.session_reference)
        managed = connection.execute(
            text("""
            UPDATE main.access_sessions SET revoked_at=coalesce(revoked_at,:now)
            WHERE session_id=:id AND member_id=:mid AND generation=:generation
                AND access_epoch=:epoch AND issued_at<=:now
            RETURNING managed_session_id
        """),
            {
                "id": session_id,
                "mid": target_member_id,
                "now": now,
                "generation": meta["session_generation"],
                "epoch": meta["access_epoch"],
            },
        ).scalar_one_or_none()
        if managed is None:
            raise ProviderDenied()
        return {}, SourceRevocation(
            session_id=session_id,
            managed_session_id=managed,
            not_before=None,
            member_id=target_member_id,
            actor_subject=member["subject"],
        )

    def _revoke(self, connection, meta, change, now, *, actor_member_id: str | None = None):
        target_member_id = change.member_id or actor_member_id
        if target_member_id is not None:
            return self._revoke_member(connection, meta, change, now, target_member_id)
        if change.all_devices:
            self._revoke_live_sessions(connection, meta, now)
            fence = self._fence(meta, now, meta["access_epoch"])
            return fence, SourceRevocation(managed_session_id=None, not_before=fence["not_before"])
        session_id = TypeAdapter(CanonicalId).validate_python(change.session_reference)
        matched = connection.execute(
            text("""
            UPDATE main.access_sessions SET revoked_at=coalesce(revoked_at,:now)
            WHERE session_id=:id AND generation=:generation AND access_epoch=:epoch AND issued_at<=:now
            RETURNING managed_session_id
        """),
            {
                "id": session_id,
                "now": now,
                "generation": meta["session_generation"],
                "epoch": meta["access_epoch"],
            },
        )
        managed = matched.scalar_one_or_none()
        if managed is None:
            raise ProviderDenied()
        return {}, SourceRevocation(
            session_id=session_id, managed_session_id=managed, not_before=None
        )

    def _commit(self, connection, context: _LifecycleCommit, *, revocation=None):

        revision = context.meta["revision"] + 1
        values = context.mutation | {"revision": revision}
        assignments = ", ".join(f"{key}=:{key}" for key in values)
        connection.execute(text(f"UPDATE main.access_meta SET {assignments} WHERE id=1"), values)
        if context.ref.kind in {"claim", "enable", "rebind"}:
            _sync_primary_member(connection, context)
        if context.ref.kind == "apply_policy":
            connection.execute(text("UPDATE usage_state SET overage_since=NULL WHERE id=1"))
        applied_policy = (
            AppliedPolicySnapshot(
                policy_id=context.mutation["effective_policy_id"],
                plan_code=context.mutation["plan_code"],
                policy_version=context.mutation["policy_version"],
                max_units=context.mutation["max_units"],
                max_members=context.mutation["max_members"],
                storage_mode=context.mutation["storage_mode"],
                usable_bytes=context.mutation["usable_bytes"],
                subscription_lifecycle=context.mutation["subscription_lifecycle"],
                subscription_effective_at=context.mutation["subscription_effective_at"],
                subscription_expires_at=context.mutation["subscription_expires_at"],
                policy_revision=context.mutation["policy_revision"],
            )
            if context.ref.kind == "apply_policy"
            else None
        )
        result = SourceResult(
            access_epoch=context.mutation.get("access_epoch", context.meta["access_epoch"]),
            effective_enabled=context.mutation.get(
                "effective_access", context.meta["effective_access"]
            )
            == "enabled",
            receipt_ref="source-receipt:" + context.ref.operation_id,
            revocation=revocation,
            applied_policy=applied_policy,
        )
        kind = RECEIPT_KINDS[context.ref.kind]
        connection.execute(
            text("""
            INSERT INTO main.access_receipts
                (operation_id, idempotency_key, request_hash, kind, access_epoch, source_revision, result_json, recorded_at)
            VALUES (:id,:key,:hash,:kind,:epoch,:revision,:result,:now)
        """),
            {
                "id": context.ref.operation_id,
                "key": context.ref.idempotency_key,
                "hash": context.ref.request_hash,
                "kind": kind,
                "epoch": result.access_epoch,
                "revision": revision,
                "result": result.model_dump_json(),
                "now": context.now,
            },
        )
        connection.execute(
            text("""
            INSERT INTO main.access_audit (audit_id,operation_id,action,actor_ref,recorded_at,safe_facts_json)
            VALUES (:audit,:id,:kind,'identity-control',:now,'{}')
        """),
            {
                "audit": str(uuid4()),
                "id": context.ref.operation_id,
                "kind": kind,
                "now": context.now,
            },
        )
        return OperationOutcome[SourceResult](
            operation=context.ref,
            state=OperationState.SUCCEEDED,
            revision=revision,
            observed_at=context.now,
            result=result,
        )

    def _lifecycle_proof(self, binding, command, intent):
        proof = None
        if intent.kind in {"claim", "enable", "rebind"}:
            # The protected owner independently verifies identity, readiness,
            # off-host evidence and the exact command before entering SQLite.
            if self.proof_owner is None:
                raise ProviderUnavailable()
            proof = self.proof_owner.verify(command, binding)
            if not isinstance(proof, LifecycleProof):
                raise ProviderDenied()
        return proof

    def _require_current_binding(self, binding, intent, meta):
        if intent.kind == "apply_policy" and meta["maintenance_operation_id"] is not None:
            raise PolicyMaintenanceDeferred()
        epoch_mismatch = (
            intent.access_epoch < binding.access_epoch
            if intent.kind == "verify_restore_binding"
            else intent.access_epoch != binding.access_epoch
        )
        if (
            self.binding() != binding
            or intent.expected_revision != meta["revision"]
            or epoch_mismatch
            or binding.deployment_id != intent.deployment_id
            or binding.scope != intent.scope
        ):
            raise ProviderDenied()


def _require_revoke_binding(binding, intent, meta):
    if intent.access_epoch != meta["access_epoch"] or (
        binding.binding_id,
        binding.resource_generation,
        binding.issuer,
        binding.subject,
    ) != (
        meta["binding_id"],
        meta["resource_generation"],
        meta["issuer"],
        meta["subject"],
    ):
        raise ProviderDenied()


def _activation_changes(binding, intent, meta):
    kind, epoch, change = intent.kind, intent.access_epoch, intent.payload
    current = meta["access_epoch"]
    if kind in {"claim", "enable"}:
        if meta["maintenance_operation_id"] is not None or meta["effective_access"] != "disabled":
            raise ProviderDenied()
        if kind == "claim" and meta["subject"] is None:
            return {"subject": binding.subject}
        if meta["subject"] != binding.subject:
            raise ProviderDenied()
        return {"effective_access": "enabled"} if kind == "enable" else {}
    if kind == "maintenance_fence":
        if epoch != current or meta["maintenance_operation_id"] is not None:
            raise ProviderDenied()
        return {"maintenance_operation_id": change.maintenance_id}
    raise ProviderDenied()


def _apply_proof(mutation, proof, kind):
    if proof and proof.assignment_revision and kind in ("claim", "enable"):
        mutation["claim_assignment_revision"] = proof.assignment_revision
    if kind == "rebind":
        mutation["email_key"] = proof.email_key


def _revoke_removed_member_sessions(connection, operator_id: str, now: int) -> None:
    connection.execute(
        text(
            "UPDATE main.access_sessions SET revoked_at=:now "
            "WHERE revoked_at IS NULL AND issued_at<=:now "
            "AND member_id IN ("
            "SELECT member_id FROM main.workspace_members "
            "WHERE operator_id=:op AND status='removed'"
            ")"
        ),
        {"now": now, "op": operator_id},
    )


def _sync_primary_member(connection, context: _LifecycleCommit) -> None:
    """Keep the active Primary workspace_members row aligned with claim/enable/rebind."""
    operator_id = context.meta["operator_id"]
    issuer = context.mutation.get("issuer", context.meta["issuer"])
    subject = context.mutation.get("subject", context.meta["subject"])
    email_key = context.mutation.get("email_key", context.meta["email_key"])
    params = {
        "now": context.now,
        "op": operator_id,
        "issuer": issuer,
        "subject": subject,
        "email_key": email_key,
    }
    if context.ref.kind == "rebind":
        connection.execute(
            text(
                "UPDATE main.workspace_members SET status='removed', removed_at=:now, "
                "session_generation=session_generation+1, revision=revision+1 "
                "WHERE operator_id=:op AND role='primary' AND status='active' "
                "AND (issuer!=:issuer OR subject!=:subject OR email_key!=:email_key)"
            ),
            params,
        )
        _revoke_removed_member_sessions(connection, operator_id, context.now)
    if subject is None:
        return
    exact = (
        connection.execute(
            text(
                "SELECT member_id, role FROM main.workspace_members "
                "WHERE operator_id=:op AND status='active' "
                "AND issuer=:issuer AND subject=:subject AND email_key=:email_key"
            ),
            params,
        )
        .mappings()
        .one_or_none()
    )
    if exact is not None:
        if exact["role"] != "primary":
            connection.execute(
                text(
                    "UPDATE main.workspace_members SET role='primary', revision=revision+1 "
                    "WHERE member_id=:mid"
                ),
                {"mid": exact["member_id"]},
            )
        return
    if context.ref.kind == "rebind":
        connection.execute(
            text(
                "UPDATE main.workspace_members SET status='removed', removed_at=:now, "
                "session_generation=session_generation+1, revision=revision+1 "
                "WHERE operator_id=:op AND status='active' "
                "AND ((issuer=:issuer AND subject=:subject) OR email_key=:email_key)"
            ),
            params,
        )
        _revoke_removed_member_sessions(connection, operator_id, context.now)
    operator_id_used = connection.execute(
        text("SELECT 1 FROM main.workspace_members WHERE member_id=:id"),
        {"id": operator_id},
    ).scalar_one_or_none()
    member_id = operator_id if operator_id_used is None else str(uuid4())
    connection.execute(
        text(
            "INSERT INTO main.workspace_members ("
            "member_id, operator_id, issuer, subject, email_key, display_name, "
            "role, status, session_generation, invited_by_member_id, joined_at, "
            "removed_at, removed_by_member_id, revision"
            ") VALUES ("
            ":member_id, :op, :issuer, :subject, :email_key, 'Workspace Primary', "
            "'primary', 'active', 1, NULL, :now, NULL, NULL, 1"
            ")"
        ),
        params | {"member_id": member_id},
    )
