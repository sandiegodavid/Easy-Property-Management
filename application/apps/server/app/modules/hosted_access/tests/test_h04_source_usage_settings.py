"""H04.4 source lifecycle (initialize_binding/apply_policy), logical usage, and Settings API."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.exc import NoResultFound, SQLAlchemyError

from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.operator_settings import (
    SETTINGS_ROUTE,
    OperatorSettingsInputs,
    operator_settings_router,
)
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    ApplyPolicy,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    UNMETERED_STORAGE_MODE,
    SourceLifecycle,
)
from app.modules.hosted_access.infrastructure.source_sessions import SessionExpired
from app.bootstrap.subscription import subscription_reader
from app.modules.hosted_access.infrastructure.usage_accounting import (
    UsageAccountingStore,
    measure_logical_usage,
)
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import (
    CommandIntent,
    OperationState,
    SemanticConflict,
)
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import InitializationResult, initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.workspace_guard import FileWorkspaceGuard
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

APPLICATION = Path(__file__).resolve().parents[6]
DEPLOYMENT_ID = "00000000-0000-4000-8000-000000000301"
OPERATOR_ID = "00000000-0000-4000-8000-000000000302"
WORKSPACE_ID = "00000000-0000-4000-8000-000000000303"
BINDING_ID = "00000000-0000-4000-8000-000000000304"
ASSIGNMENT_ID = "00000000-0000-4000-8000-000000000305"
POLICY_V1_ID = "00000000-0000-4000-8000-000000000306"
POLICY_V2_ID = "00000000-0000-4000-8000-000000000307"
ORIGIN_ID = "00000000-0000-4000-8000-000000000308"
ISSUER = "firebase:pilot0"
EMAIL_KEY = f"{ISSUER}:owner@example.invalid"
ORIGIN = "https://oak.epmdemo.xyz"
NOW = 2_000_000
HASH_A = "a" * 64
HASH_B = "b" * 64
BLOB_1_BYTES = 10_000
BLOB_2_BYTES = 25_000
EXPECTED_DEDUP_FILE_BYTES = BLOB_1_BYTES + BLOB_2_BYTES
HTTP_OK = 200
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_INSUFFICIENT_STORAGE = 507
POLICY_REV_2 = 2


def _scope() -> WorkspaceScope:
    return WorkspaceScope(operator_id=OPERATOR_ID, workspace_id=WORKSPACE_ID)


def _binding() -> IdentityBinding:
    return IdentityBinding(
        deployment_id=DEPLOYMENT_ID,
        scope=_scope(),
        binding_id=BINDING_ID,
        resource_generation=1,
        assignment_revision=1,
        access_epoch=1,
        registered_origin_id=ORIGIN_ID,
        issuer=ISSUER,
        subject="pending-subject",
        target_origin=ORIGIN,
    )


def _admin_actor() -> ServiceAuthority:
    return ServiceAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=_scope(),
        service="admin",
        authenticated_channel_ref="relay:admin-1",
    )


@pytest.fixture
def stores(tmp_path):
    private = tmp_path.resolve() / "private"
    private.mkdir(mode=0o700)
    access_path = private / "access.sqlite"
    business_path = private / "business.sqlite"
    assert (
        initialize_store(HostedStore.HOSTED_ACCESS, access_path, application_directory=APPLICATION)
        == InitializationResult.INITIALIZED
    )
    access_engine = create_sqlite_engine(access_path)
    business_engine = create_sqlite_engine(business_path)
    with immediate_transaction(business_engine) as conn:
        conn.exec_driver_sql(
            "CREATE TABLE file_records ("
            "id TEXT PRIMARY KEY, size_bytes INTEGER NOT NULL, content_sha256 TEXT NOT NULL)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE file_content_locations ("
            "file_id TEXT PRIMARY KEY, storage_provider TEXT NOT NULL, storage_state TEXT NOT NULL)"
        )
    clock = [NOW]

    @contextmanager
    def mutation():
        with immediate_transaction(access_engine) as conn:
            yield conn

    lifecycle = SourceLifecycle(
        access_engine,
        mutation=mutation,
        binding=_binding,
        workspace_guard=FileWorkspaceGuard(access_path.parent / "workspace.guard"),
        clock=lambda: clock[0],
    )
    usage = UsageAccountingStore(access_engine, business_engine, clock=lambda: clock[0])
    try:
        yield {
            "access_engine": access_engine,
            "business_engine": business_engine,
            "lifecycle": lifecycle,
            "usage": usage,
            "clock": clock,
        }
    finally:
        access_engine.dispose()
        business_engine.dispose()


def _init_command(*, key: str = "init-1", policy_id: str = POLICY_V1_ID) -> SourceCommand:
    payload = InitializeDisabled(
        binding_id=BINDING_ID,
        policy=AdmittedWorkspacePolicy(
            policy_id=policy_id,
            plan_code="pilot",
            policy_version=1,
            max_units=None,
            storage_mode=UNMETERED_STORAGE_MODE,
            usable_bytes=None,
            subscription_lifecycle="active",
            subscription_effective_at=1_700_000_000_000,
            subscription_expires_at=None,
            policy_revision=1,
            admission_hash=HASH_A,
        ),
        assignment_id=ASSIGNMENT_ID,
    )
    intent = CommandIntent[InitializeDisabled](
        deployment_id=DEPLOYMENT_ID,
        scope=_scope(),
        kind="initialize_disabled",
        expected_revision=1,
        access_epoch=1,
        payload=payload,
    )
    return SourceCommand(
        operation_id=str(uuid4()),
        idempotency_key=key,
        intent=intent,
        request_hash=semantic_hash(intent),
    )


def _apply_policy_command(
    *,
    expected_revision: int,
    policy_revision: int,
    policy_id: str = POLICY_V2_ID,
    key: str = "policy-2",
    access_epoch: int = 1,
) -> SourceCommand:
    payload = ApplyPolicy(
        binding_id=BINDING_ID,
        resource_generation=1,
        policy_id=policy_id,
        plan_code="pilot",
        policy_version=1,
        max_units=None,
        storage_mode=UNMETERED_STORAGE_MODE,
        usable_bytes=None,
        subscription_lifecycle="active",
        subscription_effective_at=1_700_000_000_000,
        subscription_expires_at=None,
        policy_revision=policy_revision,
        admission_hash=HASH_B,
    )
    intent = CommandIntent[ApplyPolicy](
        deployment_id=DEPLOYMENT_ID,
        scope=_scope(),
        kind="apply_policy",
        expected_revision=expected_revision,
        access_epoch=access_epoch,
        payload=payload,
    )
    return SourceCommand(
        operation_id=str(uuid4()),
        idempotency_key=key,
        intent=intent,
        request_hash=semantic_hash(intent),
    )


def test_initialize_binding_and_apply_policy_fencing_and_idempotency(stores):
    lifecycle: SourceLifecycle = stores["lifecycle"]
    init_cmd = _init_command()

    # Missing or invalid email_key fails closed.
    with pytest.raises(ProviderDenied):
        lifecycle.execute(_admin_actor(), init_cmd, email_key="wrong-issuer:a@b.invalid")

    # Initial disabled binding succeeds and seeds access_meta + usage_state.
    outcome = lifecycle.execute(_admin_actor(), init_cmd, email_key=EMAIL_KEY)
    assert outcome.state == OperationState.SUCCEEDED
    assert outcome.result is not None
    assert outcome.result.effective_enabled is False

    # Replay returns original outcome; changed semantics conflicts; fresh key on existing fails.
    assert lifecycle.execute(_admin_actor(), init_cmd, email_key=EMAIL_KEY) == outcome
    with pytest.raises(SemanticConflict):
        lifecycle.execute(
            _admin_actor(), _init_command(key="init-1", policy_id=POLICY_V2_ID), email_key=EMAIL_KEY
        )
    with pytest.raises(ProviderDenied):
        lifecycle.execute(_admin_actor(), _init_command(key="init-2"), email_key=EMAIL_KEY)

    # apply_policy rejects stale/equal policy_revision and wrong expected_revision.
    with pytest.raises(ProviderDenied):
        lifecycle.execute(
            _admin_actor(),
            _apply_policy_command(expected_revision=1, policy_revision=1, key="bad-pol-1"),
        )
    with pytest.raises(ProviderDenied):
        lifecycle.execute(
            _admin_actor(),
            _apply_policy_command(expected_revision=99, policy_revision=2, key="bad-pol-2"),
        )

    # Valid apply_policy advances policy_revision and replays idempotently.
    pol_cmd = _apply_policy_command(expected_revision=1, policy_revision=POLICY_REV_2)
    pol_out = lifecycle.execute(_admin_actor(), pol_cmd)
    assert pol_out.state == OperationState.SUCCEEDED
    assert pol_out.revision == POLICY_REV_2
    assert lifecycle.execute(_admin_actor(), pol_cmd) == pol_out

    with stores["access_engine"].connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT effective_policy_id, policy_revision, usable_bytes "
                    "FROM main.access_meta"
                )
            )
            .mappings()
            .one()
        )
        assert row["effective_policy_id"] == POLICY_V2_ID
        assert row["policy_revision"] == POLICY_REV_2
        assert row["usable_bytes"] is None


def test_logical_usage_deduplication_reservations_507_and_reconciliation(stores):
    lifecycle: SourceLifecycle = stores["lifecycle"]
    usage: UsageAccountingStore = stores["usage"]
    lifecycle.execute(_admin_actor(), _init_command(), email_key=EMAIL_KEY)

    # Insert deduplicated local blobs + one missing blob into business DB.
    with immediate_transaction(stores["business_engine"]) as conn:
        conn.execute(
            text(
                "INSERT INTO file_records VALUES "
                "('f1', :b1, 'sha1'), ('f2', :b1, 'sha1'), "
                "('f3', :b2, 'sha2'), ('f4', 99999, 'sha3')"
            ),
            {"b1": BLOB_1_BYTES, "b2": BLOB_2_BYTES},
        )
        conn.execute(
            text(
                "INSERT INTO file_content_locations VALUES "
                "('f1', 'local', 'available'), ('f2', 'local', 'available'), "
                "('f3', 'local', 'available'), ('f4', 'local', 'missing')"
            )
        )

    measured = measure_logical_usage(stores["business_engine"])
    assert measured.committed_db_bytes > 0
    assert measured.retained_file_bytes == EXPECTED_DEDUP_FILE_BYTES

    snap = usage.refresh_usage_state()
    assert snap.retained_file_bytes == EXPECTED_DEDUP_FILE_BYTES
    assert snap.usable_bytes is None
    assert snap.remaining_bytes is None

    # Reserve succeeds and replays idempotently; changed hash conflicts; >50 MB is unmetered.
    op1 = str(uuid4())
    res1 = usage.reserve(op1, HASH_A, reserved_bytes=40_000_000, purpose="upload", source_epoch=1)
    assert (
        usage.reserve(op1, HASH_A, reserved_bytes=40_000_000, purpose="upload", source_epoch=1)
        == res1
    )
    with pytest.raises(SemanticConflict):
        usage.reserve(op1, HASH_B, reserved_bytes=40_000_000, purpose="upload", source_epoch=1)

    # Under unmetered_fair_use, reservations above 50 MB succeed without 507 quota blocks.
    res_over = usage.reserve(
        str(uuid4()), HASH_B, reserved_bytes=15_000_000, purpose="upload", source_epoch=1
    )
    assert res_over.state == "held"
    usage.release(res_over.reservation_id)

    # Release frees reserved bytes; unknown retains reserved bytes until reconciled.
    usage.release(res1.reservation_id)
    res2 = usage.reserve(
        str(uuid4()), HASH_B, reserved_bytes=45_000_000, purpose="upload", source_epoch=1
    )
    usage.mark_unknown(res2.reservation_id)

    reconciled_snap, count = usage.reconcile_unknown()
    assert count == 1
    assert reconciled_snap.reserved_bytes == 0

    # Settle commit records post-commit usage and marks reservation committed.
    res3 = usage.reserve(
        str(uuid4()), HASH_A, reserved_bytes=1000, purpose="record_write", source_epoch=1
    )
    settled = usage.settle_commit(res3.reservation_id)
    assert settled.reserved_bytes == 0
    assert settled.retained_file_bytes == EXPECTED_DEDUP_FILE_BYTES


@pytest.mark.parametrize("failed_section", [None, "protection", "policy"])
def test_operator_settings_endpoint_auth_usage_and_honest_protection(stores, failed_section):
    lifecycle: SourceLifecycle = stores["lifecycle"]
    usage: UsageAccountingStore = stores["usage"]
    lifecycle.execute(_admin_actor(), _init_command(), email_key=EMAIL_KEY)
    usage.refresh_usage_state()

    def failed_protection():
        raise NoResultFound()

    def read_subscription():
        if failed_section == "policy":
            raise OSError("Access unavailable")
        if failed_section == "protection":
            return usage.read_subscription(lambda connection: 0)
        return subscription_reader(usage)()

    auth_mode = {"state": "ok"}

    authority = object()

    class FakeSessions:
        destination = SimpleNamespace(binding=_binding)

        def authorize_read_with_refresh(self, cookie, central):
            assert central is authority
            if auth_mode["state"] == "expired":
                raise SessionExpired()
            if cookie != "valid-session":
                raise ProviderDenied()
            return SimpleNamespace(session_id=str(uuid4())), 1

    app = FastAPI()
    app.include_router(
        operator_settings_router(
            FakeSessions(),
            OperatorSettingsInputs(
                origin=ORIGIN,
                subscription_reader=read_subscription,
                protection_reader=failed_protection if failed_section == "protection" else None,
                usage_reader=usage.read_usage,
                support_contact="support@epmdemo.xyz",
            ),
            central=authority,
        )
    )
    client = TestClient(app, base_url=ORIGIN)
    cookie_name = IdentityCookiePolicy().operator

    assert client.get(SETTINGS_ROUTE).status_code == HTTP_UNAUTHORIZED
    assert (
        client.get(
            SETTINGS_ROUTE,
            headers={"Cookie": f"{cookie_name}=valid-session", "Host": "evil.invalid"},
        ).status_code
        == HTTP_FORBIDDEN
    )

    response = client.get(SETTINGS_ROUTE, headers={"Cookie": f"{cookie_name}=valid-session"})
    assert response.status_code == HTTP_OK
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["surface"] == "operator_settings"
    assert body["delivery_owner"] == "H04"
    assert body["usage"]["state"] == "ready"
    if failed_section == "policy":
        assert body["subscription"] is None
    else:
        assert body["subscription"]["plan"] == "pilot"
        if failed_section == "protection":
            assert body["subscription"]["measurement_state"] == "known"
            assert body["subscription"]["active_units"] == 0
        else:
            assert body["subscription"]["measurement_state"] == "unavailable"
            assert body["subscription"]["active_units"] is None
    assert body["protection"]["freshness"]["error_code"] == "backup_protection_unavailable"
    assert body["usage"]["data"]["quota_mode"] == UNMETERED_STORAGE_MODE
    assert body["usage"]["data"]["usable_bytes"] is None
    assert body["usageBreakdown"]["remainingBytes"] is None
    assert body["protection"]["state"] == "unavailable"
    assert body["protection"]["data"] is None
    assert body["support_contact"] == "support@epmdemo.xyz"
    assert [a["action"] for a in body["actions"]] == ["operator_read_settings"]

    auth_mode["state"] = "expired"
    expired = client.get(SETTINGS_ROUTE, headers={"Cookie": f"{cookie_name}=valid-session"})
    assert expired.status_code == HTTP_UNAUTHORIZED
    assert expired.json()["state"] == "renewal_required"


@pytest.mark.parametrize(
    ("units", "available", "overage"),
    [
        (SQLAlchemyError, None, None),
        (OSError, None, None),
        (ProviderUnavailable, None, None),
        (0, 5, 0),
        (4, 1, 0),
        (5, 0, 0),
        (7, 0, 2),
    ],
)
def test_subscription_independent_of_storage(stores, units, available, overage):
    usage = stores["usage"]
    calls = []

    def counter(connection):
        assert connection.engine is stores["business_engine"]
        calls.append(connection)
        if isinstance(units, type):
            raise units()
        return units

    assert usage.read_subscription(counter) is None
    assert not calls
    stores["lifecycle"].execute(_admin_actor(), _init_command(), email_key=EMAIL_KEY)
    with immediate_transaction(stores["access_engine"]) as db:
        db.execute(
            text(
                "UPDATE access_meta SET plan_code='starter', policy_revision=4, policy_version=2, max_units=5, subscription_lifecycle='grace'"
            )
        )
    measurement = usage.read_subscription(counter)
    assert len(calls) == 1 and calls[0].closed
    assert measurement.plan == "starter" and measurement.lifecycle == "grace"
    assert measurement.max_units == 5
    assert measurement.policy_revision == 4 and measurement.policy_version == 2
    known = isinstance(units, int)
    assert measurement.measurement_state == ("known" if known else "unavailable")
    assert measurement.measured_at == (usage.clock() if known else None)
    assert measurement.active_units == (units if known else None)
    assert measurement.available_units == available
    assert measurement.overage == overage


@pytest.mark.parametrize(("offset", "allowed"), [(-1, False), (0, True), (1, False)])
def test_overage_guidance_uses_trial_window(stores, offset, allowed):
    stores["lifecycle"].execute(_admin_actor(), _init_command(), email_key=EMAIL_KEY)
    start = 1700000000000
    stores["clock"][0] = start + offset
    with immediate_transaction(stores["access_engine"]) as db:
        db.execute(
            text("""UPDATE access_meta SET plan_code='starter', max_units=5,
        subscription_lifecycle='trial', subscription_expires_at=subscription_effective_at+1""")
        )
        db.execute(
            text("UPDATE usage_state SET restored_units=6, restored_units_at=1, overage_since=1")
        )
    measurement = stores["usage"].read_subscription(lambda _: 6)
    assert measurement.access_allowed is allowed
    assert measurement.overage == 1 and measurement.overage_since == 1
