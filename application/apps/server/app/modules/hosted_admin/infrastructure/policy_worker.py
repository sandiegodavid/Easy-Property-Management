"""Restart-safe consumer on the authenticated Admin-to-source channel."""

from dataclasses import dataclass
import logging
from sqlalchemy import Engine, text
from app.modules.hosted_access.application.managed_provider import ProviderUnavailable
from app.modules.hosted_access.application.source_contracts import SourceCommand

from app.modules.hosted_admin.infrastructure.policy_dispatch import (
    AdminPolicyDispatcher,
    UncommittedPolicyFenced,
)


@dataclass(frozen=True)
class RelayPolicyTransport:
    source: object
    command: SourceCommand
    engine: Engine

    def _inspect(self):
        intent = self.command.intent
        current = self.source.inspect_policy(intent.scope)
        binding = current.binding
        if (
            binding.deployment_id != intent.deployment_id
            or binding.scope != intent.scope
            or binding.access_epoch < intent.access_epoch
            or binding.resource_generation < intent.payload.resource_generation
            or (
                binding.access_epoch == intent.access_epoch
                and (
                    binding.binding_id != intent.payload.binding_id
                    or binding.resource_generation != intent.payload.resource_generation
                )
            )
        ):
            raise ProviderUnavailable()
        return current

    def _require_previous(self, current):
        # An older Admin restore must never issue a new write against an unrecognized assignment.
        if current.policy_receipt is None:
            raise ProviderUnavailable()
        with self.engine.connect() as db:
            matched = db.scalar(
                text("""SELECT 1 FROM workspace_subscriptions
                WHERE last_operation_id=:op AND effective_receipt_ref=:receipt
                AND effective_policy_id=:policy_id AND effective_policy_revision=:policy_revision
                AND effective_plan_code=:plan_code AND effective_policy_version=:policy_version
                AND effective_storage_mode=:storage_mode AND effective_max_units IS :max_units
                AND effective_max_members=:max_members
                AND effective_lifecycle=:subscription_lifecycle AND effective_starts_at=:subscription_effective_at
                AND effective_expires_at IS :subscription_expires_at"""),
                current.applied_policy.model_dump()
                | dict(
                    op=self.command.operation_id,
                    receipt="source-receipt:" + current.policy_receipt,
                ),
            )
        if not matched:
            raise ProviderUnavailable()

    def apply_policy(self, actor, command):
        current = self._inspect()
        if current.binding.access_epoch != command.intent.access_epoch:
            raise ProviderUnavailable()
        if current.policy_receipt == command.operation_id:
            return self.original_receipt(actor, command.reference())
        self._require_previous(current)
        return self.source.execute_control(command, None)

    def original_receipt(self, actor, reference):
        if reference != self.command.reference():
            raise ValueError("Unexpected original reference")
        receipt = self.source.original_control(self.command)
        current = self._inspect()
        if receipt is None:
            self._require_previous(current)
            if current.binding.access_epoch > self.command.intent.access_epoch:
                raise UncommittedPolicyFenced()
        elif (
            current.policy_receipt != self.command.operation_id
            or not receipt.result
            or current.applied_policy != receipt.result.applied_policy
        ):
            raise ProviderUnavailable()
        return receipt


class PolicyWorker:
    def __init__(self, engine, source, clock):
        self.dispatcher = AdminPolicyDispatcher(engine, clock=clock)
        self.source = source

    def run_once(self, after=""):
        with self.dispatcher.engine.connect() as db:
            ids = db.scalars(
                text("""SELECT o.operation_id FROM operations o
                JOIN workspace_subscriptions s ON s.last_operation_id=o.operation_id
                JOIN workspace_policies p ON p.policy_id=s.desired_policy_id
                WHERE o.kind='apply_policy' AND o.state IN ('pending','running','unknown')
                AND o.operation_id>:after AND p.is_test_only=0 AND p.plan_code='pilot'
                ORDER BY o.operation_id LIMIT 8"""),
                dict(after=after),
            ).all()
        for identifier in ids:
            try:
                loaded = self.dispatcher._load_dispatch(identifier)
                payload = loaded.source_command.intent.payload
                if payload.plan_code != "pilot" or payload.max_units is not None:
                    continue
                transport = RelayPolicyTransport(
                    self.source, loaded.source_command, self.dispatcher.engine
                )
                self.dispatcher.deliver_policy_change(identifier, transport)
            except Exception as error:
                logging.warning("Policy reconciliation unavailable (%s)", type(error).__name__)
        return ids[-1] if ids else ""
