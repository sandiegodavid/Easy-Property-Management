"""Restart-safe consumer on the authenticated Admin-to-source channel."""

from dataclasses import dataclass
import logging
from sqlalchemy import text
from app.modules.hosted_access.application.source_contracts import SourceCommand

from app.modules.hosted_admin.infrastructure.policy_dispatch import AdminPolicyDispatcher


@dataclass(frozen=True)
class RelayPolicyTransport:
    source: object
    command: SourceCommand

    def apply_policy(self, actor, command):
        return self.source.execute_control(command, None)

    def original_receipt(self, actor, reference):
        if reference != self.command.reference():
            raise ValueError("Unexpected original reference")
        return self.source.original_control(self.command)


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
                transport = RelayPolicyTransport(self.source, loaded.source_command)
                self.dispatcher.deliver_policy_change(identifier, transport)
            except Exception as error:
                logging.warning("Policy reconciliation unavailable (%s)", type(error).__name__)
        return ids[-1] if ids else ""
