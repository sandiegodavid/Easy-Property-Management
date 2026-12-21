"""Serialized, registry-authorized dispatch shared by hosted and local agents."""

from typing import Protocol

from sqlalchemy import text
from app.modules.hosted_admin.infrastructure.automation import Receipt
from app.modules.host_agent.infrastructure.assignment_workspace import Assignment
from app.modules.hosted_admin.infrastructure.provision_worker import OWNED, Disagreement, intent
from app.platform.sqlite_engine import immediate_transaction


class BoundRuntime(Protocol):
    def observe(self, assignment, stage, create): ...
    def allocate_unregistered(self, assignment) -> None: ...
    def ensure_principal(self, db, params, now) -> None: ...


class _LocalBoundRuntime:
    """Default local runtime adapter allocating local-only UIDs in the dedicated range."""

    def __init__(self, runtime):
        self._runtime = runtime

    def observe(self, assignment, stage, create):
        return self._runtime.observe(assignment, stage, create)

    def allocate_unregistered(self, assignment) -> None:
        del assignment

    def ensure_principal(self, db, params, now) -> None:
        # Allocate only after a committed local assignment has been verified.
        # This range is internal to the dedicated local Docker project.
        db.execute(
            text("""INSERT INTO operator_principals
            (operator_id,workspace_id,host_uid,host_gid,assigned_at,revision)
            SELECT :operator_id,:workspace_id,next_id,next_id,:now,1
            FROM (SELECT coalesce(max(host_uid),199999)+1 AS next_id FROM operator_principals)
            WHERE next_id<300000 AND NOT EXISTS (SELECT 1 FROM operator_principals
            WHERE operator_id=:operator_id OR workspace_id=:workspace_id)"""),
            params | dict(now=now),
        )


class Controller:
    def __init__(self, registry, inventory, runtime, host, clock):
        self.recovery = None
        self.registry = registry
        self.inventory = inventory
        self.runtime = runtime
        self.host = host
        self.clock = clock

    def authorize(self, effect):
        if (
            effect.stage not in ("prepare", "initialize", "verify", "protect")
            or effect.deployment != self.host.deployment
        ):
            raise Disagreement()
        with self.registry.connect() as db:
            row = (
                db.execute(
                    text(
                        OWNED
                        + """
                AND j.host_id=:host AND j.operation_id=:op AND j.state='running'
                AND j.lease_until>:now AND j.fence=:fence AND o.effect_reference=:intent"""
                    ),
                    self.host.params()
                    | dict(
                        op=effect.operation_id,
                        now=self.clock(),
                        fence=effect.fence,
                        intent=effect.effect_id + ":" + effect.fingerprint,
                    ),
                )
                .mappings()
                .first()
            )
            if not row or intent(row, self.host.deployment, fence=row.fence) != effect:
                raise Disagreement()

            return Assignment.from_registry(row, self.host.deployment.domain)

    def registered(self, effect):
        with self.inventory.connect() as db:
            owner = db.execute(
                text("""SELECT operator_id,workspace_id,retired_at FROM operator_principals
              WHERE operator_id=:operator_id OR workspace_id=:workspace_id"""),
                dict(operator_id=effect.operator_id, workspace_id=effect.workspace_id),
            ).all()
            if owner and owner != [(effect.operator_id, effect.workspace_id, None)]:
                raise Disagreement()
            return bool(owner)

    def fence(self, effect, runtime=None):
        bound = runtime if runtime is not None else self._runtime(effect)
        params = effect.model_dump() | self.host.params()
        with immediate_transaction(self.inventory) as db:
            bound.ensure_principal(db, params, self.clock())
            owner = db.scalar(
                text("""SELECT 1 FROM operator_principals p,host_identity h
                WHERE h.host_id=:host AND h.deployment_id=:deployment AND p.operator_id=:operator_id
                AND p.workspace_id=:workspace_id AND p.retired_at IS NULL"""),
                params,
            )
            if not owner:
                raise Disagreement()
            db.execute(
                text("""INSERT INTO provisioning_effects(effect_id,operation_id,
                stage,target_revision,fingerprint,deployment_id,profile,host_id,operator_id,
                workspace_id,highest_fence) SELECT
                :effect_id,:operation_id,:stage,:target_revision,
                :fingerprint,:deployment,:profile,:host,:operator_id,:workspace_id,:fence
                WHERE NOT EXISTS (SELECT 1 FROM provisioning_effects WHERE effect_id=:effect_id
                OR (operation_id=:operation_id AND stage=:stage
                    AND target_revision=:target_revision))"""),
                params,
            )
            result = db.execute(
                text("""UPDATE provisioning_effects SET highest_fence=:fence
                WHERE effect_id=:effect_id AND fingerprint=:fingerprint AND highest_fence<=:fence
                AND operator_id=:operator_id AND workspace_id=:workspace_id AND host_id=:host
                AND deployment_id=:deployment AND profile=:profile AND operation_id=:operation_id
                AND stage=:stage AND target_revision=:target_revision RETURNING result_ref"""),
                params,
            ).first()
            if not result:
                raise Disagreement()
            return result.result_ref

    def _runtime(self, effect) -> BoundRuntime:
        if hasattr(self.runtime, "bind"):
            return self.runtime.bind(self, effect)
        return _LocalBoundRuntime(self.runtime)

    def execute(self, command):
        effect = command.effect
        assignment = self.authorize(effect)
        apply = command.verb == "apply"
        runtime = self._runtime(effect)
        if not self.registered(effect):
            if effect.stage != "prepare":
                raise Disagreement()
            if not apply:
                if runtime.observe(assignment, effect.stage, False):
                    raise Disagreement()
                return None
            runtime.allocate_unregistered(assignment)
        prior = self.fence(effect, runtime)
        self.authorize(effect)
        protect = effect.stage == "protect"
        verified = runtime.observe(
            assignment,
            "verify" if protect else effect.stage,
            apply and prior is None and not protect,
        )
        if not verified:
            if prior or apply:
                raise Disagreement()
            return None
        if protect:
            if self.recovery is None:
                raise Disagreement()
            return self._protect(command, assignment, prior, runtime)
        return self._record(effect, prior, effect.stage + ":" + assignment.digest)

    def _record(self, effect, prior, ref):
        if prior and prior != ref:
            raise Disagreement()
        self.authorize(effect)
        with immediate_transaction(self.inventory) as db:
            if not db.execute(
                text("""UPDATE provisioning_effects SET result_ref=:ref
                WHERE effect_id=:id AND highest_fence=:fence"""),
                dict(ref=ref, id=effect.effect_id, fence=effect.fence),
            ).rowcount:
                raise Disagreement()
        return Receipt(effect=effect, evidence_ref=ref)

    def _protect(self, command, assignment, prior, runtime):
        effect = command.effect

        def guard():
            self.authorize(effect)

        proof = self.recovery.verify(assignment, command.verb == "apply" and not prior, guard)
        if not proof:
            if prior or command.verb == "apply":
                raise Disagreement()
            return None
        guard()
        ref = proof.reference
        stable = ref.rsplit(":", 2)[0]
        if prior and prior != stable or not runtime.observe(assignment, "verify", False):
            raise Disagreement()
        guard()
        with immediate_transaction(self.inventory) as db:
            if not db.execute(
                text("""UPDATE provisioning_effects SET result_ref=:ref
               WHERE effect_id=:id AND highest_fence=:fence"""),
                dict(ref=stable, id=effect.effect_id, fence=effect.fence),
            ).rowcount:
                raise Disagreement()
        return Receipt(effect=effect, evidence_ref=ref, protection=proof)
