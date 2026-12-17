"""Focused tests for GCP candidate onboarding wiring and H07 route allowlist."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest
from sqlalchemy import text

APPLICATION_DIR = Path(__file__).resolve().parents[2]
GCP_DIR = APPLICATION_DIR / "deploy/hosted-mvp/gcp"
if str(GCP_DIR) not in sys.path:
    sys.path.insert(0, str(GCP_DIR))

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
import candidate_onboarding as co  # noqa: E402
import launch_operator as lo  # noqa: E402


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

    assert runtime.observe(assignment, "prepare", True) is True
    assert runtime.observe(assignment, "initialize", True) is True
    paths = runtime.paths_for(op_id)
    assert paths.workspace_root == tmp_path / "workspace" / op_id / "workspace"
    assert (paths.control_root / "initialized.sha256").is_file()
    assert (paths.control_root / "access.sqlite").is_file()
    assert (paths.control_root / "recovery.sqlite").is_file()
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
