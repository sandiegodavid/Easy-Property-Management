"""H04.6 Host Agent AdmissionPort, manual provisioning, retry, and synthetic-seed tests."""

from __future__ import annotations

from pathlib import Path
import sqlite3

import pytest
from sqlalchemy import text

from app.modules.host_agent.application.contracts import PrepareResources
from app.modules.host_agent.application.dispatch import (
    HostAgentDenied,
    HostEffect,
    ResourceInputs,
    require_admission,
)
from app.modules.host_agent.application.effect_contracts import EffectIdentity
from app.modules.host_agent.infrastructure.manual_provision import (
    ManualProvisionConfig,
    ManualProvisioner,
    ProvisionPaths,
)
from app.modules.hosted_admin.infrastructure.provisioning_admission import AdminEffectAdmission
from app.modules.hosted_admin.infrastructure.synthetic_seed import (
    canonical_seed_bundle_ref,
    seed_synthetic_workspace,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.modules.hosted_admin.tests.test_admin_control import (
    DEPLOYMENT_ID,
    RELEASE_ID,
    actor,
    make_create_command,
)
from app.platform.hosted_contracts.operations import OperationReference
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope

pytest_plugins = ("app.modules.hosted_admin.tests.test_admin_control",)

APPLICATION = Path(__file__).resolve().parents[6]
DATASET_PATH = APPLICATION / "demo" / "dataset.json"
BINDING_ID = "00000000-0000-4000-8000-000000000601"


def _paths_factory(base: Path):
    def build(intent) -> ProvisionPaths:
        root = base / intent.operator_id
        return ProvisionPaths(
            workspace_root=root / "workspace",
            control_root=root / "control",
            scratch_root=root / "scratch",
        )

    return build


def test_admission_port_resolves_pinned_plan_and_rejects_tampering(env):
    service = env["service"]
    cmd = make_create_command(env["policy_id"], slug="aspen", email="aspen@example.invalid")
    outcome = service.execute(actor(), cmd)
    op_id = outcome.operation.operation_id
    operator_id = cmd.intent.payload.operator_id
    workspace_id = cmd.intent.payload.workspace_id

    admission = AdminEffectAdmission(env["engine"], clock=env["clock"])
    intent = admission.load_provision_intent(op_id)
    assert intent.public_origin == "https://aspen.epmdemo.invalid"

    parent_ref = OperationReference(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=operator_id, workspace_id=workspace_id),
        kind="provision",
        operation_id=op_id,
        idempotency_key=cmd.idempotency_key,
        request_hash=cmd.request_hash,
    )
    effect = EffectIdentity(
        parent=parent_ref,
        binding_id=BINDING_ID,
        resource_generation=1,
        kind="prepare_resources",
        slot="prepare_1",
    )
    expected_hash = semantic_hash(
        ResourceInputs(plan=intent.plan, public_origin=intent.public_origin)
    )
    host_cmd = HostEffect(
        effect=effect,
        access_epoch=1,
        expected_revision=1,
        inputs_hash=expected_hash,
        payload=PrepareResources(
            binding_id=BINDING_ID,
            release_id=RELEASE_ID,
            image_id=RELEASE_ID,
            admission_commitment_id=operator_id,
            capacity_profile_ref=intent.plan.capacity_profile_ref,
        ),
    )

    admitted = admission.resolve(host_cmd)
    require_admission(host_cmd, admitted, env["clock"]())
    assert admitted.plan == intent.plan
    assert admitted.public_origin == "https://aspen.epmdemo.invalid"

    # Tampered inputs_hash or wrong access_epoch fails closed.
    bad_hash_cmd = host_cmd.model_copy(update={"inputs_hash": "0" * 64})
    with pytest.raises(HostAgentDenied):
        admission.resolve(bad_hash_cmd)
    bad_epoch_cmd = host_cmd.model_copy(update={"access_epoch": 2})
    with pytest.raises(HostAgentDenied):
        admission.resolve(bad_epoch_cmd)


def test_manual_provision_empty_workspace_and_idempotent_retry(env, tmp_path, monkeypatch):
    service = env["service"]
    cmd = make_create_command(env["policy_id"], slug="willow", email="willow@example.invalid")
    outcome = service.execute(actor(), cmd)
    op_id = outcome.operation.operation_id
    operator_id = cmd.intent.payload.operator_id

    admission = AdminEffectAdmission(env["engine"], clock=env["clock"])
    fail_once = {"should_fail": True}
    hook_calls: list[str] = []

    def hook(stage: str, _intent, _paths) -> str:
        hook_calls.append(stage)
        if stage == "start_container" and fail_once["should_fail"]:
            fail_once["should_fail"] = False
            raise RuntimeError("transient docker failure")
        return f"host-receipt:{stage}"

    provisioner = ManualProvisioner(
        admission,
        ManualProvisionConfig(
            paths_for=_paths_factory(tmp_path / "hosts"),
            application_directory=APPLICATION,
            clock=env["clock"],
            dataset_path=DATASET_PATH,
            host_effect_hook=hook,
        ),
    )

    from app.modules.hosted_admin.tests.provision_policy import (
        refused_correction,
        verify_ready_delivery,
    )

    assignment = admission.load_provision_intent(op_id)
    correction = refused_correction(env, assignment)
    # First run fails during start_container (external host effect) -> unknown state & commitment.
    first = provisioner.provision(op_id)
    assert first.state == "unknown"
    assert first.error_code == "provision_failed"
    with env["engine"].connect() as conn:
        assert (
            conn.execute(
                text("SELECT setup_state FROM main.operators WHERE operator_id = :id"),
                {"id": operator_id},
            ).scalar_one()
            == "needs_attention"
        )
        assert (
            conn.execute(
                text("SELECT state FROM main.capacity_commitments WHERE operator_id = :id"),
                {"id": operator_id},
            ).scalar_one()
            == "unknown"
        )

    # Commit Ready, then lose the acknowledgment. Re-read the committed result.
    publish = admission.mark_succeeded

    def lose_ack(**kwargs):
        publish(**kwargs)
        raise TimeoutError()

    monkeypatch.setattr(admission, "mark_succeeded", lose_ack)
    second = provisioner.provision(op_id)
    assert second.state == "succeeded"
    assert second.observation_ref == "host-receipt:start_container"
    assert second.observed_usage_bytes is not None and second.observed_usage_bytes > 0

    # Third call on already-succeeded operation is a no-op success.
    third = provisioner.provision(op_id)
    assert third.state == "succeeded"
    subscription = service.detail_operator(actor(), operator_id).subscription
    assert subscription.dispatch_status == "confirmed"
    assert (
        subscription.effective_plan_code == "pilot" and subscription.effective_policy_revision == 1
    )
    assert subscription.effective_receipt_ref.startswith("source-receipt:")

    with env["engine"].connect() as conn:
        assert (
            conn.execute(
                text("SELECT setup_state FROM main.operators WHERE operator_id = :id"),
                {"id": operator_id},
            ).scalar_one()
            == "ready_for_claim"
        )
        assert (
            conn.execute(
                text("SELECT state FROM main.component_deployments WHERE operator_id = :id"),
                {"id": operator_id},
            ).scalar_one()
            == "applied"
        )
        assert (
            conn.execute(
                text("SELECT state FROM main.capacity_commitments WHERE operator_id = :id"),
                {"id": operator_id},
            ).scalar_one()
            == "active"
        )
        assert (
            conn.execute(
                text(
                    "SELECT freshness_state FROM main.operator_source_observations "
                    "WHERE operator_id = :id"
                ),
                {"id": operator_id},
            ).scalar_one()
            == "known"
        )
    _verify_restored_policy(tmp_path, env, provisioner.paths_for(assignment), 1)
    verify_ready_delivery(
        env,
        assignment,
        correction,
        provisioner.paths_for(assignment).control_root / "access.sqlite",
    )
    _verify_restored_policy(tmp_path, env, provisioner.paths_for(assignment), 2)


def _verify_restored_policy(tmp_path, env, paths, revision):
    from contextlib import closing
    from app.workspace_audit import audit_hosted_assignment
    from app.platform.hosted_schema import initialize_store
    from app.platform.schema_resources import HostedStore

    restored = tmp_path.resolve() / f"restored-{revision}"
    restored.mkdir(mode=0o700)
    admin = restored / "admin.sqlite"
    access = restored / "access.sqlite"
    business = restored / "property-management.sqlite"
    for original, target in (
        (env["engine"].url.database, admin),
        (paths.control_root / "access.sqlite", access),
        (paths.workspace_root / "database/property-management.sqlite", business),
    ):
        with closing(sqlite3.connect(original)) as source, closing(sqlite3.connect(target)) as dest:
            source.backup(dest)
        target.chmod(0o600)
    for store, path in [(HostedStore.ADMIN, admin), (HostedStore.HOSTED_ACCESS, access)]:
        initialize_store(store, path, application_directory=APPLICATION)

    def results():
        return {
            c.name: c
            for c in audit_hosted_assignment(
                business, access_db=access, admin_db=admin, application_directory=APPLICATION
            )
        }

    checks = results()
    assert checks["hosted_access_store"].status == "passed", checks
    assert checks["hosted_admin_store"].status == "passed", checks
    with closing(sqlite3.connect(admin)) as db:
        assert db.execute(
            "SELECT effective_policy_revision FROM workspace_subscriptions"
        ).fetchone() == (revision,)
        db.execute(
            "UPDATE workspace_subscriptions SET effective_receipt_ref='source-receipt:wrong'"
        )
        db.commit()
    assert results()["hosted_admin_store"].reason == "policy_receipt_mismatch"


def test_manual_provision_synthetic_seed_pin_and_mismatch_rejection(env, tmp_path):
    service = env["service"]
    admission = AdminEffectAdmission(env["engine"], clock=env["clock"])

    # Mismatched seed_bundle fails closed and keeps workspace closed.
    bad_cmd = make_create_command(
        env["policy_id"],
        slug="bad-seed",
        email="badseed@example.invalid",
        expected_revision=1,
        idempotency_key="create-bad-seed",
        initial_data="synthetic",
        seed_bundle="synthetic-demo-v1:" + "0" * 64,
    )
    bad_op = service.execute(actor(), bad_cmd).operation.operation_id
    provisioner_bad = ManualProvisioner(
        admission,
        ManualProvisionConfig(
            paths_for=_paths_factory(tmp_path / "bad"),
            application_directory=APPLICATION,
            clock=env["clock"],
            dataset_path=DATASET_PATH,
        ),
    )
    bad_res = provisioner_bad.provision(bad_op)
    assert bad_res.state == "needs_attention"
    assert bad_res.error_code == "seed_bundle_mismatch"

    # Matching pinned seed_bundle runs seeder using scratch and succeeds.
    pinned_bundle = canonical_seed_bundle_ref(DATASET_PATH)
    seeded_markers: list[tuple[Path, Path]] = []

    def fake_seeder(workspace_root: Path, config_path: Path, journal_path: Path) -> None:
        assert config_path.parent == journal_path.parent
        assert workspace_root not in config_path.parents
        journal_path.write_text('{"seeded":true}\n', encoding="utf-8")
        seeded_markers.append((workspace_root, journal_path))

    good_cmd = make_create_command(
        env["policy_id"],
        slug="good-seed",
        email="goodseed@example.invalid",
        expected_revision=2,
        idempotency_key="create-good-seed",
        initial_data="synthetic",
        seed_bundle=pinned_bundle,
    )
    good_op = service.execute(actor(), good_cmd).operation.operation_id
    # Absent host_effect_hook fails closed and never fabricates a receipt.
    provisioner_no_hook = ManualProvisioner(
        admission,
        ManualProvisionConfig(
            paths_for=_paths_factory(tmp_path / "no-hook"),
            application_directory=APPLICATION,
            clock=env["clock"],
            dataset_path=DATASET_PATH,
            seeder_runner=fake_seeder,
        ),
    )
    no_hook_res = provisioner_no_hook.provision(good_op)
    assert no_hook_res.state == "needs_attention"
    assert no_hook_res.error_code == "missing_host_effect_hook"
    seeded_markers.clear()

    provisioner_good = ManualProvisioner(
        admission,
        ManualProvisionConfig(
            paths_for=_paths_factory(tmp_path / "good"),
            application_directory=APPLICATION,
            clock=env["clock"],
            dataset_path=DATASET_PATH,
            seeder_runner=fake_seeder,
            host_effect_hook=lambda stage, _intent, _paths: f"verified-host-receipt:{stage}",
        ),
    )
    good_res = provisioner_good.provision(good_op)
    assert good_res.state == "succeeded"
    assert good_res.observation_ref == "verified-host-receipt:start_container"
    assert len(seeded_markers) == 1
    assert good_res.observed_usage_bytes is not None
    assert good_res.observed_usage_bytes > 0


def test_offline_synthetic_seed_includes_full_workflows_and_replays_without_duplicates(tmp_path):
    workspace = tmp_path / "workspace"
    scratch = tmp_path / "scratch"
    workspace.mkdir()
    service = WorkspaceService(
        LocalConfig(config_path=tmp_path / "workspace.json", workspace_path=workspace)
    )
    service.initialize(in_place=True)
    expected = {
        "properties": 14,
        "expenses": 40,
        "security_deposit_settlements": 4,
        "prepaid_checks": 6,
        "owner_rent_reports": 3,
        "owner_concerns": 2,
    }
    for _ in range(2):
        seed_synthetic_workspace(
            workspace,
            scratch_dir=scratch,
            seed_bundle=canonical_seed_bundle_ref(DATASET_PATH),
            dataset_path=DATASET_PATH,
        )
        with sqlite3.connect(service.paths.database) as database:
            for table, count in expected.items():
                assert database.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (count,)
            assert database.execute("PRAGMA foreign_key_check").fetchall() == []
        journal = (scratch / "seed-journal.json").read_text()
        assert "demo-expense-receipt.txt" in journal
        assert "demo-owner-payment-confirmation.txt" in journal
        assert len([file for file in (workspace / "files").rglob("*") if file.is_file()]) == 2
