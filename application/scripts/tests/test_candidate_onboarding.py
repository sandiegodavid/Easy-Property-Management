"""Focused tests for GCP candidate onboarding wiring and H07 route allowlist."""

from __future__ import annotations

import json
from importlib import import_module
from contextlib import nullcontext
from app.modules.host_agent.tests.test_assignment_workspace import assignment
from app.modules.host_agent.infrastructure.assignment_recovery import capture
from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.modules.host_agent.tests.test_assignment_host import held_worker
from app.modules.hosted_admin.application.errors import AdminConflictError
from app.modules.hosted_admin.infrastructure.automation import ProtectionProof, Receipt
from app.modules.hosted_admin.infrastructure.invitation_delivery import reissue
from app.modules.hosted_admin.infrastructure.reviewed_admission import reviewed_result
from app.modules.hosted_admin.tests import test_admin_control
from app.modules.hosted_admin.tests.test_admin_control import actor
from sqlalchemy import text

env = test_admin_control.env

APPLICATION_DIR = Path(__file__).resolve().parents[2]
GCP_DIR = APPLICATION_DIR / "deploy/hosted-mvp/gcp"
if str(GCP_DIR) not in sys.path:
    sys.path.insert(0, str(GCP_DIR))

import candidate_onboarding as co  # noqa: E402
import launch_operator as lo  # noqa: E402
from app.modules.host_agent.application.assignment_contracts import Assignment  # noqa: E402
from app.modules.host_agent.application.auth_routes import ADMIN_H07_ROUTES  # noqa: E402
from app.modules.hosted_admin.infrastructure.automation import (  # noqa: E402
    Qualification,
    SetupChecks,
    capacity_status,
    prerequisites,
)
from app.modules.hosted_admin.infrastructure.capacity_store import load_capacity_state  # noqa: E402
from app.modules.hosted_admin.infrastructure.invitation_delivery import mail_query  # noqa: E402
from app.modules.hosted_admin.infrastructure.schema_store import (  # noqa: E402
    DeploymentMetadata,
    bind_deployment,
)
from app.platform.hosted_schema import initialize_store  # noqa: E402
from app.platform.schema_resources import HostedStore  # noqa: E402
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction  # noqa: E402


def test_run_identity_publishes_h07_admin_routes_including_onboarding_endpoints():
    src = (GCP_DIR / "run_identity.py").read_text(encoding="utf-8")
    assert "ADMIN_H07_ROUTES" in src
    assert "separate_exact_host_method_allowlists_v4" in src
    assert "ADMIN_H05_ROUTES" not in src
    assert "qualification.json" in src
    assert "sender-public" in src

    required = {
        ("POST", "/api/admin/operators/preview"),
        ("POST", "/api/admin/operators"),
        ("POST", "/api/admin/operations/{operation_id}/reconcile"),
        ("POST", "/api/admin/operations/{operation_id}/retry"),
        ("POST", "/api/admin/capacity/refresh"),
    }
    assert required <= set(ADMIN_H07_ROUTES)


def test_read_operator_kms_key_validates_backup_proxy_schema(tmp_path: Path):
    good = tmp_path / "backup-proxy.json"
    good.write_text(
        json.dumps({"operator_key_refs": ["projects/p/locations/l/keyRings/r/cryptoKeys/k"]}),
        encoding="utf-8",
    )
    assert co.read_operator_kms_key(good) == "projects/p/locations/l/keyRings/r/cryptoKeys/k"

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"operator_kms_key": "legacy"}), encoding="utf-8")
    with pytest.raises(ValueError, match="operator_key_refs"):
        co.read_operator_kms_key(bad)


def test_candidate_onboarding_bootstrap_clears_all_six_admin_setup_checks(tmp_path: Path):
    dep_id = "905d8ac7-5ee2-4dbe-b848-d94894f7d25b"
    admin_db = tmp_path / "admin.sqlite"
    initialize_store(HostedStore.ADMIN, admin_db, application_directory=APPLICATION_DIR)
    engine = create_sqlite_engine(admin_db)
    now = 1_797_540_000_000
    try:
        with immediate_transaction(engine) as db:
            bind_deployment(
                db,
                DeploymentMetadata(
                    deployment_id=dep_id,
                    public_base_domain="epmdemo.xyz",
                    login_origin="https://login.epmdemo.xyz",
                    registry_generation=1,
                    created_at=now,
                ),
                application_directory=APPLICATION_DIR,
            )

        backup_cfg = tmp_path / "backup-proxy.json"
        backup_cfg.write_text(
            json.dumps({"operator_key_refs": ["projects/p/locations/l/keyRings/r/cryptoKeys/k"]}),
            encoding="utf-8",
        )
        cfg = co.CandidateOnboardingConfig(
            deployment_id=dep_id,
            host_id=dep_id,
            domain="epmdemo.xyz",
            release_id="2848c333-3413-46cb-a43b-32900d0ec0da",
            release_digest="6" * 64,
            eligible_emails=("democ.epm@gmail.com",),
            admin_db=admin_db,
            auth_dir=tmp_path / "auth",
            inventory_db=tmp_path / "inventory.sqlite",
            application_dir=APPLICATION_DIR,
            backup_proxy_config=backup_cfg,
            controller_socket=tmp_path / "controller.sock",
            inbox_file=tmp_path / "inbox.json",
            data_root=tmp_path,
        )

        rev = co.bootstrap_candidate(cfg, clock=lambda: now)
        assert rev == 1
        # Idempotent second run increments snapshot revision without duplicating profile/host rows.
        rev2 = co.bootstrap_candidate(cfg, clock=lambda: now + 1000)
        assert rev2 == rev + 1

        qual = Qualification.model_validate_json((cfg.auth_dir / "qualification.json").read_bytes())
        dep = cfg.deployment()
        with engine.connect() as db:
            meta = db.execute(text("SELECT * FROM control_meta WHERE id=1")).mappings().one()
            cap = load_capacity_state(db)
            q_ok = qual.available(dep, now + 1000, db)
            result = prerequisites(
                db,
                dep,
                meta=meta,
                defaults=SetupChecks(installed=True, qualified=q_ok, qualification=qual),
                capacity=capacity_status(cap, now + 1000),
            )
        assert q_ok is True
        assert result["capacityStatus"] == "within_candidate_envelope"
        assert result["blockers"] == []
        assert all(v == "verified" for v in result["prerequisites"].values())
    finally:
        engine.dispose()


def test_candidate_runtime_prepare_then_initialize_succeeds(tmp_path: Path):
    dep_id = "905d8ac7-5ee2-4dbe-b848-d94894f7d25b"
    op_id = "436ad22f-cd66-571e-8286-179817ff6c41"
    ws_id = "858f95a7-43e5-5990-95f6-18120af5aace"
    backup_cfg = tmp_path / "backup-proxy.json"
    backup_cfg.write_text(
        json.dumps({"operator_key_refs": ["projects/p/locations/l/keyRings/r/cryptoKeys/k"]}),
        encoding="utf-8",
    )
    cfg = co.CandidateOnboardingConfig(
        deployment_id=dep_id,
        host_id=dep_id,
        domain="epmdemo.xyz",
        release_id="2848c333-3413-46cb-a43b-32900d0ec0da",
        release_digest="6" * 64,
        eligible_emails=("democ.epm@gmail.com",),
        admin_db=tmp_path / "admin.sqlite",
        auth_dir=tmp_path / "auth",
        inventory_db=tmp_path / "inventory.sqlite",
        application_dir=APPLICATION_DIR,
        backup_proxy_config=backup_cfg,
        controller_socket=tmp_path / "controller.sock",
        inbox_file=tmp_path / "inbox.json",
        data_root=tmp_path,
    )
    runtime = co.CandidateRuntime(cfg, chown_uid=None)
    assignment = Assignment(
        deployment_id=dep_id,
        operation_id="b1634c15-660b-42a2-af06-1e61e44e97a2",
        component_deployment_id="11111111-1111-4111-8111-111111111111",
        operator_id=op_id,
        workspace_id=ws_id,
        workspace_slug="test-op",
        domain="epmdemo.xyz",
        issuer="h078-google-v1",
        email_key="h078-google-v1:democ.epm@gmail.com",
        policy_id="260296aa-6596-59d8-8af1-4ab3222de41e",
        access_epoch=1,
        release_id="2848c333-3413-46cb-a43b-32900d0ec0da",
        artifact_digest="6" * 64,
        seed_digest=None,
        reservation_digest="7" * 64,
        support_contact="dctech92130@gmail.com",
    )

    recovery = co.CandidateRecovery(cfg)
    assert recovery.verify(assignment, False, lambda: None) is None
    assert runtime.observe(assignment, "prepare", True) is True
    assert runtime.observe(assignment, "initialize", True) is True
    paths = runtime.paths_for(op_id)
    assert paths.workspace_root == tmp_path / "workspace" / op_id / "workspace"
    assert (paths.control_root / "initialized.sha256").is_file()
    assert (paths.control_root / "access.sqlite").is_file()
    assert (paths.control_root / "recovery.sqlite").is_file()
    assert recovery.verify(assignment, False, lambda: None) is None
    (paths.control_root / "recovery.sqlite").write_bytes(b"unreadable")
    assert recovery.verify(assignment, False, lambda: None) is None
    assert (paths.workspace_root / "database" / "property-management.sqlite").is_file()


def test_launch_operator_cleans_up_created_container_when_register_service_fails(
    monkeypatch: pytest.MonkeyPatch,
):
    calls: list[tuple[str, ...]] = []

    def _fake_run(*args, **_kwargs):
        calls.append(args)
        if args[:2] == ("docker", "create"):
            return "deadbeef1234"
        if "--register-service" in args:
            raise subprocess.CalledProcessError(1, args)
        return ""

    removed: list[list[str]] = []

    def _fake_subproc(args, **_kwargs):
        if args[:2] == ["docker", "network"]:
            return subprocess.CompletedProcess(args, 0, "", "")
        if args[:3] == ["docker", "rm", "-f"]:
            removed.append(list(args))
            return subprocess.CompletedProcess(args, 0, "", "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(lo, "run", _fake_run)
    monkeypatch.setattr(lo.subprocess, "run", _fake_subproc)
    with pytest.raises(subprocess.CalledProcessError):
        lo._start_container(
            operator_id="436ad22f-cd66-571e-8286-179817ff6c41",
            slug="test-op",
            slot=2,
            image_id="sha256:" + "6" * 64,
        )
    assert removed == [["docker", "rm", "-f", "epm-op-test-op"]]


def test_mail_query_rejects_invalid_hosted_domain():
    with pytest.raises(ValueError, match="Invalid hosted domain"):
        mail_query("bad' OR '1'='1")


def test_running_operator_retries_route_without_launch(monkeypatch):
    runtime = co.CandidateRuntime(None)

    assignment = SimpleNamespace(workspace_slug="oak")
    monkeypatch.setattr(runtime, "_container_running", lambda slug: True)
    monkeypatch.setattr(runtime, "_launch", lambda a: pytest.fail("unexpected recreation"))
    published = []

    def refresh():
        published.append(True)
        if len(published) == 1:
            raise subprocess.CalledProcessError(1, "publish")

    monkeypatch.setattr(runtime, "_refresh_routes", refresh)
    monkeypatch.setattr(runtime, "_ready", lambda *_: len(published) > 1)
    assert not runtime._observe_verify(assignment, False)
    with pytest.raises(co.Retryable):
        runtime._observe_verify(assignment, True)
    assert runtime._observe_verify(assignment, True)


@pytest.mark.parametrize("env", ["stedana.com"], indirect=True)
def test_candidate_reissue_and_inbox_recovery(env, tmp_path, monkeypatch):

    worker, controller, _ = held_worker(env, tmp_path)
    key = co.X25519PrivateKey.generate()
    control = env["service"]
    control.sender_key = worker.sender_key = key.public_key()
    job = worker.claim()
    a = controller.authorize(job.effect)
    proof = ProtectionProof(
        profile=co.Profile.HOSTED,
        assignment=a.digest,
        operator_point=str(uuid4()),
        control_point=str(uuid4()),
        captured=worker.clock(),
        control_captured=worker.clock(),
        verified=worker.clock(),
        usage=2500000,
    )
    assert worker.publish(
        job, Receipt(effect=job.effect, evidence_ref=proof.reference, protection=proof)
    )
    with worker.engine.begin() as db:
        db.execute(
            text(
                "UPDATE control_meta SET public_base_domain='epmdemo.xyz', login_origin='https://login.epmdemo.xyz'"
            )
        )
        row = co.latest(db, a.operation_id)
        assert not row.eligible
    env["clock"].value = row.expires + 1
    user = actor(mfa_verified_at=worker.clock())
    data = dict(expectedRevision=row.rev, idempotencyKey=str(uuid4()))
    with pytest.raises(AdminConflictError):
        reissue(control, user, row.operator, data)
    dep = control.provisioning = control.provisioning.model_copy(
        update={"custom_domain": "epmdemo.xyz"}
    )
    assert reviewed_result(control, user, a.operation_id)["progress"]["delivery"]["reissue"]
    reissue(control, user, row.operator, data)
    monkeypatch.setattr(co, "now_ms", worker.clock)
    path = tmp_path / "inbox.json"

    def send(prepare):
        return co.process_test_inbox_once(worker.engine, key, path, deployment=dep, prepare=prepare)

    def unavailable(row):
        raise co.Retryable()

    assert not send(unavailable)
    assert not path.exists()
    _check_busy_backup(worker, dep, send, path, monkeypatch)
    original = co._publish

    def crash(*args):
        original(*args)
        raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(co, "_publish", crash)
        assert not send(lambda row: "point")
        assert path.exists()
    assert send(lambda row: "point") == 1
    assert not send(lambda row: "point")
    (item,) = json.loads(path.read_bytes())
    assert item["claim_url"].startswith("https://oak.epmdemo.xyz/")
    with worker.engine.connect() as db:
        live = co.latest(db, a.operation_id, dep)
        assert (
            live.generation == row.generation + 1
            and live.state == "delivered"
            and live.lifecycle == "sent"
        )


def _check_busy_backup(worker, dep, send, path, monkeypatch):
    runtime = co.CandidateRuntime(
        SimpleNamespace(
            domain=dep.domain,
            deployment_id=dep.deployment_id,
            backup_runner="backup",
            deployment=lambda: dep,
        )
    )
    monkeypatch.setattr(runtime, "_source", lambda *_: False)
    monkeypatch.setattr(runtime, "_launch", lambda *_: pytest.fail("unguarded launch"))
    attempts = []

    def busy(command, **kwargs):
        attempts.append(command)
        assert kwargs["check"]
        raise subprocess.CalledProcessError(1, command)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", busy)
        assert not send(lambda live: runtime.prepare_delivery(worker.engine, live))
    assert attempts and not path.exists()


def test_operator_point_restores_live_content_and_rejects_stale_or_wrong_release(
    tmp_path, monkeypatch
):
    monkeypatch.syspath_prepend(str(APPLICATION_DIR / "deploy/hosted-mvp/local-test"))
    local = import_module("local_recovery")
    a = assignment(False)
    cfg = SimpleNamespace(data_root=tmp_path, deployment_id=a.deployment_id)
    runtime = co.CandidateRuntime(cfg, chown_uid=None)
    paths = runtime.paths_for(a.operator_id)
    assert runtime.observe(a, "prepare", True)
    co.AssignmentWorkspace(paths, APPLICATION_DIR, local.LOCAL_KMS_KEY, co.now_ms).prepare(
        a, create=True
    )
    access = create_sqlite_engine(paths.control_root / "access.sqlite")
    service, db = local.build_local_recovery_service(
        control_root=paths.control_root,
        workspace_root=paths.workspace_root,
        scratch_root=paths.scratch_root,
        access_engine=access,
        application_dir=APPLICATION_DIR,
        assignment=a,
        backup_root=tmp_path / "remote",
    )
    service.release_ref = "rel:" + a.release_id
    service.business_schema_revision = "0001_initial_schema"
    monkeypatch.setattr(co.protection, "_operator_uid", lambda *_: 100001)
    monkeypatch.setattr(co.protection, "ScopedProxy", lambda uid: None)
    monkeypatch.setattr(
        co.protection, "ChunkedAeadBackupEngine", lambda client: service.backup_engine
    )
    try:
        capture(a, service, control=False)
        with co.protection.operator_service(cfg, a, co.now_ms) as svc:
            point = co.protection.operator_point(svc, a, False)
            assert point.usage > 0
        with db.connect() as conn:
            expiry = conn.scalar(text("SELECT retain_until FROM recovery_points"))
        with co.protection.operator_service(cfg, a, lambda: expiry) as expired:
            assert expired is None
        with (
            co.protection.operator_service(
                cfg, a.model_copy(update=dict(release_id=str(uuid4()))), co.now_ms
            ) as wrong,
            pytest.raises(Disagreement),
        ):
            co.protection.operator_point(wrong, a, False)
    finally:
        db.dispose()
        access.dispose()


def test_candidate_control_restores_exact_snapshot(tmp_path, monkeypatch):
    fixtures = import_module("app.modules.hosted_recovery.tests.test_h05_admin_control_recovery")
    target = fixtures._setup_control_fixture(tmp_path)
    target["admin_rec_engine"].dispose()
    svc = target["service"]
    admin = target["admin_db"]
    proxy = tmp_path / "proxy.json"
    proxy.write_text(json.dumps(dict(admin_uid=65532)))
    (tmp_path / "admin.json").write_text(json.dumps(dict(release_ref=svc.release_ref)))
    cfg = SimpleNamespace(
        deployment_id=svc.deployment_id,
        admin_db=admin,
        inventory_db=admin.parent / "host_inventory.sqlite",
        application_dir=APPLICATION_DIR,
        admin_recovery_db=target["admin_rec_db"],
        data_root=tmp_path,
        central_registry=tmp_path / "registry.json",
        backup_proxy_config=proxy,
    )
    monkeypatch.setattr(co.protection, "ChunkedAeadBackupEngine", lambda client: svc.backup_engine)
    op = str(uuid4())
    with co.protection.control_service(cfg, svc.clock, create=True) as control:
        assert control.latest_verified_control_point() is None
        point = control.ensure_verified_control_point(
            op, lambda *files: all(f.is_file() for f in files)
        )
        assert point
    with co.protection.control_service(cfg, svc.clock, create=False) as control:
        assert not control.ensure_verified_control_point(op, lambda *_: False, create=False)
        assert control.latest_verified_control_point().point_id == point.point_id


def test_success_exit_without_new_backup_is_not_proof(monkeypatch):
    a = assignment(False)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kw: None)
    monkeypatch.setattr(co.protection, "operator_service", lambda *_: nullcontext(object()))
    monkeypatch.setattr(
        co.protection, "operator_point", lambda *_: SimpleNamespace(captured=1, usage=1)
    )
    with pytest.raises(co.Retryable):
        co.protection.backup(SimpleNamespace(backup_runner="backup"), a, lambda: 2)


def test_config_from_dict_normalizes_pilot0_and_candidate_domains(tmp_path: Path):
    base = {
        "deployment_id": str(uuid4()),
        "host_id": str(uuid4()),
        "release_id": str(uuid4()),
        "release_digest": "a" * 64,
        "eligible_emails": ["op@example.com"],
        "admin_db": str(tmp_path / "admin.sqlite"),
        "auth_dir": str(tmp_path / "auth"),
        "application_dir": str(tmp_path / "app"),
        "backup_proxy_config": str(tmp_path / "backup-proxy.json"),
        "controller_socket": str(tmp_path / "controller.sock"),
        "inbox_file": str(tmp_path / "inbox.json"),
    }
    expected_pilot0_slots = 6
    expected_default_slots = 4
    pilot0 = co.CandidateOnboardingConfig.from_dict(
        {
            **base,
            "domain": "stedana.com",
            "filesystem_identity": "8d2fd2e0-274b-4535-90d5-da78aa6bd9b6",
            "profile_ref": "gcp-amd64-pilot0-onboarding-v1",
            "route_slots": expected_pilot0_slots,
        }
    )
    assert pilot0.filesystem_identity == "8d2fd2e0-274b-4535-90d5-da78aa6bd9b6"
    assert pilot0.profile_ref == "gcp-amd64-pilot0-onboarding-v1"
    assert pilot0.route_slots == expected_pilot0_slots
    assert pilot0.deployment().custom_domain is None
    assert pilot0.deployment().domain == "stedana.com"

    candidate = co.CandidateOnboardingConfig.from_dict({**base, "domain": "epmdemo.xyz"})
    assert candidate.deployment().custom_domain == "epmdemo.xyz"
    assert candidate.deployment().domain == "epmdemo.xyz"
    assert candidate.profile_ref == co.PROFILE_REF
    assert candidate.route_slots == expected_default_slots


def test_verify_admin_control_point_raises_when_missing(monkeypatch):
    missing_control = SimpleNamespace(latest_verified_control_point=lambda: None)
    monkeypatch.setattr(
        co.protection,
        "control_service",
        lambda *args, **kw: nullcontext(missing_control),
    )
    with pytest.raises(RuntimeError, match="No clean verified Admin control recovery point"):
        co.protection.verify_admin_control_point(SimpleNamespace(), lambda: 1)

    monkeypatch.setattr(
        co.protection,
        "control_service",
        lambda *args, **kw: nullcontext(
            SimpleNamespace(
                latest_verified_control_point=lambda: SimpleNamespace(
                    point_id="pt-1", verified_at=1234
                )
            )
        ),
    )
    assert co.protection.verify_admin_control_point(SimpleNamespace(), lambda: 1) == ("pt-1", 1234)


def test_scoped_proxy_reuses_single_worker_across_requests(monkeypatch):
    echo_worker = (
        "import json, sys\n"
        "inp, out = sys.stdin.buffer, sys.stdout.buffer\n"
        "while line := inp.readline():\n"
        "    req = json.loads(line)\n"
        "    body = inp.read(req['n']) if req['n'] else b''\n"
        "    resp_data = body[::-1]\n"
        "    out.write(json.dumps({'m': {'ok': req['h']['op']}, 'n': len(resp_data)}).encode() "
        "+ b'\\n' + resp_data)\n"
        "    out.flush()\n"
    )
    spawns: list[int] = []

    def fake_spawn(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", echo_worker],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        spawns.append(proc.pid)
        return proc

    monkeypatch.setattr(co.protection.ScopedProxy, "_spawn", fake_spawn)
    with co.protection.ScopedProxy(65532) as proxy:
        meta1, data1 = proxy._request({"op": "put"}, b"hello\nworld\x00!")
        meta2, data2 = proxy._request({"op": "get"}, b"")
        assert meta1 == {"ok": "put"}
        assert data1 == b"hello\nworld\x00!"[::-1]
        assert meta2 == {"ok": "get"}
        assert data2 == b""
        assert len(spawns) == 1
        pid = proxy._proc.pid
        assert pid == spawns[0]
    assert proxy._proc is None


def test_verify_schema_tree_alignment_fails_on_divergent_migrations(tmp_path: Path, monkeypatch):
    runtime_dir = tmp_path / "runtime"
    configured_dir = tmp_path / "schema-lib"
    for base, body in ((runtime_dir, "v1"), (configured_dir, "v1")):
        target = base / "database/sqlite-migrations/versions/0001_initial_schema.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
        (base / "database/hosted_ddl.py").write_text("ddl", encoding="utf-8")

    monkeypatch.setattr(co, "application_root", lambda: runtime_dir)
    co._verify_schema_tree_alignment(configured_dir)

    (configured_dir / "database/sqlite-migrations/versions/0001_initial_schema.py").write_text(
        "v2-divergent", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Schema tree mismatch"):
        co._verify_schema_tree_alignment(configured_dir)
