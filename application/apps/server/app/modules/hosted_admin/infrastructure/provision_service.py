"""Shared process entry for a supervisor with trusted registry and private agent pins."""

import logging
from pathlib import Path
from threading import Event, Thread, Lock
from time import sleep, time_ns

from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.h07_alerts import H07AlertTracker
from app.modules.hosted_admin.infrastructure.provision_channel import Channel
from app.modules.hosted_admin.infrastructure.provision_worker import Host, Worker
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.hosted_schema import validate_schema
from app.platform.schema_resources import HostedStore

LOG = logging.getLogger(__name__)


def open_worker(
    registry: Path, application: Path, host: Host, channel: Channel, *, sender_key=None
):
    if not registry.is_file() or registry.is_symlink() or not channel.path.is_absolute():
        raise ValueError("Invalid private provisioning configuration")
    engine = create_sqlite_engine(registry)
    with immediate_transaction(engine) as db:
        validate_schema(db, HostedStore.ADMIN, application_directory=application)
        meta = db.execute(text("SELECT deployment_id,public_base_domain FROM control_meta")).one()
        if tuple(meta) != (host.deployment.deployment_id, host.deployment.domain):
            raise ValueError("Wrong provisioning deployment")
    return Worker(engine, host, channel, lambda: time_ns() // 1_000_000, sender_key=sender_key)


def evaluate_alerts(worker: Worker, tracker: H07AlertTracker):
    evaluation = tracker.evaluate(
        worker.engine,
        deployment_id=worker.host.deployment.deployment_id,
        profile=worker.host.deployment.profile.value,
        now=worker.clock(),
    )
    for alert in evaluation.new_alerts:
        LOG.warning(
            "H07 alert %s %s %s: %s",
            alert.kind,
            alert.operation_id,
            alert.stage,
            alert.summary,
        )
    for notice in evaluation.recovered:
        LOG.info(
            "H07 alert recovered %s %s %s",
            notice.previous_kind,
            notice.operation_id,
            notice.stage,
        )
    return evaluation


def supervise(worker: Worker, *, tracker: H07AlertTracker | None = None):
    """Compose or the host supervisor restarts on fatal registry failure."""
    active_tracker = tracker or H07AlertTracker()
    stop = Event()
    lock = Lock()

    def sample():
        with lock:
            try:
                evaluate_alerts(worker, active_tracker)
            except Exception as exc:
                LOG.warning("H07 alert evaluation failed (%s)", type(exc).__name__)

    def monitor():
        while not stop.wait(2):
            sample()

    thread = Thread(target=monitor, daemon=True, name="provision-alerts")
    thread.start()
    try:
        while True:
            # Observe expired leases before claim replaces their deadlines.
            sample()
            if not worker.once():
                sleep(2)
    finally:
        stop.set()
        thread.join()
