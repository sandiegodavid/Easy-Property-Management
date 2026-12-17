"""H07 pre-claim operations on the existing native host agent, never manual completion."""

from dataclasses import dataclass
from app.modules.host_agent.infrastructure.manual_provision import initial_binding_id
from typing import Protocol

from app.modules.host_agent.application.auth_routes import ApplyAuthRoutes
from app.modules.host_agent.application.contracts import (
    PrepareResources,
    InitializeContainer,
    StartContainer,
)
from app.modules.host_agent.application.dispatch import (
    HostEffect,
    ResourceInputs,
    AdmittedEffect,
    ResourcePlan,
    HostAgentDenied,
)
from app.modules.host_agent.application.effect_contracts import EffectIdentity
from app.modules.host_agent.application.service import HostAgent
from app.modules.hosted_admin.infrastructure.capacity_store import load_capacity_state
from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement, Uncertain
from app.platform.hosted_contracts.values import WorkspaceScope, Contract, Reference, RequestHash
from app.platform.hosted_contracts.operations import OperationReference
from app.platform.hosted_contracts.semantic import semantic_hash


class HeldEvidence(Contract):
    assignment_digest: RequestHash
    manifest_ref: Reference
    manifest_sha256: RequestHash
    private_health: bool
    business_denied: bool
    source_disabled: bool
    isolated: bool


class HeldProjection(Protocol):
    def publish(self, assignment, allocation) -> None: ...
    def inspect(self, assignment, allocation) -> HeldEvidence | None: ...


@dataclass(frozen=True)
class NativeOwners:
    inventory: object
    effects: object
    gateway: object
    backup: object
    workspace: object
    projections: HeldProjection

    def bind(self, controller, effect):
        return HostedRuntime.bind(self, controller, effect)


class Grant:
    """One exact command, checked again before native dispatch."""

    def __init__(self, command, inputs, authority):
        self.command = command
        self.inputs = inputs
        self.authority = authority

    def resolve(self, command):
        if command != self.command:
            raise HostAgentDenied()
        self.authority()
        now = self.authority.clock()
        return AdmittedEffect(
            command=command,
            admitted_at=now,
            expires_at=now + 60000,
            plan=self.inputs.plan if self.inputs else None,
            public_origin=self.inputs.public_origin if self.inputs else None,
        )


class Driver:
    def __init__(self, owners, authority):
        self.owners = owners
        self.authority = authority

    def apply(self, command, allocation):
        self.authority()
        if command.effect.kind == "apply_auth_routes":
            return self.owners.gateway.auth_effect(command, allocation)
        return self.owners.effects.apply(command, allocation)

    def inspect(self, command, allocation):
        if command.effect.kind == "apply_auth_routes":
            return self.owners.gateway.auth_effect(command, allocation, inspect_only=True)
        return self.owners.effects.inspect(command, allocation)


@dataclass(frozen=True)
class Authority:
    controller: object
    effect: object

    @property
    def clock(self):
        return self.controller.clock

    def __call__(self):
        return self.controller.authorize(self.effect)


class HostedRuntime:
    def __init__(self, owners: NativeOwners, authority: Authority, parent, plan):
        self.owners = owners
        self.authority = authority
        self.parent = parent
        self.plan = plan
        self.binding = initial_binding_id(parent.scope.operator_id)

    @classmethod
    def bind(cls, owners, controller, effect):
        authority = Authority(controller, effect)
        a = authority()
        with controller.registry.connect() as db:
            from sqlalchemy import text

            op = db.execute(
                text("SELECT request_hash,idempotency_key FROM operations WHERE operation_id=:op"),
                dict(op=a.operation_id),
            ).one()
            state = load_capacity_state(db)
        if not state or not any(
            c.identity == a.operator_id
            and c.state == "pending"
            and c.reserved == state.free_budget.reservation()
            for c in state.snapshot.commitments
        ):
            raise Disagreement()
        parent = OperationReference(
            deployment_id=a.deployment_id,
            scope=WorkspaceScope(operator_id=a.operator_id, workspace_id=a.workspace_id),
            operation_id=a.operation_id,
            kind="provision",
            request_hash=op.request_hash,
            idempotency_key=op.idempotency_key,
        )
        plan = ResourcePlan(
            **state.free_budget.trees.model_dump(),
            image_id=a.release_id,
            release_id=a.release_id,
            image_digest=a.artifact_digest,
            capacity_profile_ref=state.profile.reference,
        )
        return cls(owners, authority, parent, plan)

    def identity(self, kind):
        return EffectIdentity(
            parent=self.parent, binding_id=self.binding, resource_generation=1, kind=kind, slot=kind
        )

    def step(self, payload, revision, create, inputs=None):
        command = HostEffect(
            effect=self.identity(payload.action),
            access_epoch=self.authority.effect.access_epoch,
            expected_revision=revision,
            payload=payload,
            inputs_hash=semantic_hash(inputs) if inputs else None,
        )
        inventory = self.owners.inventory
        agent = HostAgent(
            inventory,
            Grant(command, inputs, self.authority),
            Driver(self.owners, self.authority),
            clock=self.authority.clock,
        )
        with inventory.transaction(write=False) as db:
            existing = inventory.original(db, command)
        if not existing and not create:
            return None
        try:
            receipt = agent.execute(command)
        except HostAgentDenied as error:
            raise Disagreement() from error
        if receipt.state != "applied" or not receipt.evidence_ref:
            raise Uncertain()
        return inventory.runtime_allocation(command)

    def prepare(self, a, create):
        try:
            self.owners.effects.engine.require_image(a.artifact_digest)
        except HostAgentDenied as error:
            raise Disagreement() from error
        result = self.step(
            PrepareResources(
                binding_id=self.binding,
                image_id=a.release_id,
                release_id=a.release_id,
                admission_commitment_id=a.operator_id,
                capacity_profile_ref=self.plan.capacity_profile_ref,
            ),
            1,
            create,
            ResourceInputs(plan=self.plan, public_origin=a.public_origin),
        )
        if result:
            self.owners.effects.storage.verify(result)
            principal = self.owners.backup.resolve(result.host_uid)
            if (
                principal.workspace_id != a.workspace_id
                or principal.operator_id != a.operator_id
                or principal.namespace_prefix != a.prefix
                or result.image_digest != a.artifact_digest
                or result.access_epoch != a.access_epoch
            ):
                raise Disagreement()
        return result

    def allocate(self, a):
        self.prepare(a, True)

    def allocate_unregistered(self, a):
        self.allocate(a)

    def ensure_principal(self, db, params, now):
        del db, params, now

    def observe(self, a, stage, create):
        allocation = self.prepare(a, create and stage == "prepare")
        if not allocation:
            return False
        if stage == "prepare":
            return True
        self.authority()
        if not self.owners.workspace.verify_or_initialize(
            a, allocation, create and stage == "initialize"
        ):
            return False
        if stage == "initialize":
            return True
        return self._verify(a, create)

    def _verify(self, a, create):
        if not self.step(
            InitializeContainer(
                binding_id=self.binding, image_id=a.release_id, release_id=a.release_id
            ),
            2,
            create,
            ResourceInputs(plan=self.plan),
        ):
            return False
        running = self.step(StartContainer(binding_id=self.binding), 3, create)
        if not running:
            return False
        self.authority()
        if create:
            self.owners.projections.publish(a, running)
        evidence = self.owners.projections.inspect(a, running)
        if evidence is None:
            return False
        if (
            not isinstance(evidence, HeldEvidence)
            or evidence.assignment_digest != a.digest
            or not all(
                (
                    evidence.private_health,
                    evidence.source_disabled,
                    evidence.business_denied,
                    evidence.isolated,
                )
            )
        ):
            raise Disagreement()
        payload = ApplyAuthRoutes(
            effect=self.identity("apply_auth_routes"),
            access_epoch=a.access_epoch,
            expected_ingress_revision=1,
            manifest_ref=evidence.manifest_ref,
            manifest_sha256=evidence.manifest_sha256,
        )
        current = self.step(payload, 4, create)
        if not current:
            return False
        command = HostEffect(
            effect=payload.effect, access_epoch=a.access_epoch, expected_revision=4, payload=payload
        )
        row = self.owners.inventory.auth_target(binding_id=self.binding)
        if (
            row["desired_state"] != "held"
            or row["auth_route_state"] != "ready"
            or row["auth_operation_id"] != payload.effect.child_id()
            or row["auth_access_epoch"] != a.access_epoch
            or row["auth_manifest_ref"] != evidence.manifest_ref
            or row["auth_manifest_sha256"] != evidence.manifest_sha256
            or row["revision"] != payload.expected_ingress_revision + 2
        ):
            raise Disagreement()
        self.owners.gateway.auth_effect(
            command,
            current.model_copy(update={"ingress_projection_revision": row["revision"]}),
            inspect_only=True,
        )
        if self.owners.projections.inspect(a, current) != evidence:
            raise Disagreement()
        return True
