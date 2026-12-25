"""Shared policy admission checks for manual and automated provisioning."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.modules.host_agent.infrastructure.manual_provision import initial_binding
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_admin.infrastructure.policy_dispatch import (
    AdminPolicyDispatcher,
    PolicyDispatchError,
    PolicyDispatchRequest,
    SourceLifecyclePolicyTransport,
)
from app.modules.hosted_admin.tests.test_admin_control import actor
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import FileWorkspaceGuard


def refused_correction(env, assignment):
    binding = initial_binding(assignment)
    request = PolicyDispatchRequest(
        operator_id=assignment.operator_id,
        target_policy_id=assignment.policy_id,
        lifecycle="active",
        effective_at=env["clock"](),
        expires_at=None,
        authorization_basis="correction",
        operation_id=str(uuid4()),
        idempotency_key=str(uuid4()),
        expected_assignment_revision=1,
        binding_id=binding.binding_id,
        resource_generation=binding.resource_generation,
        expected_source_revision=1,
    )
    dispatcher = AdminPolicyDispatcher(env["engine"], clock=env["clock"])
    with pytest.raises(PolicyDispatchError) as error:
        dispatcher.request_policy_change(actor(), request)
    assert error.value.code == "policy_not_ready"
    with env["engine"].connect() as db:
        assert db.execute(
            text(
                "SELECT desired_assignment_revision,effective_policy_revision,dispatch_status FROM workspace_subscriptions WHERE operator_id=:op"
            ),
            dict(op=assignment.operator_id),
        ).one() == (1, None, "pending")
        assert not db.scalar(text("SELECT count(*) FROM operations WHERE kind='apply_policy'"))
    return request


def verify_ready_delivery(env, assignment, request, path):
    dispatcher = AdminPolicyDispatcher(env["engine"], clock=env["clock"])
    assert dispatcher.request_policy_change(actor(), request).assignment_revision == 2
    engine = create_sqlite_engine(path)
    try:
        lifecycle = SourceLifecycle(
            engine,
            mutation=lambda: immediate_transaction(engine),
            binding=lambda: initial_binding(assignment),
            clock=env["clock"],
            workspace_guard=FileWorkspaceGuard(path.with_name("workspace.guard")),
        )
        result = dispatcher.deliver_policy_change(
            request.operation_id, SourceLifecyclePolicyTransport(lifecycle)
        )
        assert result.dispatch_status == "confirmed"
        assert result.effective_policy_revision == 2
        assert dispatcher.request_policy_change(actor(), request).dispatch_status == "confirmed"
    finally:
        engine.dispose()
