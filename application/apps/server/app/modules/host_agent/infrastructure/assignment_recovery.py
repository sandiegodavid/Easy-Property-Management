"""Recovery-owner checks for an unclaimed assignment. Never switch a live store."""

from dataclasses import dataclass
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import UUID, uuid5

from sqlalchemy import text

from app.modules.host_agent.infrastructure.assignment_workspace import Assignment
from app.modules.hosted_admin.application.recovery_contracts import (
    AdminRecoveryCommand,
    CaptureControl,
)
from app.modules.hosted_admin.infrastructure.automation import Profile, ProtectionProof
from app.modules.hosted_admin.infrastructure.provision_worker import (
    OWNED,
    Disagreement,
    Retryable,
    Uncertain,
)
from app.modules.workspace.application.recovery_contracts import Capture, WorkspaceRecoveryCommand
from app.modules.workspace.infrastructure.hosted_recovery import (
    object_key_for_manifest_ref,
    probe_live_workspace_state,
    _prepare_restored_layout,
    _check_restored_database,
)
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import (
    DeploymentScope,
    WorkspaceScope,
    Contract,
    CanonicalId,
    Count,
    RequestHash,
)


class Point(Contract):
    assignment: RequestHash
    point: CanonicalId
    captured: Count
    usage: Count


def capture(a, service, *, control):
    engine = service.admin_recovery_engine if control else service.recovery_engine
    table = "control_backup_state" if control else "backup_state"
    operations = "control_recovery_operations" if control else "recovery_operations"
    with engine.connect() as db:
        revision = db.scalar(text(f"SELECT revision FROM {table} WHERE id=1"))
        if db.scalar(text(f"SELECT 1 FROM {operations} WHERE state IN ('running', 'unknown')")):
            raise Uncertain()
        count = db.scalar(
            text(f"SELECT count(*) FROM {operations} WHERE kind='backup' AND state='failed'")
        )
    scope = (
        DeploymentScope()
        if control
        else WorkspaceScope(operator_id=a.operator_id, workspace_id=a.workspace_id)
    )
    actor = ServiceAuthority(
        deployment_id=a.deployment_id,
        scope=scope,
        service="admin_backup" if control else "operator_backup",
        authenticated_channel_ref="internal:provision",
    )
    payload = CaptureControl if control else Capture
    kind = "capture_control" if control else "capture"
    intent = CommandIntent(
        deployment_id=a.deployment_id,
        scope=scope,
        kind=kind,
        expected_revision=revision,
        access_epoch=1 if control else a.access_epoch,
        payload=payload(capture_policy_ref="provision-v1", expected_checkpoint_revision=revision),
    )
    command = AdminRecoveryCommand if control else WorkspaceRecoveryCommand
    identifier = str(uuid5(UUID(a.operation_id), f"{kind}:{revision}:{count}"))
    service.execute(
        actor,
        command(
            operation_id=identifier,
            idempotency_key="provision:" + identifier,
            intent=intent,
            request_hash=semantic_hash(intent),
        ),
    )


def latest_point(engine, control):
    prefix = "control_" if control else ""
    with engine.connect() as db:
        return (
            db.execute(
                text(f"""SELECT p.* FROM {prefix}backup_state b
        JOIN {prefix}recovery_points p ON p.point_id=b.last_point_id
        WHERE b.id=1 AND b.protection_state='healthy' AND p.state='verified'
        AND p.verified_at>=p.captured_at""")
            )
            .mappings()
            .one_or_none()
        )


_point = latest_point


def _verify_business(service, a, point, root):
    service.backup_engine.restore_point(
        manifest_ref=object_key_for_manifest_ref(point.manifest_ref),
        expected_deployment_id=a.deployment_id,
        expected_scope_kind="operator",
        expected_operator_id=a.operator_id,
        expected_workspace_id=a.workspace_id,
        expected_point_id=point.point_id,
        expected_manifest_sha256=point.manifest_sha256,
        destination_dir=root,
    )
    _prepare_restored_layout(root, a.workspace_id, service.clock)
    _check_restored_database(root)
    with closing(
        sqlite3.connect(
            (root / "database/property-management.sqlite").as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        if db.execute("SELECT workspace_id FROM workspace_metadata").fetchall() != [
            (a.workspace_id,)
        ]:
            raise Disagreement()
    for path in (root, service.workspace_root / "workspace"):
        observed = probe_live_workspace_state(path / "database/property-management.sqlite", path)
        if (
            observed.business_revision != point.business_revision
            or observed.files_generation != point.files_generation
        ):
            raise Disagreement()


def operator_point(service, a, create):
    if (service.deployment_id, service.operator_id, service.workspace_id) != (
        a.deployment_id,
        a.operator_id,
        a.workspace_id,
    ):
        raise Disagreement()
    with service.recovery_engine.connect() as db:
        meta = db.execute(text("SELECT * FROM recovery_meta WHERE id=1")).mappings().one()
    if (
        meta.workspace_id != a.workspace_id
        or meta.namespace_prefix != a.prefix
        or meta.active_business_ref != "workspace"
    ):
        raise Disagreement()
    point = _point(service.recovery_engine, False)
    if not point:
        if not create:
            return None
        capture(a, service, control=False)
        point = _point(service.recovery_engine, False)
        if not point:
            raise Retryable()
    if (
        point.workspace_id != a.workspace_id
        or point.source_generation != meta.source_generation
        or point.release_ref != service.release_ref
        or point.retain_until <= service.clock()
        or point.schema_revision != service.business_schema_revision
        or point.access_schema_revision != service.access_schema_revision
    ):
        raise Disagreement()
    with TemporaryDirectory(dir=service.scratch_root) as path:
        _verify_business(service, a, point, Path(path))
    with service.access_engine.connect() as db:
        usage = db.scalar(
            text("""SELECT committed_db_bytes+retained_file_bytes FROM usage_state WHERE id=1""")
        )
    return Point(assignment=a.digest, point=point.point_id, captured=point.captured_at, usage=usage)


def check_control(admin, inventory, a, *, profile: Profile):
    with closing(sqlite3.connect(admin.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise Disagreement()
        db.row_factory = sqlite3.Row
        match = db.execute(
            OWNED + " AND j.operation_id=:op AND j.stage='protect'",
            dict(profile=profile.value, deployment=a.deployment_id, op=a.operation_id),
        ).fetchone()
        if not match or Assignment.from_registry(match, a.domain) != a:
            raise Disagreement()
    with closing(sqlite3.connect(inventory.as_uri() + "?mode=ro", uri=True)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or not db.execute(
                """SELECT 1 FROM provisioning_effects WHERE operation_id=? AND stage='verify' AND result_ref=? AND deployment_id=? AND workspace_id=? AND operator_id=?""",
                (
                    a.operation_id,
                    "verify:" + a.digest,
                    a.deployment_id,
                    a.workspace_id,
                    a.operator_id,
                ),
            ).fetchone()
        ):
            raise Disagreement()


@dataclass
class HostedProtection:
    operator_service: object
    control: object

    def verify(self, a, create, guard):
        guard()
        operator = operator_point(self.operator_service(a), a, create)
        if not operator:
            return None
        svc = self.control
        if svc.deployment_id != a.deployment_id:
            raise Disagreement()
        guard()
        point = _point(svc.admin_recovery_engine, True)
        if not point or not self._covers(point, a):
            if not create:
                return None
            guard()
            capture(a, svc, control=True)
            point = _point(svc.admin_recovery_engine, True)
            if not point or not self._covers(point, a):
                raise Retryable()
        guard()
        return ProtectionProof(
            profile=Profile.HOSTED,
            assignment=a.digest,
            operator_point=operator.point,
            control_point=point.point_id,
            captured=operator.captured,
            control_captured=point.captured_at,
            verified=svc.clock(),
            usage=operator.usage,
        )

    def _covers(self, point, a):
        svc = self.control
        if point.retain_until <= svc.clock():
            return False
        with TemporaryDirectory(dir=svc.scratch_root) as path:
            files = svc.restore_control_files(
                point.manifest_ref, point.manifest_sha256, point.point_id, Path(path)
            )
            svc.verify_staged_databases(*files)
            try:
                check_control(*files, a, profile=Profile.HOSTED)
            except Disagreement:
                return False
        return True
