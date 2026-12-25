"""Slice 4 tests: Host Agent integrity relay contracts and Admin-lite integrity routes."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from app.modules.hosted_access.application.handoff_channel import (
    ExecuteIntegrityRemediation,
    InspectIntegrity,
    IntegrityInspection,
    IntegrityRemediationReply,
    RecheckIntegrity,
    check_reply,
)
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.infrastructure.handoff_channel import DestinationDispatch
from app.platform.hosted_contracts.values import WorkspaceScope


def _binding() -> IdentityBinding:
    return IdentityBinding(
        deployment_id=str(uuid4()),
        scope=WorkspaceScope(operator_id=str(uuid4()), workspace_id=str(uuid4())),
        binding_id=str(uuid4()),
        resource_generation=1,
        access_epoch=2,
        assignment_revision=1,
        registered_origin_id=str(uuid4()),
        target_origin="https://demo-a.epmdemo.xyz",
        issuer="identity-epmdemo-v1",
        subject="firebase-uid-123",
    )


def test_relay_integrity_contracts_validate_matching_replies() -> None:
    binding = _binding()
    inspect_call = InspectIntegrity(binding=binding)
    recheck_call = RecheckIntegrity(binding=binding, modules=("finance",))
    inspect_reply = IntegrityInspection(
        binding=binding,
        status="degraded",
        degraded_modules=({"module": "finance", "accessMode": "blocked"},),
        backup_ready=True,
        last_point_id="point-1",
        last_verified_at=1_700_000_000_000,
        dirty_since=None,
        observed_at=1_700_000_000_500,
    )
    assert check_reply(inspect_call, inspect_reply)
    assert check_reply(recheck_call, inspect_reply)

    target_id = str(uuid4())
    remediate_call = ExecuteIntegrityRemediation(
        binding=binding,
        action_id="finance.void_superseded_prepaid_check",
        target_id=target_id,
        expected_target_revision=2,
        expected_finding_digest="b" * 64,
        approval_reason="Approved per ticket 99",
        consent_reference="ticket-99",
        principal_id="admin-1",
        admin_operation_id=str(uuid4()),
        idempotency_key=str(uuid4()),
    )
    remediate_reply = IntegrityRemediationReply(
        binding=binding,
        applied=True,
        action_id=remediate_call.action_id,
        target_id=target_id,
        replayed=False,
        recheck_cleared=True,
        pre_remediation_backup_ref="point-1",
        remaining_degraded_modules=(),
        observed_at=1_700_000_001_000,
    )
    assert check_reply(remediate_call, remediate_reply)


def test_destination_dispatch_routes_integrity_calls_to_bound_handlers() -> None:
    binding = _binding()
    runtime = SimpleNamespace(
        ready=True,
        can_write=True,
        workspace_id=binding.scope.workspace_id,
    )
    calls: list[str] = []

    def _inspect(b):
        calls.append("inspect")
        return IntegrityInspection(
            binding=b,
            status="ok",
            degraded_modules=(),
            backup_ready=True,
            observed_at=1_700_000_000_000,
        )

    def _recheck(b, modules):
        calls.append(f"recheck:{modules}")
        return _inspect(b)

    def _remediate(req):
        calls.append(f"remediate:{req.action_id}")
        return IntegrityRemediationReply(
            binding=req.binding,
            applied=True,
            action_id=req.action_id,
            target_id=req.target_id,
            recheck_cleared=True,
            observed_at=1_700_000_000_000,
        )

    dispatch = DestinationDispatch(
        owner=SimpleNamespace(),
        runtime=runtime,
        integrity_inspector=_inspect,
        integrity_rechecker=_recheck,
        integrity_remediator=_remediate,
    )
    deadline = 1e18
    assert dispatch(InspectIntegrity(binding=binding), deadline=deadline).status == "ok"
    assert (
        dispatch(RecheckIntegrity(binding=binding, modules=("finance",)), deadline=deadline).status
        == "ok"
    )
    rem = dispatch(
        ExecuteIntegrityRemediation(
            binding=binding,
            action_id="finance.void_superseded_prepaid_check",
            target_id=str(uuid4()),
            expected_target_revision=1,
            expected_finding_digest="c" * 64,
            approval_reason="Fix",
            consent_reference="consent-1",
            principal_id="admin-1",
            admin_operation_id=str(uuid4()),
            idempotency_key=str(uuid4()),
        ),
        deadline=deadline,
    )
    assert rem.applied is True
    rem_ops = dispatch(
        ExecuteIntegrityRemediation(
            binding=binding,
            action_id="operator.reconcile_or_quarantine_recovery_record",
            target_id=str(uuid4()),
            expected_target_revision=2,
            expected_finding_digest="d" * 64,
            approval_reason="Quarantine corrupt recovery",
            consent_reference="consent-2",
            principal_id="admin-1",
            admin_operation_id=str(uuid4()),
            idempotency_key=str(uuid4()),
        ),
        deadline=deadline,
    )
    assert rem_ops.applied is True
    assert calls == [
        "inspect",
        "recheck:('finance',)",
        "inspect",
        "remediate:finance.void_superseded_prepaid_check",
        "remediate:operator.reconcile_or_quarantine_recovery_record",
    ]
