"""Private assignment controller and lifecycle of the separate business listener."""

from app.modules.host_agent.infrastructure.assignment_recovery import operator_point
from app.platform.sqlite_engine import create_sqlite_engine
from local_recovery import build_local_recovery_service
from http.server import BaseHTTPRequestHandler, HTTPServer
import local_observation
import os
import json
from sqlalchemy import text
from local_claim import Owner, project, test_subject
from assigned_app import Business
from pathlib import Path


from common import LOCAL_HOST_SUFFIX, now_ms
from local_recovery import LOCAL_KMS_KEY
from app.modules.host_agent.infrastructure.assignment_workspace import (
    Assignment,
    AssignmentWorkspace,
    ProvisionPaths,
)


MAX_COMMAND = 4096


def acknowledge(handler, target, store, recovery):
    revision = int(handler.path.split("/")[-1])
    store.prepare(target, create=False)
    if not operator_point(recovery, target, False):
        handler.send_error(503)
        return
    path = store.paths.control_root / "invitation-revision"
    if path.exists() and int(path.read_text()) > revision:
        handler.send_error(409)
        return
    path.write_text(str(revision))
    handler.send_response(200)
    handler.end_headers()
    handler.wfile.write(f"{target.operator_id}:{target.access_epoch}:{revision}".encode())
    return


def main():
    target = Assignment.model_validate_json(os.environ["EPM_ASSIGNMENT"])
    roots = [Path("/" + part) for part in ("workspace", "control", "scratch")]
    for root in roots:
        root.chmod(0o700)
    roots[0] = roots[0] / "workspace"
    roots[0].mkdir(mode=0o700, exist_ok=True)
    store = AssignmentWorkspace(ProvisionPaths(*roots), Path("/opt/epm/app"), LOCAL_KMS_KEY, now_ms)
    claimed = None
    if (roots[1] / "initialized.sha256").exists():
        access = create_sqlite_engine(roots[1] / "access.sqlite")
        with access.connect() as db:
            claimed = db.scalar(text("SELECT claim_assignment_revision FROM access_meta"))
    if not claimed:
        store.prepare(target, create=True)
        access = create_sqlite_engine(roots[1] / "access.sqlite")
    elif (roots[1] / "initialized.sha256").read_text() != target.digest:
        raise ValueError("Assignment changed")

    recovery, _ = build_local_recovery_service(
        control_root=roots[1],
        workspace_root=roots[0],
        scratch_root=roots[2],
        access_engine=access,
        application_dir=Path("/opt/epm/app"),
        assignment=target,
        backup_root=Path("/recovery"),
    )

    owner = Owner(
        target,
        access,
        roots[1] / "invitation-revision",
        Business(access, store.paths, recovery, target.support_contact),
    )
    if claimed:
        resume_active(owner)
    serve(target, store, recovery, owner)


def resume_active(owner):
    target = owner.target
    with owner.access.connect() as db:
        row = db.execute(text("SELECT * FROM access_meta WHERE id=1")).mappings().one()
    if row.effective_access != "enabled":
        return
    binding = project(target, test_subject(target.email_key), int(owner.revision.read_text()) + 2)
    if (
        row.operator_id,
        row.workspace_id,
        row.deployment_id,
        row.binding_id,
        row.subject,
        row.access_epoch,
        row.claim_assignment_revision,
        row.effective_policy_id,
        row.maintenance_operation_id,
    ) != (
        target.operator_id,
        target.workspace_id,
        target.deployment_id,
        binding.binding_id,
        binding.subject,
        target.access_epoch,
        binding.assignment_revision,
        target.policy_id,
        None,
    ):
        raise ValueError("Active assignment does not match its protected registration")
    owner.start(binding)


def recovery_point(self, store, target, recovery):
    store.prepare(target, create=False)
    point = operator_point(recovery, target, self.command == "POST")
    self.send_response(200 if point else 204)
    self.end_headers()
    if point:
        self.wfile.write(point.model_dump_json().encode())


def read_status(self, owner, target, store):
    if self.path == "/internal/observation":
        data = local_observation.snapshot(owner.access, owner.start.business_engine)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(data)
        return
    if self.path in ("/internal/verify", "/internal/identity"):
        if self.path == "/internal/verify":
            store.prepare(target, create=False)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(target.digest.encode())
        return
    self.send_error(403)


def serve(target, store, recovery, owner):
    class Held(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path == "/internal/claim":
                return process_claim(self, owner)
            if self.path != "/internal/capture":
                self.send_error(403)
                return
            self.do_GET()

        def do_GET(self):
            if self.headers.get_all("Host") != [f"{target.workspace_slug}.{LOCAL_HOST_SUFFIX}"]:
                self.send_error(403)
                return
            if (self.command, self.path) in {
                ("GET", "/internal/inspect"),
                ("POST", "/internal/capture"),
            }:
                return recovery_point(self, store, target, recovery)
            if self.path.startswith("/internal/revision/"):
                return acknowledge(self, target, store, recovery)
            read_status(self, owner, target, store)

    HTTPServer(("0.0.0.0", 8000), Held).serve_forever()


def process_claim(self, owner):
    try:
        if self.headers.get_all("Host") != [f"{owner.target.workspace_slug}.{LOCAL_HOST_SUFFIX}"]:
            raise ValueError
        size = int(self.headers["Content-Length"])
        if not 0 < size <= MAX_COMMAND:
            raise ValueError
        result = owner.handle(self.rfile.read(size))
    except Exception as exc:
        print("Private claim unavailable", type(exc).__name__, flush=True)
        self.send_error(503)
        return
    self.send_response(200)
    self.end_headers()
    self.wfile.write(json.dumps(result).encode())
    return


if __name__ == "__main__":
    main()
