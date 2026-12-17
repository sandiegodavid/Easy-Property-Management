"""Controller-owned local Admin point, verified independently of the active databases."""

import hashlib
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from app.modules.host_agent.infrastructure.assignment_recovery import check_control
from app.modules.hosted_admin.infrastructure.automation import ProtectionProof, Profile
from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, sha256).hexdigest()


class LocalProtection:
    def __init__(self, controller, root: Path):
        self.controller = controller
        self.root = root

    def _snapshot(self, a, folder):
        with TemporaryDirectory(dir=self.root) as tmp:
            directory = Path(tmp)
            manifest = dict(
                assignment=a.digest, point=str(uuid4()), captured=self.controller.clock()
            )
            for name, engine in (
                ("admin", self.controller.registry),
                ("inventory", self.controller.inventory),
            ):
                path = directory / name
                with engine.connect() as conn, closing(sqlite3.connect(path)) as target:
                    conn.connection.driver_connection.backup(target)
                manifest[name] = digest(path)
            check_control(directory / "admin", directory / "inventory", a, profile=Profile.LOCAL)
            (directory / "manifest.json").write_text(json.dumps(manifest))
            directory.rename(folder)

    def verify(self, a, create, guard):
        guard()
        operator = self.controller.runtime.recovery_point(a, create)
        if operator is None:
            return None
        if operator.assignment != a.digest:
            raise Disagreement()
        guard()
        folder = self.root / a.operation_id
        if not folder.exists():
            if not create:
                return None
            self._snapshot(a, folder)
        manifest = json.loads((folder / "manifest.json").read_text())
        if manifest["assignment"] != a.digest:
            raise Disagreement()
        with TemporaryDirectory() as tmp:
            restored = Path(tmp)
            for name in ("admin", "inventory"):
                shutil.copyfile(folder / name, restored / name)
                if digest(restored / name) != manifest[name]:
                    raise Disagreement()
            check_control(restored / "admin", restored / "inventory", a, profile=Profile.LOCAL)
        return ProtectionProof(
            profile=Profile.LOCAL,
            assignment=a.digest,
            operator_point=operator.point,
            control_point=manifest["point"],
            captured=operator.captured,
            control_captured=manifest["captured"],
            verified=self.controller.clock(),
            usage=operator.usage,
        )
