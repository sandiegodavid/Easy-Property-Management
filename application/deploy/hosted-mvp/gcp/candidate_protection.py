"""Restore assignment evidence through the host's existing peer-scoped backup proxy."""

import json
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from app.modules.host_agent.infrastructure.assignment_recovery import (
    HostedProtection,
    operator_point,
)
from app.modules.host_agent.infrastructure.backup_proxy import UnixBackupProxyClient
from app.modules.hosted_admin.infrastructure.admin_recovery import AdminControlRecoveryService
from app.modules.hosted_admin.infrastructure.provision_worker import Retryable
from app.modules.hosted_recovery.infrastructure.engine import ChunkedAeadBackupEngine
from app.modules.workspace.infrastructure.hosted_recovery import HostedWorkspaceRecoveryService
from app.platform.sqlite_engine import create_sqlite_engine
from sqlalchemy import create_engine, text


class ScopedProxy(UnixBackupProxyClient):
    """Only the proxy call runs under the registered UID. Keep keys off argv and logs."""

    def __init__(self, uid):
        super().__init__(Path("/run/epm-backup-proxy/backup-proxy.sock"), expected_proxy_uid=940)
        if type(uid) is not int or uid <= 0:
            raise ValueError("Invalid backup principal")
        self.uid = uid

    def _request(self, header, body=b""):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                """
import json,sys
from pathlib import Path
from app.modules.host_agent.infrastructure.backup_proxy import UnixBackupProxyClient
client=UnixBackupProxyClient(Path("/run/epm-backup-proxy/backup-proxy.sock"),expected_proxy_uid=940)
meta,data=client._request(json.loads(sys.stdin.buffer.readline()),sys.stdin.buffer.read())
sys.stdout.buffer.write(json.dumps(meta).encode()+b'\\n'+data)
""",
            ],
            input=json.dumps(header).encode() + b"\n" + body,
            user=self.uid,
            group=self.uid,
            extra_groups=[],
            capture_output=True,
            check=True,
            timeout=25,
            cwd="/",
        )
        meta, data = result.stdout.split(b"\n", 1)
        return json.loads(meta), data


class Control(AdminControlRecoveryService):
    def latest_verified_control_point(self):
        point = super().latest_verified_control_point()
        if not point or point.verified_at > self.clock():
            return None
        with self.admin_recovery_engine.connect() as db:
            valid = db.scalar(
                text("""SELECT 1 FROM control_backup_state b
                JOIN admin_recovery_meta m USING(id)
                JOIN control_recovery_operations o ON o.operation_id=:operation
                WHERE b.last_point_id=:point AND b.dirty_since IS NULL
                AND b.consecutive_failures=0 AND b.last_error_code IS NULL
                AND m.source_generation=b.protected_source_generation
                AND o.source_generation=m.source_generation AND o.state='succeeded'
                AND o.kind='backup' AND m.deployment_id=:deployment"""),
                dict(
                    operation=point.operation_id,
                    point=point.point_id,
                    deployment=self.deployment_id,
                ),
            )
        return point if valid else None

    # Use the actual candidate stores, not the container mount placeholders.
    def _active_control_paths(self, conn):
        root, _, _, generation, key = super()._active_control_paths(conn)
        return root, self.config.admin_db, self.config.inventory_db, generation, key


def _open(stack, path, *, write=False):
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(path)
    engine = (
        create_sqlite_engine(path)
        if write
        else create_engine(
            "sqlite://", creator=lambda: sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        )
    )
    stack.callback(engine.dispose)
    return engine


def _operator_uid(stack, cfg, a):
    inv_path = cfg.data_root / "host/backup-proxy/inventory.sqlite"
    if not inv_path.is_file():
        inv_path = cfg.host_inventory_db
    inventory = _open(stack, inv_path)
    with inventory.connect() as db:
        return db.scalar(
            text(
                "SELECT host_uid FROM operator_principals WHERE operator_id=:op "
                "AND workspace_id=:ws AND retired_at IS NULL"
            ),
            dict(op=a.operator_id, ws=a.workspace_id),
        )


@contextmanager
def operator_service(cfg, a, clock):
    root = cfg.data_root / "control" / a.operator_id
    with ExitStack() as stack:
        recovery = _open(stack, root / "recovery.sqlite")
        with recovery.connect() as db:
            valid = db.scalar(
                text("""SELECT 1 FROM recovery_meta m JOIN backup_state b USING(id)
            JOIN recovery_points p ON p.point_id=b.last_point_id
            WHERE m.deployment_ref=:dep AND b.dirty_since IS NULL AND b.last_error_code IS NULL
            AND b.consecutive_failures=0 AND p.captured_at<=p.verified_at AND p.verified_at<=:now
            AND p.retain_until>:now AND p.state='verified' AND b.protection_state='healthy'
            AND b.protected_business_revision=p.business_revision
            AND b.protected_files_generation=p.files_generation
            AND b.protected_source_generation=p.source_generation"""),
                dict(dep="dep:" + a.deployment_id, now=clock()),
            )
        if not valid:
            yield None
            return
        yield HostedWorkspaceRecoveryService(
            recovery_engine=recovery,
            access_engine=_open(stack, root / "access.sqlite"),
            backup_engine=ChunkedAeadBackupEngine(ScopedProxy(_operator_uid(stack, cfg, a))),
            operator_id=a.operator_id,
            workspace_id=a.workspace_id,
            deployment_id=a.deployment_id,
            workspace_root=cfg.data_root / "workspace" / a.operator_id,
            scratch_root=cfg.data_root / "scratch" / a.operator_id,
            release_ref="rel:" + a.release_id,
            business_schema_revision="0001_initial_schema",
            access_schema_revision="access_0001_initial",
            clock=clock,
        )


@contextmanager
def control_service(cfg, clock, *, create):
    with ExitStack() as stack:
        recovery = _open(stack, cfg.admin_recovery_db, write=create)
        with recovery.connect() as db:
            if (
                db.scalar(text("SELECT deployment_id FROM admin_recovery_meta WHERE id=1"))
                != cfg.deployment_id
            ):
                raise ValueError("Wrong control deployment")
        uid = json.loads(cfg.backup_proxy_config.read_bytes())["admin_uid"]
        scratch = Path(stack.enter_context(TemporaryDirectory()))
        service = Control(
            deployment_id=cfg.deployment_id,
            clock=clock,
            admin_recovery_engine=recovery,
            backup_engine=ChunkedAeadBackupEngine(ScopedProxy(uid)),
            bootstrap_authority_path=getattr(
                cfg, "admin_recovery_authority", Path("/etc/epm/admin-recovery-authority.json")
            ),
            control_root=cfg.data_root / "host/admin-control",
            scratch_root=scratch,
            release_ref=json.loads((cfg.central_registry.parent / "admin.json").read_bytes())[
                "release_ref"
            ],
            admin_schema_revision="admin_0001_initial",
            inventory_schema_revision="host_inventory_0001_initial",
            application_directory=cfg.application_dir,
        )
        service.config = cfg
        yield service


def backup(cfg, a, clock):
    started = clock()
    subprocess.run(
        [
            "/opt/epm/python/bin/python3",
            "-B",
            cfg.backup_runner,
            "--operator",
            a.operator_id,
            "--slug",
            a.workspace_slug,
        ],
        check=True,
        timeout=180,
    )
    with operator_service(cfg, a, clock) as svc:
        point = operator_point(svc, a, False) if svc else None
        if not point or point.captured < started or point.usage <= 0:
            raise Retryable()
        return point


def verify_admin_control_point(cfg, clock):
    """Verify a clean, off-host verified Admin control recovery point exists."""
    with control_service(cfg, clock, create=False) as control:
        point = control.latest_verified_control_point()
    if point is None:
        raise RuntimeError(
            "No clean verified Admin control recovery point found in admin-recovery.sqlite. "
            "Capture and verify a fresh off-host Admin control backup before restarting Admin."
        )
    return point.point_id, point.verified_at


def verify_points(cfg, a, create, guard, clock):
    guard()
    if a.deployment_id != cfg.deployment_id:
        raise ValueError("Unexpected assignment")
    if create:
        backup(cfg, a, clock)
        guard()
    with operator_service(cfg, a, clock) as svc:
        if not svc:
            return None
        with control_service(cfg, clock, create=create) as control:
            proof = HostedProtection(lambda _: svc, control).verify(a, create, guard)
            if proof and (
                proof.usage <= 0 or max(proof.captured, proof.control_captured) > proof.verified
            ):
                raise Retryable()
            return proof
