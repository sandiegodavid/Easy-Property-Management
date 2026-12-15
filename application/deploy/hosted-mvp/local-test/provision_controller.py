"""Development only. Serialized local Docker volume allocation, no public listener."""

import fcntl
import os
from pathlib import Path
import socket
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


def serve(controller):
    with CHANNEL.with_suffix(".lock").open("a") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        CHANNEL.unlink(missing_ok=True)
        server.bind(str(CHANNEL))
        CHANNEL.chmod(0o660)
        server.listen(4)
        while True:
            conn, _ = server.accept()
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
