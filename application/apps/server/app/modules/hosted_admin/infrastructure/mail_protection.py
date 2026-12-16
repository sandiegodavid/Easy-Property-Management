"""Verify the exact post-Ready registry generation on an isolated recovery copy."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.modules.hosted_admin.infrastructure.invitation_delivery import MAIL
from app.modules.host_agent.infrastructure.assignment_recovery import capture, latest_point


def covers(path, row):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            return False
        db.row_factory = sqlite3.Row
        saved = db.execute(
            MAIL + " WHERE b.invitation_id=:id AND m.registry_generation>=b.registry_watermark",
            dict(id=row.invitation),
        ).fetchone()
        fields = (
            "deployment",
            "operator",
            "operation_id",
            "rev",
            "epoch",
            "generation",
            "provider_key",
            "registry_watermark",
            "token_hash",
            "recipient",
            "origin",
            "expires",
            "sealed_payload",
            "authorization_ref",
        )
        return bool(saved and saved["eligible"] and all(saved[k] == row[k] for k in fields))


class HostedMailProtection:
    def __init__(self, service, projections):
        self.service = service
        self.projections = projections

    def ready(self, row):
        return (
            row.profile == "hosted"
            and row.origin == f"https://{row.slug}.stedana.com"
            and self.projections.identity_revision(row) == row.rev
            and self.projections.source_revision(row) == row.rev
            and self.projections.recovery_current(row)
        )

    def checkpoint(self, row):
        svc = self.service
        if row.deployment != svc.deployment_id or row.profile != "hosted":
            return None
        point = latest_point(svc.admin_recovery_engine, True)
        if not point or not self._covers(point, row):
            capture(
                SimpleNamespace(deployment_id=row.deployment, operation_id=row.invitation),
                svc,
                control=True,
            )
            point = latest_point(svc.admin_recovery_engine, True)
            if not point or not self._covers(point, row):
                return None
        return point.point_id

    def _covers(self, point, row):
        svc = self.service
        if point.retain_until <= svc.clock():
            return False
        with TemporaryDirectory(dir=svc.scratch_root) as tmp:
            files = svc.restore_control_files(
                point.manifest_ref, point.manifest_sha256, point.point_id, Path(tmp)
            )
            svc.verify_staged_databases(*files)
            return covers(files[0], row)
