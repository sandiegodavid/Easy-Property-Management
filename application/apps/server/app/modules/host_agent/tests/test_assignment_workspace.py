from uuid import uuid4
from pathlib import Path
from hashlib import sha256
import time
import sqlite3

import pytest

from app.modules.host_agent.infrastructure.assignment_workspace import (
    Assignment,
    AssignmentWorkspace,
    ProvisionPaths,
)

ROOT = Path(__file__).resolve().parents[6]
KEY = "projects/epm-local/locations/us-west1/keyRings/epm-local/cryptoKeys/operator-backup/cryptoKeyVersions/1"


def assignment(sample):
    return Assignment(
        **{name: str(uuid4()) for name in Assignment.model_fields if name.endswith("_id")},
        plan_code="pilot",
        policy_version=1,
        max_units=None,
        storage_mode="unmetered_fair_use",
        subscription_lifecycle="active",
        subscription_effective_at=1_760_000_000_000,
        subscription_expires_at=None,
        artifact_digest="d" * 64,
        seed_digest=sha256((ROOT / "demo/dataset.json").read_bytes()).hexdigest()
        if sample
        else None,
        access_epoch=1,
        workspace_slug="maple",
        support_contact="maple@example.invalid",
        issuer="identity-local-v1",
        email_key="identity-local-v1:maple@example.invalid",
        domain="epm.local",
        reservation_digest="a" * 64,
    )


def workspace(root):
    paths = ProvisionPaths(root / "workspace", root / "control", root / "scratch")
    for path in (paths.workspace_root, paths.control_root, paths.scratch_root):
        path.mkdir(mode=0o700, parents=True)
    return AssignmentWorkspace(paths, ROOT, KEY, lambda: time.time_ns() // 1000000)


@pytest.mark.parametrize("sample", [False, True])
def test_initialization(tmp_path, sample):
    target = assignment(sample)
    store = workspace(tmp_path.resolve())
    store.prepare(target, create=True)
    store = AssignmentWorkspace(store.paths, ROOT, KEY, store.clock)
    used = store.prepare(target, create=False)
    _verify_initial_observation(store, used)
    with sqlite3.connect(store.paths.workspace_root / "database/property-management.sqlite") as db:
        assert db.execute("SELECT workspace_id FROM workspace_metadata").fetchone() == (
            target.workspace_id,
        )
        assert bool(db.execute("SELECT count(*) FROM properties").fetchone()[0]) == sample
    with pytest.raises(ValueError):
        store.prepare(assignment(sample), create=True)


def _verify_initial_observation(store, used):
    from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
    from app.platform.sqlite_engine import create_sqlite_engine

    access = create_sqlite_engine(store.paths.control_root / "access.sqlite")
    business = create_sqlite_engine(
        store.paths.workspace_root / "database/property-management.sqlite"
    )
    try:
        observed = UsageAccountingStore(access, business, clock=store.clock).read_usage()
        assert observed.used_bytes == used > 0
        assert (
            observed.plan_code,
            observed.policy_version,
            observed.max_units,
            observed.policy_revision,
        ) == ("pilot", 1, None, 1)
        assert observed.observed_at > 0
    finally:
        access.dispose()
        business.dispose()


def test_partial_seed_never_replayed(tmp_path):
    target = assignment(True).model_copy(update={"seed_digest": "0" * 64})
    store = workspace(tmp_path.resolve())
    from app.modules.hosted_admin.infrastructure.synthetic_seed import SeedBundleError

    with pytest.raises(SeedBundleError):
        store.prepare(target, create=True)
    with pytest.raises(ValueError, match="Incomplete"):
        store.prepare(target, create=True)


def test_fixture_pin_and_reservation(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "deploy/hosted-mvp/local-test"))
    import admin_server

    monkeypatch.setattr(admin_server, "APPLICATION_DIR", ROOT)

    store = tmp_path.resolve() / "private" / "admin.sqlite"
    monkeypatch.setenv("EPM_LOCAL_IMAGE_ID", "sha256:" + "a" * 64)
    setup = admin_server._build_identity_setup()
    for _ in range(2):
        admin_server._seed_admin_database(store, setup)
    with sqlite3.connect(store) as db:
        assert db.execute("SELECT count(*) FROM capacity_commitments").fetchone() == (1,)
    monkeypatch.setenv("EPM_LOCAL_IMAGE_ID", "sha256:" + "b" * 64)
    with pytest.raises(ValueError, match="fixture"):
        admin_server._seed_admin_database(store, setup)


def test_held_publication_preserves_peers_and_blocks_mismatch(tmp_path):
    from types import SimpleNamespace
    from app.modules.host_agent.infrastructure.assignment_native import HeldPublisher, registration
    from app.modules.host_agent.infrastructure.auth_registration import AuthRegistration
    from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement

    root = tmp_path.resolve()
    root.chmod(0o700)
    path = root / "sources.json"
    path.write_text(AuthRegistration(sources=()).model_dump_json())
    path.chmod(0o600)
    gateway = SimpleNamespace(auth_endpoints=SimpleNamespace(inventory=None, socket_root=root))
    network = SimpleNamespace(engine=None, firewall=None, settings=None)
    owner = HeldPublisher(path, gateway, network, (100, 100))
    for slug in ("one", "two"):
        a = assignment(False).model_copy(update={"workspace_slug": slug})
        entry = registration(a, SimpleNamespace(binding_id=str(uuid4()), resource_generation=1))
        owner.publish_held(a, entry)
        owner.publish_held(a, entry)
    with pytest.raises(Disagreement):
        owner.publish_held(a, entry.model_copy(update={"resource_generation": 2}))
    assert len(gateway.auth_endpoints.entries) == 2
    assert len(AuthRegistration.model_validate_json(path.read_bytes()).sources) == 2


@pytest.mark.parametrize("status", [403, 200])
def test_native_projection_requires_business_denial(monkeypatch, status):
    from unittest.mock import Mock
    from types import SimpleNamespace
    from app.modules.host_agent.infrastructure import assignment_native as native
    from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement

    a = assignment(False)
    allocation = SimpleNamespace(binding_id=str(uuid4()), resource_generation=1)
    entry = native.registration(a, allocation)
    row = dict(
        public_origin=a.public_origin,
        workspace_id=a.workspace_id,
        operator_id=a.operator_id,
        desired_state="held",
        container_ref="container",
    )
    sources = SimpleNamespace(
        entries={allocation.binding_id: entry},
        inventory=SimpleNamespace(auth_target=lambda **kw: row),
        verify_held_source=Mock(),
        engine=SimpleNamespace(inspect=lambda ref: {"State": {"Health": {"Status": "healthy"}}}),
    )
    gateway = SimpleNamespace(auth_endpoints=sources, settings=SimpleNamespace(port=8080))
    probe = native.NativeProjection(
        gateway, None, SimpleNamespace(verify_or_initialize=lambda *args: True)
    )

    def request(method, path, headers):
        sources.verify_held_source.assert_called_once_with(row, entry, a.access_epoch)
        assert method == "GET" and path == "/api/operator/bootstrap"
        assert headers["Host"] == entry.tls_name

    request_called = Mock(side_effect=request)
    monkeypatch.setattr(
        native,
        "HTTPConnection",
        lambda *args, **kwargs: SimpleNamespace(
            request=request_called,
            getresponse=lambda: SimpleNamespace(status=status),
            close=lambda: None,
        ),
    )
    if status == 403:
        assert probe.inspect(a, allocation).business_denied
    else:
        with pytest.raises(Disagreement):
            probe.inspect(a, allocation)
    assert request_called.call_count == 1


def test_local_capacity_refresh_on_persistent_volume(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "deploy/hosted-mvp/local-test"))
    import admin_server
    from app.modules.hosted_admin.infrastructure.capacity_store import load_capacity_state
    from app.modules.host_agent.application.capacity import Commitment, Resources, plan_reservation

    monkeypatch.setattr(admin_server, "APPLICATION_DIR", ROOT)
    store = tmp_path.resolve() / "private" / "admin.sqlite"
    setup = admin_server._build_identity_setup()
    admin_server._seed_admin_database(store, setup)
    later = admin_server.now_ms() + 86_400_001
    monkeypatch.setattr(admin_server, "now_ms", lambda: later)
    admin_server._seed_admin_database(store, setup)
    engine = admin_server.create_sqlite_engine(store)

    def status():
        with engine.connect() as db:
            state = load_capacity_state(db)
            candidate = Commitment(
                identity="candidate",
                state="pending",
                observed=Resources(),
                reserved=state.free_budget.reservation(),
            )
            return plan_reservation(
                state.profile,
                state.snapshot,
                candidate,
                now=later,
                expected_revision=state.snapshot.revision,
            ).status

    assert status() == "unavailable"
    monkeypatch.setattr(admin_server, "_measure_local", lambda directory, total: total)
    admin_server.refresh_capacity(engine, store.parent)
    assert status() == "within_candidate_envelope"
    with engine.begin() as db:
        db.exec_driver_sql(
            "INSERT INTO capacity_refresh_requests (deployment_id,requested_at,snapshot_revision) VALUES (?,?,2)",
            (admin_server.DEPLOYMENT_ID, later),
        )

    def unavailable(directory, total):
        raise OSError

    monkeypatch.setattr(admin_server, "_measure_local", unavailable)
    admin_server.refresh_capacity(engine, store.parent)
    assert status() == "unavailable"
    monkeypatch.setattr(admin_server, "_measure_local", lambda directory, total: total)
    admin_server.refresh_capacity(engine, store.parent)
    assert status() == "within_candidate_envelope"
    with engine.connect() as db:
        assert not db.exec_driver_sql("SELECT * FROM capacity_refresh_requests").first()
    engine.dispose()


def test_failed_fresh_initialize_cleans_initializing_marker_for_retry(tmp_path, monkeypatch):
    from app.modules.workspace.application.service import WorkspaceError, WorkspaceService

    target = assignment(False)
    store = workspace(tmp_path.resolve())
    original_init = WorkspaceService.initialize
    calls = {"n": 0}

    def flaky_init(self, *, in_place=False, assigned_id=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise WorkspaceError("simulated migration mismatch")
        return original_init(self, in_place=in_place, assigned_id=assigned_id)

    monkeypatch.setattr(WorkspaceService, "initialize", flaky_init)
    with pytest.raises(WorkspaceError, match="simulated migration mismatch"):
        store.prepare(target, create=True)
    assert not (store.paths.control_root / "initializing").exists()

    store.prepare(target, create=True)
    assert (store.paths.control_root / "initialized.sha256").read_text() == target.digest


def test_prepare_uses_explicit_application_directory_for_business_migrations(tmp_path, monkeypatch):
    from app.modules.workspace.application import service as ws_service

    target = assignment(False)
    store = workspace(tmp_path.resolve())
    seen_dirs: list[Path | None] = []
    real_init = ws_service.initialize_latest_schema

    def spy_init(database_path: Path, *, application_directory: Path | None = None):
        seen_dirs.append(application_directory)
        return real_init(database_path, application_directory=application_directory)

    monkeypatch.setattr(ws_service, "initialize_latest_schema", spy_init)
    store.prepare(target, create=True)
    assert seen_dirs == [ROOT]


def test_finite_seed_cannot_publish_over_limit_workspace(tmp_path):
    target = assignment(True).model_copy(update={"plan_code": "custom", "max_units": 1})
    store = workspace(tmp_path.resolve())
    with pytest.raises(RuntimeError, match="unit_limit_exceeded"):
        store.prepare(target, create=True)
    assert not (store.paths.control_root / "initialized.sha256").exists()
    with sqlite3.connect(store.paths.workspace_root / "database/property-management.sqlite") as db:
        assert db.execute("SELECT count(*) FROM spaces WHERE status='active'").fetchone()[0] <= 1
    with pytest.raises(ValueError, match="Incomplete"):
        store.prepare(target, create=True)


def test_hosted_seed_requires_matching_disabled_source(tmp_path):
    from app.modules.hosted_access.infrastructure.entitlement_policy import SeedAuthority
    from app.modules.hosted_admin.infrastructure.synthetic_seed import (
        SeedBundleError,
        canonical_seed_bundle_ref,
        seed_synthetic_workspace,
    )
    from app.platform.sqlite_engine import create_sqlite_engine

    store = workspace(tmp_path.resolve())
    target = assignment(False)
    dataset = ROOT / "demo/dataset.json"
    scratch = tmp_path / "seed"

    def reject(authority):
        with pytest.raises(SeedBundleError) as exc:
            seed_synthetic_workspace(
                store.paths.workspace_root,
                access=authority,
                scratch_dir=scratch,
                seed_bundle=canonical_seed_bundle_ref(dataset),
                dataset_path=dataset,
            )
        assert exc.value.code == "seed_not_authorized"
        assert not (scratch / "seed-journal.json").exists()

    reject(None)
    assert not any(store.paths.workspace_root.iterdir())
    assert not scratch.exists()
    store.prepare(target, create=True)
    engine = create_sqlite_engine(store.paths.control_root / "access.sqlite")
    try:
        reject(SeedAuthority(engine, str(uuid4())))
        with engine.begin() as db:
            db.exec_driver_sql(
                "UPDATE access_meta SET subject='claimed', effective_access='enabled'"
            )
        reject(SeedAuthority(engine, target.workspace_id))
    finally:
        engine.dispose()
    with sqlite3.connect(store.paths.workspace_root / "database/property-management.sqlite") as db:
        assert db.execute("SELECT count(*) FROM properties").fetchone() == (0,)
