from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.modules.host_agent.infrastructure.identity_relay import IdentityRelayCall
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.infrastructure import claim_grant
from app.modules.hosted_access.infrastructure.claim_source import command as build_command
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.values import WorkspaceScope


def test_execute_grant_returns_retained_receipt_on_concurrent_binding_change(monkeypatch):
    now = 1_798_307_076_800
    signer = IdentitySigner("central-test", Ed25519PrivateKey.generate())
    op_id, ws_id, dep_id, inv_id, claim_id = (str(uuid4()) for _ in range(5))
    row = SimpleNamespace(
        deployment=dep_id,
        operator=op_id,
        workspace_id=ws_id,
        invitation=inv_id,
        rev=2,
        epoch=1,
        issuer="h078-google-v1",
        claim_id=claim_id,
        claim_subject="sub-123",
        claim_hash="a" * 64,
        email="h078-google-v1:demoa.epm@gmail.com",
        desired_policy_id=str(uuid4()),
        origin="https://demo-a.epmdemo.xyz",
        expires=now + 60_000,
    )
    req = build_command(row, True)
    call = IdentityRelayCall(
        method="execute", command=req, claim_proof=claim_grant.sign(signer, row, req, now)
    )
    initial_binding = SimpleNamespace(
        deployment_id=dep_id,
        scope=WorkspaceScope(operator_id=op_id, workspace_id=ws_id),
        target_origin=row.origin,
        access_epoch=row.epoch,
        issuer=row.issuer,
        assignment_revision=3,
        subject=row.claim_subject,
        model_copy=lambda *, update: SimpleNamespace(
            assignment_revision=update["assignment_revision"]
        ),
    )
    advanced_binding = SimpleNamespace(assignment_revision=4, subject=row.claim_subject)
    actor_auth = ServiceAuthority(
        deployment_id=dep_id,
        scope=initial_binding.scope,
        service="admin",
        authenticated_channel_ref="host-agent-identity",
    )
    inputs = SimpleNamespace(
        engine=None,
        clock=lambda: now,
        central_key=lambda *_: signer.key.public_key(),
    )

    # Case 1: concurrent duplicate commits enable between original() -> None and scoped.execute() -> binding()
    retained = SimpleNamespace(revision=3, state="succeeded")
    binding_reads = [initial_binding, advanced_binding]
    original_reads = [None, retained]
    lifecycle = SimpleNamespace(
        binding=lambda: binding_reads.pop(0),
        original=lambda _actor, _ref: original_reads.pop(0),
        mutation=None,
    )

    class _FakeScoped:
        def __init__(self, _engine, *, binding, **_kwargs):
            self._binding = binding

        def execute(self, _actor, _cmd):
            return self._binding()

    monkeypatch.setattr(claim_grant, "SourceLifecycle", _FakeScoped)
    assert claim_grant.execute_grant(lifecycle, inputs, actor_auth, call) is retained

    # Case 2: unrelated mutation changes binding with no retained receipt -> still raises ProviderDenied
    binding_reads = [initial_binding, advanced_binding]
    original_reads = [None, None]
    with pytest.raises(ProviderDenied):
        claim_grant.execute_grant(lifecycle, inputs, actor_auth, call)
