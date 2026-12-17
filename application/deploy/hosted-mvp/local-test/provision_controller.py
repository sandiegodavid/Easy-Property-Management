"""Development only. Serialized local Docker volume allocation, no public listener."""

import fcntl
import os
from pathlib import Path
import socket
from held_gateway import GENERATION, READY
from app.modules.host_agent.infrastructure.assignment_workspace import Assignment
from app.modules.hosted_admin.infrastructure.provision_worker import ASSIGNMENTS, OWNED
import sqlite3

from common import DEPLOYMENT_ID, now_ms
from sqlalchemy import create_engine, text

from app.modules.host_agent.infrastructure.schema_store import bind_host, HostMetadata
from assignment_docker import LocalDocker
from app.modules.host_agent.infrastructure.assignment_controller import Controller
from app.modules.hosted_admin.infrastructure.automation import Deployment, Profile
from app.modules.hosted_admin.infrastructure.provision_channel import handle
from app.modules.hosted_admin.infrastructure.provision_worker import (
    Host,
)
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

HOST = Host(Deployment(profile=Profile.LOCAL, deployment_id=DEPLOYMENT_ID), DEPLOYMENT_ID)
CHANNEL = Path("/channel/controller.sock")
WORKER_UID = 65532
GENERATION_LENGTH = 64


def reconcile_gateway(controller):
    generation = GENERATION.read_text()
    if len(generation) != GENERATION_LENGTH:
        return
    if not READY.is_file() or READY.read_text() != generation:
        READY.write_text(generation)
    with controller.registry.connect() as db:
        rows = (
            db.execute(
                text(
                    ASSIGNMENTS
                    + """
            AND j.host_id=:host AND j.state='succeeded' AND j.stage='ready'
            AND o.kind='provision' AND o.operator_id=p.operator_id
            AND p.desired_access='enabled' AND p.access_epoch=j.access_epoch
            AND c.state='active' AND d.state='applied' AND d.observed_release_id=j.release_id
            """
                ),
                controller.host.params(),
            )
            .mappings()
            .all()
        )
        rows.extend(
            db.execute(
                text(
                    OWNED
                    + """
            AND j.host_id=:host AND j.stage IN ('verify','protect')"""
                ),
                controller.host.params(),
            )
            .mappings()
            .all()
        )
    for row in rows:
        try:
            target = Assignment.from_registry(row, controller.host.deployment.domain)
            marker = READY.parent / (".verified-" + target.workspace_slug)
            if (
                marker.is_file()
                and marker.read_text() == generation + ":epm-" + target.workspace_id
            ):
                continue
            if not controller.registered(target) or not initialized(
                controller, target, row.assignment_revision
            ):
                raise ValueError("Unverified workspace")
            controller.runtime.restore_route(target)
        except Exception as error:
            print("Route verification pending:", row.operation_id, type(error).__name__, flush=True)


def initialized(controller, target, revision):
    with controller.registry.connect() as db:
        return db.scalar(
            text("""SELECT 1 FROM provisioning_receipts
            WHERE operation_id=:op AND target_revision=:rev AND stage='initialize'
            AND evidence_ref=:ref"""),
            dict(op=target.operation_id, rev=revision, ref="initialize:" + target.digest),
        )


def serve(controller):
    with CHANNEL.with_suffix(".lock").open("a") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        CHANNEL.unlink(missing_ok=True)
        server.bind(str(CHANNEL))
        CHANNEL.chmod(0o660)
        server.listen(4)
        server.settimeout(2)
        while True:
            try:
                reconcile_gateway(controller)
            except Exception as error:
                print("Gateway reconciliation pending:", type(error).__name__, flush=True)
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                try:
                    handle(conn, WORKER_UID, controller)
                except OSError:
                    continue


if __name__ == "__main__":
    directory = Path("/inventory/private")
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / "inventory.sqlite"
    initialize_store(
        HostedStore.HOST_INVENTORY,
        path,
        application_directory=Path(os.environ["EPM_APPLICATION_DIR"]),
    )
    registry = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect("file:/registry/admin.sqlite?mode=ro", uri=True),
    )
    inventory = create_sqlite_engine(path)
    with immediate_transaction(inventory) as db:
        created = db.scalar(text("SELECT created_at FROM host_identity"))
        bind_host(
            db,
            HostMetadata(
                host_id=HOST.host_id,
                deployment_id=DEPLOYMENT_ID,
                filesystem_identity="docker:epm-local-hosting-test",
                agent_contract_version="h07-local",
                created_at=created or now_ms(),
            ),
            application_directory=Path(os.environ["EPM_APPLICATION_DIR"]),
        )
    from local_protection import LocalProtection

    controller = Controller(registry, inventory, LocalDocker(), HOST, now_ms)
    controller.recovery = LocalProtection(controller, Path("/recovery"))
    serve(controller)
