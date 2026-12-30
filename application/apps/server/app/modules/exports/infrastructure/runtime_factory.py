"""Lazy composition of DATA-004 Release A readers, SQLite estimator, worker & auth."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Literal
from urllib.parse import urlencode

from app.modules.exports.application.authorization import (
    ExportAuthError,
    ExportAuthorizationService,
)
from app.modules.exports.application.delivery import (
    CleanupRetryScheduler,
    ExportDeliveryService,
)
from app.modules.exports.application.incident_controls import (
    ExportIncidentControlService,
    IncidentControlDeps,
)
from app.modules.exports.application.package_executor import (
    ExportPackageExecutor,
    PackageExecutorConfig,
)
from app.modules.exports.application.registry import ExportRegistry, ExportRegistryConfig
from app.modules.exports.application.service import (
    DatasetCountEstimate,
    WorkspaceExportsConfig,
    WorkspaceExportsDeps,
    WorkspaceExportsService,
)
from app.modules.exports.application.worker import (
    ExportWorkerConfig,
    ExportWorkerDeps,
    SupervisedExportWorker,
)
from app.modules.exports.domain.models import ExportDatasetDescriptor
from app.modules.exports.infrastructure.encrypted_spool import (
    EncryptedExportSpool,
    EncryptedSpoolConfig,
)
from app.modules.exports.infrastructure.host_capacity import (
    FileHostCapacityManager,
    HostCapacityConfig,
)
from app.modules.exports.infrastructure.hosted_auth import (
    HostedExportAuthAdapter,
    HostedExportAuthPolicy,
)
from app.modules.exports.infrastructure.snapshot_runner import (
    SQLiteSnapshotConfig,
    SQLiteSnapshotPort,
)
from app.modules.exports.infrastructure.standalone_auth import StandaloneExportAuthAdapter
from app.modules.exports.infrastructure.store import ExportsStore
from app.modules.finance.infrastructure.export_readers import build_finance_export_components
from app.modules.leases.infrastructure.export_readers import build_leases_export_readers
from app.modules.communications.infrastructure.export_readers import (
    build_communication_export_readers,
)
from app.modules.tasks.infrastructure.export_readers import build_task_export_readers
from app.modules.operator.infrastructure.review_export_reader import ReviewReader
from app.bootstrap.file_link_policies import build_file_link_policy_registry
from app.modules.files.infrastructure.export_readers import build_document_export_readers
from app.bootstrap.operator_coverage import compose_coverage_sources
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from app.modules.owner_management.infrastructure.export_readers import build_concern_export_readers
from app.modules.inspections.infrastructure.export_readers import build_inspection_export_readers
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.maintenance.infrastructure.export_readers import build_maintenance_export_readers
from app.modules.operator.infrastructure.export_readers import build_operator_export_readers
from app.modules.parties.infrastructure.export_readers import build_parties_export_readers
from app.modules.portfolio.infrastructure.export_readers import build_portfolio_export_readers
from app.modules.tenants.infrastructure.export_readers import build_tenants_export_readers
from app.modules.vendors.infrastructure.export_readers import build_vendors_export_readers
from app.platform.config import application_root

_COUNT_SQL_BY_DATASET: dict[str, str] = {
    "portfolio/properties": "SELECT COUNT(*) FROM properties",
    "portfolio/spaces": "SELECT COUNT(*) FROM spaces",
    "portfolio/property_ownerships": "SELECT COUNT(*) FROM property_ownerships",
    "portfolio/space_occupancy": "SELECT COUNT(*) FROM space_occupancy_periods WHERE record_state = 'valid'",
    "portfolio/space_availability": "SELECT COUNT(*) FROM space_availability",
    "people/parties": "SELECT COUNT(*) FROM parties",
    "people/party_contacts": "SELECT COUNT(*) FROM party_contact_methods",
    "people/owners": "SELECT COUNT(DISTINCT party_id) FROM property_ownerships WHERE owner_kind = 'client_owner' AND party_id IS NOT NULL",
    "people/tenants": "SELECT COUNT(*) FROM tenant_profiles",
    "people/providers": "SELECT COUNT(*) FROM provider_profiles",
    "people/provider_categories": "SELECT COUNT(*) FROM provider_categories",
    "people/provider_category_assignments": "SELECT COUNT(*) FROM provider_category_assignments",
    "people/provider_services": "SELECT COUNT(*) FROM provider_services",
    "people/provider_service_areas": "SELECT COUNT(*) FROM provider_service_areas",
    "people/provider_work_history": "SELECT COUNT(*) FROM provider_work_history",
    "people/provider_references": "SELECT COUNT(*) FROM provider_references",
    "people/provider_reputation_links": "SELECT COUNT(*) FROM provider_reputation_links",
    "people/workspace_members": "SELECT COUNT(*) FROM workspace_member_profiles",
    "leases/leases": "SELECT COUNT(*) FROM leases",
    "leases/lease_terms": "SELECT COUNT(*) FROM lease_term_versions",
    "leases/recurring_charges": "SELECT COUNT(*) FROM lease_term_recurring_charges",
    "leases/lease_participants": "SELECT COUNT(*) FROM lease_participants",
    "leases/lease_operating_notes": "SELECT COUNT(*) FROM lease_operating_notes n WHERE NOT EXISTS (SELECT 1 FROM lease_operating_notes newer WHERE newer.supersedes_id = n.id)",
    "leases/renewal_options": "SELECT COUNT(*) FROM lease_renewal_options",
    "leases/termination_cases": "SELECT COUNT(*) FROM lease_termination_cases",
    "leases/termination_proposals": "SELECT COUNT(*) FROM lease_termination_proposals",
    "money/financial_activity": (
        "SELECT "
        "(SELECT COUNT(*) FROM rent_expectations WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM late_fee_assessments WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM rent_receipts WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM late_fee_receipts WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM prepaid_checks WHERE status = 'scheduled') + "
        "(SELECT COUNT(*) FROM expenses WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM expense_refunds f JOIN expenses e ON e.id = f.expense_id WHERE f.voided_at IS NULL AND e.voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM security_deposit_receipts WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM security_deposit_refunds WHERE voided_at IS NULL) + "
        "(SELECT COUNT(*) FROM security_deposit_credits cr JOIN security_deposit_settlements st ON st.id = cr.settlement_id WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL) + "
        "(SELECT COUNT(*) FROM security_deposit_deductions dd JOIN security_deposit_settlements st ON st.id = dd.settlement_id WHERE st.status IN ('approved', 'completed') AND st.approved_at IS NOT NULL) + "
        "(SELECT COUNT(*) FROM security_deposit_transfers WHERE voided_at IS NULL)"
    ),
    "maintenance/issues": "SELECT COUNT(*) FROM maintenance_issues",
    "maintenance/cost_contexts": (
        "SELECT COUNT(*) FROM maintenance_cost_contexts c "
        "WHERE c.voided_at IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM maintenance_cost_contexts newer "
        "WHERE newer.replaces_cost_context_id = c.id)"
    ),
    "maintenance/quotes": (
        "SELECT COUNT(*) FROM maintenance_quotes q "
        "WHERE NOT EXISTS (SELECT 1 FROM maintenance_quotes newer "
        "WHERE newer.replaces_quote_id = q.id)"
    ),
    "maintenance/assignments": (
        "SELECT COUNT(*) FROM maintenance_assignments a "
        "WHERE NOT EXISTS (SELECT 1 FROM maintenance_assignments newer "
        "WHERE newer.replaces_assignment_id = a.id)"
    ),
    "maintenance/appointments": "SELECT COUNT(*) FROM maintenance_appointments",
    "maintenance/work_journal": (
        "SELECT COUNT(*) FROM maintenance_work_journal_entries w "
        "WHERE NOT EXISTS (SELECT 1 FROM maintenance_work_journal_entries newer "
        "WHERE newer.corrects_entry_id = w.id)"
    ),
    "maintenance/issue_expenses": "SELECT COUNT(*) FROM maintenance_issue_expense_links",
}


@dataclass(frozen=True)
class ExportsRuntimeConfig:
    mode: Literal["hosted", "standalone"]
    business_database_path: Path
    exports_root: Path
    runtime: object
    workspace_display_name_reader: Callable[[], str]
    hosted_sessions: object | None = None
    hosted_policy: HostedExportAuthPolicy | None = None
    application_directory: Path | None = None
    now_ms: Callable[[], int] = lambda: int(datetime.now(UTC).timestamp() * 1000)


@dataclass(frozen=True)
class _PreviewScope:
    disclosures: DisclosureOptions
    read_blocked_modules: frozenset[str]


def _operational_readers():
    return {
        **build_communication_export_readers(),
        **build_task_export_readers(),
        "reviews/information_reviews": ReviewReader(compose_coverage_sources()),
        **build_concern_export_readers(),
        **build_inspection_export_readers(),
        **build_document_export_readers(build_file_link_policy_registry()),
    }


class SQLiteExportCountEstimator:
    """Best-effort query-only row estimator that never opens read-blocked modules."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def estimate_counts(
        self,
        descriptors: Sequence[ExportDatasetDescriptor],
        *,
        read_blocked_modules: frozenset[str],
        disclosures: DisclosureOptions = DisclosureOptions(),
    ) -> DatasetCountEstimate:
        if not self._database_path.exists():
            return DatasetCountEstimate({}, None, False)
        uri = f"{self._database_path.resolve().as_uri()}?mode=ro"
        counts: dict[str, int | None] = {}
        engine = create_engine(
            "sqlite://", creator=lambda: sqlite3.connect(uri, uri=True, timeout=1.0)
        )
        try:
            with engine.connect() as session:
                conn = session.connection.driver_connection
                conn.execute("PRAGMA query_only = ON")
                conn.execute("BEGIN")
                operational = _operational_readers()
                scope = _PreviewScope(disclosures, read_blocked_modules)
                for desc in descriptors:
                    if any(mod in read_blocked_modules for mod in desc.required_modules):
                        counts[desc.key] = None
                        continue
                    if desc.key == "reviews/information_reviews":
                        counts[desc.key] = sum(
                            1 for _ in operational[desc.key].current(session, datetime.now(UTC))
                        )
                        continue
                    sql = _COUNT_SQL_BY_DATASET.get(desc.key)
                    if desc.key == "tasks/tasks":
                        sql = "SELECT COUNT(*) FROM tasks WHERE deleted_at_utc IS NULL"
                    elif desc.key in operational:
                        sql = f"SELECT COUNT(*) FROM ({operational[desc.key].query(scope)})"
                    if sql is None:
                        counts[desc.key] = None
                        continue
                    counts[desc.key] = int(conn.execute(sql).fetchone()[0])
        except sqlite3.Error, SQLAlchemyError:
            return DatasetCountEstimate({}, None, False)
        finally:
            engine.dispose()
        now_utc = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return DatasetCountEstimate(counts, now_utc, True)


def build_release_a_registry() -> tuple[ExportRegistry, Callable]:
    """Build the Release A ExportRegistry wired with all 27 Core module readers + Money validator."""
    fin_readers, fin_validators, money_summary_builder = build_finance_export_components()
    readers = {
        **build_portfolio_export_readers(),
        **build_parties_export_readers(),
        **build_tenants_export_readers(),
        **build_vendors_export_readers(),
        **build_operator_export_readers(),
        **build_leases_export_readers(),
        **fin_readers,
    }
    registry = ExportRegistry(
        ExportRegistryConfig(
            readers=readers,
            validators=fin_validators,
            require_readers=True,
        )
    )
    return registry, money_summary_builder


def build_runtime_registry() -> tuple[ExportRegistry, Callable]:
    """Build the live Settings runtime ExportRegistry (Core + enabled Milestone B categories)."""
    fin_readers, fin_validators, money_summary_builder = build_finance_export_components()
    readers = {
        **build_portfolio_export_readers(),
        **build_parties_export_readers(),
        **build_tenants_export_readers(),
        **build_vendors_export_readers(),
        **build_operator_export_readers(),
        **build_leases_export_readers(),
        **fin_readers,
        **build_maintenance_export_readers(),
        **_operational_readers(),
    }
    registry = ExportRegistry(
        ExportRegistryConfig(
            active_categories=frozenset(
                {
                    "maintenance",
                    "inspections",
                    "tasks",
                    "communications",
                    "owners",
                    "reviews",
                    "documents",
                }
            ),
            readers=readers,
            validators=fin_validators,
            require_readers=True,
        )
    )
    return registry, money_summary_builder


def _load_or_create_spool_key(key_path: Path) -> bytes:
    if key_path.exists():
        raw = key_path.read_bytes()
        if len(raw) == 32:
            return raw
    key = secrets.token_bytes(32)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    return key


def _read_workspace_id(business_db: Path) -> str:
    uri = f"{business_db.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2.0)) as conn:
        row = conn.execute(
            "SELECT workspace_id FROM workspace_metadata WHERE singleton = 1"
        ).fetchone()
    if row is None or not row[0]:
        raise RuntimeError("Workspace metadata is unavailable for CSV export.")
    return str(row[0])


def _read_blocked_from_runtime(runtime: object) -> frozenset[str]:
    degraded = getattr(runtime, "degraded_modules", {}) or {}
    return frozenset(
        mod for mod, report in degraded.items() if getattr(report, "access_mode", None) == "blocked"
    )


def _hosted_reauth_url(challenge_id: str) -> str:
    params = urlencode({"recent_challenge": challenge_id, "return_to": "/settings/data/export"})
    return f"/auth/start?{params}"


def _build_hosted_worker_authority_checker(cfg: ExportsRuntimeConfig):
    if cfg.mode != "hosted" or cfg.hosted_sessions is None:
        return None
    engine = getattr(cfg.hosted_sessions, "engine", None)
    if engine is None:
        return None

    def _check(operation) -> None:
        from sqlalchemy import text

        with engine.connect() as conn:
            meta = (
                conn.execute(
                    text(
                        "SELECT effective_access, restore_generation, maintenance_operation_id "
                        "FROM main.access_meta WHERE id=1"
                    )
                )
                .mappings()
                .one_or_none()
            )
            if (
                meta is None
                or meta["effective_access"] != "enabled"
                or meta["maintenance_operation_id"] is not None
                or int(meta["restore_generation"]) != operation.workspace_generation
            ):
                raise ExportAuthError(
                    "workspace_authority_fenced",
                    403,
                    "Workspace access or generation changed during export.",
                )
            member = (
                conn.execute(
                    text(
                        "SELECT role, status, revision FROM main.workspace_members "
                        "WHERE member_id=:mid"
                    ),
                    {"mid": operation.initiating_member_id},
                )
                .mappings()
                .one_or_none()
            )
            if (
                member is None
                or member["status"] != "active"
                or member["role"] != "primary"
                or int(member["revision"]) != operation.authority_revision
            ):
                raise ExportAuthError(
                    "primary_authority_lost",
                    403,
                    "Initiating member no longer holds workspace Primary authority.",
                )

    return _check


def _build_auth_port(cfg: ExportsRuntimeConfig, workspace_id: str):
    if cfg.mode == "hosted":
        if cfg.hosted_sessions is None:
            raise RuntimeError("Hosted export runtime requires hosted destination sessions.")
        policy = cfg.hosted_policy or HostedExportAuthPolicy(
            tier1_healthy_reader=lambda: bool(getattr(cfg.runtime, "ready", False))
        )
        return HostedExportAuthAdapter(cfg.hosted_sessions, policy=policy)
    return StandaloneExportAuthAdapter(
        workspace_id=workspace_id,
        workspace_generation=1,
        hosted_destination_active=False,
    )


def _current_workspace_generation(cfg: ExportsRuntimeConfig) -> int:
    """Return authoritative workspace generation (access_meta.restore_generation in hosted mode)."""
    if cfg.mode == "hosted" and cfg.hosted_sessions is not None:
        engine = getattr(cfg.hosted_sessions, "engine", None)
        if engine is not None:
            from sqlalchemy import text

            with engine.connect() as conn:
                val = conn.execute(
                    text("SELECT restore_generation FROM main.access_meta WHERE id=1")
                ).scalar_one_or_none()
                if val is not None:
                    return int(val)
    return 1


def _reconcile_startup_state(
    store: ExportsStore,
    spool: EncryptedExportSpool,
    capacity: FileHostCapacityManager,
    *,
    cfg: ExportsRuntimeConfig,
    workspace_id: str,
) -> None:
    now_ms = cfg.now_ms()
    report = store.reconcile_on_startup(
        workspace_id,
        current_generation=_current_workspace_generation(cfg),
        existing_handles=spool.list_artifact_handles(),
        now_ms=now_ms,
    )
    for orphan_handle in report.orphan_artifact_handles:
        spool.cleanup_artifact(orphan_handle)
    for op_id in (
        *report.interrupted_operation_ids,
        *report.invalidated_operation_ids,
        *report.expired_operation_ids,
        *report.unavailable_operation_ids,
    ):
        op = store.get_operation(workspace_id, op_id, now_ms=now_ms)
        if op is not None and op.artifact_handle is not None:
            if spool.cleanup_artifact(op.artifact_handle):
                store.mark_artifact_cleaned(workspace_id, op_id, now_ms=now_ms)
        capacity.release_reservation(op_id)
    for reserved_op_id in capacity.list_reservation_operation_ids():
        op = store.get_operation(workspace_id, reserved_op_id, now_ms=now_ms)
        if op is None or (
            op.lifecycle_state.value not in {"queued", "generating", "validating", "canceling"}
            and op.artifact_state.value != "available"
        ):
            capacity.release_reservation(reserved_op_id)


class LazyWorkspaceExportsRuntime:
    """Lazily initializes exports.sqlite, encrypted spool & worker outside OpenAPI generation."""

    def __init__(self, config: ExportsRuntimeConfig) -> None:
        self._cfg = config
        self._lock = threading.Lock()
        self._service: WorkspaceExportsService | None = None
        self._store: ExportsStore | None = None
        self._capacity: FileHostCapacityManager | None = None
        self._auth_port: HostedExportAuthAdapter | StandaloneExportAuthAdapter | None = None
        self._workspace_id: str | None = None

    def has_existing_store(self) -> bool:
        return (self._cfg.exports_root / "exports.sqlite").is_file() and (
            self._cfg.business_database_path.is_file()
        )

    def reconcile_if_existing(self) -> None:
        """Run startup reconciliation eagerly on lifespan boot when exports.sqlite already exists."""
        if self.has_existing_store():
            self.get_service()

    def run_periodic_sweep_if_existing(self) -> tuple[int, int]:
        """Expire due artifacts, run cleanup retries & retention if exports.sqlite exists."""
        if not self.has_existing_store():
            return 0, 0
        svc = self.get_service()
        assert self._store is not None and self._workspace_id is not None
        now_ms = self._cfg.now_ms()
        self._store.sweep_expired_artifacts(self._workspace_id, now_ms=now_ms)
        for op_id, handle in self._store.list_uncleaned_terminal_artifacts(
            self._workspace_id, now_ms=now_ms
        ):
            svc.cleanup.schedule(
                self._workspace_id,
                op_id,
                artifact_handle=handle,
                now_ms=now_ms,
            )
        cleaned, deferred = svc.cleanup.run_due(
            now_ms=now_ms,
            active_readers_fn=svc.delivery.active_downloads_for_operation,
        )
        self._store.run_retention_maintenance(self._workspace_id, now_ms=now_ms)
        return len(cleaned), len(deferred)

    def revoke_session(self, session_id: str, *, revoke_access_tokens: bool = True) -> None:
        """Revoke export grants/receipts and active streams for one signed-out session."""
        now_ms = self._cfg.now_ms()
        if self._service is not None:
            self._service.delivery.signal_session_revoked(session_id)
        if not revoke_access_tokens:
            return
        if isinstance(self._auth_port, HostedExportAuthAdapter):
            self._auth_port.revoke_session_grants(session_id, now_ms=now_ms)
        elif self._cfg.mode == "hosted" and self._cfg.hosted_sessions is not None:
            HostedExportAuthAdapter(self._cfg.hosted_sessions).revoke_session_grants(
                session_id, now_ms=now_ms
            )

    def fence_member(
        self,
        member_id: str,
        *,
        reason_code: str,
        revoke_access_tokens: bool = True,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Revoke member export tokens, interrupt jobs, abort streams & schedule cleanup."""
        now_ms = self._cfg.now_ms()
        if (
            revoke_access_tokens
            and self._cfg.mode == "hosted"
            and self._cfg.hosted_sessions is not None
        ):
            adapter = (
                self._auth_port
                if isinstance(self._auth_port, HostedExportAuthAdapter)
                else HostedExportAuthAdapter(self._cfg.hosted_sessions)
            )
            adapter.revoke_member_all(member_id, now_ms=now_ms)
        if not self.has_existing_store():
            return (), ()
        svc = self.get_service()
        assert self._store is not None and self._workspace_id is not None
        interrupted, invalidated = self._store.fence_member_authority(
            self._workspace_id, member_id, reason_code=reason_code, now_ms=now_ms
        )
        self._abort_and_schedule_cleanup(svc, (*interrupted, *invalidated), now_ms=now_ms)
        return interrupted, invalidated

    def fence_workspace_operations(
        self,
        *,
        reason_code: str,
        revoke_access_tokens: bool = True,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Fence active jobs & available artifacts at current generation without bumping generation."""
        now_ms = self._cfg.now_ms()
        if (
            revoke_access_tokens
            and self._cfg.mode == "hosted"
            and self._cfg.hosted_sessions is not None
        ):
            adapter = (
                self._auth_port
                if isinstance(self._auth_port, HostedExportAuthAdapter)
                else HostedExportAuthAdapter(self._cfg.hosted_sessions)
            )
            adapter.revoke_workspace_all(now_ms=now_ms)
        if not self.has_existing_store():
            return (), ()
        svc = self.get_service()
        assert self._store is not None and self._workspace_id is not None
        interrupted, invalidated = self._store.fence_workspace_operations(
            self._workspace_id, reason_code=reason_code, now_ms=now_ms
        )
        self._abort_and_schedule_cleanup(svc, (*interrupted, *invalidated), now_ms=now_ms)
        return interrupted, invalidated

    def sync_workspace_generation(
        self,
        *,
        reason_code: str,
        revoke_access_tokens: bool = True,
    ) -> tuple[int, tuple[str, ...], tuple[str, ...]]:
        """Sync exports.sqlite workspace_generation to authoritative restore_generation & fence."""
        now_ms = self._cfg.now_ms()
        if (
            revoke_access_tokens
            and self._cfg.mode == "hosted"
            and self._cfg.hosted_sessions is not None
        ):
            adapter = (
                self._auth_port
                if isinstance(self._auth_port, HostedExportAuthAdapter)
                else HostedExportAuthAdapter(self._cfg.hosted_sessions)
            )
            adapter.revoke_workspace_all(now_ms=now_ms)
        target_gen = _current_workspace_generation(self._cfg)
        if not self.has_existing_store():
            return target_gen, (), ()
        svc = self.get_service()
        assert self._store is not None and self._workspace_id is not None
        synced_gen, interrupted, invalidated = self._store.sync_workspace_generation(
            self._workspace_id,
            target_generation=target_gen,
            reason_code=reason_code,
            now_ms=now_ms,
        )
        self._abort_and_schedule_cleanup(svc, (*interrupted, *invalidated), now_ms=now_ms)
        return synced_gen, interrupted, invalidated

    def _abort_and_schedule_cleanup(
        self,
        svc: WorkspaceExportsService,
        operation_ids: Sequence[str],
        *,
        now_ms: int,
    ) -> None:
        assert self._store is not None and self._workspace_id is not None
        for op_id in operation_ids:
            svc.delivery.signal_operation_revoked(op_id)
            op = self._store.get_operation(self._workspace_id, op_id, now_ms=now_ms)
            if op is not None and op.artifact_handle is not None:
                svc.cleanup.schedule(
                    self._workspace_id,
                    op_id,
                    artifact_handle=op.artifact_handle,
                    now_ms=now_ms,
                )
        svc.cleanup.run_due(
            now_ms=now_ms,
            active_readers_fn=svc.delivery.active_downloads_for_operation,
        )

    def get_service(self) -> WorkspaceExportsService:
        with self._lock:
            if self._service is not None:
                return self._service
            cfg = self._cfg
            cfg.exports_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(cfg.exports_root, 0o700)
            spool_dir = cfg.exports_root / "spool"
            spool_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(spool_dir, 0o700)

            now_ms = cfg.now_ms()
            workspace_id = _read_workspace_id(cfg.business_database_path)
            store = ExportsStore(
                cfg.exports_root / "exports.sqlite",
                application_directory=(cfg.application_directory or application_root()).resolve(),
            )
            store.ensure_binding(workspace_id, now_ms=now_ms)
            master_key = _load_or_create_spool_key(cfg.exports_root / "spool.key")
            spool = EncryptedExportSpool(
                EncryptedSpoolConfig(
                    spool_dir=spool_dir,
                    workspace_id=workspace_id,
                    master_key=master_key,
                )
            )
            capacity = FileHostCapacityManager(HostCapacityConfig(spool_dir=spool_dir))
            _reconcile_startup_state(
                store,
                spool,
                capacity,
                cfg=cfg,
                workspace_id=workspace_id,
            )
            registry, money_summary_builder = build_runtime_registry()

            def _read_blocked() -> frozenset[str]:
                return _read_blocked_from_runtime(cfg.runtime)

            def _read_only() -> bool:
                return not bool(getattr(cfg.runtime, "can_write", True))

            executor = ExportPackageExecutor(
                registry,
                spool,
                PackageExecutorConfig(
                    workspace_display_name=cfg.workspace_display_name_reader(),
                    source_read_only_warning=_read_only(),
                    workspace_display_name_reader=cfg.workspace_display_name_reader,
                    source_read_only_warning_reader=_read_only,
                    read_blocked_modules_reader=_read_blocked,
                ),
                money_summary_builder=money_summary_builder,
            )
            snapshot_port = SQLiteSnapshotPort(
                SQLiteSnapshotConfig(database_path=cfg.business_database_path)
            )
            worker = SupervisedExportWorker(
                ExportWorkerConfig(workspace_id=workspace_id, wall_clock_ms=cfg.now_ms),
                ExportWorkerDeps(
                    store=store,
                    snapshot_port=snapshot_port,
                    capacity=capacity,
                    executor=executor,
                    generation_reader=lambda: _current_workspace_generation(cfg),
                    authority_checker=_build_hosted_worker_authority_checker(cfg),
                ),
            )
            delivery = ExportDeliveryService(store=store, spool=spool)
            cleanup = CleanupRetryScheduler(store=store, spool=spool, capacity=capacity)
            incidents = ExportIncidentControlService(
                IncidentControlDeps(
                    workspace_id=workspace_id,
                    store=store,
                    delivery=delivery,
                    cleanup=cleanup,
                    capacity=capacity,
                    spool_budget_bytes=HostCapacityConfig(spool_dir=spool_dir).spool_budget_bytes,
                    now_ms=cfg.now_ms,
                )
            )
            auth_port = _build_auth_port(cfg, workspace_id)
            auth_service = ExportAuthorizationService(auth_port, store)
            svc = WorkspaceExportsService(
                WorkspaceExportsConfig(
                    mode=cfg.mode,
                    read_blocked_modules_reader=_read_blocked,
                    source_read_only_reader=_read_only,
                    now_ms=cfg.now_ms,
                    reauth_path_builder=_hosted_reauth_url if cfg.mode == "hosted" else None,
                ),
                WorkspaceExportsDeps(
                    registry=registry,
                    store=store,
                    auth=auth_service,
                    worker=worker,
                    delivery=delivery,
                    spool=spool,
                    cleanup=cleanup,
                    estimator=SQLiteExportCountEstimator(cfg.business_database_path),
                    incidents=incidents,
                ),
            )
            self._store = store
            self._capacity = capacity
            self._auth_port = auth_port
            self._workspace_id = workspace_id
            self._service = svc
            return svc

    def shutdown(self) -> None:
        with self._lock:
            if self._service is not None:
                self._service.shutdown()
                self._service = None
            if self._store is not None:
                self._store.close()
                self._store = None
            self._capacity = None
            self._auth_port = None
            self._workspace_id = None
