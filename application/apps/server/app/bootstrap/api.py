from __future__ import annotations

import asyncio
import logging
import random
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request

from app.bootstrap.subscription import inventory_admission
from app.bootstrap.communication_context import SQLiteCommunicationContextOperations
from app.bootstrap.file_link_policies import build_file_link_policy_registry
from app.bootstrap.hosted_access import compose_hosted_access
from app.modules.hosted_access.api.unit_capacity import capacity_router
from app.modules.hosted_access.application.standalone_policy import StandaloneUnlimitedPolicy
from app.modules.hosted_access.infrastructure.entitlement_policy import (
    LiveHostedPolicy,
    workspace_policy_guard,
)
from app.bootstrap.operator_home import compose_home_sources, compose_task_locations
from app.bootstrap.operator_recovery import RecoverySourcePorts
from app.bootstrap.operator_recovery_composition import compose_attempt_namespaces
from app.bootstrap.operator_support import compose_operator
from app.bootstrap.owner_concern_context import SQLiteOwnerConcernContext
from app.modules.ai_governance.api.router import build_router as build_ai_governance_router
from app.modules.ai_governance.application.external_effects import AiExternalEffectService
from app.modules.ai_governance.application.registry import (
    ACTION_REGISTRY,
    ADAPTER_REGISTRY,
    REDACTION_PROFILE_REGISTRY,
    SOURCE_VALIDATORS,
)
from app.modules.ai_governance.application.service import (
    AiConfigurationService,
    AiDraftReviewService,
    AiGenerationCoordinator,
)
from app.modules.ai_governance.domain.audit_policy import AI_ACTIVITY_POLICY
from app.modules.ai_governance.infrastructure.credentials import KeyringAiTransportCredentialStore
from app.modules.ai_governance.infrastructure.unit_of_work import SQLiteAiGovernanceUnitOfWork
from app.modules.audit.api.router import build_router as build_audit_router
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.domain.models import DEFAULT_SNAPSHOT_POLICY, AuditSnapshotPolicyRegistry
from app.modules.audit.infrastructure.read_marker import SQLiteAuditReadMarker
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.communications.api.router import build_router as build_communications_router
from app.modules.communications.application.service import CommunicationService
from app.modules.communications.domain.audit_policy import COMMUNICATION_ACTIVITY_POLICY
from app.modules.communications.infrastructure.link_reader import SQLiteCommunicationLinkReader
from app.modules.communications.infrastructure.unit_of_work import SQLiteCommunicationUnitOfWork
from app.modules.exports.api.router import build_exports_router
from app.modules.exports.infrastructure.runtime_factory import (
    ExportsRuntimeConfig,
    LazyWorkspaceExportsRuntime,
)
from app.modules.files.api.router import build_router as build_files_router
from app.modules.files.application.service import FileService
from app.modules.files.application.verification import FileStorageVerificationService
from app.modules.files.domain.audit_policy import (
    FILE_ACTIVITY_SNAPSHOT_POLICY,
    FILE_COMMAND_ACTIVITY_SNAPSHOT_POLICY,
    FILE_LINK_ACTIVITY_SNAPSHOT_POLICY,
)
from app.bootstrap.r2_evidence import build_content_stores, build_portable_exporter
from app.modules.files.infrastructure.upload_scratch import UploadScratchPool
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.finance.api.deposit_router import build_router as build_deposit_router
from app.modules.finance.api.expense_router import build_router as build_expense_router
from app.modules.finance.api.late_fee_router import build_router as build_late_fee_router
from app.modules.finance.api.money_router import build_router as build_money_router
from app.modules.finance.api.prepaid_check_router import build_router as build_prepaid_check_router
from app.modules.finance.api.router import build_router as build_finance_router
from app.modules.finance.application.deposit_service import DepositService
from app.modules.finance.application.expense_service import ExpenseService
from app.modules.finance.application.late_fee_service import LateFeeService
from app.modules.finance.application.money_models import MoneyWorkspaceUnavailable
from app.modules.finance.application.money_service import MoneySummaryService
from app.modules.parties.infrastructure.identity_relations import SQLitePartyIdentityRelations
from app.modules.portfolio.application.owner_read_ports import PortfolioSubject
from app.modules.portfolio.infrastructure.owner_context_reader import SQLiteOwnerContextReader
from app.modules.finance.application.prepaid_check_service import PrepaidCheckService
from app.modules.finance.application.service import FinanceService
from app.modules.finance.domain.audit_policy import (
    ALLOCATION_ACTIVITY_POLICY,
    DEPOSIT_ACTIVITY_POLICY,
    EXPECTATION_ACTIVITY_POLICY,
    EXPENSE_ACTIVITY_POLICY,
    EXPENSE_CATEGORY_ACTIVITY_POLICY,
    EXPENSE_REFUND_ACTIVITY_POLICY,
    LATE_FEE_ASSESSMENT_ACTIVITY_POLICY,
    LATE_FEE_POLICY_ACTIVITY_POLICY,
    LATE_FEE_RECEIPT_ACTIVITY_POLICY,
    LATE_FEE_WAIVER_ACTIVITY_POLICY,
    PREPAID_CHECK_ACTIVITY_POLICY,
    RECEIPT_ACTIVITY_POLICY,
    REVIEW_ACTIVITY_POLICY,
)
from app.modules.finance.domain.command_audit_policy import FINANCE_COMMAND_ACTIVITY_POLICY
from app.modules.finance.infrastructure.deposit_unit_of_work import SQLiteDepositUnitOfWork
from app.modules.finance.infrastructure.expense_context_reader import SQLiteExpenseContextReader
from app.modules.finance.infrastructure.expense_unit_of_work import SQLiteExpenseUnitOfWork
from app.modules.finance.infrastructure.lease_activity_reader import (
    SQLiteLeaseFinanceActivityReader,
)
from app.modules.finance.infrastructure.money_unit_of_work import SQLiteMoneySummaryUnitOfWork
from app.modules.finance.infrastructure.receipt_transaction_operations import (
    SQLiteReceiptTransactionOperations,
)
from app.modules.finance.infrastructure.unit_of_work import SQLiteFinanceUnitOfWork
from app.modules.hosted_access.api.draft_leases import build_draft_lease_router
from app.modules.hosted_access.api.router import build_session_router
from app.modules.hosted_access.infrastructure.configuration import (
    HostedConfigurationError,
    load_hosted_deployment,
    validate_workspace_binding,
)
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
    compose_operator_identity,
    managed_entry_metadata,
)
from app.modules.inspections.api.router import build_router as build_inspection_router
from app.modules.inspections.application.service import InspectionService
from app.modules.inspections.domain.audit_policy import (
    INSPECTION_ACTIVITY_POLICY,
    INSPECTION_COMMAND_ACTIVITY_POLICY,
)
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.inspections.infrastructure.unit_of_work import SQLiteInspectionUnitOfWork
from app.modules.intake.api.router import build_router as build_intake_router
from app.modules.intake.application.service import IntakeService, TrustedIntakeAdmission
from app.modules.intake.domain.audit_policy import INTAKE_ACTIVITY_POLICY
from app.modules.intake.infrastructure.attention_operations import SQLiteIntakeAttentionOperations
from app.modules.intake.infrastructure.integrity_consequences import (
    SQLiteIntakeIntegrityConsequences,
)
from app.modules.intake.infrastructure.source_reader import SQLiteIntakeSourceReader
from app.modules.intake.infrastructure.unit_of_work import SQLiteIntakeUnitOfWork
from app.modules.leases.api.router import build_router as build_lease_router
from app.modules.leases.application.service import LeaseService
from app.modules.leases.domain.audit_policy import LEASE_COMMAND_ACTIVITY_POLICY
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.infrastructure.location_relation import SQLiteLeaseLocationRelation
from app.modules.leases.infrastructure.unit_of_work import (
    SQLiteLeaseParticipationGuard,
    SQLiteLeaseRentalArchiveGuard,
    SQLiteLeaseUnitOfWork,
)
from app.modules.maintenance.api.router import build_router as build_maintenance_router
from app.modules.maintenance.application.service import MaintenanceService
from app.modules.maintenance.application.work_journal_service import WorkJournalService
from app.modules.maintenance.domain.audit_policy import MAINTENANCE_ACTIVITY_POLICY
from app.modules.maintenance.infrastructure.unit_of_work import SQLiteMaintenanceUnitOfWork
from app.modules.operator.api.product_feedback import (
    product_feedback_router,
    validated_google_form_url,
)
from app.modules.operator.api.router import build_router as build_operator_router
from app.modules.owner_accounting.api.router import build_router as build_owner_rent_report_router
from app.modules.owner_accounting.application.service import OwnerRentReportService
from app.modules.owner_accounting.domain.audit_policy import OWNER_REPORT_ACTIVITY_POLICY
from app.modules.owner_accounting.infrastructure.unit_of_work import SQLiteOwnerRentReportUnitOfWork
from app.modules.owner_management.api.router import build_router as build_owner_concern_router
from app.modules.owner_management.application.service import OwnerConcernService
from app.modules.owner_management.domain.audit_policy import OWNER_CONCERN_ACTIVITY_POLICY
from app.modules.owner_management.infrastructure.unit_of_work import (
    SQLiteOwnerConcernPropertyArchiveGuard,
    SQLiteOwnerConcernUnitOfWork,
)
from app.modules.parties.api.router import build_router as build_party_router
from app.modules.parties.application.service import (
    PartyContactService,
    PartyIdentityService,
    SharedPartyFactory,
)
from app.modules.parties.domain.audit_policy import PARTY_CONTACT_SNAPSHOT_POLICY
from app.modules.parties.infrastructure.unit_of_work import (
    SQLitePartyOperations,
    SQLitePartyReadOperations,
    SQLitePartyUnitOfWork,
)
from app.modules.portfolio.api.router import build_router as build_portfolio_router
from app.modules.portfolio.application.service import PortfolioService
from app.modules.portfolio.domain.inventory_audit_policy import INVENTORY_ACTIVITY_POLICY
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.location_relations import SQLitePortfolioLocationRelations
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import (
    SQLitePortfolioLeaseOperations,
    SQLitePortfolioPartyRoleActivityGuard,
    SQLitePortfolioRoleSummaryReader,
    SQLitePortfolioUnitOfWork,
)
from app.modules.tasks.api.router import build_router as build_tasks_router
from app.modules.tasks.application.mutations import TaskMutationService
from app.modules.tasks.application.service import TaskService
from app.modules.tasks.application.waiting import WaitingUnavailable
from app.modules.tasks.application.waiting_service import TaskWaitingService
from app.modules.tasks.domain.audit_policy import TASK_ACTIVITY_POLICY
from app.modules.tasks.infrastructure.context_reader import SQLiteTaskContextReader
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.tasks.infrastructure.unit_of_work import SQLiteTaskUnitOfWork
from app.modules.tenants.api.router import build_router as build_tenant_router
from app.modules.tenants.application.service import TenantService
from app.modules.tenants.domain.audit_policy import TENANT_ACTIVITY_POLICY
from app.modules.tenants.infrastructure.unit_of_work import (
    SQLiteTenantContactReferenceGuard,
    SQLiteTenantProfileAvailability,
    SQLiteTenantRoleActivityGuard,
    SQLiteTenantRoleSummaryReader,
    SQLiteTenantUnitOfWork,
)
from app.modules.vendors.api.router import (
    build_category_router,
)
from app.modules.vendors.api.router import (
    build_router as build_provider_router,
)
from app.modules.vendors.application.service import ProviderService
from app.modules.vendors.domain.audit_policy import (
    PROVIDER_ACTIVITY_SNAPSHOT_POLICY,
    PROVIDER_CATEGORY_ACTIVITY_POLICY,
    PROVIDER_REPUTATION_LINK_ACTIVITY_POLICY,
)
from app.modules.vendors.infrastructure.context_reader import SQLiteProviderContextReader
from app.modules.vendors.infrastructure.unit_of_work import (
    SQLiteProviderRoleActivityGuard,
    SQLiteProviderRoleSummaryReader,
    SQLiteProviderUnitOfWork,
)
from app.modules.workspace.api.router import build_router
from app.modules.workspace.application.backup_service import BackupError, BackupService
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.modules.workspace.application.service import WorkspaceService
from app.platform.actor_context import (
    SAFE_HTTP_METHODS,
    assert_actor_capability,
    require_capability,
    route_capability_dependency,
)
from app.platform.api_errors import module_integrity_dependency, register_api_error_handlers
from app.platform.conflict_attribution import conflict_database_scope
from app.platform.browser_transport import (
    BrowserTransportMiddleware,
    BrowserTransportPolicy,
    TransportErrorResponse,
)
from app.platform.local_integrity_router import build_local_integrity_router
from app.platform.version import application_version
from app.platform.web_delivery import PACKAGED_WEB_ROOT, PackagedWebMiddleware

logger = logging.getLogger(__name__)


def _ai_governance_capability(request: Request) -> None:
    if request.method.upper() in SAFE_HTTP_METHODS:
        assert_actor_capability("audit.read")
        return
    path = request.url.path
    if path.startswith("/api/ai/drafts") or path.startswith("/api/ai/runs"):
        assert_actor_capability("ai.review")
        return
    assert_actor_capability("settings.ai_config.write")


def _reconcile_standalone_exports(app: FastAPI) -> None:
    standalone_exports = getattr(app.state, "standalone_exports_runtime", None)
    if standalone_exports is None:
        return
    try:
        standalone_exports.reconcile_if_existing()
    except Exception:
        logger.warning("Startup CSV exports reconciliation deferred.")


def _include_guarded_router(
    app: FastAPI,
    router,
    runtime: WorkspaceRuntime,
    module_key: str,
    *,
    capabilities=None,
) -> None:
    deps = [Depends(module_integrity_dependency(runtime, module_key))]
    if callable(capabilities):
        deps.append(Depends(capabilities))
    elif isinstance(capabilities, tuple):
        deps.append(Depends(route_capability_dependency(*capabilities)))
    app.include_router(router, dependencies=deps)


# Keep dependency wiring visible in one composition root; service behavior remains in modules.
def create_app(  # noqa: C901, PLR0915
    config_path: Path | None = None,
    *,
    transport_policy: BrowserTransportPolicy | None = None,
    web_build_path: Path | None = None,
    hosted_deployment_path: Path | None = None,
    operator_identity_inputs: OperatorIdentityInputs | None = None,
) -> FastAPI:
    """Create the local API without implicitly initializing a workspace."""
    service = WorkspaceService.from_local_config(config_path)
    hosted = load_hosted_deployment(hosted_deployment_path) if hosted_deployment_path else None
    if hosted is not None:
        if transport_policy is not None:
            raise HostedConfigurationError("Hosted and local transport cannot be combined.")
        validate_workspace_binding(hosted, service)
    audit_repository = SQLiteAuditRepository(service.paths.database)
    recorder = AuditRecorder(audit_repository)
    runtime = WorkspaceRuntime(
        service,
        writer_lock=operator_identity_inputs.writer_lock if operator_identity_inputs else None,
    )
    r2_cfg = getattr(operator_identity_inputs, "r2_evidence_config", None)
    primary_store, additional_stores = build_content_stores(service.paths.files, r2_cfg)
    upload_scratch_pool = (
        getattr(operator_identity_inputs, "upload_scratch_pool", None) or UploadScratchPool()
    )
    party_operations = SQLitePartyOperations(service.paths.database)
    file_link_reader = SQLiteFileLinkReader()
    task_transaction_operations = SQLiteTaskTransactionOperations()
    portfolio_context_reader = SQLitePortfolioContextReader()
    inspection_context_reader = SQLiteInspectionContextReader()
    ai_generation = AiGenerationCoordinator(
        SQLiteAiGovernanceUnitOfWork(
            service.paths.database,
            recorder,
            SOURCE_VALIDATORS,
        ),
        # This stable local identity is used only as the keyring namespace.  It
        # is never persisted or exported as a credential.
        workspace_id=str(service.paths.database.resolve()),
        actions=ACTION_REGISTRY,
        profiles=REDACTION_PROFILE_REGISTRY,
        adapters=ADAPTER_REGISTRY,
        credentials=KeyringAiTransportCredentialStore(),
    )
    ai_configuration = AiConfigurationService(
        ai_generation.unit_of_work,
        workspace_id=ai_generation.workspace_id,
        actions=ai_generation.actions,
        adapters=ai_generation.adapters,
        providers=ai_generation.providers,
        credentials=ai_generation.credentials,
    )
    ai_drafts = AiDraftReviewService(
        ai_generation.unit_of_work,
        actions=ai_generation.actions,
        approval_handlers={},
        source_projections={},
    )
    ai_external = AiExternalEffectService(
        ai_generation.unit_of_work,
        workspace_id=ai_generation.workspace_id,
        adapters=ai_generation.adapters,
        providers=ai_generation.providers,
        credentials=ai_generation.credentials,
    )
    lease_context_reader = SQLiteLeaseContextReader(portfolio_context_reader)
    party_reads = SQLitePartyReadOperations(party_operations)
    portfolio_lease_operations = SQLitePortfolioLeaseOperations(service.paths.database)
    lease_unit_of_work = SQLiteLeaseUnitOfWork(
        service.paths.database,
        recorder,
        SQLiteTenantProfileAvailability(),
        portfolio_lease_operations,
        inspection_context_reader,
        SQLiteLeaseFinanceActivityReader(),
        file_link_reader=file_link_reader,
    )
    inspection_unit_of_work = SQLiteInspectionUnitOfWork(
        service.paths.database,
        recorder,
        space_time_zones=portfolio_lease_operations.space_time_zones,
        lease_context_reader=lease_context_reader,
        file_link_reader=file_link_reader,
        lease_locations=SQLiteLeaseLocationRelation(SQLitePortfolioLocationRelations()),
    )
    maintenance_unit_of_work = SQLiteMaintenanceUnitOfWork(
        service.paths.database,
        recorder,
        portfolio_context_reader,
        SQLiteExpenseContextReader(),
        SQLiteTaskContextReader(),
        task_transaction_operations,
        file_link_reader,
        party_operations,
        lease_context_reader,
        SQLiteCommunicationLinkReader(),
        SQLiteProviderContextReader(),
    )
    # One validator can own several entity types; preserve validator identity
    # while avoiding duplicate entries from the entity-type mapping.
    policy_values = build_file_link_policy_registry().as_mapping().values()
    file_link_policies = tuple(dict.fromkeys(policy_values))
    files = FileService(
        service,
        primary_store,
        SQLiteFileUnitOfWork(service.paths.database, recorder),
        additional_stores=additional_stores,
        link_validators=file_link_policies,
    )
    files.upload_scratch_pool = upload_scratch_pool
    intake_source_reader = SQLiteIntakeSourceReader()
    intake_unit_of_work = SQLiteIntakeUnitOfWork(service.paths.database, recorder, file_link_reader)
    intake = IntakeService(
        intake_unit_of_work,
        files,
        attention_operations=SQLiteIntakeAttentionOperations(recorder, intake_source_reader),
    )
    intake_admission = TrustedIntakeAdmission(intake)
    intake_integrity_consequences = SQLiteIntakeIntegrityConsequences(recorder, file_link_reader)
    files.verification_consequences = intake_integrity_consequences
    file_verification = FileStorageVerificationService(
        files.unit_of_work,
        files.content_stores,
        intake_integrity_consequences,
    )
    backups = BackupService(
        service,
        recorder,
        lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        portable_exporter=build_portable_exporter(service.paths.root, primary_store, r2_cfg),
    )
    tasks = TaskService(
        SQLiteTaskUnitOfWork(service.paths.database, recorder, relations=compose_task_locations())
    )

    def task_read_identity():
        if not runtime.ready or runtime.error:
            raise WaitingUnavailable("Workspace is unavailable.")
        return runtime.workspace_id or "", runtime.read_epoch

    task_waiting = TaskWaitingService(tasks.unit_of_work, read_identity=task_read_identity)
    communications = CommunicationService(
        SQLiteCommunicationUnitOfWork(
            service.paths.database,
            recorder,
            SQLiteCommunicationContextOperations(task_transaction_operations, intake_source_reader),
        )
    )
    owner_concern_guard = SQLiteOwnerConcernPropertyArchiveGuard()
    portfolio = PortfolioService(
        SQLitePortfolioUnitOfWork(
            service.paths.database,
            recorder,
            (SQLiteTenantRoleActivityGuard(),),
            (owner_concern_guard,),
            party_operations,
            rental_archive_guard=SQLiteLeaseRentalArchiveGuard(),
            inventory_admission=lambda: inventory_admission(app),
        ),
        party_reads=party_reads,
        time_zone_resolver=BundledAddressTimeZoneResolver(),
    )
    tenants = TenantService(
        SQLiteTenantUnitOfWork(
            service.paths.database,
            recorder,
            SQLiteLeaseParticipationGuard(portfolio_lease_operations.rental_labels),
            party_operations,
            party_reads,
        ),
        SharedPartyFactory(),
    )
    party_contacts = PartyContactService(
        SQLitePartyUnitOfWork(
            service.paths.database,
            recorder,
            (SQLiteTenantContactReferenceGuard(recorder),),
            (
                SQLiteTenantRoleActivityGuard(),
                SQLitePortfolioPartyRoleActivityGuard(),
                SQLiteProviderRoleActivityGuard(),
            ),
        )
    )
    party_identities = PartyIdentityService(
        SQLitePartyUnitOfWork(
            service.paths.database,
            recorder,
            (),
            (
                SQLiteTenantRoleActivityGuard(),
                SQLitePortfolioPartyRoleActivityGuard(),
                SQLiteProviderRoleActivityGuard(),
            ),
        ),
        party_reads,
        role_summary_readers=(
            SQLiteTenantRoleSummaryReader(service.paths.database),
            SQLitePortfolioRoleSummaryReader(service.paths.database),
            SQLiteProviderRoleSummaryReader(service.paths.database),
        ),
    )
    providers = ProviderService(
        SQLiteProviderUnitOfWork(
            service.paths.database,
            recorder,
            party_operations,
            portfolio_lease_operations,
        )
    )
    finance = FinanceService(
        SQLiteFinanceUnitOfWork(
            service.paths.database,
            recorder,
            lease_context_reader,
            portfolio_context_reader,
            party_operations,
            task_transaction_operations,
        )
    )
    prepaid_checks = PrepaidCheckService(finance.unit_of_work)
    late_fees = LateFeeService(finance.unit_of_work)
    money_locations = SQLitePortfolioLocationRelations()

    def money_read_identity() -> tuple[str, str]:
        if not runtime.ready:
            raise MoneyWorkspaceUnavailable(
                "The workspace is unavailable. Open and validate it before reading money."
            )
        return runtime.workspace_id or "", runtime.read_epoch

    owner_context = SQLiteOwnerContextReader(SQLitePartyIdentityRelations())

    def money_owner_scope(connection, owner_id, instant):
        return owner_context.property_scope(
            connection, PortfolioSubject("owner", owner_id), as_of=instant
        )

    money = MoneySummaryService(
        SQLiteMoneySummaryUnitOfWork(
            service.paths.database,
            money_locations,
            SQLiteLeaseLocationRelation(money_locations),
            SQLiteAuditReadMarker(),
            owner_scope=money_owner_scope,
        ),
        read_identity=money_read_identity,
    )
    expenses = ExpenseService(
        SQLiteExpenseUnitOfWork(
            service.paths.database,
            recorder,
            portfolio_context_reader,
            SQLiteProviderContextReader(),
            party_operations,
            file_link_reader,
        )
    )
    deposits = DepositService(
        SQLiteDepositUnitOfWork(
            service.paths.database,
            recorder,
            lease_context_reader,
            portfolio_context_reader,
            party_operations,
            inspection_context_reader,
            file_link_reader,
        )
    )
    owner_rent_reports = OwnerRentReportService(
        SQLiteOwnerRentReportUnitOfWork(
            service.paths.database,
            recorder,
            lease_context_reader,
            portfolio_context_reader,
            party_operations,
            file_link_reader,
            SQLiteReceiptTransactionOperations(
                recorder,
                lease_context_reader,
                portfolio_context_reader,
                party_operations,
            ),
        )
    )
    owner_concerns = OwnerConcernService(
        SQLiteOwnerConcernUnitOfWork(
            service.paths.database,
            recorder,
            SQLiteOwnerConcernContext(task_transaction_operations, compose_home_sources().concerns),
        )
    )
    inspections = InspectionService(inspection_unit_of_work, files)
    maintenance = MaintenanceService(maintenance_unit_of_work)
    work_journal = WorkJournalService(maintenance_unit_of_work)
    leases = LeaseService(lease_unit_of_work, inspections.attention_for_lease)

    def start_workspace_runtime() -> asyncio.Task[None] | None:
        try:
            runtime.start()
        except Exception:
            app.state.epm_ready = False
            logger.exception("Workspace runtime startup check failed; continuing in degraded mode.")
            return None
        if not runtime.ready:
            app.state.epm_ready = False
        is_hosted = hosted is not None or operator_identity_inputs is not None
        if is_hosted and not runtime.ready:
            logger.error(
                "Hosted workspace could not acquire its validated single-writer runtime."
                " Reason: %s. Error: %s",
                runtime.reason_code,
                runtime.error,
            )
            return None
        if not is_hosted and runtime.ready:
            try:
                ai_generation.recover_interrupted()
            except Exception:
                logger.exception("AI generation recovery check failed during startup.")
        if not is_hosted and runtime.writer_lock_acquired:
            return asyncio.create_task(_automatic_backup_scheduler(backups, runtime))
        if runtime.error:
            logger.warning("Workspace is not ready: %s", runtime.error)
        if runtime.degraded_modules:
            logger.warning(
                "Workspace started with degraded modules pending review: %s",
                sorted(runtime.degraded_modules),
            )
        return None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        scheduler = start_workspace_runtime()
        try:
            async with AsyncExitStack() as stack:
                if operator_identity_inputs is not None:
                    try:
                        await stack.enter_async_context(serve_operator_identity())
                    except Exception:
                        app.state.epm_ready = False
                        logger.exception(
                            "Operator identity runtime startup failed; continuing in degraded mode."
                        )
                elif runtime.ready:
                    await stack.enter_async_context(_standalone_exports_lifespan(app, runtime))
                yield
        finally:
            try:
                if scheduler is not None:
                    scheduler.cancel()
                    try:
                        await scheduler
                    except asyncio.CancelledError:
                        pass
                    except Exception:
                        logger.exception(
                            "Automatic backup scheduler stopped unexpectedly during shutdown."
                        )
            finally:
                standalone_exports = getattr(app.state, "standalone_exports_runtime", None)
                if standalone_exports is not None:
                    standalone_exports.shutdown()
                runtime.stop()
                if hosted is not None:
                    hosted_store.engine.dispose()

    app = FastAPI(
        title="Easy Property Management",
        version=application_version(),
        lifespan=lifespan,
        responses={
            403: {"model": TransportErrorResponse, "description": "Local transport rejected."}
        },
    )
    web_root = web_build_path or PACKAGED_WEB_ROOT
    if web_root.resolve().is_relative_to(service.paths.root.resolve()) or (
        service.paths.root.resolve().is_relative_to(web_root.resolve())
    ):
        raise ValueError("Packaged web assets must be separate from the workspace.")
    entry_metadata = (
        {
            "epm-deployment": "hosted_demo",
            "epm-administrator-contact": hosted.administrator_contact,
            "epm-demo-expires": hosted.expires_at.isoformat(),
        }
        if hosted is not None
        else None
    )
    entry_metadata = managed_entry_metadata(operator_identity_inputs) or entry_metadata
    app.add_middleware(PackagedWebMiddleware, root=web_root, entry_metadata=entry_metadata)
    if hosted is None and operator_identity_inputs is None:
        app.add_middleware(
            BrowserTransportMiddleware, policy=transport_policy or BrowserTransportPolicy()
        )
    register_api_error_handlers(app)

    @app.middleware("http")
    async def _bind_conflict_db(request, call_next):
        with conflict_database_scope(service.paths.database, request_path=request.url.path):
            return await call_next(request)

    app.state.backup_service = backups
    app.state.workspace_runtime = runtime
    app.state.audit_recorder = recorder
    app.state.prepaid_check_service = prepaid_checks
    app.state.file_service = files
    app.state.file_link_policy_registry = files.policy_registry
    app.state.file_verification_service = file_verification
    app.state.task_service = tasks
    app.state.task_waiting_service = task_waiting
    app.state.communication_service = communications
    app.state.intake_service = intake
    app.state.intake_admission = intake_admission
    app.state.portfolio_service = portfolio
    app.state.tenant_service = tenants
    app.state.party_contact_service = party_contacts
    app.state.party_identity_service = party_identities
    app.state.provider_service = providers
    app.state.lease_service = leases
    app.state.inspection_service = inspections
    app.state.finance_service = finance
    app.state.money_summary_reader = money
    app.state.prepaid_check_service = prepaid_checks
    app.state.late_fee_service = late_fees
    app.state.expense_service = expenses
    app.state.deposit_service = deposits
    app.state.maintenance_service = maintenance
    app.state.work_journal_service = work_journal
    app.state.owner_rent_report_service = owner_rent_reports
    app.state.owner_concern_service = owner_concerns
    app.state.ai_generation_service = ai_generation
    app.state.ai_configuration_service = ai_configuration
    app.state.ai_draft_review_service = ai_drafts
    app.include_router(build_router(service, runtime, backups))
    (
        operator,
        operator_directories,
        operator_overviews,
        operator_search,
        operator_coverage,
        operator_home,
    ) = compose_operator(
        service,
        runtime,
        recorder,
        RecoverySourcePorts(
            portfolio_context_reader,
            party_operations,
            SQLiteCommunicationContextOperations(
                task_transaction_operations, SQLiteIntakeSourceReader()
            ),
        ),
        allow_writes=hosted is None or "records.write" in hosted.capabilities,
    )
    app.state.operator_service = operator
    app.state.operator_directory_service = operator_directories
    app.state.operator_overview_service = operator_overviews
    app.state.operator_search_service = operator_search
    app.state.operator_coverage_service = operator_coverage
    app.state.operator_home_service = operator_home
    app.include_router(
        build_operator_router(
            operator,
            operator_directories,
            operator_overviews,
            operator_search,
            operator_coverage,
            home=operator_home,
            recovery_dependencies=(
                Depends(module_integrity_dependency(runtime, "operator_recovery")),
            ),
            coverage_dependencies=(
                Depends(module_integrity_dependency(runtime, "operator_coverage")),
            ),
        )
    )
    policies = AuditSnapshotPolicyRegistry(
        {
            ("operator_preferences", 1): DEFAULT_SNAPSHOT_POLICY,
            ("operator_recovery", 1): DEFAULT_SNAPSHOT_POLICY,
            ("operator_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("operator_coverage_review", 1): DEFAULT_SNAPSHOT_POLICY,
            ("workspace", 1): DEFAULT_SNAPSHOT_POLICY,
            ("file", 1): DEFAULT_SNAPSHOT_POLICY,
            ("file_link", 1): DEFAULT_SNAPSHOT_POLICY,
            ("file_publication_cleanup", 1): DEFAULT_SNAPSHOT_POLICY,
            ("file_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("task", 1): DEFAULT_SNAPSHOT_POLICY,
            ("task_reminder", 1): DEFAULT_SNAPSHOT_POLICY,
            ("task_waiting_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("task_creation_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("task_mutation_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("property", 1): DEFAULT_SNAPSHOT_POLICY,
            ("portfolio_inventory_operation", 1): INVENTORY_ACTIVITY_POLICY,
            ("party", 1): DEFAULT_SNAPSHOT_POLICY,
            ("party_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("property_ownership", 1): DEFAULT_SNAPSHOT_POLICY,
            ("space", 1): DEFAULT_SNAPSHOT_POLICY,
            ("space_occupancy", 1): DEFAULT_SNAPSHOT_POLICY,
            ("space_availability", 1): DEFAULT_SNAPSHOT_POLICY,
            ("tenant_profile", 1): DEFAULT_SNAPSHOT_POLICY,
            ("tenant_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("party_contact_method", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease_command_operation", 1): LEASE_COMMAND_ACTIVITY_POLICY,
            ("finance_command_operation", 1): FINANCE_COMMAND_ACTIVITY_POLICY,
            ("finance_command_scope", 1): FINANCE_COMMAND_ACTIVITY_POLICY,
            ("lease_term", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease_operating_note", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease_participant", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease_renewal_option", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease_termination_case", 1): DEFAULT_SNAPSHOT_POLICY,
            ("lease_termination_proposal", 1): DEFAULT_SNAPSHOT_POLICY,
            ("backup_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("backup_retention", 1): DEFAULT_SNAPSHOT_POLICY,
            ("workspace_restore", 1): DEFAULT_SNAPSHOT_POLICY,
            ("workspace_remediation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("condition_report", 1): INSPECTION_ACTIVITY_POLICY,
            ("inspection_command_operation", 1): INSPECTION_COMMAND_ACTIVITY_POLICY,
            ("condition_area", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_observation", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_report_acknowledgment", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_checklist_template", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_checklist_template_item", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_comparison", 1): INSPECTION_ACTIVITY_POLICY,
            ("provider_profile", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_category_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_service", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_service_area", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_work_history", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_reference", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_reputation_link", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_category", 1): DEFAULT_SNAPSHOT_POLICY,
            ("provider_category_assignment", 1): DEFAULT_SNAPSHOT_POLICY,
            ("rent_expectation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("rent_expectation_timeliness_review", 1): DEFAULT_SNAPSHOT_POLICY,
            ("rent_receipt", 1): DEFAULT_SNAPSHOT_POLICY,
            ("rent_receipt_allocation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("prepaid_check", 1): DEFAULT_SNAPSHOT_POLICY,
            ("late_fee_policy_version", 1): DEFAULT_SNAPSHOT_POLICY,
            ("late_fee_assessment", 1): DEFAULT_SNAPSHOT_POLICY,
            ("late_fee_waiver", 1): DEFAULT_SNAPSHOT_POLICY,
            ("late_fee_receipt", 1): DEFAULT_SNAPSHOT_POLICY,
            ("late_fee_receipt_allocation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("expense_category", 1): DEFAULT_SNAPSHOT_POLICY,
            ("expense_category_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("expense", 1): DEFAULT_SNAPSHOT_POLICY,
            ("expense_refund", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_account", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_receipt", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_settlement", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_deduction", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_deduction_source", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_credit", 1): DEFAULT_SNAPSHOT_POLICY,
            ("security_deposit_refund", 1): DEFAULT_SNAPSHOT_POLICY,
            ("communication", 1): DEFAULT_SNAPSHOT_POLICY,
            ("communication_participant", 1): DEFAULT_SNAPSHOT_POLICY,
            ("communication_link", 1): DEFAULT_SNAPSHOT_POLICY,
            ("intake_source", 1): DEFAULT_SNAPSHOT_POLICY,
            ("intake_evidence_revision", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_issue", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_appointment", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_cost_context", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_expense_link", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_quote", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_assignment", 1): DEFAULT_SNAPSHOT_POLICY,
            ("maintenance_work_journal_entry", 1): DEFAULT_SNAPSHOT_POLICY,
            ("owner_rent_report", 1): DEFAULT_SNAPSHOT_POLICY,
            ("owner_rent_report_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("owner_concern", 1): DEFAULT_SNAPSHOT_POLICY,
            ("owner_concern_follow_up_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("owner_concern_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_run", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_draft", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_review_decision", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_settings", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_command_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_external_operation", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_action_limit", 1): DEFAULT_SNAPSHOT_POLICY,
            ("ai_model_connection", 1): DEFAULT_SNAPSHOT_POLICY,
        },
        activity_policies={
            ("tenant_profile", 1): TENANT_ACTIVITY_POLICY,
            ("task", 1): TASK_ACTIVITY_POLICY,
            ("file", 1): FILE_ACTIVITY_SNAPSHOT_POLICY,
            ("file_link", 1): FILE_LINK_ACTIVITY_SNAPSHOT_POLICY,
            ("file_command_operation", 1): FILE_COMMAND_ACTIVITY_SNAPSHOT_POLICY,
            ("party_contact_method", 1): PARTY_CONTACT_SNAPSHOT_POLICY,
            ("condition_report", 1): INSPECTION_ACTIVITY_POLICY,
            ("inspection_command_operation", 1): INSPECTION_COMMAND_ACTIVITY_POLICY,
            ("condition_area", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_observation", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_report_acknowledgment", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_checklist_template", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_checklist_template_item", 1): INSPECTION_ACTIVITY_POLICY,
            ("condition_comparison", 1): INSPECTION_ACTIVITY_POLICY,
            ("provider_profile", 1): PROVIDER_ACTIVITY_SNAPSHOT_POLICY,
            ("provider_service", 1): PROVIDER_ACTIVITY_SNAPSHOT_POLICY,
            ("provider_service_area", 1): PROVIDER_ACTIVITY_SNAPSHOT_POLICY,
            ("provider_work_history", 1): PROVIDER_ACTIVITY_SNAPSHOT_POLICY,
            ("provider_reference", 1): PROVIDER_ACTIVITY_SNAPSHOT_POLICY,
            ("provider_reputation_link", 1): PROVIDER_REPUTATION_LINK_ACTIVITY_POLICY,
            ("provider_category", 1): PROVIDER_CATEGORY_ACTIVITY_POLICY,
            ("provider_category_assignment", 1): PROVIDER_CATEGORY_ACTIVITY_POLICY,
            ("rent_expectation", 1): EXPECTATION_ACTIVITY_POLICY,
            ("rent_expectation_timeliness_review", 1): REVIEW_ACTIVITY_POLICY,
            ("rent_receipt", 1): RECEIPT_ACTIVITY_POLICY,
            ("rent_receipt_allocation", 1): ALLOCATION_ACTIVITY_POLICY,
            ("prepaid_check", 1): PREPAID_CHECK_ACTIVITY_POLICY,
            ("late_fee_policy_version", 1): LATE_FEE_POLICY_ACTIVITY_POLICY,
            ("late_fee_assessment", 1): LATE_FEE_ASSESSMENT_ACTIVITY_POLICY,
            ("late_fee_waiver", 1): LATE_FEE_WAIVER_ACTIVITY_POLICY,
            ("late_fee_receipt", 1): LATE_FEE_RECEIPT_ACTIVITY_POLICY,
            ("late_fee_receipt_allocation", 1): ALLOCATION_ACTIVITY_POLICY,
            ("expense_category", 1): EXPENSE_CATEGORY_ACTIVITY_POLICY,
            ("expense", 1): EXPENSE_ACTIVITY_POLICY,
            ("expense_refund", 1): EXPENSE_REFUND_ACTIVITY_POLICY,
            ("security_deposit_account", 1): DEPOSIT_ACTIVITY_POLICY,
            ("security_deposit_receipt", 1): DEPOSIT_ACTIVITY_POLICY,
            ("security_deposit_settlement", 1): DEPOSIT_ACTIVITY_POLICY,
            ("security_deposit_deduction", 1): DEPOSIT_ACTIVITY_POLICY,
            ("security_deposit_deduction_source", 1): DEPOSIT_ACTIVITY_POLICY,
            ("security_deposit_credit", 1): DEPOSIT_ACTIVITY_POLICY,
            ("security_deposit_refund", 1): DEPOSIT_ACTIVITY_POLICY,
            ("communication", 1): COMMUNICATION_ACTIVITY_POLICY,
            ("communication_participant", 1): COMMUNICATION_ACTIVITY_POLICY,
            ("communication_link", 1): COMMUNICATION_ACTIVITY_POLICY,
            ("intake_source", 1): INTAKE_ACTIVITY_POLICY,
            ("intake_evidence_revision", 1): INTAKE_ACTIVITY_POLICY,
            ("maintenance_issue", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("maintenance_appointment", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("maintenance_cost_context", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("maintenance_expense_link", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("maintenance_quote", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("maintenance_assignment", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("maintenance_work_journal_entry", 1): MAINTENANCE_ACTIVITY_POLICY,
            ("owner_rent_report", 1): OWNER_REPORT_ACTIVITY_POLICY,
            ("owner_rent_report_operation", 1): OWNER_REPORT_ACTIVITY_POLICY,
            ("owner_concern", 1): OWNER_CONCERN_ACTIVITY_POLICY,
            ("owner_concern_follow_up_operation", 1): OWNER_CONCERN_ACTIVITY_POLICY,
            ("owner_concern_command_operation", 1): OWNER_CONCERN_ACTIVITY_POLICY,
            ("ai_run", 1): AI_ACTIVITY_POLICY,
            ("ai_draft", 1): AI_ACTIVITY_POLICY,
            ("ai_review_decision", 1): AI_ACTIVITY_POLICY,
            ("ai_settings", 1): AI_ACTIVITY_POLICY,
            ("ai_command_operation", 1): AI_ACTIVITY_POLICY,
            ("ai_external_operation", 1): AI_ACTIVITY_POLICY,
            ("ai_action_limit", 1): AI_ACTIVITY_POLICY,
            ("ai_model_connection", 1): AI_ACTIVITY_POLICY,
        },
    )
    app.include_router(
        build_audit_router(runtime, audit_repository, policies),
        dependencies=[Depends(require_capability("audit.read"))],
    )
    _include_guarded_router(
        app,
        build_files_router(files, runtime),
        runtime,
        "files",
        capabilities=("files.read", "files.write"),
    )
    _include_guarded_router(
        app,
        build_tasks_router(
            tasks, runtime, task_waiting, TaskMutationService(tasks.unit_of_work, now=tasks.instant)
        ),
        runtime,
        "tasks",
        capabilities=("tasks.read", "tasks.write"),
    )
    app.state.active_unit_count = lambda: portfolio.unit_of_work.read(
        lambda tx: tx.active_unit_count()
    )
    _include_guarded_router(
        app,
        build_portfolio_router(portfolio, runtime),
        runtime,
        "portfolio",
        capabilities=("portfolio.read", "portfolio.write"),
    )
    _include_guarded_router(
        app,
        capacity_router(
            runtime,
            app.state.active_unit_count,
        ),
        runtime,
        "portfolio",
        capabilities=("portfolio.read", "portfolio.write"),
    )
    _include_guarded_router(
        app,
        build_party_router(party_identities, party_contacts, runtime),
        runtime,
        "parties",
        capabilities=("portfolio.read", "portfolio.write"),
    )
    _include_guarded_router(
        app,
        build_provider_router(providers, runtime),
        runtime,
        "vendors",
        capabilities=("providers.read", "providers.write"),
    )
    _include_guarded_router(
        app,
        build_category_router(providers, runtime),
        runtime,
        "vendors",
        capabilities=("providers.read", "settings.provider_categories.write"),
    )
    _include_guarded_router(
        app,
        build_tenant_router(tenants, runtime),
        runtime,
        "tenants",
        capabilities=("portfolio.read", "portfolio.write"),
    )
    _include_guarded_router(
        app,
        build_lease_router(leases, runtime),
        runtime,
        "leases",
        capabilities=("leases.read", "leases.write"),
    )
    _include_guarded_router(
        app,
        build_inspection_router(inspections, runtime),
        runtime,
        "inspections",
        capabilities=("inspections.read", "inspections.write"),
    )
    _include_guarded_router(
        app,
        build_finance_router(finance, runtime),
        runtime,
        "finance",
        capabilities=("finance.read", "finance.write"),
    )
    _include_guarded_router(
        app,
        build_money_router(money, runtime),
        runtime,
        "finance",
        capabilities=("reports.read", "finance.write"),
    )
    _include_guarded_router(
        app,
        build_prepaid_check_router(prepaid_checks, runtime),
        runtime,
        "finance",
        capabilities=("finance.read", "finance.write"),
    )
    _include_guarded_router(
        app,
        build_late_fee_router(
            late_fees,
            runtime,
            nightly_assessment_reader=(
                operator_identity_inputs.nightly_assessment_reader
                if operator_identity_inputs is not None
                else None
            ),
        ),
        runtime,
        "finance",
        capabilities=("finance.read", "finance.write"),
    )
    _include_guarded_router(
        app,
        build_expense_router(expenses, runtime, files),
        runtime,
        "finance",
        capabilities=("finance.read", "finance.write"),
    )
    hosted_business_enabled = (
        operator_identity_inputs is not None and operator_identity_inputs.business is not None
    )
    app.include_router(
        product_feedback_router(
            feedback_form_url=validated_google_form_url(service.config.feedback_form_url),
            invite_request_url=validated_google_form_url(service.config.invite_request_url),
            require_actor=hosted_business_enabled,
        )
    )
    _include_guarded_router(
        app,
        build_deposit_router(deposits, runtime),
        runtime,
        "finance",
        capabilities=("finance.read", "finance.write"),
    )
    _include_guarded_router(
        app,
        build_communications_router(communications, runtime),
        runtime,
        "communications",
        capabilities=("communications.read", "communications.write"),
    )
    _include_guarded_router(
        app,
        build_intake_router(intake, runtime),
        runtime,
        "intake",
        capabilities=("communications.read", "ai.review"),
    )
    _include_guarded_router(
        app,
        build_maintenance_router(maintenance, work_journal, runtime),
        runtime,
        "maintenance",
        capabilities=("maintenance.read", "maintenance.write"),
    )
    _include_guarded_router(
        app,
        build_owner_rent_report_router(owner_rent_reports, runtime),
        runtime,
        "owner_accounting",
        capabilities=("owners.read", "owners.write"),
    )
    _include_guarded_router(
        app,
        build_owner_concern_router(owner_concerns, runtime),
        runtime,
        "owner_management",
        capabilities=("owners.read", "owners.write"),
    )
    _include_guarded_router(
        app,
        build_ai_governance_router(
            ai_configuration, ai_generation, ai_drafts, runtime, ai_external
        ),
        runtime,
        "ai_governance",
        capabilities=_ai_governance_capability,
    )
    if hosted is not None:
        app.state.workspace_guard = workspace_policy_guard(hosted.administration_database)
        app.state.entitlement_policy = LiveHostedPolicy.from_path(hosted.administration_database)
        hosted_store = compose_hosted_access(app, hosted, runtime)
    elif operator_identity_inputs is None:
        app.state.entitlement_policy = StandaloneUnlimitedPolicy()
        app.include_router(
            build_local_integrity_router(
                runtime=runtime,
                prepaid_checks=prepaid_checks,
                operator_service=operator,
                backups=backups,
            )
        )
        app.include_router(build_session_router())
        app.include_router(build_draft_lease_router())
        standalone_exports = LazyWorkspaceExportsRuntime(
            ExportsRuntimeConfig(
                mode="standalone",
                business_database_path=service.paths.database,
                exports_root=service.paths.root / ".csv-exports",
                runtime=runtime,
                workspace_display_name_reader=lambda: service.paths.root.name or "Workspace",
                application_directory=service.application_directory,
            )
        )
        app.state.standalone_exports_runtime = standalone_exports
        app.include_router(build_exports_router(standalone_exports.get_service, mode="standalone"))
    if operator_identity_inputs is not None:
        if hosted is not None or transport_policy is not None:
            raise HostedConfigurationError("Managed and legacy hosted identity cannot be combined.")
        serve_operator_identity = compose_operator_identity(
            app,
            runtime,
            operator_identity_inputs,
            database=service.paths.database,
            namespaces=compose_attempt_namespaces() if operator_identity_inputs.business else None,
        )
    return app


async def _automatic_backup_scheduler(backups: BackupService, runtime: WorkspaceRuntime) -> None:
    """Recheck the local backup schedule while this server owns the workspace."""
    while runtime.writer_lock_acquired:
        if not runtime.ready:
            await asyncio.sleep(1)
            continue
        worker = asyncio.create_task(asyncio.to_thread(backups.run_due_automatic_backup))
        try:
            # Shield cancellation without abandoning its synchronous worker.
            await asyncio.shield(worker)
        except asyncio.CancelledError:
            try:
                await worker
            except BackupError as error:
                logger.warning("Automatic backup stopped with an error during shutdown: %s", error)
            except Exception:
                logger.exception("Automatic backup worker crashed during shutdown.")
            raise
        except BackupError as error:
            logger.warning("Automatic backup was not run: %s", error)
        except Exception as error:
            logger.exception("Automatic backup worker crashed; recording failure before retrying.")
            backups.record_scheduler_failure(error)
        await asyncio.sleep(60)


@asynccontextmanager
async def _standalone_exports_lifespan(app: FastAPI, runtime: WorkspaceRuntime):
    _reconcile_standalone_exports(app)
    standalone_rt = getattr(app.state, "standalone_exports_runtime", None)
    if standalone_rt is None:
        yield
        return
    stop_event = asyncio.Event()
    sweeper = asyncio.create_task(_standalone_exports_sweeper(standalone_rt, runtime, stop_event))
    try:
        yield
    finally:
        stop_event.set()
        try:
            await sweeper
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Standalone CSV exports sweeper stopped unexpectedly.")


async def _standalone_exports_sweeper(
    exports_runtime: LazyWorkspaceExportsRuntime,
    runtime: WorkspaceRuntime,
    stop_event: asyncio.Event,
) -> None:
    """Periodically expire due CSV artifacts and retry cleanup (~60s ±10s jitter)."""
    while not stop_event.is_set() and runtime.writer_lock_acquired:
        delay = 60.0 + random.uniform(-10.0, 10.0)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=max(1.0, delay))
            return
        except TimeoutError:
            pass
        if not runtime.ready:
            continue
        try:
            await asyncio.to_thread(exports_runtime.run_periodic_sweep_if_existing)
        except Exception:
            logger.warning("Standalone CSV exports periodic sweep deferred.")
