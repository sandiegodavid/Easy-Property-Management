"""SUB-001 Slice 1 contract tests: catalog, subscriptions, access messages, and hosted audit."""

from __future__ import annotations

from contextlib import contextmanager
import importlib.util
from pathlib import Path
import sqlite3
import sys
from uuid import UUID, uuid4

from pydantic import ValidationError
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.host_agent.application.assignment_contracts import Assignment
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.infrastructure.schema_store import record_initial_binding
from app.modules.hosted_access.application.source_contracts import (
    initialization_id,
    AdmittedWorkspacePolicy,
    AppliedPolicySnapshot,
    ApplyPolicy,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.infrastructure.claim_grant import GrantOwner
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    UNMETERED_STORAGE_MODE,
    WorkspacePolicy,
    bootstrap_pilot_v1_policy,
    bootstrap_workspace_policies,
    pilot_v1_policy_id,
    seed_workspace_policy,
)
from app.modules.hosted_admin.infrastructure.provisioning_admission import ProvisioningIntent
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import HostedSchemaError, initialize_store, validate_schema
from app.platform.schema_resources import HostedStore
from app.platform.workspace_guard import FileWorkspaceGuard
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.workspace_audit import audit, audit_hosted_assignment

APPLICATION = Path(__file__).resolve().parents[6]
DEPLOYMENT_ID = "00000000-0000-4000-8000-000000000901"
OPERATOR_ID = "00000000-0000-4000-8000-000000000902"
WORKSPACE_ID = "00000000-0000-4000-8000-000000000903"
BINDING_ID = "00000000-0000-4000-8000-000000000904"
ASSIGNMENT_ID = "00000000-0000-4000-8000-000000000905"
ORIGIN_ID = "00000000-0000-4000-8000-000000000906"
NOW = 1_760_000_000_000
ISSUER = "firebase:pilot-sub001"
EMAIL_KEY = f"{ISSUER}:operator@example.invalid"


def _init_admin_db(tmp_path: Path) -> Path:
    private = tmp_path / "admin-private"
    private.mkdir(mode=0o700)
    db_path = private / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, db_path, application_directory=APPLICATION)
    engine = create_sqlite_engine(db_path)
    try:
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.control_meta "
                    "(id, deployment_id, public_base_domain, login_origin, "
                    "registry_generation, created_at) "
                    "VALUES (1, :dep, 'epmdemo.xyz', 'https://login.epmdemo.xyz', 1, :now)"
                ),
                {"dep": DEPLOYMENT_ID, "now": NOW},
            )
    finally:
        engine.dispose()
    return db_path


def _init_access_db(tmp_path: Path) -> Path:
    private = tmp_path / "access-private"
    private.mkdir(mode=0o700)
    db_path = private / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, db_path, application_directory=APPLICATION)
    return db_path


def _seed_operator(conn, *, policy_id: str) -> None:
    conn.execute(
        text(
            "INSERT INTO main.operators ("
            "operator_id, workspace_id, display_name, invited_email, email_key, "
            "workspace_slug, issuer, subject, desired_policy_id, desired_access, "
            "setup_state, support_contact, access_epoch, revision, created_at, updated_at"
            ") VALUES ("
            ":op, :ws, 'Pilot Op', 'operator@example.invalid', :email, "
            "'pilot-sub001', :issuer, NULL, :pol, 'enabled', "
            "'pending', 'support@epmdemo.xyz', 1, 1, :now, :now"
            ")"
        ),
        {
            "op": OPERATOR_ID,
            "ws": WORKSPACE_ID,
            "email": EMAIL_KEY,
            "issuer": ISSUER,
            "pol": policy_id,
            "now": NOW,
        },
    )


def test_catalog_bootstrap_is_idempotent_and_rejects_conflicting_reseeds(tmp_path):
    admin_db = _init_admin_db(tmp_path)
    engine = create_sqlite_engine(admin_db)
    try:
        with immediate_transaction(engine) as conn:
            seeded = bootstrap_workspace_policies(
                conn, created_at=NOW, application_directory=APPLICATION
            )
            assert set(seeded) == {
                "pilot:v1",
                "trial:v1",
                "starter:v1",
                "growth:v1",
                "professional:v1",
                "business:v1",
            }
            assert all(inserted for _, inserted in seeded.values())
            assert seeded["pilot:v1"][0].max_units is None
            assert seeded["pilot:v1"][0].is_test_only == 0
            for key in ("trial:v1", "starter:v1", "growth:v1", "professional:v1", "business:v1"):
                policy, _ = seeded[key]
                assert policy.max_units is not None and policy.max_units > 0
                assert policy.is_test_only == 1

            # Second bootstrap is idempotent.
            again = bootstrap_workspace_policies(
                conn, created_at=NOW + 5000, application_directory=APPLICATION
            )
            assert all(not inserted for _, inserted in again.values())

            # Conflicting reseed on same (plan_code, policy_version) is rejected.
            conflicting = WorkspacePolicy(
                policy_id=seeded["starter:v1"][0].policy_id,
                plan_code="starter",
                policy_version=1,
                max_units=15,
                storage_mode=UNMETERED_STORAGE_MODE,
                usable_bytes=None,
                backup_interval_seconds=86_400,
                retained_nightly_points=7,
                keep_warm=1,
                is_test_only=1,
                created_at=NOW,
            )
            with pytest.raises(HostedSchemaError):
                seed_workspace_policy(conn, conflicting, application_directory=APPLICATION)
    finally:
        engine.dispose()


def test_catalog_and_subscription_ddl_reject_invalid_combinations_dates_and_duplicates(tmp_path):
    admin_db = _init_admin_db(tmp_path)
    engine = create_sqlite_engine(admin_db)
    try:
        with immediate_transaction(engine) as conn:
            pilot, _ = bootstrap_pilot_v1_policy(
                conn, created_at=NOW, application_directory=APPLICATION
            )
            _seed_operator(conn, policy_id=pilot.policy_id)

        # Invalid unlimited combinations & removed storage/plan values rejected by DDL.
        bad_policies = [
            ("free", 1, None, "unmetered_fair_use", None, 0),
            ("pilot", 2, 10, "unmetered_fair_use", None, 0),
            ("starter", 1, None, "unmetered_fair_use", None, 1),
            ("starter", 1, 10, "unit_limited", None, 1),
            ("starter", 1, 10, "unmetered_fair_use", 50_000_000, 1),
        ]
        for plan, ver, max_u, mode, usable, test_only in bad_policies:
            with pytest.raises(IntegrityError):
                with immediate_transaction(engine) as conn:
                    conn.execute(
                        text(
                            "INSERT INTO main.workspace_policies ("
                            "policy_id, plan_code, policy_version, max_units, storage_mode, "
                            "usable_bytes, backup_interval_seconds, retained_nightly_points, "
                            "keep_warm, is_test_only, created_at"
                            ") VALUES ("
                            ":pid, :plan, :ver, :max_u, :mode, :usable, 86400, 7, 1, :t, :now)"
                        ),
                        {
                            "pid": str(uuid4()),
                            "plan": plan,
                            "ver": ver,
                            "max_u": max_u,
                            "mode": mode,
                            "usable": usable,
                            "t": test_only,
                            "now": NOW,
                        },
                    )

        # Invalid expiry date (<= effective_at) rejected on workspace_subscriptions.
        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.workspace_subscriptions ("
                        "operator_id, workspace_id, desired_policy_id, desired_lifecycle, "
                        "desired_effective_at, desired_expires_at, desired_assignment_revision, "
                        "authorization_basis, dispatch_status, created_at, updated_at, revision"
                        ") VALUES ("
                        ":op, :ws, :pol, 'active', :now, :now, 1, 'pilot_grant', 'pending', "
                        ":now, :now, 1)"
                    ),
                    {"op": OPERATOR_ID, "ws": WORKSPACE_ID, "pol": pilot.policy_id, "now": NOW},
                )

        # Valid subscription row succeeds, and duplicate assignment is rejected.
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.workspace_subscriptions ("
                    "operator_id, workspace_id, desired_policy_id, desired_lifecycle, "
                    "desired_effective_at, desired_expires_at, desired_assignment_revision, "
                    "authorization_basis, dispatch_status, created_at, updated_at, revision"
                    ") VALUES ("
                    ":op, :ws, :pol, 'active', :now, NULL, 1, 'pilot_grant', 'pending', "
                    ":now, :now, 1)"
                ),
                {"op": OPERATOR_ID, "ws": WORKSPACE_ID, "pol": pilot.policy_id, "now": NOW},
            )
            validate_schema(conn, HostedStore.ADMIN, application_directory=APPLICATION)

        with pytest.raises(IntegrityError):
            with immediate_transaction(engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO main.workspace_subscriptions ("
                        "operator_id, workspace_id, desired_policy_id, desired_lifecycle, "
                        "desired_effective_at, desired_expires_at, desired_assignment_revision, "
                        "authorization_basis, dispatch_status, created_at, updated_at, revision"
                        ") VALUES ("
                        ":op, :ws, :pol, 'active', :now, NULL, 2, 'pilot_grant', 'pending', "
                        ":now, :now, 1)"
                    ),
                    {"op": OPERATOR_ID, "ws": WORKSPACE_ID, "pol": pilot.policy_id, "now": NOW},
                )
    finally:
        engine.dispose()


def test_omitted_max_units_is_rejected_distinctly_from_explicit_null():
    base = {
        "policy_id": str(uuid4()),
        "plan_code": "pilot",
        "policy_version": 1,
        "storage_mode": "unmetered_fair_use",
        "usable_bytes": None,
        "subscription_lifecycle": "active",
        "subscription_effective_at": NOW,
        "subscription_expires_at": None,
        "policy_revision": 1,
        "admission_hash": "a" * 64,
    }
    # Omitted max_units must fail even for Pilot (never decoded as unlimited).
    with pytest.raises(ValidationError):
        AdmittedWorkspacePolicy.model_validate(base)
    with pytest.raises(ValidationError):
        ApplyPolicy.model_validate(dict(base, binding_id=BINDING_ID, resource_generation=1))

    # Explicit null succeeds for Pilot, fails for finite plans.
    admitted = AdmittedWorkspacePolicy.model_validate(base | {"max_units": None})
    assert admitted.max_units is None
    with pytest.raises(ValidationError):
        AdmittedWorkspacePolicy.model_validate(base | {"plan_code": "starter", "max_units": None})

    # Finite plan with positive max_units succeeds.
    starter = ApplyPolicy.model_validate(
        dict(base, binding_id=BINDING_ID, resource_generation=1)
        | {"plan_code": "starter", "max_units": 10}
    )
    assert starter.max_units == 10

    # Invalid dates and removed storage_mode rejected.
    with pytest.raises(ValidationError):
        ApplyPolicy.model_validate(
            dict(base, binding_id=BINDING_ID, resource_generation=1)
            | {"max_units": None, "subscription_expires_at": NOW}
        )
    with pytest.raises(ValidationError):
        ApplyPolicy.model_validate(
            dict(base, binding_id=BINDING_ID, resource_generation=1)
            | {"max_units": None, "storage_mode": "unit_limited"}
        )


def test_outer_provisioning_contracts_require_explicit_subscription_terms():
    base_assignment = {
        "deployment_id": DEPLOYMENT_ID,
        "operator_id": OPERATOR_ID,
        "workspace_id": WORKSPACE_ID,
        "operation_id": str(uuid4()),
        "component_deployment_id": ASSIGNMENT_ID,
        "policy_id": pilot_v1_policy_id(DEPLOYMENT_ID),
        "plan_code": "pilot",
        "policy_version": 1,
        "max_units": None,
        "storage_mode": UNMETERED_STORAGE_MODE,
        "subscription_lifecycle": "active",
        "subscription_effective_at": NOW,
        "subscription_expires_at": None,
        "release_id": str(uuid4()),
        "artifact_digest": "a" * 64,
        "seed_digest": None,
        "access_epoch": 1,
        "workspace_slug": "pilot-sub001",
        "issuer": ISSUER,
        "support_contact": "support@epmdemo.xyz",
        "email_key": EMAIL_KEY,
        "domain": "epmdemo.xyz",
        "reservation_digest": "b" * 64,
    }
    valid = Assignment.model_validate(base_assignment)
    assert valid.plan_code == "pilot"
    assert valid.max_units is None

    # Omitted max_units or omitted subscription_effective_at must fail at the outer boundary.
    for omitted in ("max_units", "plan_code", "subscription_effective_at", "storage_mode"):
        incomplete = dict(base_assignment)
        incomplete.pop(omitted)
        with pytest.raises(ValidationError):
            Assignment.model_validate(incomplete)

    # Invalid unlimited/finite combinations and dates rejected at outer boundary.
    with pytest.raises(ValidationError):
        Assignment.model_validate(base_assignment | {"max_units": 10})
    with pytest.raises(ValidationError):
        Assignment.model_validate(base_assignment | {"plan_code": "starter", "max_units": None})
    with pytest.raises(ValidationError):
        Assignment.model_validate(base_assignment | {"subscription_expires_at": NOW})

    # ProvisioningIntent dataclass requires all explicit subscription fields (no implicit defaults).
    with pytest.raises(TypeError):
        ProvisioningIntent(  # type: ignore[call-arg]
            operation_id=str(uuid4()),
            operation_state="pending",
            idempotency_key="k1",
            request_hash="a" * 64,
            operator_id=OPERATOR_ID,
            workspace_id=WORKSPACE_ID,
            component_deployment_id=ASSIGNMENT_ID,
            workspace_slug="pilot-sub001",
            public_origin="https://pilot-sub001.epmdemo.xyz",
            email_key=EMAIL_KEY,
            issuer=ISSUER,
            policy_id=pilot_v1_policy_id(DEPLOYMENT_ID),
            release_id=str(uuid4()),
            initial_data="empty",
            seed_bundle=None,
            access_epoch=1,
            deployment_id=DEPLOYMENT_ID,
            plan=None,  # type: ignore[arg-type]
        )


def test_claim_grant_and_gcp_sizing_actor_use_storage_mode_and_full_pilot_terms(tmp_path):
    # Load free_sizing_actor.build_provision_command directly and run it against a fresh access DB.
    actor_path = APPLICATION / "deploy/hosted-mvp/gcp/free_sizing_actor.py"
    spec = importlib.util.spec_from_file_location("free_sizing_actor_test", actor_path)
    assert spec is not None and spec.loader is not None
    sizing_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = sizing_mod
    try:
        spec.loader.exec_module(sizing_mod)
    finally:
        sys.modules.pop(spec.name, None)

    access_db = _init_access_db(tmp_path)
    engine = create_sqlite_engine(access_db)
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
        target_origin="https://pilot-sub001.epmdemo.xyz",
    )

    @contextmanager
    def mutation():
        with immediate_transaction(engine) as conn:
            yield conn

    try:
        cmd = sizing_mod.build_provision_command(binding, effective_at=NOW)
        assert cmd.intent.payload.policy.plan_code == "pilot"
        assert cmd.intent.payload.policy.policy_version == 1
        assert cmd.intent.payload.policy.max_units is None
        assert cmd.intent.payload.policy.storage_mode == UNMETERED_STORAGE_MODE
        assert cmd.intent.payload.policy.subscription_lifecycle == "active"
        assert cmd.intent.payload.policy.subscription_effective_at == NOW
        assert cmd.intent.payload.policy.subscription_expires_at is None

        lifecycle = SourceLifecycle(
            engine,
            mutation=mutation,
            binding=lambda: binding,
            clock=lambda: NOW,
            workspace_guard=FileWorkspaceGuard(access_db.parent / "workspace.guard"),
        )
        actor = ServiceAuthority(
            deployment_id=DEPLOYMENT_ID,
            scope=scope,
            service="admin",
            authenticated_channel_ref="admin:test",
        )
        # Fresh provisioning + idempotent retry both succeed with explicit Pilot v1 terms.
        first = lifecycle.execute(actor, cmd, email_key=EMAIL_KEY)
        retry = lifecycle.execute(actor, cmd, email_key=EMAIL_KEY)
        assert first.result == retry.result

        # Hosted GrantOwner.verify succeeds against the fresh access_meta (storage_mode column).
        owner = GrantOwner(
            {
                "policy": cmd.intent.payload.policy.policy_id,
                "email": EMAIL_KEY,
                "epoch": 1,
                "expires": NOW + 10_000,
            },
            engine,
        )
        proof = owner.verify(cmd, binding)
        assert proof.email_key == EMAIL_KEY
    finally:
        engine.dispose()


def test_apply_policy_persists_subscription_snapshot_without_changing_session_generation(tmp_path):
    access_db = _init_access_db(tmp_path)
    engine = create_sqlite_engine(access_db)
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
        target_origin="https://pilot-sub001.epmdemo.xyz",
    )

    @contextmanager
    def mutation():
        with immediate_transaction(engine) as conn:
            yield conn

    from app.modules.hosted_access.application.managed_provider import ProviderDenied
    from app.platform.workspace_guard import WorkspaceGuardContentionError

    usage = [11, 10]

    def count():
        with (
            pytest.raises(WorkspaceGuardContentionError),
            FileWorkspaceGuard(access_db.parent / "workspace.guard").acquire(blocking=False),
        ):
            pytest.fail("policy count ran without the workspace guard")
        return usage.pop(0)

    lifecycle = SourceLifecycle(
        engine,
        mutation=mutation,
        binding=lambda: binding,
        clock=lambda: NOW,
        workspace_guard=FileWorkspaceGuard(access_db.parent / "workspace.guard"),
        active_unit_count=count,
    )
    actor = ServiceAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        service="admin",
        authenticated_channel_ref="admin:test",
    )
    pilot_id = pilot_v1_policy_id(DEPLOYMENT_ID)
    starter_id = str(uuid4())
    try:
        init_intent = CommandIntent[InitializeDisabled](
            deployment_id=DEPLOYMENT_ID,
            scope=scope,
            kind="initialize_disabled",
            expected_revision=1,
            access_epoch=1,
            payload=InitializeDisabled(
                binding_id=BINDING_ID,
                policy=AdmittedWorkspacePolicy(
                    policy_id=pilot_id,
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
        init_out = lifecycle.execute(
            actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="init-sub001",
                intent=init_intent,
                request_hash=semantic_hash(init_intent),
            ),
            email_key=EMAIL_KEY,
        )
        assert init_out.result.applied_policy == AppliedPolicySnapshot(
            policy_id=pilot_id,
            plan_code="pilot",
            policy_version=1,
            max_units=None,
            storage_mode=UNMETERED_STORAGE_MODE,
            usable_bytes=None,
            subscription_lifecycle="active",
            subscription_effective_at=NOW,
            subscription_expires_at=None,
            policy_revision=1,
        )

        apply_intent = CommandIntent[ApplyPolicy](
            deployment_id=DEPLOYMENT_ID,
            scope=scope,
            kind="apply_policy",
            expected_revision=1,
            access_epoch=1,
            payload=ApplyPolicy(
                binding_id=BINDING_ID,
                resource_generation=1,
                policy_id=starter_id,
                plan_code="starter",
                policy_version=1,
                max_units=10,
                storage_mode=UNMETERED_STORAGE_MODE,
                usable_bytes=None,
                subscription_lifecycle="active",
                subscription_effective_at=NOW + 1000,
                subscription_expires_at=NOW + 86_400_000,
                policy_revision=2,
                admission_hash="b" * 64,
            ),
        )
        command = SourceCommand(
            operation_id=str(uuid4()),
            idempotency_key="apply-sub001",
            intent=apply_intent,
            request_hash=semantic_hash(apply_intent),
        )
        with pytest.raises(ProviderDenied):
            lifecycle.execute(actor, command)
        with engine.connect() as db:
            assert db.scalar(text("SELECT policy_revision FROM access_meta")) == 1
        apply_out = lifecycle.execute(actor, command)
        assert lifecycle.execute(actor, command) == apply_out
        assert usage == []
        assert apply_out.result.applied_policy is not None
        assert apply_out.result.applied_policy.plan_code == "starter"
        assert apply_out.result.applied_policy.max_units == 10
        assert apply_out.result.applied_policy.policy_revision == 2

        with immediate_transaction(engine) as conn:
            validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APPLICATION)
            row = conn.execute(text("SELECT * FROM main.access_meta WHERE id = 1")).mappings().one()
            assert row["session_generation"] == 1
            assert row["access_epoch"] == 1
            assert row["plan_code"] == "starter"
            assert row["max_units"] == 10
            assert row["policy_revision"] == 2
    finally:
        engine.dispose()


def _flush_standalone_snapshot(db_path: Path) -> None:
    raw = sqlite3.connect(db_path, isolation_level=None)
    try:
        raw.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        raw.execute("PRAGMA journal_mode=DELETE")
    finally:
        raw.close()


def test_workspace_audit_stays_standalone_and_checks_hosted_cross_store_consistency(tmp_path):
    ws_root = tmp_path / "workspace"
    ws_root.mkdir()
    service = WorkspaceService(
        LocalConfig(config_path=tmp_path / "workspace.json", workspace_path=ws_root),
        application_directory=APPLICATION,
    )
    service.initialize(in_place=True, assigned_id=UUID(WORKSPACE_ID))
    _flush_standalone_snapshot(service.paths.database)

    # 1. Business workspace audit stays usable standalone.
    standalone = audit(ws_root)
    assert all(check.status == "passed" for check in standalone)

    # 2. Hosted audit with unavailable stores skips explicitly.
    skipped = audit_hosted_assignment(ws_root, application_directory=APPLICATION)
    by_name = {check.name: check for check in skipped}
    assert by_name["hosted_access_store"].status == "skipped"
    assert by_name["hosted_access_store"].reason == "store_unavailable"
    assert by_name["hosted_admin_store"].status == "skipped"
    assert by_name["hosted_admin_store"].reason == "store_unavailable"

    # 3. Consistent business + access + admin snapshots pass.
    admin_db = _init_admin_db(tmp_path)
    access_db = _init_access_db(tmp_path)
    admin_eng = create_sqlite_engine(admin_db)
    access_eng = create_sqlite_engine(access_db)
    try:
        with immediate_transaction(admin_eng) as conn:
            pilot, _ = bootstrap_pilot_v1_policy(
                conn, created_at=NOW, application_directory=APPLICATION
            )
            _seed_operator(conn, policy_id=pilot.policy_id)
            conn.execute(
                text(
                    "INSERT INTO main.workspace_subscriptions ("
                    "operator_id, workspace_id, desired_policy_id, desired_lifecycle, "
                    "desired_effective_at, desired_expires_at, desired_assignment_revision, "
                    "authorization_basis, dispatch_status, effective_policy_id, "
                    "effective_plan_code, effective_policy_version, effective_max_units, "
                    "effective_max_members, "
                    "effective_storage_mode, effective_lifecycle, effective_starts_at, "
                    "effective_expires_at, effective_policy_revision, effective_receipt_ref, "
                    "effective_confirmed_at, created_at, updated_at, revision"
                    ") VALUES ("
                    ":op, :ws, :pol, 'active', :now, NULL, 1, 'pilot_grant', 'confirmed', "
                    ":pol, 'pilot', 1, NULL, 1, 'unmetered_fair_use', 'active', :now, NULL, 1, "
                    ":receipt, :now, :now, :now, 1)"
                ),
                {
                    "op": OPERATOR_ID,
                    "ws": WORKSPACE_ID,
                    "pol": pilot.policy_id,
                    "now": NOW,
                    "receipt": "source-receipt:" + initialization_id(OPERATOR_ID),
                },
            )
        with immediate_transaction(access_eng) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.access_meta ("
                    "id, deployment_id, operator_id, workspace_id, binding_id, "
                    "resource_generation, issuer, subject, email_key, effective_access, "
                    "access_epoch, session_generation, not_before, effective_policy_id, "
                    "plan_code, policy_version, max_units, max_members, storage_mode, usable_bytes, "
                    "subscription_lifecycle, subscription_effective_at, subscription_expires_at, "
                    "policy_revision, maintenance_operation_id, restore_generation, revision"
                    ") VALUES ("
                    "1, :dep, :op, :ws, :bind, 1, :issuer, NULL, :email, 'disabled', "
                    "1, 1, :now, :pol, 'pilot', 1, NULL, 1, 'unmetered_fair_use', NULL, "
                    "'active', :now, NULL, 1, NULL, 1, 1)"
                ),
                {
                    "dep": DEPLOYMENT_ID,
                    "op": OPERATOR_ID,
                    "ws": WORKSPACE_ID,
                    "bind": BINDING_ID,
                    "issuer": ISSUER,
                    "email": EMAIL_KEY,
                    "now": NOW,
                    "pol": pilot.policy_id,
                },
            )
            record_initial_binding(conn)
        admin_eng.dispose()
        access_eng.dispose()
        _flush_standalone_snapshot(admin_db)
        _flush_standalone_snapshot(access_db)

        passed = audit_hosted_assignment(
            ws_root,
            access_db=access_db,
            admin_db=admin_db,
            application_directory=APPLICATION,
        )
        passed_map = {check.name: check for check in passed}
        assert passed_map["hosted_access_store"].status == "passed", passed_map
        assert passed_map["hosted_admin_store"].status == "passed", passed_map

        # 4. Drift between Admin confirmed policy and Access effective policy is detected.
        access_eng = create_sqlite_engine(access_db)
        with immediate_transaction(access_eng) as conn:
            conn.execute(
                text("UPDATE main.access_meta SET plan_code='starter', max_units=10 WHERE id=1")
            )
        access_eng.dispose()
        _flush_standalone_snapshot(access_db)

        drifted = audit_hosted_assignment(
            ws_root,
            access_db=access_db,
            admin_db=admin_db,
            application_directory=APPLICATION,
        )
        drifted_map = {check.name: check for check in drifted}
        assert drifted_map["hosted_access_store"].status == "failed"
        assert drifted_map["hosted_admin_store"].status == "skipped"

        # 5. Deleting a provisioned operator's workspace_subscriptions row fails both
        # retained schema validation (for ready_for_claim/active operators) and cross-store audit.
        access_eng = create_sqlite_engine(access_db)
        with immediate_transaction(access_eng) as conn:
            conn.execute(
                text(
                    "UPDATE main.access_meta SET plan_code='pilot', max_units=NULL, "
                    "policy_revision=1 WHERE id=1"
                )
            )
        access_eng.dispose()
        _flush_standalone_snapshot(access_db)

        admin_eng = create_sqlite_engine(admin_db)
        with immediate_transaction(admin_eng) as conn:
            conn.execute(
                text("DELETE FROM main.workspace_subscriptions WHERE operator_id=:op"),
                {"op": OPERATOR_ID},
            )
        admin_eng.dispose()
        _flush_standalone_snapshot(admin_db)

        missing_sub = audit_hosted_assignment(
            ws_root,
            access_db=access_db,
            admin_db=admin_db,
            application_directory=APPLICATION,
        )
        missing_map = {check.name: check for check in missing_sub}
        assert missing_map["hosted_access_store"].status == "passed"
        assert missing_map["hosted_admin_store"].status == "failed"
        assert missing_map["hosted_admin_store"].reason == "missing_workspace_subscription"

        admin_eng = create_sqlite_engine(admin_db)
        with immediate_transaction(admin_eng) as conn:
            conn.execute(
                text(
                    "UPDATE main.operators SET setup_state='ready_for_claim' WHERE operator_id=:op"
                ),
                {"op": OPERATOR_ID},
            )
            with pytest.raises(HostedSchemaError):
                validate_schema(conn, HostedStore.ADMIN, application_directory=APPLICATION)
    finally:
        admin_eng.dispose()
        access_eng.dispose()


def test_local_docker_operator_bootstrap_matches_admin_and_local_claim(tmp_path, monkeypatch):
    local_dir = str(APPLICATION / "deploy/hosted-mvp/local-test")
    monkeypatch.syspath_prepend(local_dir)
    import admin_server
    import operator_server

    monkeypatch.setattr(admin_server, "APPLICATION_DIR", APPLICATION)
    monkeypatch.setattr(operator_server, "APPLICATION_DIR", APPLICATION)
    # Deliberately different startup clocks across Admin and Operator.
    monkeypatch.setattr(admin_server, "now_ms", lambda: NOW + 10_000)
    monkeypatch.setattr(operator_server, "now_ms", lambda: NOW + 250_000)

    ws_root = tmp_path.resolve() / "local-ws"
    ws_root.mkdir()
    ws_service = WorkspaceService(
        LocalConfig(config_path=tmp_path.resolve() / "local-ws.json", workspace_path=ws_root),
        application_directory=APPLICATION,
    )
    monkeypatch.setenv("EPM_LOCAL_SEED_DEMO", "0")
    for _ in range(2):
        operator_server._ensure_seeded_workspace(ws_root, tmp_path.resolve() / "local-ws.json")
    assert ws_service.open().workspace_id == operator_server.WORKSPACE_ID
    _flush_standalone_snapshot(ws_service.paths.database)

    admin_db = tmp_path.resolve() / "admin-priv" / "admin.sqlite"
    setup = admin_server._build_identity_setup()
    # Two startups on the same volume both pass strict Admin schema validation.
    for _ in range(2):
        admin_server._seed_admin_database(admin_db, setup)

    access_db = tmp_path.resolve() / "op-priv" / "hosted-access.sqlite"
    for _ in range(2):
        operator_server._ensure_access_database(access_db)

    admin_eng = create_sqlite_engine(admin_db)
    access_eng = create_sqlite_engine(access_db)
    try:
        with immediate_transaction(admin_eng) as conn:
            validate_schema(conn, HostedStore.ADMIN, application_directory=APPLICATION)
            admin_policy_id = conn.execute(
                text("SELECT desired_policy_id FROM main.operators WHERE operator_id=:op"),
                {"op": operator_server.OPERATOR_ID},
            ).scalar_one()
        assert operator_server.POLICY_ID == admin_policy_id

        with immediate_transaction(access_eng) as conn:
            validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APPLICATION)
            # Exercise the exact local_claim.py predicate against the fresh local Operator store.
            matched = conn.scalar(
                text(
                    "SELECT 1 FROM access_meta WHERE effective_policy_id=:policy "
                    "AND access_epoch=:epoch AND storage_mode=:storage_mode "
                    "AND usable_bytes IS NULL AND maintenance_operation_id IS NULL"
                ),
                {
                    "policy": admin_policy_id,
                    "epoch": 1,
                    "storage_mode": UNMETERED_STORAGE_MODE,
                },
            )
            assert matched == 1

        import local_observation
        from app.modules.hosted_admin.infrastructure.unit_refresh import UnitRefreshWorker

        business = create_sqlite_engine(ws_service.paths.database)
        try:
            usage = operator_server.UsageAccountingStore(
                access_eng, business, clock=local_observation.now_ms
            )
            usage.refresh_usage_state()

            def fetch(conn, host):
                conn.close()
                data = local_observation.snapshot(access_eng, business)
                assert len(data) <= local_observation.MAX_SIZE
                return data

            monkeypatch.setattr(local_observation, "fetch", fetch)
            worker = UnitRefreshWorker(
                admin_eng, local_observation.inspector(admin_eng), local_observation.now_ms
            )
            worker.run_once()
            with admin_eng.connect() as db:
                assert db.execute(
                    text("SELECT active_units,unit_state FROM operator_source_observations")
                ).one() == (0, "known")
        finally:
            business.dispose()
    finally:
        admin_eng.dispose()
        access_eng.dispose()

    # Cross-store assignment check passes despite different Admin/Operator startup clocks.
    _flush_standalone_snapshot(admin_db)
    _flush_standalone_snapshot(access_db)
    cross_checks = {
        check.name: check
        for check in audit_hosted_assignment(
            ws_root,
            access_db=access_db,
            admin_db=admin_db,
            application_directory=APPLICATION,
        )
    }
    assert cross_checks["hosted_access_store"].status == "passed", cross_checks
    assert cross_checks["hosted_admin_store"].status == "passed", cross_checks
    for path, statement, restart in (
        (
            admin_db,
            "UPDATE workspace_subscriptions SET effective_receipt_ref='wrong:receipt'",
            lambda: admin_server._seed_admin_database(admin_db, setup),
        ),
        (
            access_db,
            "UPDATE access_meta SET binding_id='" + str(uuid4()) + "'",
            lambda: operator_server._ensure_access_database(access_db),
        ),
    ):
        with sqlite3.connect(path) as db:
            db.execute(statement)
        db.close()
        with pytest.raises(ValueError, match="Local Pilot assignment"):
            restart()


def test_h05_sizing_actor_setup_recovery_service_seeds_valid_pilot_access_meta(tmp_path):
    actor_path = APPLICATION / "deploy/hosted-mvp/gcp/h05_sizing_actor.py"
    spec = importlib.util.spec_from_file_location("h05_sizing_actor_test", actor_path)
    assert spec is not None and spec.loader is not None
    h05_mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = h05_mod
    try:
        spec.loader.exec_module(h05_mod)
    finally:
        sys.modules.pop(spec.name, None)

    run_root = tmp_path.resolve() / "h05-run"
    dirs = h05_mod.SizingDirs(
        workspace=run_root / "workspace",
        control=run_root / "control",
        scratch=run_root / "scratch",
        r2=run_root / "r2",
    )
    service, rec_engine, acc_engine = h05_mod._setup_recovery_service(dirs, clock_ms=[NOW])
    try:
        assert service is not None
        with immediate_transaction(acc_engine) as conn:
            validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APPLICATION)
            row = conn.execute(text("SELECT * FROM main.access_meta WHERE id=1")).mappings().one()
            assert row["plan_code"] == "pilot"
            assert row["policy_version"] == 1
            assert row["max_units"] is None
            assert row["storage_mode"] == UNMETERED_STORAGE_MODE
            assert row["usable_bytes"] is None
            assert row["subscription_lifecycle"] == "active"
            assert row["subscription_effective_at"] == NOW
            assert row["subscription_expires_at"] is None
    finally:
        rec_engine.dispose()
        acc_engine.dispose()
