"""Verify the exact post-Ready registry generation on an isolated recovery copy."""

from contextlib import closing
import sqlite3

from app.modules.hosted_admin.infrastructure.automation import Deployment, Profile
from app.modules.hosted_admin.infrastructure.invitation_delivery import MAIL, mail_query


def covers(path, row, *, hosted_domain=None):
    query = mail_query(hosted_domain) if hosted_domain else MAIL
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            return False
        db.row_factory = sqlite3.Row
        saved = db.execute(
            query + " WHERE b.invitation_id=:id AND m.registry_generation>=b.registry_watermark",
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
        domain = Deployment(profile=Profile(row.profile), deployment_id=row.deployment).domain
        return (
            row.profile == Profile.HOSTED.value
            and row.origin == f"https://{row.slug}.{domain}"
            and self.projections.identity_revision(row) == row.rev
            and self.projections.source_revision(row) == row.rev
            and self.projections.recovery_current(row)
        )

    def checkpoint(self, row):
        svc = self.service
        if row.deployment != svc.deployment_id or row.profile != Profile.HOSTED.value:
            return None
        point = svc.ensure_verified_control_point(
            row.invitation,
            lambda admin_db, _inv_db: covers(admin_db, row),
            create=True,
        )
        return point["point_id"] if point else None
