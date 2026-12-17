"""Run inside an isolated, pinned Operator process. Never grant business access."""

from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

from app.modules.host_agent.infrastructure.manual_provision import (
    ProvisionPaths,
    initial_binding_id,
    initialize_disabled,
)
from app.modules.hosted_admin.infrastructure.synthetic_seed import (
    seed_synthetic_workspace,
    SEED_BUNDLE_PREFIX,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import FREE_V1_USABLE_BYTES
from app.modules.hosted_access.infrastructure.usage_accounting import (
    UsageAccountingStore,
    measure_logical_usage,
)
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.infrastructure.hosted_recovery import kms_ref_to_db_ref
from app.platform.config import LocalConfig
from app.platform.hosted_contracts.values import (
    Contract,
    CanonicalId,
    PublicSlug,
    EmailAddress,
    Reference,
    Revision,
    RequestHash,
)
from app.platform.hosted_schema import initialize_store, validate_schema
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


class Assignment(Contract):
    deployment_id: CanonicalId
    operator_id: CanonicalId
    workspace_id: CanonicalId
    operation_id: CanonicalId
    component_deployment_id: CanonicalId
    policy_id: CanonicalId
    release_id: CanonicalId
    artifact_digest: RequestHash
    seed_digest: RequestHash | None
    access_epoch: Revision
    workspace_slug: PublicSlug
    issuer: Reference
    support_contact: EmailAddress
    email_key: str
    domain: str
    reservation_digest: RequestHash

    @property
    def public_origin(self):
        return f"https://{self.workspace_slug}.{self.domain}"

    @property
    def prefix(self):
        return f"deployments/{self.deployment_id}/operators/{self.operator_id}/"

    @property
    def digest(self):
        return sha256(self.model_dump_json().encode()).hexdigest()

    @classmethod
    def from_registry(cls, row, domain):
        return cls(
            domain=domain,
            reservation_digest=sha256(row["reserved_json"].encode()).hexdigest(),
            **{
                key: row[key]
                for key in cls.model_fields
                if key not in ("domain", "reservation_digest")
            },
        )


def _engine(stack, path):
    engine = create_sqlite_engine(path)
    stack.callback(engine.dispose)
    return engine


def _recovery(db, assignment, key, create):
    params = dict(
        ws=assignment.workspace_id,
        dep="dep:" + assignment.deployment_id,
        key=kms_ref_to_db_ref(key),
        prefix=assignment.prefix,
    )
    if create:
        db.execute(
            text("""INSERT INTO recovery_meta(id,workspace_id,deployment_ref,
          source_generation,restore_generation,active_business_ref,encryption_key_ref,
          namespace_prefix,revision) VALUES(1,:ws,:dep,1,1,'workspace',:key,:prefix,1)"""),
            params,
        )
        db.execute(
            text("""INSERT INTO backup_state(id,protection_state,consecutive_failures,revision)
          VALUES(1,'unknown',0,1)""")
        )
    if not db.scalar(
        text("""SELECT 1 FROM recovery_meta m JOIN backup_state b USING(id)
        WHERE m.workspace_id=:ws AND m.deployment_ref=:dep AND m.encryption_key_ref=:key
        AND source_generation=1 AND restore_generation=1 AND namespace_prefix=:prefix AND active_business_ref='workspace'"""),
        params,
    ):
        raise ValueError("Recovery assignment mismatch")


def _access(db, assignment):
    if not db.scalar(
        text("""SELECT 1 FROM access_meta WHERE deployment_id=:deployment_id
        AND operator_id=:operator_id AND workspace_id=:workspace_id AND issuer=:issuer
        AND binding_id=:binding AND policy_revision=1 AND resource_generation=1
        AND email_key=:email_key AND subject IS NULL AND effective_access='disabled'
        AND access_epoch=:access_epoch AND effective_policy_id=:policy_id AND usable_bytes=:limit"""),
        assignment.model_dump()
        | dict(
            limit=FREE_V1_USABLE_BYTES,
            binding=initial_binding_id(assignment.operator_id),
        ),
    ):
        raise ValueError("Disabled access binding mismatch")


class AssignmentWorkspace:
    def __init__(self, paths: ProvisionPaths, application: Path, key, clock):
        self.paths = paths
        self.application = application
        self.key = key
        self.clock = clock

    def prepare(self, assignment, *, create):
        paths = self.paths
        marker = paths.control_root / "initialized.sha256"
        fresh = not marker.exists()
        if fresh:
            if not create or any(
                any(root.iterdir())
                for root in (paths.workspace_root, paths.control_root, paths.scratch_root)
            ):
                raise ValueError("Incomplete workspace requires inspection")
            (paths.control_root / "initializing").touch(exist_ok=False)
        elif marker.read_text() != assignment.digest:
            raise ValueError("Mismatched initialization receipt")
        service = WorkspaceService(
            LocalConfig(
                config_path=paths.control_root / "workspace.json",
                workspace_path=paths.workspace_root,
            )
        )
        if fresh:
            service.initialize(in_place=True, assigned_id=UUID(assignment.workspace_id))
        if service.open(integrity_check=True).workspace_id != assignment.workspace_id:
            raise ValueError("Unexpected workspace")
        with ExitStack() as stack:
            access = self._store(stack, "access.sqlite", HostedStore.HOSTED_ACCESS, fresh)
            recovery = self._store(stack, "recovery.sqlite", HostedStore.RECOVERY, fresh)
            if fresh:
                initialize_disabled(access, assignment, self.clock)
            with access.connect() as db:
                _access(db, assignment)
            with immediate_transaction(recovery) as db:
                _recovery(db, assignment, self.key, fresh)
            if fresh and assignment.seed_digest:
                seed_synthetic_workspace(
                    paths.workspace_root,
                    scratch_dir=paths.scratch_root,
                    seed_bundle=SEED_BUNDLE_PREFIX + assignment.seed_digest,
                    dataset_path=self.application / "demo/dataset.json",
                )
                service.open(integrity_check=True)
            business = _engine(stack, service.paths.database)
            usage = self._usage(access, business, fresh)
        if fresh:
            pending = paths.control_root / "initializing"
            pending.write_text(assignment.digest)
            pending.replace(marker)
        return usage.used_bytes

    def _store(self, stack, name, store, fresh):
        path = self.paths.control_root / name
        if fresh:
            initialize_store(store, path, application_directory=self.application)
        if not path.is_file() or path.is_symlink():
            raise ValueError("Missing assignment store")
        engine = _engine(stack, path)
        with immediate_transaction(engine) as db:
            validate_schema(db, store, application_directory=self.application)
        return engine

    def _usage(self, access, business, fresh):
        accounting = UsageAccountingStore(access, business, clock=self.clock)
        usage = accounting.refresh_usage_state() if fresh else accounting.read_usage()
        measured = measure_logical_usage(business)
        if (
            not usage
            or usage.used_bytes != measured.committed_db_bytes + measured.retained_file_bytes
        ):
            raise ValueError("Workspace usage disagrees with source")
        if usage.used_bytes > FREE_V1_USABLE_BYTES:
            raise ValueError("Workspace exceeds allowance")
        return usage
