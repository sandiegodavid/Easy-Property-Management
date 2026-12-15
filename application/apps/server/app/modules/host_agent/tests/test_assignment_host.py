"""Real Admin and host stores with isolated native boundaries."""

import pytest
from types import SimpleNamespace
from sqlalchemy import text
from app.modules.host_agent.application.build_inputs import PrincipalRange
from app.modules.host_agent.infrastructure.assignment_controller import Controller
from app.modules.host_agent.infrastructure.assignment_host import NativeOwners, HeldEvidence
from app.modules.host_agent.infrastructure.inventory import Inventory
from app.modules.host_agent.infrastructure.schema_store import HostMetadata, bind_host
from app.modules.host_agent.tests.test_agent import Driver
from app.modules.hosted_admin.infrastructure.automation import Profile
from app.modules.hosted_admin.infrastructure.provision_channel import Command
from app.modules.hosted_admin.infrastructure.provision_worker import Host, Worker
from app.modules.hosted_admin.tests.test_admin_control import (
    APPLICATION,
    DEPLOYMENT_ID,
    env as env,
    _automatic,
    _authorize,
    _draft,
)
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


def host_inventory(tmp_path):
    path = tmp_path.resolve() / "private" / "inventory.sqlite"
    initialize_store(HostedStore.HOST_INVENTORY, path, application_directory=APPLICATION)
    identity = HostMetadata(
        host_id=DEPLOYMENT_ID,
        deployment_id=DEPLOYMENT_ID,
        filesystem_identity="synthetic-ext4",
        agent_contract_version="host-agent-v1",
        created_at=1,
    )
    engine = create_sqlite_engine(path)
    with immediate_transaction(engine) as db:
        bind_host(db, identity, application_directory=APPLICATION)
    bounds = PrincipalRange(first=100000, last=100100, reserved=(100000,))
    inventory = Inventory(
        path,
        application_directory=APPLICATION,
        identity=identity,
        uids=bounds,
        gids=bounds,
        projects=PrincipalRange(first=1, last=100),
        public_domain="stedana.com",
        system_ids=lambda: (set(), set()),
    )
    return engine, inventory


class Effects(Driver):
    initialized = False
    published = False

    def observation(self, command):
        result = super().observation(command)
        if command.effect.kind == "initialize_container":
            return result.model_copy(update={"image_digest": "d" * 64})
        return result

    def verify_or_initialize(self, a, allocation, create):
        self.initialized = self.initialized or create
        return self.initialized

    def auth_effect(self, command, allocation, inspect_only=False):
        return self.observation(command).model_copy(
            update={"ingress_state": "held", "ingress_revision": 3}
        )


class Projections:
    published = False

    def publish(self, a, allocation):
        self.published = True

    def inspect(self, a, allocation):
        if self.published:
            return HeldEvidence(
                assignment_digest=a.digest,
                manifest_ref="manifest:held",
                manifest_sha256="e" * 64,
                private_health=True,
                business_denied=True,
                source_disabled=True,
                isolated=True,
            )


class Adapter:
    def __init__(self, controller):
        self.controller = controller
        self.deployment = controller.host.deployment

    def inspect(self, effect):
        return self.controller.execute(Command(verb="inspect", effect=effect))

    def apply(self, effect):
        return self.controller.execute(Command(verb="apply", effect=effect))


@pytest.mark.parametrize("env", ["stedana.com"], indirect=True)
def test_held_host(env, tmp_path):
    held_worker(env, tmp_path)


def held_worker(env, tmp_path):
    admission = _automatic(env, Profile.HOSTED)
    result = admission.create(_authorize(admission, _draft()))
    registry = env["engine"]
    with registry.connect() as db:
        ws = db.scalar(text("SELECT workspace_id FROM operators"))
    op = result["operatorId"]
    engine, inventory = host_inventory(tmp_path)
    effects = Effects(inventory.path)
    effects.engine = SimpleNamespace(require_image=lambda digest: None)
    effects.storage = SimpleNamespace(verify=lambda allocation: True)
    backup = SimpleNamespace(
        resolve=lambda uid: SimpleNamespace(
            operator_id=op,
            workspace_id=ws,
            namespace_prefix=f"deployments/{DEPLOYMENT_ID}/operators/{op}/",
        )
    )
    owners = NativeOwners(inventory, effects, effects, backup, effects, Projections())
    controller = Controller(
        registry, engine, owners, Host(admission.scope, DEPLOYMENT_ID), env["clock"]
    )
    adapter = Adapter(controller)
    worker = Worker(registry, controller.host, adapter, env["clock"])
    for stage in ("reserve", "prepare", "initialize", "verify"):
        job = worker.claim()
        assert job.effect.stage == stage
        from threading import Event

        result = worker._run(job, Event())
        if stage != "reserve":
            assert adapter.inspect(job.effect) == result
        assert worker.publish(job, result)
    assert not worker.once()
    assert len(effects.applied) == 3
    with registry.connect() as db:
        assert db.scalar(text("SELECT stage FROM provisioning_jobs")) == "protect"
        assert db.scalar(text("SELECT count(*) FROM invitations")) == 0
        assert db.scalar(text("SELECT setup_state FROM operators")) == "pending"
    return worker, controller, effects


@pytest.mark.parametrize("env", ["stedana.com"], indirect=True)
def test_hosted_protection_and_ready(env, tmp_path, monkeypatch):
    from contextlib import closing
    import sqlite3
    from threading import Event
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from app.modules.host_agent.infrastructure.assignment_recovery import HostedProtection
    from app.modules.hosted_recovery.tests import test_h05_admin_control_recovery as control
    from app.modules.host_agent.tests.test_assignment_workspace import workspace
    from app.platform.sqlite_engine import create_sqlite_engine

    monkeypatch.syspath_prepend(str(APPLICATION / "deploy/hosted-mvp/local-test"))
    from local_recovery import build_local_recovery_service

    worker, controller, effects = held_worker(env, tmp_path)
    private = X25519PrivateKey.generate()
    worker.sender_key = private.public_key()
    job = worker.claim()
    a = controller.authorize(job.effect)
    monkeypatch.setattr(control, "DEPLOYMENT_ID", a.deployment_id)
    fixture = control._setup_control_fixture(tmp_path / "recovery")
    svc = fixture["service"]
    target = fixture["admin_db"]
    for engine, path in (
        (controller.registry, target),
        (controller.inventory, target.parent / "host_inventory.sqlite"),
    ):
        with engine.connect() as db, closing(sqlite3.connect(path)) as dest:
            db.connection.driver_connection.backup(dest)
    store = workspace(tmp_path.resolve() / "source")
    store.prepare(a, create=True)
    paths = store.paths
    access = create_sqlite_engine(paths.control_root / "access.sqlite")
    operator, catalog = build_local_recovery_service(
        control_root=paths.control_root,
        workspace_root=paths.workspace_root,
        scratch_root=paths.scratch_root,
        access_engine=access,
        application_dir=APPLICATION,
        assignment=a,
        backup_root=tmp_path.resolve() / "backup",
    )
    controller.recovery = HostedProtection(lambda _: operator, svc)
    svc.clock = operator.clock
    env["clock"].value = operator.clock()
    try:
        from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement

        with pytest.raises(Disagreement):
            controller.authorize(job.effect)
        job = worker.claim()
        from app.modules.hosted_admin.infrastructure.provision_worker import Retryable

        def unavailable(*args):
            raise Retryable()

        with monkeypatch.context() as patch:
            patch.setattr(svc, "execute", unavailable)
            with pytest.raises(Retryable):
                worker._run(job, Event())
        with worker.engine.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM invitations")) == 0
            assert db.scalar(text("SELECT state FROM capacity_commitments")) == "pending"
        with catalog.connect() as db:
            point = db.scalar(text("SELECT last_point_id FROM backup_state"))
            assert point
        proof = worker._run(job, Event())
        assert proof.protection.operator_point == point
        replay = worker.adapter.inspect(job.effect)
        assert replay.protection.control_point == proof.protection.control_point
        assert proof.protection.profile == Profile.HOSTED
        env["clock"].value = operator.clock()
        assert worker.publish(job, proof)
        assert not worker.once()
        with worker.engine.connect() as db:
            assert db.scalar(text("SELECT setup_state FROM operators")) == "ready_for_claim"
            assert db.scalar(text("SELECT count(*) FROM invitation_outbox")) == 1
        with worker.engine.connect() as db, closing(sqlite3.connect(target)) as dest:
            db.connection.driver_connection.backup(dest)
        check_hosted_dispatch(worker, svc, private, tmp_path)
        check_automatic_sign_in(worker, access, a, svc.clock)
        assert len(effects.applied) == 3
    finally:
        access.dispose()
        catalog.dispose()
        fixture["admin_rec_engine"].dispose()


def check_hosted_dispatch(worker, svc, private, tmp_path):
    from types import SimpleNamespace
    from app.modules.hosted_admin.infrastructure.mail_protection import HostedMailProtection
    from app.modules.hosted_admin.infrastructure.mail_dispatch import Sender, Journal, Policy
    from app.modules.hosted_admin.infrastructure.mail_provider import Resend
    from app.modules.hosted_recovery.infrastructure.r2_store import LocalDirectoryObjectStore

    calls = []

    def submit(path, **options):
        calls.append(path)
        return SimpleNamespace(
            raise_for_status=lambda: None, json=lambda: dict(id="qualified-test")
        )

    provider = Resend(
        SimpleNamespace(post=submit), "sender@example.invalid", "YWJjZGVmZ2hpamtsbW5vcA=="
    )
    projections = SimpleNamespace(
        identity_revision=lambda row: row.rev,
        source_revision=lambda row: row.rev,
        recovery_current=lambda row: True,
    )
    sender = Sender(
        worker.engine,
        provider,
        HostedMailProtection(svc, projections),
        Journal(LocalDirectoryObjectStore(tmp_path / "mail"), svc.deployment_id),
        Policy(private, svc.clock, 1),
    )
    assert sender.once()
    assert calls == ["/emails"]
    with worker.engine.connect() as db:
        assert db.scalar(text("SELECT state FROM invitation_outbox")) == "accepted"


def check_automatic_sign_in(worker, access, target, clock):
    from uuid import uuid4
    from types import SimpleNamespace
    from unittest.mock import Mock
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from app.modules.hosted_access.infrastructure.automatic_claim import Claims
    from app.modules.hosted_access.infrastructure.claim_source import ManagedSource
    from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
    from app.modules.hosted_access.infrastructure.central_invitations import CentralInvitations
    from app.modules.hosted_access.infrastructure.central_attempts import CentralAttempts
    from app.modules.hosted_access.infrastructure.central_login import CentralLogin
    from app.modules.hosted_access.infrastructure.shared_identity_entry import CurrentRegistry
    from app.modules.hosted_access.application.central_login import SourceLoginContext
    from app.modules.hosted_admin.infrastructure.invitation_delivery import latest
    from local_claim import project

    with worker.engine.connect() as db:
        row = latest(db, target.operation_id)
    signer = IdentitySigner("central-test", Ed25519PrivateKey.generate())
    directory = Mock()
    initial = project(target, "unbound-initial", row.rev)
    directory.registry = CurrentRegistry(
        lambda: SimpleNamespace(by_operator=lambda _: initial), worker.engine
    )
    setup = SimpleNamespace(realm=SimpleNamespace(alias=row.issuer))
    context = SourceLoginContext(
        operator_id=row.operator,
        assignment_revision=row.rev,
        access_epoch=row.epoch,
        target_origin=row.origin,
        source_attempt_id=str(uuid4()),
        source_browser_hash="d" * 64,
        return_path="/home",
        expires_at=clock() + 60000,
        invitation_id=row.invitation,
        invitation_hash=row.token_hash,
    )
    directory.resolve_start.return_value = directory.inspect_start.return_value = context
    attempts = CentralAttempts(worker.engine, setup, directory, clock=clock)
    invitations = CentralInvitations(worker.engine, None, clock=clock)
    invitations.automatic = Claims(worker.engine, clock, ManagedSource(directory, signer, clock))
    provider = Mock()
    service = CentralLogin(
        attempts, provider, deployment_id=row.deployment, invitations=invitations
    )
    wire_source(access, initial, directory, signer, clock)
    now = clock()
    provider.complete_google.return_value = (
        "cookie",
        SimpleNamespace(
            method="google",
            realm=row.issuer,
            email_key=row.email,
            subject="test-google",
            issued_at=now,
            authenticated_at=now,
            expires_at=now + 3600000,
        ),
    )
    provider.status_cache.observe.return_value = SimpleNamespace(
        checked_at=now, valid_until=now + 30000
    )
    attempt, browser = attempts.start("test", method="google")
    result = service.complete_google(attempt, browser, "synthetic")
    assert result.result["claim"]["result_id"] == row.invitation
    with worker.engine.connect() as db:
        assert latest(db, target.operation_id).setup_state == "active"


def wire_source(access, initial, directory, signer, clock):
    from types import SimpleNamespace
    from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
    from app.modules.hosted_access.infrastructure.operator_entry import _live_binding
    from app.modules.hosted_access.infrastructure.claim_grant import execute_grant
    from app.modules.host_agent.infrastructure.identity_relay import IdentityRelayCall
    from app.platform.sqlite_engine import immediate_transaction
    from app.platform.hosted_contracts.authority import ServiceAuthority

    binding = _live_binding(initial, access)
    actor = ServiceAuthority(
        deployment_id=initial.deployment_id,
        scope=initial.scope,
        service="admin",
        authenticated_channel_ref="test",
    )
    lifecycle = SourceLifecycle(
        access, mutation=lambda: immediate_transaction(access), binding=binding, clock=clock
    )
    inputs = SimpleNamespace(
        engine=access, clock=clock, central_key=lambda *_: signer.key.public_key()
    )

    def inspect(expected):
        assert expected == binding()
        with access.connect() as db:
            assert db.scalar(text("SELECT effective_access FROM access_meta")) == "enabled"
        return SimpleNamespace(effective_enabled=True, source_revision=3)

    directory.inspect_projection.side_effect = inspect
    directory.original_control.side_effect = lambda cmd: lifecycle.original(actor, cmd.reference())
    directory.execute_control.side_effect = lambda cmd, proof: execute_grant(
        lifecycle,
        inputs,
        actor,
        IdentityRelayCall(method="execute", command=cmd, claim_proof=proof),
    )
