"""Private development channel. Only the sender can call the gateway probe."""

from contextlib import closing
from dataclasses import asdict
from hashlib import sha256
from http import HTTPStatus
from operator_server import _mint_operator_session
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid5, NAMESPACE_URL
import json

from sqlalchemy import text

from common import LOCAL_HOST_SUFFIX, now_ms
from app.modules.host_agent.infrastructure.docker_engine import UnixConnection
from app.modules.hosted_access.infrastructure.automatic_claim import Receipt
from app.modules.hosted_access.infrastructure.claim_source import command, checked
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    SourceLifecycle,
    LifecycleProof,
    UNMETERED_STORAGE_MODE,
)
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.sqlite_engine import immediate_transaction


def test_subject(email):
    return "local-" + sha256(email.encode()).hexdigest()


def probe(row, action):
    body = json.dumps(
        dict(
            action=action,
            claim_id=row.claim_id,
            claim_hash=row.claim_hash,
            invitation=row.invitation,
            rev=row.rev,
            operator=row.operator,
            workspace_id=row.workspace_id,
            epoch=row.epoch,
            deployment=row.deployment,
            claim_subject=row.claim_subject,
            release=row.release_id,
            policy=row.desired_policy_id,
            expires=row.expires,
        )
    )
    with closing(UnixConnection(Path("/probe/gateway.sock"))) as conn:
        conn.request(
            "POST", "/claim", headers={"Host": f"{row.slug}.{LOCAL_HOST_SUFFIX}"}, body=body
        )
        response = conn.getresponse()
        if response.status != HTTPStatus.OK:
            raise OSError("Private source unavailable")
        return json.loads(response.read(4096))


class LocalSource:
    def bind(self, row):
        return Receipt(**probe(row, "claim"))

    def lookup(self, row):
        result = probe(row, "original")
        return Receipt(**result) if result is not None else None

    def original(self, row):
        return self.lookup(row) or self.bind(row)

    def activate(self, row):
        return Receipt(**probe(row, "enable"))


def project(target, subject, revision):
    return IdentityBinding(
        deployment_id=target.deployment_id,
        scope=WorkspaceScope(operator_id=target.operator_id, workspace_id=target.workspace_id),
        binding_id=str(uuid5(NAMESPACE_URL, f"binding:{target.operator_id}:1")),
        registered_origin_id=str(uuid5(NAMESPACE_URL, f"origin:{target.operator_id}:1")),
        resource_generation=1,
        access_epoch=target.access_epoch,
        assignment_revision=revision,
        issuer=target.issuer,
        subject=subject,
        target_origin=target.public_origin,
    )


class Owner:
    def __init__(self, target, access, revision, start, expires=None):
        self.expires = expires
        self.target, self.access, self.revision, self.start = target, access, revision, start

    def verify(self, request, binding):
        return LifecycleProof(
            binding,
            request.request_hash,
            min(now_ms() + 5000, self.expires) if self.expires is not None else now_ms() + 5000,
            self.target.email_key,
            binding.assignment_revision,
        )

    def _validate(self, row):
        a = self.target
        if (
            (
                row.operator,
                row.workspace_id,
                row.epoch,
                row.deployment,
                row.policy,
                row.release,
                row.claim_subject,
            )
            != (
                a.operator_id,
                a.workspace_id,
                a.access_epoch,
                a.deployment_id,
                a.policy_id,
                a.release_id,
                test_subject(a.email_key),
            )
            or int(self.revision.read_text()) != row.rev
            or row.action not in {"claim", "enable", "original", "session"}
        ):
            raise ValueError
        with self.access.connect() as db:
            if not db.scalar(
                text("""SELECT 1 FROM access_meta WHERE effective_policy_id=:policy
            AND access_epoch=:epoch AND storage_mode=:storage_mode AND usable_bytes IS NULL AND
            maintenance_operation_id IS NULL"""),
                dict(policy=row.policy, epoch=row.epoch, storage_mode=UNMETERED_STORAGE_MODE),
            ):
                raise ValueError

    def handle(self, body):
        row = SimpleNamespace(**json.loads(body))
        self._validate(row)
        enable = row.action in {"enable", "session"}
        binding = project(self.target, row.claim_subject, row.rev + (2 if enable else 1))
        request = command(row, enable)
        actor = ServiceAuthority(
            deployment_id=row.deployment,
            scope=binding.scope,
            service="admin",
            authenticated_channel_ref="local:private",
        )
        lifecycle = SourceLifecycle(
            self.access,
            mutation=lambda: immediate_transaction(self.access),
            binding=lambda: binding,
            clock=now_ms,
            proof_owner=Owner(
                self.target, self.access, self.revision, self.start, None if enable else row.expires
            ),
        )
        result = lifecycle.original(actor, request.reference())
        if result is None and row.action in {"claim", "enable"}:
            if not enable and now_ms() >= row.expires:
                raise ValueError
            result = lifecycle.execute(actor, request)
        receipt = checked(row, request, result)
        if enable and receipt:
            self.start(binding)
            if row.action == "session":
                return _mint_operator_session(self.access)[0]
        return asdict(receipt) if receipt else None
