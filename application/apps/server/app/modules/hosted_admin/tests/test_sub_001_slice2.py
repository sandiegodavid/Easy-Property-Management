"""SUB-001 Slice 2 tests: crash-released guard, durable dispatch, reconciliation, and standalone."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.bootstrap.api import create_app
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.application.standalone_policy import (
    HostedEntitlementUnavailableError,
    StandaloneUnlimitedPolicy,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_admin.infrastructure.admin_control import AdminControlService
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    UNMETERED_STORAGE_MODE,
    bootstrap_workspace_policies,
)
from app.modules.hosted_admin.infrastructure.policy_dispatch import (
    AdminPolicyDispatcher,
    PolicyDispatchRequest,
    PolicyMaintenanceDeferredError,
    SourceLifecyclePolicyTransport,
    TransportResponseLostError,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.authority import AdminAuthority, ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent, SemanticConflict
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.modules.hosted_access.infrastructure.entitlement_policy import (
    resolve_hosted_effective_policy,
)
from app.platform.hosted_schema import initialize_store, validate_schema
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import (
    FileWorkspaceGuard,
    WorkspaceGuardContentionError,
    WorkspaceGuardUnavailableError,
)

APPLICATION = Path(__file__).resolve().parents[6]
DEPLOYMENT_ID = "00000000-0000-4000-8000-000000002101"
OPERATOR_ID = "00000000-0000-4000-8000-000000002102"
WORKSPACE_ID = "00000000-0000-4000-8000-000000002103"
BINDING_ID = "00000000-0000-4000-8000-000000002104"
ASSIGNMENT_ID = "00000000-0000-4000-8000-000000002105"
ORIGIN_ID = "00000000-0000-4000-8000-000000002106"
PRINCIPAL_ID = "00000000-0000-4000-8000-000000002107"
RELEASE_ID = "00000000-0000-4000-8000-000000002108"
SESSION_ID = "00000000-0000-4000-8000-000000002109"
MANAGED_SESSION_ID = "00000000-0000-4000-8000-000000002110"
NOW = 1_760_100_000_000
ISSUER = "firebase:sub001-s2"
EMAIL_KEY = f"{ISSUER}:operator@example.invalid"


def _setup_stores(tmp_path: Path):
    admin_dir = tmp_path / "admin-priv"
    access_dir = tmp_path / "access-priv"
    admin_dir.mkdir(mode=0o700)
    access_dir.mkdir(mode=0o700)
    admin_db = admin_dir / "admin.sqlite"
    access_db = access_dir / "access.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=APPLICATION)
    initialize_store(HostedStore.HOSTED_ACCESS, access_db, application_directory=APPLICATION)

    admin_engine = create_sqlite_engine(admin_db)
    access_engine = create_sqlite_engine(access_db)

    with immediate_transaction(admin_engine) as conn:
        conn.execute(
            text(
                "INSERT INTO main.control_meta "
                "(id, deployment_id, public_base_domain, login_origin, "
                "registry_generation, created_at) "
                "VALUES (1, :dep, 'epmdemo.xyz', 'https://login.epmdemo.xyz', 1, :now)"
            ),
            {"dep": DEPLOYMENT_ID, "now": NOW},
        )
        policies = bootstrap_workspace_policies(
            conn, created_at=NOW, application_directory=APPLICATION, include_test_commercial=True
        )
        pilot = policies["pilot:v1"][0]
        starter = policies["starter:v1"][0]
        growth = policies["growth:v1"][0]
        conn.execute(
            text(
                "INSERT INTO main.admin_principals "
                "(principal_id, issuer, subject, enabled, session_generation, revision, created_at) "
                "VALUES (:pid, :iss, 'admin-sub', 1, 1, 1, :now)"
            ),
            {"pid": PRINCIPAL_ID, "iss": ISSUER, "now": NOW},
        )
        conn.execute(
            text(
                "INSERT INTO main.managed_identity_sessions "
                "(managed_session_id, cookie_hash, purpose, operator_id, issuer, subject, "
                "email_key, method, authenticated_at, mfa_verified_at, provider_valid_until, "
                "remembered_until, revocation_checked_at, revocation_valid_until, "
                "issued_at, revoked_at, revision) "
                "VALUES (:msid, :ck, 'admin', NULL, :iss, 'admin-sub', 'admin@epmdemo.xyz', "
                "'google_totp', :now, :now, :exp, :exp, :now, :rev_exp, :now, NULL, 1)"
            ),
            {
                "msid": MANAGED_SESSION_ID,
                "ck": "e" * 64,
                "iss": ISSUER,
                "now": NOW,
                "exp": NOW + 28_800_000,
                "rev_exp": NOW + 300_000,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.admin_sessions "
                "(session_hash, principal_id, csrf_hash, generation, authenticated_at, "
                "mfa_verified_at, expires_at, last_seen_at, revoked_at, managed_session_id, "
                "managed_valid_until, revocation_valid_until) "
                "VALUES (:sh, :pid, :ch, 1, :now, :now, :exp, :now, NULL, :msid, :exp, :rev_exp)"
            ),
            {
                "sh": "a" * 64,
                "ch": "b" * 64,
                "pid": PRINCIPAL_ID,
                "now": NOW,
                "exp": NOW + 28_800_000,
                "rev_exp": NOW + 300_000,
                "msid": MANAGED_SESSION_ID,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.qualified_releases ("
                "release_id, component, artifact_kind, artifact_digest, artifact_ref, "
                "compatibility_manifest_ref, compatibility_manifest_sha256, "
                "business_schema_revision, access_schema_revision, recovery_schema_revision, "
                "qualification_ref, state, qualified_at, revision"
                ") VALUES ("
                ":rid, 'operator', 'oci_image', :dig, 'img:v1', 'man:v1', :dig, "
                "'biz_1', 'access_0001_initial', 'recovery_0001_initial', 'qual:v1', "
                "'qualified', :now, 1)"
            ),
            {"rid": RELEASE_ID, "dig": "c" * 64, "now": NOW},
        )
        conn.execute(
            text(
                "INSERT INTO main.operators ("
                "operator_id, workspace_id, display_name, invited_email, email_key, "
                "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
                "setup_state, support_contact, access_epoch, revision, created_at, updated_at"
                ") VALUES ("
                ":op, :ws, 'Slice2 Op', 'operator@example.invalid', :email, 'slice2-op', "
                ":iss, 'sub-op-1', :pid, 'enabled', 'active', 'support@epmdemo.xyz', "
                "1, 1, :now, :now)"
            ),
            {
                "op": OPERATOR_ID,
                "ws": WORKSPACE_ID,
                "email": EMAIL_KEY,
                "iss": ISSUER,
                "pid": pilot.policy_id,
                "now": NOW,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.component_deployments ("
                "component_deployment_id, deployment_id, component, scope_kind, "
                "operator_id, workspace_id, desired_release_id, observed_release_id, "
                "operation_id, state, observation_ref, observed_at, revision"
                ") VALUES ("
                ":cd, :dep, 'operator', 'workspace', :op, :ws, :rid, :rid, "
                "NULL, 'applied', 'obs:1', :now, 1)"
            ),
            {
                "cd": ASSIGNMENT_ID,
                "dep": DEPLOYMENT_ID,
                "op": OPERATOR_ID,
                "ws": WORKSPACE_ID,
                "rid": RELEASE_ID,
                "now": NOW,
            },
        )
        conn.execute(
            text(
                "INSERT INTO main.workspace_subscriptions ("
                "operator_id, workspace_id, desired_policy_id, desired_lifecycle, "
                "desired_effective_at, desired_expires_at, desired_assignment_revision, "
                "authorization_basis, dispatch_status, created_at, updated_at, revision"
                ") VALUES (:op,:ws,:pid,'active',:now,NULL,1,'pilot_grant','pending',:now,:now,1)"
            ),
            {"op": OPERATOR_ID, "ws": WORKSPACE_ID, "pid": pilot.policy_id, "now": NOW},
        )

    scope = WorkspaceScope(operator_id=OPERATOR_ID, workspace_id=WORKSPACE_ID)
    binding = IdentityBinding(
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        binding_id=BINDING_ID,
        resource_generation=1,
        assignment_revision=1,
        access_epoch=1,
        registered_origin_id=ORIGIN_ID,
        issuer=ISSUER,
        subject="sub-op-1",
        target_origin="https://slice2-op.epmdemo.xyz",
    )
    guard = FileWorkspaceGuard(access_dir.resolve() / "workspace.guard")

    @contextmanager
    def mutation():
        with immediate_transaction(access_engine) as conn:
            yield conn

    lifecycle = SourceLifecycle(
        access_engine,
        mutation=mutation,
        binding=lambda: binding,
        clock=lambda: NOW,
        workspace_guard=guard,
        active_unit_count=lambda: 0,
    )
    svc_actor = ServiceAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        service="admin",
        authenticated_channel_ref="admin:test",
    )
    init_intent = CommandIntent[InitializeDisabled](
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        kind="initialize_disabled",
        expected_revision=1,
        access_epoch=1,
        payload=InitializeDisabled(
            binding_id=BINDING_ID,
            policy=AdmittedWorkspacePolicy(
                policy_id=pilot.policy_id,
                plan_code="pilot",
                policy_version=1,
                max_units=None,
                storage_mode=UNMETERED_STORAGE_MODE,
                usable_bytes=None,
                subscription_lifecycle="active",
                subscription_effective_at=NOW,
                subscription_expires_at=None,
                policy_revision=1,
                admission_hash="a" * 64,
            ),
            assignment_id=ASSIGNMENT_ID,
        ),
    )
    init = lifecycle.execute(
        svc_actor,
        SourceCommand(
            operation_id=str(uuid4()),
            idempotency_key="init-s2",
            intent=init_intent,
            request_hash=semantic_hash(init_intent),
        ),
        email_key=EMAIL_KEY,
    )
    policy = init.result.applied_policy
    with immediate_transaction(admin_engine) as conn:
        conn.execute(
            text("""UPDATE workspace_subscriptions SET dispatch_status='confirmed',
           effective_policy_id=:policy_id,effective_plan_code=:plan_code,
           effective_policy_version=:policy_version,effective_max_units=:max_units,
           effective_max_members=:max_members,
           effective_storage_mode=:storage_mode,effective_lifecycle=:subscription_lifecycle,
           effective_starts_at=:subscription_effective_at,effective_expires_at=:subscription_expires_at,
           effective_policy_revision=:policy_revision,effective_receipt_ref=:receipt,
           effective_confirmed_at=:now"""),
            policy.model_dump() | dict(receipt=init.result.receipt_ref, now=NOW),
        )
    admin_actor = AdminAuthority(
        deployment_id=DEPLOYMENT_ID,
        principal_id=PRINCIPAL_ID,
        identity_proof_ref="session:" + "a" * 64,
        mfa_verified_at=NOW,
    )
    return {
        "admin_engine": admin_engine,
        "access_engine": access_engine,
        "lifecycle": lifecycle,
        "guard": guard,
        "binding": binding,
        "admin_actor": admin_actor,
        "pilot": pilot,
        "starter": starter,
        "growth": growth,
    }


def test_workspace_guard_rejects_unsafe_paths_recursion_and_missing_guard(tmp_path):
    # Relative path rejected.
    with pytest.raises(WorkspaceGuardUnavailableError):
        with FileWorkspaceGuard(Path("relative.guard")).acquire():
            pass

    # Symlink rejected.
    target = tmp_path.resolve() / "real.guard"
    target.write_text("")
    os.chmod(target, 0o600)
    link = tmp_path.resolve() / "link.guard"
    link.symlink_to(target)
    with pytest.raises(WorkspaceGuardUnavailableError):
        with FileWorkspaceGuard(link).acquire():
            pass

    # Group-readable file rejected.
    wide = tmp_path.resolve() / "wide.guard"
    wide.write_text("")
    os.chmod(wide, 0o644)
    with pytest.raises(WorkspaceGuardUnavailableError):
        with FileWorkspaceGuard(wide).acquire():
            pass

    # Recursive acquisition forbidden.
    guard = FileWorkspaceGuard(tmp_path.resolve() / "ok.guard")
    with guard.acquire():
        with pytest.raises(RuntimeError, match="Recursive"):
            with guard.acquire():
                pass

    # SourceLifecycle rejects apply_policy without a workspace guard.
    env = _setup_stores(tmp_path)
    try:
        unprotected = SourceLifecycle(
            env["access_engine"],
            mutation=env["lifecycle"].mutation,
            binding=env["lifecycle"].binding,
            clock=lambda: NOW,
            workspace_guard=None,
        )
        dispatcher = AdminPolicyDispatcher(env["admin_engine"], clock=lambda: NOW + 100)
        rec = dispatcher.request_policy_change(
            env["admin_actor"],
            PolicyDispatchRequest(
                operator_id=OPERATOR_ID,
                target_policy_id=env["starter"].policy_id,
                lifecycle="active",
                effective_at=NOW + 100,
                expires_at=None,
                authorization_basis="manual_paid",
                operation_id=str(uuid4()),
                idempotency_key="need-guard-1",
                expected_assignment_revision=1,
                binding_id=BINDING_ID,
                resource_generation=1,
                expected_source_revision=1,
            ),
            allow_test_policies=True,
        )
        with pytest.raises(WorkspaceGuardUnavailableError):
            unprotected.execute(
                ServiceAuthority(
                    deployment_id=DEPLOYMENT_ID,
                    scope=WorkspaceScope(operator_id=OPERATOR_ID, workspace_id=WORKSPACE_ID),
                    service="admin",
                    authenticated_channel_ref="admin:test",
                ),
                rec.source_command,
            )
    finally:
        env["admin_engine"].dispose()
        env["access_engine"].dispose()


def test_workspace_guard_multiprocess_mutual_exclusion_and_crash_release(tmp_path):
    lock_path = tmp_path.resolve() / "mp.guard"
    events_path = tmp_path.resolve() / "events.jsonl"
    ready_path = tmp_path.resolve() / "ready.flag"
    env = os.environ | {"PYTHONPATH": str(APPLICATION / "apps/server")}

    # 1. Crash-release: child acquires lock, signals ready, sleeps; parent SIGKILLs child
    # and immediately acquires the guard without blocking.
    crash_script = "\n".join(
        [
            "from pathlib import Path",
            "import time",
            "from app.platform.workspace_guard import FileWorkspaceGuard",
            f"g = FileWorkspaceGuard(Path({str(lock_path)!r}))",
            "with g.acquire():",
            f"    Path({str(ready_path)!r}).write_text('locked')",
            "    time.sleep(30)",
        ]
    )
    proc = subprocess.Popen([sys.executable, "-c", crash_script], env=env)
    try:
        deadline = time.monotonic() + 5.0
        while not ready_path.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ready_path.exists()

        parent_guard = FileWorkspaceGuard(lock_path)
        with pytest.raises(WorkspaceGuardContentionError):
            with parent_guard.acquire(blocking=False):
                pass

        proc.kill()
        proc.wait(timeout=5)

        # Kernel releases flock on SIGKILL; parent acquires immediately.
        with parent_guard.acquire(blocking=False):
            pass
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    # 2. Multiprocess ordering: two processes contend on the guard and record non-overlapping spans.
    worker_script = "\n".join(
        [
            "import json, sys, time",
            "from pathlib import Path",
            "from app.platform.workspace_guard import FileWorkspaceGuard",
            f"g = FileWorkspaceGuard(Path({str(lock_path)!r}))",
            f"log = Path({str(events_path)!r})",
            "wid = sys.argv[1]",
            "with g.acquire(blocking=True, timeout_seconds=5.0):",
            "    start = time.monotonic_ns()",
            "    time.sleep(0.08)",
            "    end = time.monotonic_ns()",
            "    with log.open('a', encoding='utf-8') as f:",
            "        f.write(json.dumps({'worker': wid, 'start': start, 'end': end}) + '\\n')",
        ]
    )
    p1 = subprocess.Popen([sys.executable, "-c", worker_script, "w1"], env=env)
    p2 = subprocess.Popen([sys.executable, "-c", worker_script, "w2"], env=env)
    assert p1.wait(timeout=10) == 0
    assert p2.wait(timeout=10) == 0

    spans = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines()]
    assert len(spans) == 2
    spans.sort(key=lambda item: item["start"])
    assert spans[0]["end"] <= spans[1]["start"]


def test_durable_dispatch_monotonic_revisions_idempotency_receipt_reconcile_and_detail(tmp_path):
    env = _setup_stores(tmp_path)
    clock_val = [NOW + 1000]

    def tick() -> int:
        clock_val[0] += 100
        return clock_val[0]

    try:
        dispatcher = AdminPolicyDispatcher(env["admin_engine"], clock=tick)
        transport = SourceLifecyclePolicyTransport(env["lifecycle"])
        control = AdminControlService(
            env["admin_engine"], issuer=ISSUER, clock=tick, application_directory=APPLICATION
        )

        # 1. Request + deliver Starter v1 (assignment revision 1 -> 2, catalog version stays 1).
        op1_id = str(uuid4())
        req1 = PolicyDispatchRequest(
            operator_id=OPERATOR_ID,
            target_policy_id=env["starter"].policy_id,
            lifecycle="active",
            effective_at=NOW + 1000,
            expires_at=None,
            authorization_basis="manual_paid",
            operation_id=op1_id,
            idempotency_key="apply-starter-1",
            expected_assignment_revision=1,
            binding_id=BINDING_ID,
            resource_generation=1,
            expected_source_revision=1,
        )
        queued = dispatcher.request_policy_change(
            env["admin_actor"], req1, allow_test_policies=True
        )
        assert queued.assignment_revision == 2
        assert queued.dispatch_status == "pending"

        # Admin detail shows previous confirmed Pilot effective policy + pending status.
        detail_pending = control.detail_operator(env["admin_actor"], OPERATOR_ID)
        assert detail_pending.subscription is not None
        assert detail_pending.subscription.dispatch_status == "pending"
        assert detail_pending.subscription.effective_plan_code == "pilot"
        assert detail_pending.subscription.desired_plan_code == "starter"

        # Repeated operation_id resolves BEFORE revision comparisons (assignment rev is now 2).
        replayed = dispatcher.request_policy_change(
            env["admin_actor"], req1, allow_test_policies=True
        )
        assert replayed.operation_id == op1_id
        assert replayed.assignment_revision == 2

        # Changed payload with same operation_id raises SemanticConflict.
        with pytest.raises(SemanticConflict):
            dispatcher.request_policy_change(
                env["admin_actor"],
                req1.model_copy(update={"target_policy_id": env["growth"].policy_id}),
                allow_test_policies=True,
            )

        delivered = dispatcher.deliver_policy_change(op1_id, transport)
        assert delivered.dispatch_status == "confirmed"
        assert delivered.effective_policy_revision == 2
        assert delivered.receipt_ref == f"source-receipt:{op1_id}"

        # Session generation is unchanged for policy-only operations.
        with immediate_transaction(env["access_engine"]) as conn:
            row = conn.execute(text("SELECT * FROM main.access_meta WHERE id=1")).mappings().one()
            assert row["session_generation"] == 1
            assert row["access_epoch"] == 1
            assert row["plan_code"] == "starter"
            assert row["max_units"] == 10
            assert row["policy_revision"] == 2

        detail_confirmed = control.detail_operator(env["admin_actor"], OPERATOR_ID)
        assert detail_confirmed.subscription is not None
        assert detail_confirmed.subscription.dispatch_status == "confirmed"
        assert detail_confirmed.subscription.effective_plan_code == "starter"
        assert detail_confirmed.subscription.effective_max_units == 10
        assert detail_confirmed.subscription.effective_policy_revision == 2

        # 2. Lost response after source commit -> checking -> original-receipt lookup confirms!
        class _DropResponseAfterCommit:
            def apply_policy(self, actor, command):
                transport.apply_policy(actor, command)
                raise TransportResponseLostError("network drop after commit")

            def original_receipt(self, actor, reference):
                return transport.original_receipt(actor, reference)

        op2_id = str(uuid4())
        req2 = PolicyDispatchRequest(
            operator_id=OPERATOR_ID,
            target_policy_id=env["growth"].policy_id,
            lifecycle="active",
            effective_at=NOW + 2000,
            expires_at=None,
            authorization_basis="manual_paid",
            operation_id=op2_id,
            idempotency_key="apply-growth-2",
            expected_assignment_revision=2,
            binding_id=BINDING_ID,
            resource_generation=1,
            expected_source_revision=2,
        )
        queued2 = dispatcher.request_policy_change(
            env["admin_actor"], req2, allow_test_policies=True
        )
        assert queued2.assignment_revision == 3

        uncertain = dispatcher.deliver_policy_change(op2_id, _DropResponseAfterCommit())
        assert uncertain.dispatch_status == "checking"
        detail_checking = control.detail_operator(env["admin_actor"], OPERATOR_ID)
        assert detail_checking.subscription is not None
        assert detail_checking.subscription.dispatch_status == "checking"
        assert detail_checking.subscription.effective_plan_code == "starter"

        reconciled = dispatcher.reconcile_policy_change(op2_id, _DropResponseAfterCommit())
        assert reconciled.dispatch_status == "confirmed"
        assert reconciled.effective_policy_revision == 3
        assert reconciled.receipt_ref == f"source-receipt:{op2_id}"

        assert dispatcher.reconcile_policy_change(op1_id, transport) == delivered

        # 3. Definitive source rejection preserves previous effective policy and marks rejected.
        class _RejectTransport:
            def apply_policy(self, actor, command):
                raise ProviderDenied()

            def original_receipt(self, actor, reference):
                return None

        op3_id = str(uuid4())
        req3 = PolicyDispatchRequest(
            operator_id=OPERATOR_ID,
            target_policy_id=env["pilot"].policy_id,
            lifecycle="active",
            effective_at=NOW + 3000,
            expires_at=None,
            authorization_basis="correction",
            operation_id=op3_id,
            idempotency_key="apply-pilot-reject-3",
            expected_assignment_revision=3,
            binding_id=BINDING_ID,
            resource_generation=1,
            expected_source_revision=3,
        )
        dispatcher.request_policy_change(env["admin_actor"], req3, allow_test_policies=True)
        rejected = dispatcher.deliver_policy_change(op3_id, _RejectTransport())
        assert rejected.dispatch_status == "rejected"
        assert dispatcher.reconcile_policy_change(op3_id, transport) == rejected
        detail_rejected = control.detail_operator(env["admin_actor"], OPERATOR_ID)
        assert detail_rejected.subscription is not None
        assert detail_rejected.subscription.dispatch_status == "rejected"
        assert detail_rejected.subscription.effective_plan_code == "growth"
        assert detail_rejected.subscription.effective_policy_revision == 3
        assert (
            dispatcher.request_policy_change(
                env["admin_actor"], req1, allow_test_policies=True
            ).dispatch_status
            == "confirmed"
        )

        # 4. Active maintenance defers policy changes cleanly.
        with immediate_transaction(env["admin_engine"]) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.operations ("
                    "operation_id, operator_id, component_deployment_id, kind, idempotency_key, "
                    "request_hash, request_json, actor_principal_id, system_actor, "
                    "expected_revision, access_epoch, state, created_at, updated_at, revision"
                    ") VALUES ("
                    ":op, NULL, :cd, 'maintenance_release', 'maint-1', :h, '{}', "
                    ":pid, NULL, 1, NULL, 'running', :now, :now, 1)"
                ),
                {
                    "op": str(uuid4()),
                    "cd": ASSIGNMENT_ID,
                    "h": "d" * 64,
                    "pid": PRINCIPAL_ID,
                    "now": NOW + 4000,
                },
            )
            validate_schema(conn, HostedStore.ADMIN, application_directory=APPLICATION)
        with pytest.raises(PolicyMaintenanceDeferredError):
            dispatcher.request_policy_change(
                env["admin_actor"],
                PolicyDispatchRequest(
                    operator_id=OPERATOR_ID,
                    target_policy_id=env["pilot"].policy_id,
                    lifecycle="active",
                    effective_at=NOW + 5000,
                    expires_at=None,
                    authorization_basis="correction",
                    operation_id=str(uuid4()),
                    idempotency_key="apply-during-maint",
                    expected_assignment_revision=4,
                    binding_id=BINDING_ID,
                    resource_generation=1,
                    expected_source_revision=3,
                ),
                allow_test_policies=True,
            )
    finally:
        env["admin_engine"].dispose()
        env["access_engine"].dispose()


def test_standalone_composition_uses_dedicated_unlimited_policy_and_hosted_never_falls_back(
    tmp_path,
):
    ws_root = tmp_path.resolve() / "local-ws"
    ws_root.mkdir()
    config_path = tmp_path.resolve() / "workspace.json"
    config_path.write_text(json.dumps({"localWorkspacePath": str(ws_root)}), encoding="utf-8")
    service = WorkspaceService(
        LocalConfig(config_path=config_path, workspace_path=ws_root),
        application_directory=APPLICATION,
    )
    service.initialize(in_place=True)

    app = create_app(config_path)
    policy = app.state.entitlement_policy
    assert isinstance(policy, StandaloneUnlimitedPolicy)
    assert policy.mode == "standalone"
    assert policy.plan_code == "local"
    assert policy.max_units is None
    assert policy.is_unlimited is True

    # Hosted policy resolution fails closed on missing/uninitialized access store (never falls back).
    empty_dir = tmp_path.resolve() / "empty-access"
    empty_dir.mkdir(mode=0o700)
    empty_access = empty_dir / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, empty_access, application_directory=APPLICATION)
    empty_engine = create_sqlite_engine(empty_access)
    try:
        with pytest.raises(HostedEntitlementUnavailableError):
            resolve_hosted_effective_policy(empty_engine)
    finally:
        empty_engine.dispose()


@pytest.fixture
def queued_policy(tmp_path):
    env = _setup_stores(tmp_path)
    try:
        dispatcher = AdminPolicyDispatcher(env["admin_engine"], clock=lambda: NOW + 2000)

        def queue(**changes):
            req = PolicyDispatchRequest(
                operator_id=OPERATOR_ID,
                target_policy_id=env["pilot"].policy_id,
                lifecycle="active",
                effective_at=NOW + 1000,
                expires_at=None,
                authorization_basis="correction",
                operation_id=str(uuid4()),
                idempotency_key=str(uuid4()),
                expected_assignment_revision=1,
                binding_id=BINDING_ID,
                resource_generation=1,
                expected_source_revision=1,
            ).model_copy(update=changes)
            dispatcher.request_policy_change(env["admin_actor"], req)
            return req.operation_id

        yield env, dispatcher, SourceLifecyclePolicyTransport(env["lifecycle"]), queue
    finally:
        env["admin_engine"].dispose()
        env["access_engine"].dispose()


@pytest.mark.parametrize("changes", [{"binding_id": str(uuid4())}, {"resource_generation": 99}])
def test_reject_other_assignment(queued_policy, changes):
    env, d, t, queue = queued_policy
    op = queue(**changes)
    assert d.deliver_policy_change(op, t).dispatch_status == "rejected"
    loaded = d._load_dispatch(op)
    assert t.original_receipt(d._service_actor(loaded), loaded.source_command.reference()) is None
    assert resolve_hosted_effective_policy(env["access_engine"]).policy_revision == 1


def test_worker_restart_recovers_commit(queued_policy):
    from app.modules.hosted_admin.infrastructure.policy_worker import PolicyWorker

    env, d, t, queue = queued_policy
    op = queue()
    actor = d._service_actor(d._load_dispatch(op))
    calls = []

    class Relay:
        def inspect_policy(self, scope):
            return inspect_assignment(env)

        def execute_control(self, command, proof):
            calls.append("execute")
            t.apply_policy(actor, command)
            raise TransportResponseLostError()

        def original_control(self, command):
            calls.append("original")
            return t.original_receipt(actor, command.reference())

    for state in ("unknown", "succeeded"):
        worker = PolicyWorker(env["admin_engine"], Relay(), lambda: NOW + 3000)
        assert worker.run_once() == op
        assert d._load_dispatch(op).state == state
    assert calls == ["execute", "original"]


def test_fence_and_delayed_timeout(queued_policy):
    env, d, t, queue = queued_policy
    op = queue()
    with immediate_transaction(env["access_engine"]) as db:
        db.execute(
            text("UPDATE access_meta SET maintenance_operation_id=:id"), dict(id=str(uuid4()))
        )
    assert d.deliver_policy_change(op, t).deferred
    with immediate_transaction(env["access_engine"]) as db:
        db.execute(text("UPDATE access_meta SET maintenance_operation_id=NULL"))
    stale = []

    class Late:
        def apply_policy(self, actor, command):
            stale.append(d._load_dispatch(op))
            t.apply_policy(actor, command)
            assert d.reconcile_policy_change(op, t).dispatch_status == "confirmed"
            raise TimeoutError()

    assert d.deliver_policy_change(op, Late()).dispatch_status == "confirmed"
    newer = queue(
        expected_assignment_revision=2, expected_source_revision=2, effective_at=NOW + 2000
    )
    assert d.deliver_policy_change(newer, t).dispatch_status == "confirmed"
    assert d._finish(stale[0], "unknown").effective_policy_revision == 2
    with env["admin_engine"].connect() as db:
        assert db.execute(
            text("SELECT dispatch_status,effective_policy_revision FROM workspace_subscriptions")
        ).one() == ("confirmed", 3)


def test_bad_receipts_remain_reconcilable(queued_policy):
    env, d, t, queue = queued_policy
    first = queue()
    assert d.deliver_policy_change(first, t).dispatch_status == "confirmed"
    previous = d._load_dispatch(first)
    op = queue(expected_assignment_revision=2, expected_source_revision=2, effective_at=NOW + 2000)

    class Wrong:
        def apply_policy(self, actor, command):
            t.apply_policy(actor, command)
            return t.original_receipt(actor, previous.source_command.reference())

        def original_receipt(self, actor, reference):
            outcome = t.original_receipt(actor, reference)
            altered = outcome.result.applied_policy.model_copy(update={"max_units": 99})
            return outcome.model_copy(
                update={"result": outcome.result.model_copy(update={"applied_policy": altered})}
            )

    assert d.deliver_policy_change(op, Wrong()).dispatch_status == "checking"
    assert d.reconcile_policy_change(op, Wrong()).dispatch_status == "checking"
    assert d.reconcile_policy_change(op, t).effective_policy_revision == 3


def test_live_readers_during_competing_policy_write(queued_policy):
    from concurrent.futures import ThreadPoolExecutor
    from app.modules.hosted_access.infrastructure.entitlement_policy import LiveHostedPolicy

    env, d, t, queue = queued_policy
    engine = env["access_engine"]
    readers = [LiveHostedPolicy(engine), LiveHostedPolicy.from_path(Path(engine.url.database))]
    op = queue()
    script = """from pathlib import Path
from app.platform.workspace_guard import FileWorkspaceGuard
import sys,time
with FileWorkspaceGuard(Path(sys.argv[1])).acquire():
    print('locked',flush=True)
    time.sleep(15)
"""
    with (
        ThreadPoolExecutor(1) as pool,
        subprocess.Popen(
            [sys.executable, "-c", script, str(env["guard"].lock_path)],
            stdout=subprocess.PIPE,
            env=os.environ | {"PYTHONPATH": str(APPLICATION / "apps/server")},
        ) as proc,
    ):
        try:
            assert proc.stdout.readline().strip() == b"locked"
            future = pool.submit(d.deliver_policy_change, op, t)
            with pytest.raises(TimeoutError):
                future.result(timeout=0.25)
            assert [r.policy_revision for r in readers] == [1, 1]
        finally:
            proc.kill()
        assert future.result(timeout=5).dispatch_status == "confirmed"
        assert [r.policy_revision for r in readers] == [2, 2]
    with immediate_transaction(engine) as db:
        db.execute(text("PRAGMA ignore_check_constraints=ON"))
        db.execute(text("UPDATE access_meta SET policy_revision=0"))
        db.execute(text("PRAGMA ignore_check_constraints=OFF"))
    for reader in readers:
        with pytest.raises(HostedEntitlementUnavailableError):
            reader.read()


@pytest.mark.parametrize("missing", ["ready_state", "initial_confirmation"])
def test_policy_admission_requires_both_readiness_signals(queued_policy, missing):
    from app.modules.hosted_admin.infrastructure.policy_dispatch import PolicyDispatchError

    env, _, _, queue = queued_policy
    with immediate_transaction(env["admin_engine"]) as db:
        if missing == "ready_state":
            db.execute(text("UPDATE operators SET setup_state='preparing'"))
        else:
            db.execute(
                text("""UPDATE workspace_subscriptions SET dispatch_status='pending',
                effective_policy_id=NULL,effective_plan_code=NULL,effective_policy_version=NULL,
                effective_max_members=NULL,
                effective_storage_mode=NULL,effective_lifecycle=NULL,effective_starts_at=NULL,
                effective_policy_revision=NULL,effective_receipt_ref=NULL,effective_confirmed_at=NULL""")
            )
    with pytest.raises(PolicyDispatchError) as error:
        queue()
    assert error.value.code == "policy_not_ready"


def inspect_assignment(env):
    from types import SimpleNamespace
    from app.modules.hosted_access.infrastructure.schema_validation import read_policy_snapshot

    with env["access_engine"].connect() as db:
        return SimpleNamespace(
            binding=env["binding"],
            applied_policy=read_policy_snapshot(db),
            policy_receipt=db.scalar(
                text(
                    "SELECT operation_id FROM access_receipts WHERE kind IN ('initialize_binding','apply_policy') ORDER BY source_revision DESC LIMIT 1"
                )
            ),
        )


@pytest.mark.parametrize("same_operation", [True, False])
def test_restored_admin_requires_matching_source_proof(queued_policy, tmp_path, same_operation):
    import sqlite3
    from contextlib import closing
    from unittest.mock import Mock
    from app.modules.hosted_admin.infrastructure.policy_worker import PolicyWorker

    env, d, t, queue = queued_policy
    restored_path = tmp_path.resolve() / "prior.sqlite"
    if same_operation:
        op = queue()
    with (
        closing(sqlite3.connect(env["admin_engine"].url.database)) as src,
        closing(sqlite3.connect(restored_path)) as dst,
    ):
        src.backup(dst)
    if not same_operation:
        op = queue()
    assert d.deliver_policy_change(op, t).dispatch_status == "confirmed"
    env["access_engine"].dispose()
    restored = create_sqlite_engine(restored_path)
    try:
        source = Mock()
        source.inspect_policy.return_value = inspect_assignment(env)
        actor = d._service_actor(d._load_dispatch(op))
        source.original_control.side_effect = lambda command: t.original_receipt(
            actor, command.reference()
        )
        worker = PolicyWorker(restored, source, lambda: NOW + 4000)
        if not same_operation:
            request = PolicyDispatchRequest(
                operator_id=OPERATOR_ID,
                target_policy_id=env["pilot"].policy_id,
                lifecycle="active",
                effective_at=NOW + 3000,
                expires_at=None,
                authorization_basis="correction",
                operation_id=str(uuid4()),
                idempotency_key=str(uuid4()),
                expected_assignment_revision=1,
                binding_id=BINDING_ID,
                resource_generation=1,
                expected_source_revision=2,
            )
            op = worker.dispatcher.request_policy_change(env["admin_actor"], request).operation_id
        assert worker.run_once() == op
        source.execute_control.assert_not_called()
        with restored.connect() as db:
            assert db.execute(
                text(
                    "SELECT dispatch_status,effective_policy_revision FROM workspace_subscriptions"
                )
            ).one() == (("confirmed", 2) if same_operation else ("checking", 1))
    finally:
        restored.dispose()


@pytest.mark.parametrize("update", ["policy_revision=1", "subscription_effective_at=1"])
def test_startup_rejects_policy_drift_from_retained_receipt(queued_policy, update):
    from app.platform.hosted_schema import validate_schema, HostedSchemaError

    env, d, t, queue = queued_policy
    assert d.deliver_policy_change(queue(), t).dispatch_status == "confirmed"
    with immediate_transaction(env["access_engine"]) as db:
        db.execute(text("UPDATE access_meta SET " + update))
    env["access_engine"].dispose()
    with env["access_engine"].begin() as db, pytest.raises(HostedSchemaError):
        validate_schema(db, HostedStore.HOSTED_ACCESS, application_directory=APPLICATION)


def test_missing_subscription_field_blocks_reopen(queued_policy):
    from app.platform.hosted_schema import HostedSchemaError

    env, _, _, _ = queued_policy
    engine = env["access_engine"]
    with immediate_transaction(engine) as db:
        db.exec_driver_sql("ALTER TABLE access_meta RENAME COLUMN max_units TO missing_limit")
    engine.dispose()
    with pytest.raises(HostedSchemaError):
        initialize_store(
            HostedStore.HOSTED_ACCESS, Path(engine.url.database), application_directory=APPLICATION
        )


@pytest.mark.parametrize("rebind", [False, True])
@pytest.mark.parametrize("delivery", ["committed", "before_delivery", "timeout_before_commit"])
def test_policy_ack_after_epoch_change(queued_policy, rebind, delivery):
    from app.modules.hosted_admin.infrastructure.policy_worker import PolicyWorker
    from app.modules.hosted_access.application.source_contracts import Disable, Rebind
    from app.modules.hosted_access.tests.test_handoff import command_for

    env, d, t, queue = queued_policy
    lifecycle = env["lifecycle"]
    lifecycle.binding = lambda: env["binding"]
    op = queue()
    actor = d._service_actor(d._load_dispatch(op))
    writes = []

    class Relay:
        def inspect_policy(self, scope):
            assert scope == env["binding"].scope
            return inspect_assignment(env)

        def execute_control(self, command, proof):
            if command.operation_id == op and delivery == "timeout_before_commit":
                raise TransportResponseLostError()
            writes.append(command.operation_id)
            result = t.apply_policy(actor, command)
            if command.operation_id == op:
                raise TransportResponseLostError()
            return result

        def original_control(self, command):
            return t.original_receipt(actor, command.reference())

    worker = PolicyWorker(env["admin_engine"], Relay(), lambda: NOW + 3000)
    if delivery != "before_delivery":
        worker.run_once()
        assert d._load_dispatch(op).state == "unknown"
    env["binding"] = env["binding"].model_copy(update={"access_epoch": 2, "assignment_revision": 2})
    lifecycle.execute(actor, command_for(lifecycle, Disable(reason="operator-request")))
    if rebind:
        env["binding"] = env["binding"].model_copy(
            update={
                "access_epoch": 3,
                "assignment_revision": 3,
                "binding_id": str(uuid4()),
                "resource_generation": 2,
                "subject": "new-user",
            }
        )
        from unittest.mock import Mock
        from app.modules.hosted_access.infrastructure.source_lifecycle import LifecycleProof

        lifecycle.proof_owner = Mock()
        lifecycle.proof_owner.verify.side_effect = lambda command, binding: LifecycleProof(
            binding, command.request_hash, NOW + 1000, EMAIL_KEY
        )
        lifecycle.execute(
            actor,
            command_for(
                lifecycle,
                Rebind(
                    assignment_id=ASSIGNMENT_ID,
                    assignment_revision=3,
                    verified_identity_hash="a" * 64,
                    expected_session_generation=2,
                ),
            ),
        )
    current = env["binding"]
    with immediate_transaction(env["admin_engine"]) as db:
        db.execute(
            text("UPDATE operators SET access_epoch=:epoch,desired_access='disabled'"),
            dict(epoch=current.access_epoch),
        )
    worker.run_once()
    if delivery == "before_delivery":
        worker.run_once()
    committed = delivery == "committed"
    assert d._load_dispatch(op).state == ("succeeded" if committed else "failed")
    expected_writes = [op] if committed else []
    assert writes == expected_writes
    with env["admin_engine"].connect() as db:
        assert db.scalar(text("SELECT effective_policy_revision FROM workspace_subscriptions")) == (
            2 if committed else 1
        )
    correction = queue(
        expected_assignment_revision=2,
        expected_source_revision=current.access_epoch + int(committed),
        binding_id=current.binding_id,
        resource_generation=current.resource_generation,
        effective_at=NOW + 3000,
    )
    worker.run_once()
    assert d._load_dispatch(correction).state == "succeeded"
    assert writes == [*expected_writes, correction]
    with env["access_engine"].connect() as db:
        assert db.execute(
            text(
                "SELECT access_epoch,binding_id,effective_access,session_generation,policy_revision FROM access_meta"
            )
        ).one() == (current.access_epoch, current.binding_id, "disabled", current.access_epoch, 3)


@pytest.mark.parametrize("receipt", [None, "unrelated"])
def test_newer_epoch_requires_prior_assignment_proof(queued_policy, receipt):
    from unittest.mock import Mock
    from app.modules.hosted_admin.infrastructure.policy_worker import PolicyWorker

    env, dispatcher, _, queue = queued_policy
    op = queue()
    source = Mock()
    current = inspect_assignment(env)
    current.binding = current.binding.model_copy(update={"access_epoch": 2})
    current.policy_receipt = receipt
    source.inspect_policy.return_value = current
    source.original_control.return_value = None
    worker = PolicyWorker(env["admin_engine"], source, lambda: NOW + 3000)
    worker.run_once()
    worker.run_once()
    source.original_control.assert_called_once()
    source.execute_control.assert_not_called()
    assert dispatcher._load_dispatch(op).state == "unknown"


def test_missing_initial_receipt_fails_restore_and_audit(queued_policy, tmp_path):
    from app.platform.hosted_schema import validate_schema, HostedSchemaError
    from app.workspace_audit import _check_admin_assignment_rows

    env, _, _, _ = queued_policy
    empty = tmp_path.resolve() / "partial"
    empty.mkdir(mode=0o700)
    path = empty / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, path, application_directory=APPLICATION)
    engine = create_sqlite_engine(path)
    try:
        with env["access_engine"].connect() as db:
            meta = dict(db.execute(text("SELECT * FROM access_meta")).mappings().one())
        with immediate_transaction(engine) as db:
            db.execute(
                text("INSERT INTO access_meta VALUES (" + ",".join(":" + k for k in meta) + ")"),
                meta,
            )
        with engine.begin() as db, pytest.raises(HostedSchemaError):
            validate_schema(db, HostedStore.HOSTED_ACCESS, application_directory=APPLICATION)
        with env["admin_engine"].connect() as db:
            assert _check_admin_assignment_rows(db, meta).reason == "policy_receipt_mismatch"
    finally:
        engine.dispose()
