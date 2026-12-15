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
        artifact_digest="d" * 64,
        seed_digest=sha256((ROOT / "demo/dataset.json").read_bytes()).hexdigest()
        if sample
        else None,
        access_epoch=1,
        workspace_slug="maple",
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
    store.prepare(target, create=False)
    with sqlite3.connect(store.paths.workspace_root / "database/property-management.sqlite") as db:
        assert db.execute("SELECT workspace_id FROM workspace_metadata").fetchone() == (
            target.workspace_id,
        )
        assert bool(db.execute("SELECT count(*) FROM properties").fetchone()[0]) == sample
    with pytest.raises(ValueError):
        store.prepare(assignment(sample), create=True)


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
        _running=lambda *args: None,
        _source_socket=lambda *args: None,
        engine=SimpleNamespace(inspect=lambda ref: {"State": {"Health": {"Status": "healthy"}}}),
    )
    gateway = SimpleNamespace(auth_endpoints=sources, settings=SimpleNamespace(port=8080))
    probe = native.NativeProjection(
        gateway, None, SimpleNamespace(verify_or_initialize=lambda *args: True)
    )

    def request(method, path, headers):
        assert method == "GET" and path == "/api/operator/bootstrap"
        assert headers["Host"] == entry.tls_name

    monkeypatch.setattr(
        native,
        "HTTPConnection",
        lambda *args, **kwargs: SimpleNamespace(
            request=request, getresponse=lambda: SimpleNamespace(status=status), close=lambda: None
        ),
    )
    if status == 403:
        assert probe.inspect(a, allocation).business_denied
    else:
        with pytest.raises(Disagreement):
            probe.inspect(a, allocation)
