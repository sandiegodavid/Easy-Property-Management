"""Run a Pilot 0 backup from the host's isolated, stopped-workspace job."""

import argparse
from contextlib import ExitStack
import logging
from pathlib import Path
from time import time_ns

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.modules.portfolio.infrastructure.directory_reader import active_unit_count
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.finance.application.late_fee_service import LateFeeService
from app.modules.finance.infrastructure.unit_of_work import SQLiteFinanceUnitOfWork
from app.modules.host_agent.infrastructure.backup_proxy import UnixBackupProxyClient
from app.modules.hosted_access.infrastructure.firebase_tokens import unique_json
from app.modules.hosted_access.infrastructure.maintenance_notice import is_maintenance_in_progress
from app.modules.hosted_access.infrastructure.operator_entry import (
    OperatorDeployment,
    private_file,
    protected_workspace,
    validate_operator_access,
    validate_operator_recovery,
)
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    build_nightly_late_fee_callback,
)
from app.modules.hosted_access.infrastructure.shared_identity_entry import read_private
from app.modules.hosted_recovery.infrastructure.engine import ChunkedAeadBackupEngine
from app.modules.hosted_recovery.infrastructure.nightly_assessment_status import (
    NightlyAssessmentStatusStore,
)
from app.modules.hosted_recovery.infrastructure.scheduler import WorkspaceBackupScheduler
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.infrastructure.hosted_recovery import HostedWorkspaceRecoveryService
from app.modules.workspace.infrastructure.r2_recovery import EVIDENCE_REFS_FILENAME
from app.platform.config import LocalConfig
from app.platform.hosted_writer_lock import HostedWriterLock
from app.platform.sqlite_engine import create_sqlite_engine

DEPLOYMENT_CONFIGURATION = Path("/control/deployment.json")


def _finance(database: Path) -> LateFeeService:
    portfolio = SQLitePortfolioContextReader()
    return LateFeeService(
        SQLiteFinanceUnitOfWork(
            database,
            AuditRecorder(SQLiteAuditRepository(database)),
            SQLiteLeaseContextReader(portfolio),
            portfolio,
            SQLitePartyOperations(database),
        )
    )


def run_backup(recovery, cfg: OperatorDeployment, *, nightly: bool) -> None:
    """Capture with the existing recovery engine after optional fenced Finance work."""
    active_source = recovery.active_business_source()
    workspace, generation = active_source
    service = WorkspaceService(LocalConfig(cfg.workspace_configuration, workspace))
    runtime = WorkspaceRuntime(service, writer_lock=HostedWriterLock(cfg.writer_lock))
    runtime.start()
    try:
        if not runtime.writer_lock_acquired:
            raise RuntimeError("Offline backup could not acquire the workspace writer lock.")
        store = NightlyAssessmentStatusStore(
            cfg.access_database.parent,
            workspace_id=recovery.workspace_id,
            source_generation=generation,
            is_current_source=lambda: recovery.active_business_source() == active_source,
        )
        scheduler = WorkspaceBackupScheduler(
            recovery,
            deployment_id=recovery.deployment_id,
            operator_id=recovery.operator_id,
            workspace_id=recovery.workspace_id,
            clock=recovery.clock,
            assessment_publisher=store.publish,
        )

        def assess(cutoff, deadline):
            # Construct Finance inside the scheduler boundary so setup failure falls through.
            finance = _finance(service.paths.database)
            with ExitStack() as cleanup:
                cleanup.callback(finance.unit_of_work.engine.dispose)
                cleanup.callback(finance.unit_of_work.party_operations.engine.dispose)
                callback = build_nightly_late_fee_callback(
                    finance,
                    runtime,
                    recovery,
                    database=service.paths.database,
                    access_engine=recovery.access_engine,
                    maintenance_active=lambda: is_maintenance_in_progress(
                        cfg.maintenance_notice_path, clock=recovery.clock
                    ),
                    namespaces={},
                )
                callback(cutoff, deadline)

        previous = recovery.read_protection_status()
        ran = scheduler.run_once(assess_late_fees=assess if nightly else None, force_capture=True)
        protection = recovery.read_protection_status()
        if (
            not ran
            or (not nightly and protection.last_point_id == previous.last_point_id)
            or recovery.active_business_source() != active_source
            or protection.dirty_since is not None
            or protection.consecutive_failures
            or not protection.last_point_id
            or protection.protection_state not in {"healthy", "unchanged"}
            or protection.last_verified_at is None
            or protection.last_error_code is not None
        ):
            raise RuntimeError("Offline backup did not verify a recovery point.")
    finally:
        runtime.stop()


def build_recovery_service(
    cfg: OperatorDeployment,
    access,
    recovery,
    workspace: Path,
    *,
    backup_transport=None,
) -> HostedWorkspaceRecoveryService:
    """Build the offline Pilot 0 recovery service preserving R2 provider and inventory signing."""
    if (
        cfg.backup_proxy_socket is None
        or cfg.backup_proxy_uid is None
        or cfg.scratch_directory is None
    ):
        raise ValueError(
            "The offline backup job requires protected recovery and proxy configuration."
        )
    transport = backup_transport or UnixBackupProxyClient(
        cfg.backup_proxy_socket, expected_proxy_uid=cfg.backup_proxy_uid
    )
    signer_key = (
        Ed25519PrivateKey.from_private_bytes(read_private(cfg.signing_key, 32))
        if cfg.evidence_storage_provider == "r2" or cfg.signing_key.is_file()
        else None
    )
    return HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        recovery_engine=recovery,
        access_engine=access,
        backup_engine=ChunkedAeadBackupEngine(transport),
        operator_id=cfg.binding.scope.operator_id,
        workspace_id=cfg.binding.scope.workspace_id,
        deployment_id=cfg.binding.deployment_id,
        workspace_root=workspace,
        scratch_root=cfg.scratch_directory,
        release_ref=cfg.release_ref,
        business_schema_revision=cfg.business_schema_revision,
        access_schema_revision=cfg.access_schema_revision,
        clock=lambda: time_ns() // 1_000_000,
        summary_signer_key=signer_key,
        summary_key_id=cfg.signing_key_id,
        evidence_storage_provider=cfg.evidence_storage_provider,
        evidence_refs_path=cfg.access_database.parent / EVIDENCE_REFS_FILENAME,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nightly", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raw = read_private(DEPLOYMENT_CONFIGURATION)
    unique_json(raw)
    cfg = OperatorDeployment.model_validate_json(raw)
    if (
        cfg.recovery_database is None
        or cfg.backup_proxy_socket is None
        or cfg.backup_proxy_uid is None
        or cfg.scratch_directory is None
    ):
        raise ValueError(
            "The offline backup job requires protected recovery and proxy configuration."
        )
    if cfg.backup_capture_owner != "host":
        raise ValueError("The offline job requires host-owned backup capture.")
    workspace = protected_workspace(cfg)
    private_file(cfg.access_database)
    private_file(cfg.recovery_database)
    access = create_sqlite_engine(cfg.access_database)
    recovery = create_sqlite_engine(cfg.recovery_database)
    try:
        validate_operator_access(access, cfg.binding)
        validate_operator_recovery(recovery, cfg.binding)
        service = build_recovery_service(cfg, access, recovery, workspace)
        run_backup(service, cfg, nightly=args.nightly)
    finally:
        recovery.dispose()
        access.dispose()


if __name__ == "__main__":
    main()
