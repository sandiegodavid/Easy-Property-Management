"""Start the assigned managed app only after an acknowledged local enable command."""

from operator_server import (
    _write_workspace_config,
    _NoopCentralClient,
    _read_physical_headroom,
    WEB_BUILD_DIR,
)
from pathlib import Path
import os
import socket
from threading import Thread
from time import monotonic, sleep
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from common import CENTRAL_ORIGIN, now_ms
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
)
from app.bootstrap.subscription import subscription_reader
from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.hosted_access.infrastructure.free_storage_admission import FreeStorageAdmission
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.workspace.application.service import WorkspacePaths
from app.platform.sqlite_engine import create_sqlite_engine
from app.platform.hosted_writer_lock import HostedWriterLock
from app.bootstrap.api import create_app


class Business:
    def __init__(self, access, paths, recovery, support_contact):
        self.support_contact = support_contact
        self.access, self.paths, self.recovery = access, paths, recovery
        self.server = None

    def __call__(self, binding):
        if self.server and self.server.started:
            return

        paths = self.paths
        engine = create_sqlite_engine(WorkspacePaths(root=paths.workspace_root).database)
        self.business_engine = engine
        usage = UsageAccountingStore(self.access, engine, clock=now_ms)
        usage.refresh_usage_state()
        storage = FreeStorageAdmission(
            usage,
            physical_headroom=lambda: _read_physical_headroom(
                paths.workspace_root, paths.control_root, paths.scratch_root
            ),
        )
        sock = Path("/tmp/assigned.sock")
        sock.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(sock))
        lock = paths.control_root / "operator.lock"
        lock.touch(mode=0o600)
        _write_workspace_config(paths.control_root / "workspace.json", paths.workspace_root)
        app = create_app(
            paths.control_root / "workspace.json",
            web_build_path=WEB_BUILD_DIR,
            operator_identity_inputs=OperatorIdentityInputs(
                engine=self.access,
                binding=lambda: binding,
                signer=IdentitySigner("assigned", Ed25519PrivateKey.generate()),
                central_key=lambda *_: None,
                central=_NoopCentralClient(),
                clock=now_ms,
                listener=listener,
                relay_uid=os.geteuid(),
                source_origin=binding.target_origin,
                central_origin=CENTRAL_ORIGIN,
                support_contact=self.support_contact,
                business=ManagedBusinessInputs(readiness=lambda: True, storage=storage, files=True),
                writer_lock=HostedWriterLock(lock),
                subscription_reader=subscription_reader(usage),
                usage_reader=usage.read_usage,
                protection_reader=self.recovery.protection_section,
                recovery_service=self.recovery,
            ),
        )
        self.server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="0.0.0.0",
                port=8001,
                proxy_headers=True,
                forwarded_allow_ips="*",
                access_log=False,
            )
        )
        thread = Thread(target=self.server.run, daemon=True)
        thread.start()
        until = monotonic() + 10
        while not self.server.started:
            if not thread.is_alive() or monotonic() >= until:
                raise OSError("Workspace startup failed")
            sleep(0.05)
