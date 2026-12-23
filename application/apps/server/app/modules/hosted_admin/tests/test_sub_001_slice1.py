"""SUB-001 Slice 1 contract tests: catalog, subscriptions, access messages, and hosted audit."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

from pydantic import ValidationError
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    AppliedPolicySnapshot,
    ApplyPolicy,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    PILOT_V1_PLAN_CODE,
    UNMETERED_STORAGE_MODE,
    WorkspacePolicy,
    bind_legacy_free_to_pilot,
    bootstrap_pilot_v1_policy,
    bootstrap_workspace_policies,
    pilot_v1_policy_id,
    seed_workspace_policy,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import HostedSchemaError, initialize_store, validate_schema
from app.platform.schema_resources import HostedStore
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
        ApplyPolicy.model_validate(base)

    # Explicit null succeeds for Pilot, fails for finite plans.
    admitted = AdmittedWorkspacePolicy.model_validate(base | {"max_units": None})
    assert admitted.max_units is None
    with pytest.raises(ValidationError):
        AdmittedWorkspacePolicy.model_validate(base | {"plan_code": "starter", "max_units": None})

    # Finite plan with positive max_units succeeds.
    starter = ApplyPolicy.model_validate(base | {"plan_code": "starter", "max_units": 10})
    assert starter.max_units == 10

    # Invalid dates and removed storage_mode rejected.
    with pytest.raises(ValidationError):
        ApplyPolicy.model_validate(base | {"max_units": None, "subscription_expires_at": NOW})
    with pytest.raises(ValidationError):
        ApplyPolicy.model_validate(base | {"max_units": None, "storage_mode": "unit_limited"})


def test_legacy_free_transition_requires_verified_transition_ref():
    pilot = WorkspacePolicy(
        policy_id=pilot_v1_policy_id(DEPLOYMENT_ID),
        plan_code=PILOT_V1_PLAN_CODE,
        policy_version=1,
        max_units=None,
        storage_mode=UNMETERED_STORAGE_MODE,
        usable_bytes=None,
        backup_interval_seconds=86_400,
        retained_nightly_points=7,
        keep_warm=1,
        is_test_only=0,
        created_at=NOW,
    )
    with pytest.raises(ValueError):
        bind_legacy_free_to_pilot(
            legacy_plan_code="free",
            legacy_policy_version=1,
            verified_transition_ref=None,
            pilot_policy=pilot,
        )
    with pytest.raises(ValueError):
        bind_legacy_free_to_pilot(
            legacy_plan_code="starter",
            legacy_policy_version=1,
            verified_transition_ref="transition:pilot-001",
            pilot_policy=pilot,
        )
    bound = bind_legacy_free_to_pilot(
        legacy_plan_code="free",
        legacy_policy_version=1,
        verified_transition_ref="transition:pilot-001",
        pilot_policy=pilot,
    )
    assert bound == pilot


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

    lifecycle = SourceLifecycle(
        engine, mutation=mutation, binding=lambda: binding, clock=lambda: NOW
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
        apply_out = lifecycle.execute(
            actor,
            SourceCommand(
                operation_id=str(uuid4()),
                idempotency_key="apply-sub001",
                intent=apply_intent,
                request_hash=semantic_hash(apply_intent),
            ),
        )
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
                    "effective_storage_mode, effective_lifecycle, effective_starts_at, "
                    "effective_expires_at, effective_policy_revision, effective_receipt_ref, "
                    "effective_confirmed_at, created_at, updated_at, revision"
                    ") VALUES ("
                    ":op, :ws, :pol, 'active', :now, NULL, 1, 'pilot_grant', 'confirmed', "
                    ":pol, 'pilot', 1, NULL, 'unmetered_fair_use', 'active', :now, NULL, 1, "
                    "'source-receipt:op1', :now, :now, :now, 1)"
                ),
                {"op": OPERATOR_ID, "ws": WORKSPACE_ID, "pol": pilot.policy_id, "now": NOW},
            )
        with immediate_transaction(access_eng) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.access_meta ("
                    "id, deployment_id, operator_id, workspace_id, binding_id, "
                    "resource_generation, issuer, subject, email_key, effective_access, "
                    "access_epoch, session_generation, not_before, effective_policy_id, "
                    "plan_code, policy_version, max_units, storage_mode, usable_bytes, "
                    "subscription_lifecycle, subscription_effective_at, subscription_expires_at, "
                    "policy_revision, maintenance_operation_id, restore_generation, revision"
                    ") VALUES ("
                    "1, :dep, :op, :ws, :bind, 1, :issuer, NULL, :email, 'disabled', "
                    "1, 1, :now, :pol, 'pilot', 1, NULL, 'unmetered_fair_use', NULL, "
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
                text(
                    "UPDATE main.access_meta SET plan_code='starter', max_units=10, "
                    "policy_revision=2 WHERE id=1"
                )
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
        assert drifted_map["hosted_access_store"].status == "passed"
        assert drifted_map["hosted_admin_store"].status == "failed"
        assert drifted_map["hosted_admin_store"].reason == "effective_policy_mismatch"
    finally:
        admin_eng.dispose()
        access_eng.dispose()
