"""No external transport. Only encrypted generations enter the local inbox."""

from http.server import BaseHTTPRequestHandler
from socketserver import UnixStreamServer
from threading import Thread
from http import HTTPStatus
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
import json
import re
import os
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import sleep

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from sqlalchemy import text

from local_login import Login
from common import DEPLOYMENT_ID, LOCAL_HOST_SUFFIX, now_ms
from app.modules.host_agent.infrastructure.docker_engine import UnixConnection
from app.modules.hosted_admin.infrastructure.mail_dispatch import Journal, Sender, Policy
from app.modules.hosted_admin.infrastructure.mail_provider import unseal
from app.modules.hosted_admin.infrastructure.mail_protection import covers
from app.modules.hosted_admin.infrastructure.invitation_delivery import latest, summary
from app.modules.hosted_admin.application.errors import AdminConflictError
from app.modules.hosted_recovery.infrastructure.r2_store import LocalDirectoryObjectStore
from app.platform.sqlite_engine import create_sqlite_engine

MAX_FLOW = 4096
INBOX = Path("/inbox")


def handoff(control, actor, operator, data):
    now = control.clock()
    with control.engine.connect() as db:
        control.verify_actor(db, actor, now=now, sensitive=True)
        op = db.scalar(
            text("""SELECT j.operation_id FROM provisioning_jobs j
          JOIN admission_attempts a USING(operation_id)
          WHERE j.operator_id=:operator AND j.deployment_id=:deployment
          AND a.state='committed' AND j.state='succeeded'"""),
            dict(operator=operator, deployment=actor.deployment_id),
        )
        row = latest(db, op)
        if (
            not row
            or not summary(row, now)["inbox"]
            or row.generation != data.get("generation")
            or not (INBOX / row.invitation).is_file()
        ):
            raise AdminConflictError("stale_invitation", "Refresh the test inbox.")
        return issue_link(row, now)


def issue_link(row, now):
    code = token_urlsafe(32)
    path = INBOX / ("open-" + sha256(code.encode()).hexdigest())
    with path.open("x") as f:
        json.dump(
            dict(
                op=row.operation_id,
                id=row.invitation,
                expires=min(now + 60000, row.expires),
                revision=row.rev,
            ),
            f,
        )
    return dict(url=f"http://{row.slug}.{LOCAL_HOST_SUFFIX}/auth/start#handoff={code}")


def redeem(worker, host, code):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise ValueError
    worker.journal.reconcile(worker.engine)
    path = INBOX / ("open-" + sha256(code.encode()).hexdigest())
    item = json.loads(path.read_text())
    path.unlink()
    with worker.engine.connect() as db:
        row = latest(db, item["op"])
        now = worker.clock()
        if (
            not row
            or item["expires"] <= now
            or row.invitation != item["id"]
            or row.rev != item["revision"]
            or host != f"{row.slug}.{LOCAL_HOST_SUFFIX}"
            or not summary(row, now)["inbox"]
        ):
            raise ValueError
        sealed = (INBOX / row.invitation).read_text()

        return unseal(worker.key, row, payload=sealed)


class Exchange(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/health/ready":
            self.send_error(404)
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def do_POST(self):
        try:
            if self.path == "/flow":
                size = int(self.headers["Content-Length"])
                if not 0 < size <= MAX_FLOW:
                    raise ValueError
                result = self.server.login.dispatch(
                    self.headers["Host"], json.loads(self.rfile.read(size))
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())
                return
            if self.path != "/auth/start" or self.headers.get("Content-Length") != "43":
                raise ValueError
            redeem(self.server.worker, self.headers.get("Host"), self.rfile.read(43).decode())
        except Exception:
            self.send_error(403)
            return
        self.send_response(204)
        self.end_headers()


def serve(worker):
    path = Path("/mail-channel/open.sock")
    path.unlink(missing_ok=True)
    server = UnixStreamServer(str(path), Exchange)
    server.worker = worker
    server.login = Login(worker, redeem)
    Thread(target=server.serve_forever, daemon=True).start()
    Thread(target=reconcile_claims, args=(server.login.claims,), daemon=True).start()


def reconcile_claims(claims):
    after = ""
    while True:
        try:
            after = claims.reconcile("local_docker", after=after, limit=6)
        except Exception:
            print("Local claim reconciliation paused. Retrying.", flush=True)
        sleep(3)


class Inbox:
    profile = "local_docker"

    def __init__(self, root):
        self.root = root

    def submit(self, row, token):
        path = self.root / row.invitation
        if not path.exists():
            with path.open("xb") as f:
                f.write(row.sealed_payload.encode())
                f.flush()
                os.fsync(f.fileno())
        if path.read_text() != row.sealed_payload:
            raise ValueError("Mismatched inbox generation")
        return "delivered", row.invitation

    def prune(self, engine):
        with engine.connect() as db:
            for path in self.root.iterdir():
                if path.name.startswith("open-"):
                    if path.stat().st_mtime * 1000 + 60000 < now_ms():
                        path.unlink(missing_ok=True)
                elif not db.scalar(
                    text(
                        "SELECT 1 FROM invitations WHERE invitation_id=:id "
                        "AND state IN ('sent','pending_delivery') AND expires_at>:now"
                    ),
                    dict(id=path.name, now=now_ms()),
                ):
                    path.unlink(missing_ok=True)


class LocalCheckpoint:
    def __init__(self, engine, root):
        self.engine = engine
        self.root = root

    def checkpoint(self, row):
        path = self.root / row.invitation
        if not path.exists():
            with TemporaryDirectory(dir=self.root) as tmp:
                copy = Path(tmp) / "admin.sqlite"
                with self.engine.connect() as db, closing(sqlite3.connect(copy)) as target:
                    db.connection.driver_connection.backup(target)
                if not covers(copy, row):
                    return None
                copy.rename(path)
        return row.invitation if covers(path, row) else None

    def ready(self, row):
        with closing(UnixConnection(Path("/probe/gateway.sock"))) as conn:
            conn.request(
                "GET", f"/revision/{row.rev}", headers={"Host": f"{row.slug}.{LOCAL_HOST_SUFFIX}"}
            )
            response = conn.getresponse()
            return (
                response.status == HTTPStatus.OK
                and response.read(128) == f"{row.operator}:{row.epoch}:{row.rev}".encode()
            )


if __name__ == "__main__":
    if sys.argv[1:] == ["--healthcheck"]:
        with closing(UnixConnection("/mail-channel/open.sock")) as connection:
            connection.timeout = 2
            connection.request("GET", "/health/ready")
            sys.exit(0 if connection.getresponse().status == HTTPStatus.NO_CONTENT else 1)
    engine = create_sqlite_engine(Path("/data/admin.sqlite"))
    root = Path("/mail")
    inbox = Inbox(INBOX)
    journal = Journal(LocalDirectoryObjectStore(root / "journal"), DEPLOYMENT_ID)
    worker = Sender(
        engine,
        inbox,
        LocalCheckpoint(engine, root),
        journal,
        Policy(
            key=X25519PrivateKey.from_private_bytes(Path("/sender/private").read_bytes()),
            clock=now_ms,
            budget=100,
        ),
    )
    journal.reconcile(engine)
    serve(worker)
    while True:
        try:
            inbox.prune(engine)
            worker.once()
        except Exception:
            print("Local delivery paused. Check recovery and sender configuration.", flush=True)
        sleep(3)
