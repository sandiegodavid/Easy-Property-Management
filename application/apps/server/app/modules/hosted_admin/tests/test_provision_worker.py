import signal
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.automation import Profile, Receipt
from app.modules.hosted_admin.infrastructure.provision_progress import progress, enqueue
from app.modules.hosted_admin.infrastructure.provision_worker import Worker, Host, Retryable
from app.modules.hosted_admin.tests.test_admin_control import (
    env as env,
    _automatic,
    _authorize,
    _draft,
    actor,
    DEPLOYMENT_ID,
)

pytestmark = pytest.mark.parametrize("env", ["epm.local"], indirect=True)


class Adapter:
    def __init__(self, deployment):
        self.deployment = deployment
        self.calls = 0
        self.error = None
        self.found = False

    def inspect(self, effect):
        if self.found:
            return Receipt(effect=effect, evidence_ref="storage:verified")
        return None

    def apply(self, effect):
        self.calls += 1
        if self.error:
            raise self.error
        return Receipt(effect=effect, evidence_ref="storage:verified")


def setup_job(env):
    admission = _automatic(env, Profile.LOCAL)
    op = admission.create(_authorize(admission, _draft()))["operationId"]
    worker = Worker(
        env["engine"], Host(admission.scope, DEPLOYMENT_ID), Adapter(admission.scope), env["clock"]
    )
    assert worker.once()
    return worker, op


def status(worker, op):
    with worker.engine.connect() as db:
        return progress(db, op)


def test_unknown(env):
    worker, op = setup_job(env)
    worker.adapter.error = TimeoutError()
    assert worker.once()
    assert not worker.once()
    for action in ("reconcile", "retry"):
        p = status(worker, op)
        assert p["action"] == action
        body = dict(
            expectedRevision=p["revision"], actionKey=str(uuid4()), reason="Checked inventory"
        )
        for _ in range(2):
            enqueue(env["service"], actor(), op, action, body)
        worker.adapter.error = None
        assert worker.once()
    assert worker.adapter.calls == 2
    assert status(worker, op)["stage"] == "Initialize workspace"


def test_retry(env):
    worker, op = setup_job(env)
    worker.adapter.error = Retryable()
    for delay in (30000, 120000, 600000):
        assert worker.once()
        assert not worker.once()
        due = status(worker, op)["nextDue"]
        assert delay <= due - worker.clock() < delay * 1.1
        env["clock"].value = due
    assert worker.once()
    assert status(worker, op)["action"] == "retry"
    assert not worker.once()


@pytest.mark.parametrize("after", [False, True])
def test_takeover(env, tmp_path, after):
    worker, op = setup_job(env)
    file = tmp_path / "effect"
    code = """
from pathlib import Path
import os,signal,sys
from app.modules.hosted_admin.infrastructure.automation import Deployment
from app.modules.hosted_admin.infrastructure.provision_worker import Worker,Host
from app.platform.sqlite_engine import create_sqlite_engine
class Agent:
    deployment=Deployment.model_validate_json(sys.argv[1])
    def inspect(self,effect):
        if sys.argv[5]=='False':
            os.kill(os.getpid(),signal.SIGKILL)
    def apply(self,effect):
        with Path(sys.argv[4]).open('x') as stream:
            stream.write(effect.effect_id)
        os.kill(os.getpid(),signal.SIGKILL)
Worker(create_sqlite_engine(Path(sys.argv[2])),Host(Agent.deployment,Agent.deployment.deployment_id),Agent(),lambda:int(sys.argv[3])).once()
"""
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            code,
            worker.host.deployment.model_dump_json(),
            worker.engine.url.database,
            str(worker.clock()),
            str(file),
            str(after),
        ],
        check=False,
        timeout=15,
    )
    assert child.returncode == -signal.SIGKILL
    assert not worker.once()
    env["clock"].value += 91000
    worker.adapter.found = file.exists()
    assert worker.once()
    assert worker.adapter.calls == int(not after)
    with worker.engine.connect() as db:
        receipt = db.execute(
            text("SELECT effect_id,fence FROM provisioning_receipts WHERE stage='prepare'")
        ).one()
        assert receipt.fence == 3
        if after:
            assert file.read_text() == receipt.effect_id
    assert status(worker, op)["stage"] == "Initialize workspace"


def test_expired_and_disabled(env):
    worker, op = setup_job(env)
    job = worker.claim()
    assert worker.renew(job)
    env["clock"].value += 91000
    newer = worker.claim()
    assert newer.effect.fence > job.effect.fence
    assert not worker.renew(job)
    assert not worker.publish(job, Retryable())
    with worker.engine.begin() as db:
        db.execute(
            text(
                "UPDATE operators SET desired_access='disabled',access_epoch=access_epoch+1, revision=revision+1"
            )
        )
    assert not worker.publish(newer, Retryable())
    env["clock"].value += 91000
    assert not worker.once()
    assert status(worker, op)["action"] is None


def test_controller(env, tmp_path):
    from app.modules.hosted_admin.tests.test_admin_control import APPLICATION
    from app.modules.host_agent.infrastructure.schema_store import HostMetadata, bind_host
    from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement
    from app.modules.hosted_admin.infrastructure.provision_channel import Command
    from app.platform.hosted_schema import initialize_store
    from app.platform.schema_resources import HostedStore
    from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

    from app.modules.host_agent.infrastructure.assignment_controller import Controller

    class FakeDocker:
        writes = 0
        mismatch = False

        def observe(self, assignment, stage, create):
            if self.mismatch:
                raise Disagreement()
            if create:
                self.writes += 1
            return bool(self.writes)

    worker, _ = setup_job(env)
    path = tmp_path.resolve() / "private" / "inventory.sqlite"
    initialize_store(HostedStore.HOST_INVENTORY, path, application_directory=APPLICATION)
    inventory = create_sqlite_engine(path)
    with immediate_transaction(inventory) as db:
        bind_host(
            db,
            HostMetadata(
                host_id=DEPLOYMENT_ID,
                deployment_id=DEPLOYMENT_ID,
                filesystem_identity="docker:epm-local-hosting-test",
                agent_contract_version="h07-local",
                created_at=worker.clock(),
            ),
            application_directory=APPLICATION,
        )
    docker = FakeDocker()
    controller = Controller(worker.engine, inventory, docker, worker.host, worker.clock)
    first = worker.claim().effect
    assert controller.execute(Command(verb="inspect", effect=first)) is None
    with pytest.raises(Disagreement):
        controller.execute(
            Command(verb="apply", effect=first.model_copy(update={"fingerprint": "0" * 64}))
        )
    original = controller.execute(Command(verb="apply", effect=first))
    env["clock"].value += 91000
    second = worker.claim().effect
    with pytest.raises(Disagreement):
        controller.execute(Command(verb="apply", effect=first))
    assert (
        controller.execute(Command(verb="inspect", effect=second)).evidence_ref
        == original.evidence_ref
    )
    docker.mismatch = True
    with pytest.raises(Disagreement):
        controller.execute(Command(verb="apply", effect=second))
    assert docker.writes == 1
    with inventory.connect() as db:
        assert db.scalar(text("SELECT highest_fence FROM provisioning_effects")) == second.fence


def test_directory(env):
    from app.modules.hosted_admin.application.ui_contracts import AdminFilters
    from app.platform.hosted_contracts.authority import ObservationQuery
    from app.platform.hosted_contracts.values import DeploymentScope

    worker, op = setup_job(env)

    def page(state):
        return (
            env["service"]
            .list_operators(
                actor(),
                ObservationQuery(deployment_id=DEPLOYMENT_ID, scope=DeploymentScope(), limit=10),
                AdminFilters(setup_state=state),
            )
            .directory.data
        )

    item = page("in_progress").items[0]
    assert item.provision_operation_id == op
    worker.adapter.error = TimeoutError()
    assert worker.once()
    assert page("in_progress").matching_total == 0
    assert page("needs_attention").items[0].provision_operation_id == op
    assert (
        env["service"].detail_operator(actor(), item.operator_id).operator.provision_operation_id
        == op
    )


def test_private_channel(env):
    import socket
    import os
    from threading import Thread
    from app.modules.hosted_admin.infrastructure.provision_channel import (
        handle,
        Command,
        receive,
        Reply,
    )

    worker, _ = setup_job(env)
    effect = worker.claim().effect

    class Receiver:
        calls = 0

        def execute(self, cmd):
            self.calls += 1
            return worker.adapter.apply(cmd.effect)

    receiver = Receiver()
    for offset in (0, 1):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(3)
            client.sendall(Command(verb="apply", effect=effect).model_dump_json().encode() + b"\n")
            thread = Thread(target=handle, args=(server, os.getuid() + offset, receiver))
            thread.start()
            reply = receive(client, os.getuid(), Reply)
            thread.join()
            if offset:
                assert reply.status == "disagreement"
            else:
                assert reply.receipt.matches(effect)
    assert receiver.calls == 1


def test_service_startup(env, tmp_path):
    from app.modules.hosted_admin.infrastructure.provision_channel import Channel
    from app.modules.hosted_admin.infrastructure.provision_service import open_worker
    from app.modules.hosted_admin.tests.test_admin_control import APPLICATION
    from pathlib import Path

    worker, op = setup_job(env)
    registry = Path(worker.engine.url.database)
    channel = Channel(worker.host.deployment, tmp_path / "unavailable.sock", 0)
    service = open_worker(registry, APPLICATION, worker.host, channel)
    assert service.once()
    assert status(worker, op)["action"] == "reconcile"
    other = Host(
        worker.host.deployment.model_copy(update={"profile": Profile.HOSTED}), DEPLOYMENT_ID
    )
    with pytest.raises(ValueError, match="Wrong provisioning deployment"):
        open_worker(registry, APPLICATION, other, channel)


def test_receipt_mismatch_pauses(env):
    worker, op = setup_job(env)
    job = worker.claim()
    wrong = job.effect.model_copy(update={"operator_id": str(uuid4())})
    assert worker.publish(job, Receipt(effect=wrong, evidence_ref="storage:mismatch"))
    state = status(worker, op)
    assert state["reason"] == "ownership_mismatch"
    assert state["action"] is None
    assert len(state["completed"]) == 1
    assert not worker.once()


def protection_job(env):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from app.modules.host_agent.infrastructure.assignment_workspace import Assignment
    from app.modules.hosted_admin.infrastructure.automation import ProtectionProof

    worker, op = setup_job(env)
    worker.sender_key = X25519PrivateKey.generate().public_key()
    for stage in ("prepare", "initialize", "verify"):
        job = worker.claim()
        a = Assignment.from_registry(job.row, worker.host.deployment.domain)
        assert worker.publish(job, Receipt(effect=job.effect, evidence_ref=stage + ":" + a.digest))
    job = worker.claim()
    assert job.effect.stage == "protect"
    proof = ProtectionProof(
        profile=Profile.LOCAL,
        assignment=a.digest,
        operator_point=str(uuid4()),
        control_point=str(uuid4()),
        captured=worker.clock(),
        control_captured=worker.clock(),
        verified=worker.clock(),
        usage=2500000,
    )
    return worker, job, Receipt(effect=job.effect, evidence_ref=proof.reference, protection=proof)


def blocked(worker):
    with worker.engine.connect() as db:
        assert db.scalar(text("SELECT state FROM capacity_commitments")) == "pending"
        assert db.scalar(text("SELECT count(*) FROM invitations")) == 0
        assert db.scalar(text("SELECT count(*) FROM invitation_outbox")) == 0
        assert db.scalar(text("SELECT setup_state FROM operators")) == "pending"
        assert (
            db.scalar(text("SELECT count(*) FROM provisioning_receipts WHERE stage='protect'")) == 0
        )


@pytest.mark.parametrize("failure", ["missing", "profile", "stale", "disabled", "revision"])
def test_ready_fences(env, failure):
    worker, job, result = protection_job(env)
    if failure in ("disabled", "revision"):
        with worker.engine.begin() as db:
            if failure == "disabled":
                db.execute(
                    text(
                        "UPDATE operators SET desired_access='disabled',access_epoch=access_epoch+1,revision=revision+1"
                    )
                )
            else:
                db.execute(text("UPDATE operators SET revision=revision+1"))
        assert not worker.publish(job, result)
    else:
        proof = result.protection
        if failure == "profile":
            proof = proof.model_copy(update=dict(profile=Profile.HOSTED))
        elif failure == "stale":
            proof = proof.model_copy(update=dict(verified=1, captured=1, control_captured=1))
        else:
            proof = None
        assert worker.publish(
            job,
            Receipt(
                effect=job.effect,
                protection=proof,
                evidence_ref=proof.reference if proof else "missing",
            ),
        )
    blocked(worker)


def test_ready_rollback_and_resume(env, monkeypatch):
    from app.modules.hosted_admin.infrastructure import provision_ready

    worker, job, result = protection_job(env)

    def fail(*args):
        raise RuntimeError("sender key unavailable")

    with monkeypatch.context() as m:
        m.setattr(provision_ready, "sealed_generation", fail)
        with pytest.raises(RuntimeError, match="sender key"):
            worker.publish(job, result)
    blocked(worker)
    assert worker.publish(job, result)
    assert not worker.publish(job, result)
    assert not worker.once()
    with worker.engine.connect() as db:
        assert db.scalar(text("SELECT state FROM capacity_commitments")) == "active"
        assert db.scalar(text("SELECT count(*) FROM capacity_commitments")) == 1
        assert db.scalar(text("SELECT effective_enabled FROM operator_source_observations")) == 0
        info = (
            db.execute(
                text("""SELECT b.*,i.token_hash,i.expires_at,i.created_at,i.state AS delivery,
            m.registry_generation FROM invitation_outbox b JOIN invitations i USING(invitation_id) CROSS JOIN control_meta m""")
            )
            .mappings()
            .one()
        )
        assert info.delivery == "pending_delivery" and info.state == "pending"
        assert info.registry_watermark == info.registry_generation
        assert (
            info.generation == 1 and info.sealed_payload and info.token_hash != info.sealed_payload
        )
        assert info.expires_at - info.created_at == 7 * 24 * 60 * 60 * 1000
    assert status(worker, job.effect.operation_id)["stage"] == "Ready for claim"
    detail = env["service"].detail_operator(actor(), job.effect.operator_id)
    assert detail.subscription.dispatch_status == "confirmed"
    assert (
        detail.subscription.effective_plan_code == "pilot"
        and detail.subscription.effective_policy_revision == 1
    )
    assert detail.subscription.effective_receipt_ref.startswith("source-receipt:")
    item = detail.operator
    assert item.setup_state == "ready_for_claim"


def test_failed_backup_retries_protect_only(env):
    worker, job, result = protection_job(env)
    assert worker.publish(job, Retryable())
    blocked(worker)
    env["clock"].value = status(worker, job.effect.operation_id)["nextDue"]
    retry = worker.claim()
    assert retry.effect.stage == "protect" and retry.effect.effect_id == job.effect.effect_id
    assert worker.publish(retry, result.model_copy(update={"effect": retry.effect}))
    assert not worker.once()


def test_failed_protection_cannot_issue_manually(env):
    from app.modules.hosted_access.tests.test_central_login import invitations, NOW
    from app.modules.hosted_access.application.managed_provider import ProviderDenied
    from app.modules.hosted_admin.application.errors import AdminConflictError

    worker, job, _ = protection_job(env)
    assert worker.publish(job, Retryable())
    with worker.engine.connect() as db, pytest.raises(AdminConflictError):
        env["service"]._require_manual(db, job.effect.operator_id)
    central = invitations(worker)
    central.clock = lambda: NOW * 1000
    with pytest.raises(ProviderDenied):
        central.issue(
            "session",
            job.effect.operator_id,
            expected_revision=job.effect.target_revision,
            access_epoch=job.effect.access_epoch,
            expires_at=NOW * 1000 + 30000,
        )
    blocked(worker)


def test_policy_correction_waits_for_automatic_ready(env, tmp_path):
    from app.modules.host_agent.application.assignment_contracts import Assignment
    from app.modules.host_agent.infrastructure.manual_provision import initialize_disabled
    from app.modules.hosted_admin.tests.provision_policy import (
        refused_correction,
        verify_ready_delivery,
    )
    from app.platform.hosted_schema import initialize_store
    from app.platform.schema_resources import HostedStore
    from app.platform.sqlite_engine import create_sqlite_engine
    from app.modules.hosted_admin.tests.test_admin_control import APPLICATION

    worker, job, result = protection_job(env)
    assignment = Assignment.from_registry(job.row, worker.host.deployment.domain)
    path = tmp_path.resolve() / "access.sqlite"
    initialize_store(HostedStore.HOSTED_ACCESS, path, application_directory=APPLICATION)
    engine = create_sqlite_engine(path)
    try:
        initialize_disabled(engine, assignment, worker.clock)
    finally:
        engine.dispose()
    correction = refused_correction(env, assignment)
    assert worker.publish(job, result)
    verify_ready_delivery(env, assignment, correction, path)
