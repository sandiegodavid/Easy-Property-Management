"""Slice 4 tests: Host Agent integrity relay contracts and Admin-lite integrity routes."""

from __future__ import annotations

from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.modules.hosted_access.application.handoff_channel import (
    ExecuteIntegrityRemediation,
    InspectIntegrity,
    IntegrityInspection,
    IntegrityRemediationReply,
    RecheckIntegrity,
    check_reply,
)
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.infrastructure.handoff_channel import DestinationDispatch
from app.modules.hosted_admin.api.router import build_admin_lite_router
from app.modules.hosted_admin.infrastructure.admin_control import (
    AdminControlService,
    IntegrityRemediationCompletion,
)
from app.modules.hosted_admin.infrastructure.policy_bootstrap import bootstrap_pilot_v1_policy
from app.modules.hosted_admin.infrastructure.schema_store import DeploymentMetadata, bind_deployment
from app.platform.hosted_contracts.authority import AdminAuthority
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

EXPECTED_DISPATCH_CALLS = 2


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


def _seed_admin_integrity_db(tmp_path: Path, now: int):
    app_dir = Path(__file__).resolve().parents[5]
    private = tmp_path.resolve() / "private"
    private.mkdir(mode=0o700)
    admin_db = private / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=app_dir)
    engine = create_sqlite_engine(admin_db)
    ids = {
        "deployment_id": str(uuid4()),
        "principal_id": str(uuid4()),
        "operator_id": str(uuid4()),
        "workspace_id": str(uuid4()),
        "release_id": str(uuid4()),
        "comp_id": str(uuid4()),
    }
    with immediate_transaction(engine) as conn:
        bind_deployment(
            conn,
            DeploymentMetadata(
                deployment_id=ids["deployment_id"],
                public_base_domain="epmdemo.invalid",
                login_origin="https://login.epmdemo.invalid",
                registry_generation=1,
                created_at=now,
            ),
            application_directory=app_dir,
        )
        policy, _ = bootstrap_pilot_v1_policy(conn, created_at=now, application_directory=app_dir)
        conn.execute(
            text(
                "INSERT INTO admin_principals (principal_id, issuer, subject, enabled, "
                "session_generation, revision, created_at) "
                "VALUES (:principal_id, 'firebase:pilot0', 'admin-uid', 1, 1, 1, :now)"
            ),
            {**ids, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO qualified_releases ("
                "release_id, component, artifact_kind, artifact_digest, artifact_ref, "
                "compatibility_manifest_ref, compatibility_manifest_sha256, "
                "business_schema_revision, access_schema_revision, recovery_schema_revision, "
                "qualification_ref, state, qualified_at, revision"
                ") VALUES ("
                ":release_id, 'operator', 'oci_image', :digest, 'operator-image:v1', "
                "'manifest-v1', :mhash, 'biz_1', 'access_0001_initial', 'rec_1', "
                "'qual-v1', 'qualified', :now, 1"
                ")"
            ),
            {**ids, "digest": "a" * 64, "mhash": "b" * 64, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO operators ("
                "operator_id, workspace_id, display_name, invited_email, email_key, "
                "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                "setup_state, support_contact, access_epoch, revision, created_at, updated_at"
                ") VALUES ("
                ":operator_id, :workspace_id, 'Demo Op', 'op@example.com', "
                "'firebase:pilot0:op@example.com', 'demo-op', 'firebase:pilot0', 'sub-op', "
                ":policy_id, 'enabled', 'active', 'support@example.com', 2, 1, :now, :now"
                ")"
            ),
            {**ids, "policy_id": policy.policy_id, "now": now},
        )
        conn.execute(
            text(
                "INSERT INTO component_deployments ("
                "component_deployment_id, deployment_id, component, scope_kind, operator_id, "
                "workspace_id, desired_release_id, observed_release_id, state, observation_ref, "
                "observed_at, revision"
                ") VALUES ("
                ":comp_id, :deployment_id, 'operator', 'workspace', :operator_id, "
                ":workspace_id, :release_id, :release_id, 'applied', 'obs-1', :now, 1"
                ")"
            ),
            {**ids, "now": now},
        )
    return app_dir, engine, ids


def _make_admin_integrity_app(engine, app_dir: Path, ids: dict[str, str], now: int):
    binding = IdentityBinding(
        deployment_id=ids["deployment_id"],
        scope=WorkspaceScope(operator_id=ids["operator_id"], workspace_id=ids["workspace_id"]),
        binding_id=ids["comp_id"],
        resource_generation=1,
        access_epoch=2,
        assignment_revision=1,
        registered_origin_id=str(uuid4()),
        target_origin="https://demo-op.epmdemo.xyz",
        issuer="identity-epmdemo-v1",
        subject="sub-op",
    )
    seen_admin_op_ids: list[str] = []
    relay_faults: dict[str, Exception | None] = {
        "inspect": None,
        "recheck": None,
        "remediate": ProviderUnavailable(),
    }

    class _FakeRelay:
        def inspect_integrity(self, _oid, _wid, _epoch):
            err = relay_faults.get("inspect")
            if err is not None:
                relay_faults["inspect"] = None
                raise err
            return IntegrityInspection(
                binding=binding,
                status="degraded",
                degraded_modules=({"module": "operator_recovery", "accessMode": "blocked"},),
                backup_ready=True,
                last_point_id="point-1",
                last_verified_at=now,
                observed_at=now,
            )

        def recheck_integrity(self, oid, wid, epoch):
            err = relay_faults.get("recheck")
            if err is not None:
                relay_faults["recheck"] = None
                raise err
            return self.inspect_integrity(oid, wid, epoch)

        def execute_integrity_remediation(self, _oid, _wid, _epoch, **kwargs):
            seen_admin_op_ids.append(kwargs["admin_operation_id"])
            err = relay_faults.get("remediate")
            if err is not None:
                relay_faults["remediate"] = None
                raise err
            return IntegrityRemediationReply(
                binding=binding,
                applied=True,
                action_id=kwargs["action_id"],
                target_id=kwargs["target_id"],
                replayed=False,
                recheck_cleared=True,
                pre_remediation_backup_ref="point-1",
                remaining_degraded_modules=(),
                observed_at=now + 1000,
            )

    class _FakeSessions:
        def authenticate(self, _cookie, *, sensitive=False):
            _ = sensitive
            return SimpleNamespace(
                principal_id=ids["principal_id"],
                managed_session_id=str(uuid4()),
                mfa_verified_at=now - 10_000,
            )

        def csrf_token(self, _cookie) -> str:
            return "tok"

    control = AdminControlService(
        engine,
        clock=lambda: now,
        issuer="firebase:pilot0",
        application_directory=app_dir,
        integrity_relay=_FakeRelay(),
    )
    app = FastAPI()

    async def _read_body(request):
        return await request.json()

    app.include_router(
        build_admin_lite_router(
            control,
            _FakeSessions(),
            read_cookie=lambda _req, _name: "cookie",
            read_body=_read_body,
        )
    )
    return app, control, seen_admin_op_ids, relay_faults


def test_admin_api_integrity_endpoints_persist_operations_retry_and_list_projection(
    tmp_path: Path,
) -> None:
    now = 1_700_000_000_000
    app_dir, engine, ids = _seed_admin_integrity_db(tmp_path, now)
    operator_id = ids["operator_id"]
    app, _control, seen_admin_op_ids, _faults = _make_admin_integrity_app(engine, app_dir, ids, now)
    headers = {"X-CSRF-Token": "tok"}
    try:
        with TestClient(app) as client:
            chk = client.post(
                f"/api/admin/operators/{operator_id}/integrity/check", headers=headers
            )
            assert chk.status_code == HTTPStatus.OK, chk.text
            listed = client.get("/api/admin/operators")
            assert listed.status_code == HTTPStatus.OK, listed.text
            assert listed.json()["directory"]["data"]["items"][0]["degraded_modules"] == [
                "operator_recovery"
            ]

            body = {
                "actionId": "operator.reconcile_or_quarantine_recovery_record",
                "targetId": str(uuid4()),
                "expectedTargetRevision": 2,
                "expectedFindingDigest": "a" * 64,
                "approvalReason": "Approved quarantine",
                "consentReference": "ticket-900",
                "idempotencyKey": str(uuid4()),
            }
            first = client.post(
                f"/api/admin/operators/{operator_id}/integrity/remediate",
                json=body,
                headers=headers,
            )
            assert first.status_code == HTTPStatus.SERVICE_UNAVAILABLE, first.text
            assert first.json()["state"] == "unknown"
            first_op_id = first.json()["adminOperationId"]
            with engine.connect() as conn:
                persisted_state = conn.execute(
                    text("SELECT state FROM main.operations WHERE operation_id = :op_id"),
                    {"op_id": first_op_id},
                ).scalar_one()
            assert persisted_state == "unknown"

            second = client.post(
                f"/api/admin/operators/{operator_id}/integrity/remediate",
                json=body,
                headers=headers,
            )
            assert second.status_code == HTTPStatus.OK, second.text
            assert second.json()["adminOperationId"] == first_op_id
            assert seen_admin_op_ids == [first_op_id, first_op_id]

            listed_after = client.get("/api/admin/operators")
            assert listed_after.status_code == HTTPStatus.OK
            assert listed_after.json()["directory"]["data"]["items"][0]["degraded_modules"] == []

            third = client.post(
                f"/api/admin/operators/{operator_id}/integrity/remediate",
                json=body,
                headers=headers,
            )
            assert third.status_code == HTTPStatus.OK
            assert third.json()["replayed"] is True
            assert len(seen_admin_op_ids) == EXPECTED_DISPATCH_CALLS

            conflict = client.post(
                f"/api/admin/operators/{operator_id}/integrity/remediate",
                json={**body, "targetId": str(uuid4())},
                headers=headers,
            )
            assert conflict.status_code == HTTPStatus.CONFLICT
    finally:
        engine.dispose()


def test_admin_api_integrity_relay_faults_and_stale_completion_guard(
    tmp_path: Path,
) -> None:
    now = 1_700_000_000_000
    app_dir, engine, ids = _seed_admin_integrity_db(tmp_path, now)
    operator_id = ids["operator_id"]
    app, control, seen_admin_op_ids, relay_faults = _make_admin_integrity_app(
        engine, app_dir, ids, now
    )
    headers = {"X-CSRF-Token": "tok"}
    try:
        with TestClient(app) as client:
            relay_faults["inspect"] = ProviderUnavailable()
            unavail_inspect = client.get(f"/api/admin/operators/{operator_id}/integrity")
            assert unavail_inspect.status_code == HTTPStatus.SERVICE_UNAVAILABLE
            assert unavail_inspect.json()["code"] == "integrity_relay_unavailable"

            relay_faults["recheck"] = ProviderDenied()
            denied_recheck = client.post(
                f"/api/admin/operators/{operator_id}/integrity/check", headers=headers
            )
            assert denied_recheck.status_code == HTTPStatus.CONFLICT
            assert denied_recheck.json()["code"] == "integrity_relay_denied"

            relay_faults["remediate"] = ProviderDenied()
            denied_body = {
                "actionId": "operator.reconcile_or_quarantine_recovery_record",
                "targetId": str(uuid4()),
                "expectedTargetRevision": 2,
                "expectedFindingDigest": "a" * 64,
                "approvalReason": "Approved quarantine",
                "consentReference": "ticket-901",
                "idempotencyKey": str(uuid4()),
            }
            denied = client.post(
                f"/api/admin/operators/{operator_id}/integrity/remediate",
                json=denied_body,
                headers=headers,
            )
            assert denied.status_code == HTTPStatus.CONFLICT, denied.text
            assert denied.json()["code"] == "integrity_relay_denied"
            denied_op_id = denied.json()["adminOperationId"]
            with engine.connect() as conn:
                denied_state = conn.execute(
                    text("SELECT state FROM main.operations WHERE operation_id = :op_id"),
                    {"op_id": denied_op_id},
                ).scalar_one()
                audit_before = conn.execute(
                    text("SELECT COUNT(*) FROM main.admin_audit WHERE operation_id = :op_id"),
                    {"op_id": denied_op_id},
                ).scalar_one()
            assert denied_state == "failed"

            # Retrying a terminal failed ProviderDenied operation replays 409 without re-dispatch.
            dispatch_count_before_replay = len(seen_admin_op_ids)
            denied_replay = client.post(
                f"/api/admin/operators/{operator_id}/integrity/remediate",
                json=denied_body,
                headers=headers,
            )
            assert denied_replay.status_code == HTTPStatus.CONFLICT, denied_replay.text
            assert denied_replay.json()["replayed"] is True
            assert denied_replay.json()["code"] == "integrity_relay_denied"
            assert len(seen_admin_op_ids) == dispatch_count_before_replay

            # Stale completion against an advanced operation must return False and skip audit.
            stale_applied = control.complete_integrity_remediation(
                AdminAuthority(
                    deployment_id=ids["deployment_id"],
                    principal_id=ids["principal_id"],
                    identity_proof_ref="admin-session:test",
                    mfa_verified_at=now - 10_000,
                ),
                IntegrityRemediationCompletion(
                    operation_id=denied_op_id,
                    expected_revision=1,
                    operator_id=operator_id,
                    workspace_id=ids["workspace_id"],
                    access_epoch=2,
                    outcome_state="unknown",
                    error_code="integrity_relay_unknown",
                    consent_reference="ticket-901",
                ),
            )
            assert stale_applied is False
            with engine.connect() as conn:
                audit_after = conn.execute(
                    text("SELECT COUNT(*) FROM main.admin_audit WHERE operation_id = :op_id"),
                    {"op_id": denied_op_id},
                ).scalar_one()
            assert audit_after == audit_before
    finally:
        engine.dispose()
