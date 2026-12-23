"""Read-only local observation sockets. Admin never receives probe or claim access."""

from http import HTTPStatus
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5
from app.bootstrap.subscription import subscription_reader
from app.modules.hosted_access.application.handoff_channel import UnitReport
from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.platform.hosted_contracts.values import WorkspaceScope
from common import BINDING_ID
from common import (
    DEPLOYMENT_ID,
    LOCAL_HOST_SUFFIX,
    OPERATOR_ID,
    is_valid_container_name,
    is_valid_local_host,
    now_ms,
)
from socketserver import UnixStreamServer
from threading import Thread

from sqlalchemy import text
from app.modules.host_agent.infrastructure.docker_engine import UnixConnection
from app.modules.hosted_admin.infrastructure.admin_control import SourceObservationReading

MAX_SIZE = 1024
FIXTURE = Path("/fixture-status/read.sock")
ASSIGNED = Path("/assigned-status/read.sock")


def snapshot(access, business):
    with access.connect() as db:
        row = (
            db.execute(
                text("""SELECT operator_id,workspace_id,deployment_id,access_epoch,
        effective_access,usable_bytes,a.revision,binding_id,resource_generation,policy_revision,
        (SELECT operation_id FROM access_receipts WHERE kind IN
            ('initialize_binding','apply_policy') ORDER BY source_revision DESC LIMIT 1)
            AS receipt,committed_db_bytes+retained_file_bytes AS used
        FROM access_meta a JOIN usage_state u ON u.id=a.id WHERE a.id=1""")
            )
            .mappings()
            .one()
        )
    usage = UsageAccountingStore(access, business, clock=now_ms)
    terms = subscription_reader(usage)()
    if terms is None or terms.policy_revision != row.policy_revision:
        raise ValueError("Assignment changed")
    report = UnitReport(
        binding_id=row.binding_id,
        resource_generation=row.resource_generation,
        policy_revision=terms.policy_revision,
        policy_receipt=row.receipt,
        active_units=terms.active_units,
        measured_at=terms.measured_at,
    )
    return json.dumps(dict(row, units=report.model_dump(), observed=now_ms())).encode()


def fetch(conn, host):
    conn.timeout = 3
    try:
        conn.request("GET", "/internal/observation", headers={"Host": host})
        response = conn.getresponse()
        data = response.read(MAX_SIZE + 1)
        if response.status != HTTPStatus.OK or len(data) > MAX_SIZE:
            raise ValueError("Source unavailable")
        return data
    finally:
        conn.close()


def gateway_read(routes, host):
    name = (routes / host.split(".")[0]).read_text()
    if not is_valid_container_name(name):
        raise ValueError
    return fetch(HTTPConnection(name, 8000), host)


def listen(path, reader):
    if not path.parent.is_dir():
        return

    class Status(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.connection.settimeout(5)
            host = self.headers.get("Host", "")
            if self.path != "/internal/observation" or not is_valid_local_host(host):
                self.send_error(403)
                return
            try:
                data = reader(host)
            except Exception:
                self.send_error(503)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

    path.unlink(missing_ok=True)
    server = UnixStreamServer(str(path), Status)
    Thread(target=server.serve_forever, daemon=True).start()


def inspector(engine):
    def read(operator, workspace, epoch):
        with engine.connect() as db:
            slug = db.scalar(
                text("""SELECT workspace_slug FROM operators WHERE operator_id=:op
                AND workspace_id=:ws AND access_epoch=:epoch"""),
                dict(op=operator, ws=workspace, epoch=epoch),
            )
        if not slug:
            return None
        path = FIXTURE if operator == OPERATOR_ID else ASSIGNED
        data = json.loads(fetch(UnixConnection(path), f"{slug}.{LOCAL_HOST_SUFFIX}"))
        if (
            data["operator_id"],
            data["workspace_id"],
            data["deployment_id"],
            data["access_epoch"],
        ) != (operator, workspace, DEPLOYMENT_ID, epoch):
            return None
        binding_id = (
            BINDING_ID
            if operator == OPERATOR_ID
            else str(uuid5(NAMESPACE_URL, f"binding:{operator}:1"))
        )
        units = UnitReport.model_validate(data["units"])
        if (
            units.binding_id != binding_id
            or data["binding_id"] != binding_id
            or units.resource_generation != 1
            or data["resource_generation"] != 1
            or data["receipt"] != units.policy_receipt
            or data["policy_revision"] != units.policy_revision
        ):
            raise ValueError("Local binding changed")
        return SourceObservationReading(
            binding=SimpleNamespace(
                binding_id=binding_id,
                resource_generation=1,
                deployment_id=DEPLOYMENT_ID,
                scope=WorkspaceScope(operator_id=operator, workspace_id=workspace),
                access_epoch=epoch,
            ),
            units=units,
            effective_enabled=data["effective_access"] == "enabled",
            usage_bytes=data["used"],
            usable_bytes=data["usable_bytes"],
            source_revision=data["revision"],
            observed_at=data["observed"],
        )

    return read
