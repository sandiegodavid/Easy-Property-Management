"""Installed Operator authentication listener with protected workspace and source bindings."""

import argparse
import json
import logging
import os
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path
from time import time_ns
from typing import Annotated, Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import Field
from sqlalchemy import Engine, text
from starlette.responses import Response

from app.bootstrap.api import create_app
from app.bootstrap.r2_evidence import HostedR2EvidenceConfig
from app.hosted_candidates.runtime import inspect
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.upload_scratch import UploadScratchPool
from app.modules.host_agent.infrastructure.backup_proxy import UnixBackupProxyClient
from app.modules.host_agent.infrastructure.blob_proxy import UnixBlobProxyClient
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.identity_setup import HttpsOrigin
from app.modules.hosted_access.infrastructure.admin_bootstrap import private_file
from app.modules.hosted_access.infrastructure.firebase_tokens import unique_json
from app.modules.hosted_access.infrastructure.free_storage_admission import (
    FreeStorageAdmission,
    PhysicalQuotaHeadroom,
)
from app.modules.hosted_access.infrastructure.handoff_channel import CentralHandoffClient
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.health_probes import internal_health_server
from app.modules.hosted_access.infrastructure.maintenance_notice import (
    DEFAULT_MAINTENANCE_NOTICE_PATH,
    is_maintenance_in_progress,
    read_maintenance_notice,
)
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
    create_minimal_recovery_app,
)
from app.modules.hosted_access.infrastructure.shared_identity_entry import (
    Uid,
    owned_identity_socket,
    read_private,
)
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_access.infrastructure.tls_candidate import run_identity_tls
from app.bootstrap.subscription import restore_counter, subscription_reader
from app.modules.hosted_access.infrastructure.usage_accounting import (
    UsageAccountingStore,
    read_subscription_policy,
)
from app.modules.hosted_admin.infrastructure.recovery_status_ingest import UnixSummaryPublisher
from app.modules.hosted_recovery.infrastructure.alerting import build_alert_emitter
from app.modules.hosted_recovery.infrastructure.engine import ChunkedAeadBackupEngine
from app.modules.hosted_recovery.infrastructure.nightly_assessment_status import (
    NightlyAssessmentStatusStore,
)
from app.modules.hosted_recovery.infrastructure.scheduler import WorkspaceBackupScheduler
from app.modules.workspace.application.service import WorkspacePaths
from app.modules.workspace.infrastructure.hosted_recovery import HostedWorkspaceRecoveryService
from app.modules.workspace.infrastructure.r2_recovery import EVIDENCE_REFS_FILENAME
from app.platform.config import application_root
from app.platform.hosted_contracts.values import Contract, EmailAddress, Reference
from app.platform.hosted_logging import configure_hosted_logging, emit_structured_event
from app.platform.hosted_schema import validate_schema
from app.platform.hosted_writer_lock import HostedWriterLock
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _RecoveryStartup:
    binding: IdentityBinding
    clock: Callable[[], int]
    configuration: "OperatorDeployment"
    current_binding: Callable[[], IdentityBinding]
    engine: Engine
    scratch: Path
    signer: IdentitySigner
    upload_scratch_pool: UploadScratchPool
    workspace: Path


class OperatorDeployment(Contract):
    version: Literal[1] = 1
    binding: IdentityBinding
    workspace_configuration: Path
    writer_lock: Path
    access_database: Path
    signing_key: Path
    signing_key_id: Reference
    central_origin: HttpsOrigin
    central_key: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    central_key_id: Reference
    central_relay: Path
    relay_uid: Uid
    socket_directory: Path
    gateway_address: IPv4Address
    listen_address: IPv4Address
    scratch_directory: Path | None = None
    support_contact: EmailAddress | None = None
    recovery_database: Path | None = None
    backup_capture_owner: Literal["host", "operator"] = "host"
    backup_proxy_socket: Path | None = None
    backup_proxy_uid: Uid | None = None
    recovery_status_socket: Path | None = None
    recovery_status_peer_uid: Uid | None = None
    alert_webhook_url: str | None = None
    maintenance_notice_path: Path = Field(
        default=DEFAULT_MAINTENANCE_NOTICE_PATH, validate_default=False
    )
    release_ref: Reference = "rel-hosted-mvp"
    business_schema_revision: Reference = "20260401_0001"
    access_schema_revision: Reference = "access_0001_initial"
    evidence_storage_provider: Literal["local", "r2"] = "local"
    blob_proxy_socket: Path | None = None
    blob_proxy_uid: Uid | None = None
    evidence_kms_key_ref: str | None = None
    container_instance_id: Reference | None = None
    export_spool_directory: Path | None = None
    export_spool_budget_bytes: int | None = None

    def check_private_network(self):
        if any(
            address.is_unspecified or not address.is_private
            for address in (self.gateway_address, self.listen_address)
        ):
            raise ValueError("Use the protected private peers.")


def _r2_evidence_config(
    configuration: OperatorDeployment, binding: IdentityBinding
) -> HostedR2EvidenceConfig | None:
    if configuration.evidence_storage_provider != "r2":
        return None
    return HostedR2EvidenceConfig(
        enabled=True,
        deployment_id=binding.deployment_id,
        operator_id=binding.scope.operator_id,
        workspace_id=binding.scope.workspace_id,
        recovery_db_path=configuration.recovery_database,
        kms_key_ref=configuration.evidence_kms_key_ref,
        owner_container_instance_id=(
            configuration.container_instance_id or f"op-{binding.scope.operator_id}"
        ),
        blob_proxy_socket=configuration.blob_proxy_socket,
        expected_proxy_uid=configuration.blob_proxy_uid,
        scratch_dir=configuration.scratch_directory or configuration.access_database.parent,
        export_spool_dir=configuration.export_spool_directory,
        export_spool_budget_bytes=configuration.export_spool_budget_bytes,
    )


class TrustedSourceHTTP:
    def __init__(self, app, gateway):
        self.app = app
        self.gateway = str(gateway)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (
            scope["scheme"] != "https"
            or (scope.get("client") or ("",))[0] != self.gateway
            or [value for key, value in scope["headers"] if key == b"x-forwarded-proto"]
            != [b"https"]
            or any(
                key in {b"forwarded", b"x-forwarded-host", b"x-forwarded-for"}
                for key, _ in scope["headers"]
            )
        ):
            await Response(status_code=421)(scope, receive, send)
        else:
            await self.app(scope, receive, send)


def _is_maintenance_active(access_engine, notice_path: Path, clock) -> bool:
    """Return True when maintenance_operation_id is set or shared notice marks in_progress."""
    if is_maintenance_in_progress(notice_path, clock=clock):
        return True
    try:
        with access_engine.connect() as conn:
            row = (
                conn.execute(text("SELECT maintenance_operation_id FROM access_meta"))
                .mappings()
                .one_or_none()
            )
        return row is not None and row["maintenance_operation_id"] is not None
    except Exception:
        return False


def _live_business_readiness(access_engine, recovery_service) -> bool:
    """Section 6 H05.7 live readiness check; fails closed on any missing proof or error."""
    if recovery_service is None:
        return False
    try:
        with access_engine.connect() as conn:
            row = (
                conn.execute(
                    text("SELECT effective_access, maintenance_operation_id FROM access_meta")
                )
                .mappings()
                .one_or_none()
            )
        if row is None or row["effective_access"] != "enabled":
            return False
        if row["maintenance_operation_id"] is not None:
            return False
        if recovery_service.detect_runtime_mode().mode != "normal":
            return False
        protection = recovery_service.read_protection_status()
        return (
            protection.last_point_id is not None
            and protection.last_verified_at is not None
            and protection.protection_state in {"healthy", "unchanged"}
        )
    except Exception:
        return False


def _read_physical_headroom(workspace: Path, control: Path, scratch: Path) -> PhysicalQuotaHeadroom:
    ws_stat = os.statvfs(workspace)
    ctrl_stat = os.statvfs(control)
    scratch_stat = os.statvfs(scratch)
    return PhysicalQuotaHeadroom(
        workspace_available_bytes=ws_stat.f_bavail * ws_stat.f_frsize,
        workspace_available_inodes=ws_stat.f_favail,
        control_available_bytes=ctrl_stat.f_bavail * ctrl_stat.f_frsize,
        control_available_inodes=ctrl_stat.f_favail,
        scratch_available_bytes=scratch_stat.f_bavail * scratch_stat.f_frsize,
        scratch_available_inodes=scratch_stat.f_favail,
    )


ALLOWED_WORKSPACE_CONFIG_KEYS = frozenset(
    {"localWorkspacePath", "feedbackFormUrl", "inviteRequestUrl"}
)


def protected_workspace(configuration: OperatorDeployment) -> Path:
    business = unique_json(read_private(configuration.workspace_configuration))
    if "localWorkspacePath" not in business or not (set(business) <= ALLOWED_WORKSPACE_CONFIG_KEYS):
        raise ValueError("Authentication candidates accept only an owned workspace mount.")
    control = configuration.access_database.parent
    workspace = Path(business["localWorkspacePath"])
    if (
        not workspace.is_absolute()
        or workspace.resolve(strict=True) != workspace
        or workspace == control
        or workspace in control.parents
        or control in workspace.parents
    ):
        raise ValueError("Use separate protected access and workspace mounts.")
    return workspace


def write_runtime_workspace_config(
    source_config: Path, active_workspace: Path, control: Path
) -> Path:
    """Materialize active-workspace-config.json preserving allowlisted workspace settings."""
    business = unique_json(read_private(source_config))
    runtime_payload = {
        key: value for key, value in business.items() if key in ALLOWED_WORKSPACE_CONFIG_KEYS
    }
    runtime_payload["localWorkspacePath"] = str(active_workspace)
    runtime_ws_config = control / "active-workspace-config.json"
    runtime_ws_config.write_text(json.dumps(runtime_payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(runtime_ws_config, 0o600)
    return runtime_ws_config


def validate_operator_access(engine, binding):
    with engine.connect() as connection:
        validate_schema(
            connection, HostedStore.HOSTED_ACCESS, application_directory=application_root()
        )
        if connection.execute(
            text(
                "SELECT deployment_id, operator_id, workspace_id, binding_id, resource_generation FROM access_meta"
            )
        ).all() != [
            (
                binding.deployment_id,
                binding.scope.operator_id,
                binding.scope.workspace_id,
                binding.binding_id,
                binding.resource_generation,
            )
        ]:
            raise ValueError("The retained access store does not match the protected binding.")


def validate_active_workspace_identity(active_workspace: Path, expected_workspace_id: str) -> None:
    """Fail fast at startup if an initialized workspace's identity disagrees with the binding."""
    paths = WorkspacePaths(root=active_workspace)
    if paths.manifest.exists():
        manifest = unique_json(paths.manifest.read_text(encoding="utf-8"))
        if manifest.get("workspaceId") != expected_workspace_id:
            raise ValueError("The active workspace manifest does not match the protected binding.")
    if paths.database.exists():
        biz_engine = create_sqlite_engine(paths.database)
        try:
            with biz_engine.connect() as conn:
                row = conn.execute(text("SELECT workspace_id FROM workspace_metadata")).fetchone()
        finally:
            biz_engine.dispose()
        if row is not None and row[0] != expected_workspace_id:
            raise ValueError("The active workspace database does not match the protected binding.")


def ensure_initial_usage_state(usage_store: UsageAccountingStore, active_workspace: Path) -> None:
    """Populate the initial logical usage row once when an initialized workspace lacks one."""
    if not WorkspacePaths(root=active_workspace).database.exists():
        return
    if usage_store.read_usage() is None:
        usage_store.refresh_usage_state()


def validate_operator_recovery(recovery_engine, binding):
    with recovery_engine.connect() as rec_conn:
        validate_schema(rec_conn, HostedStore.RECOVERY, application_directory=application_root())
        # Verify recovery_meta matches configuration.binding (#18a).
        rec_meta = (
            rec_conn.execute(
                text("SELECT deployment_ref, workspace_id FROM recovery_meta WHERE id = 1")
            )
            .mappings()
            .one_or_none()
        )
        if (
            rec_meta is None
            or rec_meta["workspace_id"] != binding.scope.workspace_id
            or rec_meta["deployment_ref"] != f"dep:{binding.deployment_id}"
        ):
            raise ValueError("The retained recovery store does not match the protected binding.")


@contextmanager
def candidate(configuration):
    configuration.check_private_network()
    workspace = protected_workspace(configuration)
    control = configuration.access_database.parent
    binding = configuration.binding
    signer = IdentitySigner(
        configuration.signing_key_id,
        Ed25519PrivateKey.from_private_bytes(read_private(configuration.signing_key, 32)),
    )
    central_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(configuration.central_key))
    private_file(configuration.access_database)
    engine = create_sqlite_engine(configuration.access_database)
    try:
        validate_operator_access(engine, binding)

        current_binding = _live_binding(binding, engine)

        def clock():
            return time_ns() // 1_000_000

        scratch = (
            configuration.scratch_directory
            if configuration.scratch_directory is not None
            else (Path("/scratch") if Path("/scratch").is_dir() else control)
        )
        upload_scratch_pool = UploadScratchPool(
            scratch_free_reader=lambda: _raw_free_bytes(scratch)
        )
        recovery_engine, recovery_service, startup_recovery_mode, live_business_engine_holder = (
            _prepare_recovery(
                _RecoveryStartup(
                    binding=binding,
                    clock=clock,
                    configuration=configuration,
                    current_binding=current_binding,
                    engine=engine,
                    scratch=scratch,
                    signer=signer,
                    upload_scratch_pool=upload_scratch_pool,
                    workspace=workspace,
                )
            )
        )

        try:
            with owned_identity_socket(
                configuration.socket_directory, binding.scope.operator_id
            ) as listener:
                if startup_recovery_mode:
                    app = create_minimal_recovery_app(
                        OperatorIdentityInputs(
                            engine=engine,
                            binding=current_binding,
                            signer=signer,
                            central_key=lambda scope, issuer, kid: (
                                central_key
                                if (scope, issuer, kid)
                                == (
                                    current_binding(),
                                    "central_identity",
                                    configuration.central_key_id,
                                )
                                else None
                            ),
                            central=CentralHandoffClient(
                                configuration.central_relay,
                                configuration.relay_uid,
                                current_binding,
                            ),
                            clock=clock,
                            listener=listener,
                            relay_uid=configuration.relay_uid,
                            source_origin=binding.target_origin,
                            central_origin=configuration.central_origin,
                            support_contact=configuration.support_contact,
                            business=None,
                            writer_lock=HostedWriterLock(configuration.writer_lock),
                            usage_reader=lambda: None,
                            subscription_reader=lambda: read_subscription_policy(engine, clock()),
                            protection_reader=(
                                recovery_service.protection_section
                                if recovery_service is not None
                                else None
                            ),
                            maintenance_reader=lambda: read_maintenance_notice(
                                configuration.maintenance_notice_path, clock=clock
                            ),
                            recovery_service=recovery_service,
                            recovery_mode=True,
                        )
                    )
                    app.state.epm_ready = False
                    yield TrustedSourceHTTP(app, configuration.gateway_address)
                else:
                    active_workspace = workspace
                    assessment_status = None
                    if recovery_service is not None:
                        active_source = recovery_service.active_business_source()
                        active_workspace, source_generation = active_source
                        assessment_status = NightlyAssessmentStatusStore(
                            control,
                            workspace_id=binding.scope.workspace_id,
                            source_generation=source_generation,
                            is_current_source=lambda: (
                                recovery_service.active_business_source() == active_source
                            ),
                        )
                    runtime_ws_config = configuration.workspace_configuration
                    if active_workspace != workspace:
                        runtime_ws_config = write_runtime_workspace_config(
                            configuration.workspace_configuration,
                            active_workspace,
                            control,
                        )
                    validate_active_workspace_identity(active_workspace, binding.scope.workspace_id)
                    business_engine = create_sqlite_engine(
                        WorkspacePaths(root=active_workspace).database
                    )
                    live_business_engine_holder.append(business_engine)
                    try:
                        usage_store = UsageAccountingStore(engine, business_engine, clock=clock)
                        ensure_initial_usage_state(usage_store, active_workspace)
                        storage_admission = FreeStorageAdmission(
                            usage_store,
                            physical_headroom=lambda: _read_physical_headroom(
                                active_workspace, control, scratch
                            ),
                        )
                        app = create_app(
                            runtime_ws_config,
                            operator_identity_inputs=OperatorIdentityInputs(
                                engine=engine,
                                binding=current_binding,
                                signer=signer,
                                central_key=lambda scope, issuer, kid: (
                                    central_key
                                    if (scope, issuer, kid)
                                    == (
                                        current_binding(),
                                        "central_identity",
                                        configuration.central_key_id,
                                    )
                                    else None
                                ),
                                central=CentralHandoffClient(
                                    configuration.central_relay,
                                    configuration.relay_uid,
                                    current_binding,
                                ),
                                clock=clock,
                                listener=listener,
                                relay_uid=configuration.relay_uid,
                                source_origin=binding.target_origin,
                                central_origin=configuration.central_origin,
                                support_contact=configuration.support_contact,
                                business=ManagedBusinessInputs(
                                    readiness=lambda: _live_business_readiness(
                                        engine, recovery_service
                                    ),
                                    storage=storage_admission,
                                    files=True,
                                    maintenance_active=lambda: _is_maintenance_active(
                                        engine, configuration.maintenance_notice_path, clock
                                    ),
                                    upload_scratch_pool=upload_scratch_pool,
                                ),
                                writer_lock=HostedWriterLock(configuration.writer_lock),
                                subscription_reader=subscription_reader(usage_store),
                                usage_reader=usage_store.read_usage,
                                r2_evidence_config=_r2_evidence_config(configuration, binding),
                                upload_scratch_pool=upload_scratch_pool,
                                protection_reader=(
                                    recovery_service.protection_section
                                    if recovery_service is not None
                                    else None
                                ),
                                maintenance_reader=lambda: read_maintenance_notice(
                                    configuration.maintenance_notice_path, clock=clock
                                ),
                                recovery_service=recovery_service,
                                recovery_mode=False,
                                nightly_assessment_reader=(
                                    assessment_status.read
                                    if assessment_status is not None
                                    else None
                                ),
                                background_scheduler=(
                                    WorkspaceBackupScheduler(
                                        recovery_service,
                                        deployment_id=binding.deployment_id,
                                        operator_id=binding.scope.operator_id,
                                        workspace_id=binding.scope.workspace_id,
                                        clock=clock,
                                        assessment_publisher=assessment_status.publish,
                                        capture_enabled=configuration.backup_capture_owner
                                        == "operator",
                                    )
                                    if assessment_status is not None
                                    else None
                                ),
                            ),
                        )
                        yield TrustedSourceHTTP(app, configuration.gateway_address)
                    finally:
                        business_engine.dispose()
        finally:
            if recovery_engine is not None:
                recovery_engine.dispose()
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configuration", type=Path, required=True)
    parser.add_argument("--tls-key", type=Path, required=True)
    parser.add_argument("--tls-certificate", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--health-port", type=int, default=8081)
    args = parser.parse_args()
    configure_hosted_logging("operator")
    try:
        inspect("operator")
        configuration = OperatorDeployment.model_validate_json(read_private(args.configuration))
        with candidate(configuration) as app:
            inner_app = getattr(app, "app", app)
            with internal_health_server(
                lambda: bool(getattr(getattr(inner_app, "state", None), "epm_ready", True)),
                degraded_modules_reader=lambda: sorted(
                    getattr(
                        getattr(getattr(inner_app, "state", None), "workspace_runtime", None),
                        "degraded_modules",
                        (),
                    )
                ),
                port=args.health_port,
            ):
                run_identity_tls(app, configuration.listen_address, args)
    except Exception as error:
        emit_structured_event(
            logging.getLogger(__name__),
            "operator",
            "startup_failed",
            severity="ERROR",
            error_type=type(error).__name__,
        )
        parser.exit(3, "The protected Operator authentication candidate is unavailable.\n")


def _live_binding(binding, engine):
    def current_binding():
        # Track post-restore access_epoch advancement when backed by a verified restore_binding receipt (#10).
        with engine.connect() as conn:
            meta = conn.execute(
                text(
                    "SELECT access_epoch,subject,claim_assignment_revision FROM access_meta WHERE id=1"
                )
            ).first()
            live_epoch = meta.access_epoch if meta else None
            if (
                meta
                and meta.claim_assignment_revision
                and meta.subject
                and live_epoch == binding.access_epoch
            ):
                return binding.model_copy(
                    update=dict(
                        subject=meta.subject, assignment_revision=meta.claim_assignment_revision
                    )
                )
            if live_epoch is not None and int(live_epoch) > binding.access_epoch:
                has_epoch_receipt = conn.execute(
                    text(
                        "SELECT 1 FROM main.access_receipts "
                        "WHERE kind IN ('restore_binding', 'break_glass_primary_transfer') "
                        "AND access_epoch >= :live_epoch "
                        "LIMIT 1"
                    ),
                    {"live_epoch": int(live_epoch)},
                ).first()
                if has_epoch_receipt is not None:
                    updates: dict[str, object] = {"access_epoch": int(live_epoch)}
                    if meta and meta.subject is None:
                        updates["subject"] = None
                    elif meta and meta.subject and meta.claim_assignment_revision:
                        updates["subject"] = meta.subject
                        updates["assignment_revision"] = meta.claim_assignment_revision
                    return binding.model_copy(update=updates)
        return binding

    return current_binding


def _raw_free_bytes(path: Path) -> int:
    stat = os.statvfs(path)
    return int(stat.f_bavail * stat.f_frsize)


def _read_restore_headroom(
    scratch: Path, workspace: Path, upload_scratch_pool: UploadScratchPool | None = None
) -> tuple[int, int]:
    raw_scratch_free = _raw_free_bytes(scratch)
    scratch_recovery_free = (
        upload_scratch_pool.available_recovery_bytes(raw_scratch_free)
        if upload_scratch_pool is not None
        else raw_scratch_free
    )
    return (
        scratch_recovery_free,
        _raw_free_bytes(workspace),
    )


def _r2_recovery_dependencies(context: _RecoveryStartup) -> dict[str, object]:
    cfg = context.configuration
    if cfg.evidence_storage_provider != "r2":
        return {"evidence_storage_provider": "local"}
    blob_proxy = None
    key_store = None
    if cfg.blob_proxy_socket is not None and cfg.blob_proxy_uid is not None:
        blob_proxy = UnixBlobProxyClient(
            cfg.blob_proxy_socket, expected_proxy_uid=cfg.blob_proxy_uid
        )
        if cfg.recovery_database is not None and cfg.evidence_kms_key_ref:
            key_store = EvidenceKeyStore(
                cfg.recovery_database,
                kms_proxy=blob_proxy,
                kms_key_ref=cfg.evidence_kms_key_ref,
            )
    return {
        "evidence_storage_provider": "r2",
        "evidence_refs_path": cfg.access_database.parent / EVIDENCE_REFS_FILENAME,
        "blob_proxy": blob_proxy,
        "evidence_key_store": key_store,
        "upload_scratch_pool": context.upload_scratch_pool,
        "restore_headroom_reader": lambda: _read_restore_headroom(
            context.scratch, context.workspace, context.upload_scratch_pool
        ),
    }


def _prepare_recovery(context: _RecoveryStartup):

    recovery_engine = None
    recovery_service = None
    live_business_engine_holder: list[object] = []
    startup_recovery_mode = os.environ.get("EPM_RECOVERY_MODE_REQUIRED") == "1"
    if context.configuration.recovery_database is not None:
        private_file(context.configuration.recovery_database)
        recovery_engine = create_sqlite_engine(context.configuration.recovery_database)
        validate_operator_recovery(recovery_engine, context.binding)
        if (
            context.configuration.backup_proxy_socket is not None
            and context.configuration.backup_proxy_uid is not None
        ):
            transport = UnixBackupProxyClient(
                context.configuration.backup_proxy_socket,
                expected_proxy_uid=context.configuration.backup_proxy_uid,
            )
            backup_engine = ChunkedAeadBackupEngine(transport)

            def _close_business_connections() -> None:
                for active_eng in list(live_business_engine_holder):
                    active_eng.dispose()

            summary_publisher = (
                UnixSummaryPublisher(
                    context.configuration.recovery_status_socket,
                    expected_peer_uid=(
                        context.configuration.recovery_status_peer_uid
                        if context.configuration.recovery_status_peer_uid is not None
                        else context.configuration.relay_uid
                    ),
                )
                if context.configuration.recovery_status_socket is not None
                else None
            )

            @contextmanager
            def _recovery_mutation():
                with immediate_transaction(context.engine) as tx_conn:
                    yield tx_conn

            recovery_lifecycle = SourceLifecycle(
                context.engine,
                mutation=_recovery_mutation,
                binding=context.current_binding,
                clock=context.clock,
            )
            recovery_service = HostedWorkspaceRecoveryService(
                unit_counter=restore_counter,
                recovery_engine=recovery_engine,
                access_engine=context.engine,
                backup_engine=backup_engine,
                operator_id=context.binding.scope.operator_id,
                workspace_id=context.binding.scope.workspace_id,
                deployment_id=context.binding.deployment_id,
                workspace_root=context.workspace,
                scratch_root=context.scratch,
                release_ref=context.configuration.release_ref,
                business_schema_revision=context.configuration.business_schema_revision,
                access_schema_revision=context.configuration.access_schema_revision,
                clock=context.clock,
                alert_emitter=build_alert_emitter(
                    webhook_url=context.configuration.alert_webhook_url
                ),
                summary_signer_key=getattr(context.signer, "key", None),
                summary_key_id=context.configuration.signing_key_id,
                summary_publisher=summary_publisher,
                source_lifecycle=recovery_lifecycle,
                close_business_connections=_close_business_connections,
                **_r2_recovery_dependencies(context),
            )
            try:
                recovery_service.resume_switched_restore()
                recovery_service.reconcile_startup()
                startup = recovery_service.detect_startup_mode(
                    force_recovery_mode=startup_recovery_mode
                )
                startup_recovery_mode = startup.mode == "recovery"
            except Exception:
                logger.exception(
                    "Workspace recovery startup check failed; continuing in recovery mode."
                )
                startup_recovery_mode = True
    return recovery_engine, recovery_service, startup_recovery_mode, live_business_engine_holder


if __name__ == "__main__":
    main()
