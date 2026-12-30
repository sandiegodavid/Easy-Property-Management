"""Application facade coordinating DATA-004 catalog, preview, admission, status & delivery."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
import threading
import time
from typing import Literal, Protocol

from app.modules.exports.application.authorization import (
    ExportAuthError,
    ExportAuthorizationService,
    ExportChallengeResult,
    ExportRequestCredentials,
    VerifyAndAdmitRequest,
)
from app.modules.exports.application.delivery import (
    CleanupRetryScheduler,
    ExportDeliveryService,
    PreparedDownloadStream,
    StreamOpenContext,
)
from app.modules.exports.application.incident_controls import (
    ExportIncidentControlService,
)
from app.modules.exports.application.registry import ExportRegistry
from app.modules.exports.application.spool_ports import EncryptedSpoolPort
from app.modules.exports.application.store_ports import ExportsStorePort
from app.modules.exports.application.worker import SupervisedExportWorker
from app.modules.exports.domain.contract_v1 import (
    MONEY_DISCLAIMER,
    PERSONAL_DATA_WARNING,
    REQUIRED_DISCLAIMER,
)
from app.modules.exports.domain.lifecycle import (
    ArtifactState,
    ExportOperationRecord,
    RECENT_OPERATIONS_LIMIT,
)
from app.modules.exports.domain.models import (
    FORMAT_VERSION,
    CoverageScope,
    DisclosureFlag,
    DisclosureOptions,
    ExportDatasetDescriptor,
    ExportPlanError,
    NormalizedExportPlan,
)
from app.modules.exports.domain.package_docs import MONEY_DATASET_KEY


@dataclass(frozen=True)
class DatasetCountEstimate:
    counts_by_dataset: dict[str, int | None]
    estimated_at_utc: str | None
    estimates_available: bool


class CountEstimatorPort(Protocol):
    """Best-effort read-only count estimator that never opens read-blocked modules."""

    def estimate_counts(
        self,
        descriptors: Sequence[ExportDatasetDescriptor],
        *,
        read_blocked_modules: frozenset[str],
        disclosures: DisclosureOptions = DisclosureOptions(),
    ) -> DatasetCountEstimate: ...


@dataclass(frozen=True)
class WorkspaceExportsConfig:
    mode: Literal["hosted", "standalone"]
    read_blocked_modules_reader: Callable[[], frozenset[str]] = frozenset
    source_read_only_reader: Callable[[], bool] = lambda: False
    now_ms: Callable[[], int] = lambda: int(time.time() * 1000)
    default_reserved_bytes: int = 8 * 1024 * 1024
    reauth_path_builder: Callable[[str], str] | None = None


@dataclass(frozen=True)
class WorkspaceExportsDeps:
    registry: ExportRegistry
    store: ExportsStorePort
    auth: ExportAuthorizationService
    worker: SupervisedExportWorker
    delivery: ExportDeliveryService
    spool: EncryptedSpoolPort
    cleanup: CleanupRetryScheduler
    estimator: CountEstimatorPort
    incidents: ExportIncidentControlService | None = None


@dataclass(frozen=True)
class PreviewExportInput:
    selected_datasets: Sequence[str]
    disclosures: DisclosureOptions
    format_version: str | None = None


@dataclass(frozen=True)
class GenerateChallengeInput:
    raw_request_key: str
    selected_datasets: Sequence[str]
    disclosures: DisclosureOptions
    sensitive_acknowledged: bool
    format_version: str | None = None


@dataclass(frozen=True)
class AdmitExportInput:
    raw_request_key: str
    selected_datasets: Sequence[str]
    disclosures: DisclosureOptions
    sensitive_acknowledged: bool
    expected_selection_digest: str | None = None
    format_version: str | None = None


@dataclass(frozen=True)
class CatalogPayload:
    format_version: str
    coverage_scope: CoverageScope
    access_mode: Literal["hosted", "standalone"]
    outstanding_milestone_b_categories: tuple[str, ...]
    read_blocked_modules: tuple[str, ...]
    source_read_only_warning: bool
    reusable_selection: tuple[str, ...] | None
    categories: tuple[dict[str, object], ...]
    datasets: tuple[dict[str, object], ...]
    limits: dict[str, int]


@dataclass(frozen=True)
class PreviewPayload:
    plan: NormalizedExportPlan
    estimates: DatasetCountEstimate
    show_private_notes: bool
    show_provider_references: bool
    show_communication_content: bool
    show_unsent_drafts: bool
    requires_sensitive_acknowledgement: bool
    disclaimers: tuple[str, ...]
    warnings: tuple[str, ...]
    source_read_only_warning: bool


@dataclass(frozen=True)
class OperationDetailPayload:
    operation: ExportOperationRecord
    summary: dict[str, object] | None


def _catalog_dataset_dict(
    desc: ExportDatasetDescriptor,
    *,
    category_available: bool,
    read_blocked: frozenset[str],
) -> dict[str, object]:
    blocked_mods = sorted(mod for mod in desc.required_modules if mod in read_blocked)
    available = category_available and not blocked_mods
    if not category_available:
        reason = "milestone_b_planned"
    elif blocked_mods:
        reason = "source_module_read_blocked"
    else:
        reason = None
    return {
        "key": desc.key,
        "category": desc.category,
        "label": desc.label,
        "description": desc.description,
        "milestone": desc.milestone.value,
        "selectable": desc.selectable and category_available,
        "dependencies": list(desc.dependencies),
        "requiredDisclosure": (
            desc.required_disclosure.value if desc.required_disclosure is not None else None
        ),
        "hasPrivateFields": desc.has_private_fields,
        "isFinancial": desc.is_financial,
        "available": available,
        "unavailableReason": reason,
    }


def _filter_reusable_selection(
    registry: ExportRegistry,
    reusable_keys: tuple[str, ...] | None,
) -> tuple[str, ...] | None:
    if not reusable_keys:
        return None
    active_selectable = {
        desc.key for desc in registry.descriptors(active_only=True) if desc.selectable
    }
    filtered = tuple(
        key
        for key in reusable_keys
        if key in active_selectable and registry.get(key).descriptor.required_disclosure is None
    )
    return filtered or None


def _preview_disclaimers(plan: NormalizedExportPlan) -> tuple[str, ...]:
    lines = [REQUIRED_DISCLAIMER, PERSONAL_DATA_WARNING]
    if MONEY_DATASET_KEY in plan.selected_datasets:
        lines.append(MONEY_DISCLAIMER)
    return tuple(lines)


def _preview_warnings(
    plan: NormalizedExportPlan,
    *,
    estimates_available: bool,
    source_read_only: bool,
) -> tuple[str, ...]:
    warnings: list[str] = []
    if source_read_only:
        warnings.append(
            "Workspace is currently in validated read-only mode; the export will capture the "
            "validated read-only snapshot."
        )
    if not estimates_available:
        warnings.append(
            "Row count estimates are temporarily unavailable; you can still review and prepare this export."
        )
    if plan.blocked_datasets:
        warnings.append(
            f"{len(plan.blocked_datasets)} dataset(s) are temporarily unavailable due to "
            "read-blocked source modules and will be skipped."
        )
    return tuple(warnings)


def _validate_format_version(format_version: str | None) -> str:
    if format_version is None or format_version == FORMAT_VERSION:
        return FORMAT_VERSION
    raise ExportAuthError(
        "stale_format_version",
        409,
        f"Export format version '{format_version}' is out of date; refresh and review again.",
    )


class WorkspaceExportsService:
    """Cohesive DATA-004 application service mounted by hosted and standalone HTTP routers."""

    def __init__(
        self,
        config: WorkspaceExportsConfig,
        deps: WorkspaceExportsDeps,
    ) -> None:
        self._config = config
        self._registry = deps.registry
        self._store = deps.store
        self._auth = deps.auth
        self._worker = deps.worker
        self._delivery = deps.delivery
        self._spool = deps.spool
        self._cleanup = deps.cleanup
        self._estimator = deps.estimator
        self._incidents = deps.incidents
        self._started = False
        self._start_lock = threading.Lock()

    @property
    def mode(self) -> Literal["hosted", "standalone"]:
        return self._config.mode

    @property
    def registry(self) -> ExportRegistry:
        return self._registry

    @property
    def incidents(self) -> ExportIncidentControlService:
        if self._incidents is None:
            raise RuntimeError("Export incident control service is not configured.")
        return self._incidents

    @property
    def delivery(self) -> ExportDeliveryService:
        return self._delivery

    @property
    def cleanup(self) -> CleanupRetryScheduler:
        return self._cleanup

    def ensure_started(self) -> None:
        with self._start_lock:
            if self._started:
                return
            self._worker.start()
            self._started = True

    def shutdown(self) -> None:
        with self._start_lock:
            if not self._started:
                return
            self._worker.shutdown()
            self._started = False

    def _read_blocked(self) -> frozenset[str]:
        return frozenset(self._config.read_blocked_modules_reader())

    def _plan(
        self,
        selected_datasets: Sequence[str],
        disclosures: DisclosureOptions,
        format_version: str | None,
    ) -> NormalizedExportPlan:
        _validate_format_version(format_version)
        return self._registry.plan_selection(
            selected_datasets,
            disclosures=disclosures,
            read_blocked_modules=self._read_blocked(),
        )

    def get_catalog(self, credentials: ExportRequestCredentials) -> CatalogPayload:
        now_ms = self._config.now_ms()
        principal = self._auth.authenticate_primary(credentials, require_csrf=False, now_ms=now_ms)
        catalog = self._registry.catalog()
        read_blocked = self._read_blocked()
        reusable_keys = self._store.get_latest_reusable_selection(
            principal.workspace_id, principal.member_id, now_ms=now_ms
        )
        categories = tuple(
            {
                "key": cat.key,
                "label": cat.label,
                "description": cat.description,
                "milestone": cat.milestone.value,
                "available": cat.available,
            }
            for cat in catalog.categories
        )
        datasets = tuple(
            _catalog_dataset_dict(desc, category_available=cat.available, read_blocked=read_blocked)
            for cat in catalog.categories
            for desc in cat.datasets
        )
        return CatalogPayload(
            format_version=catalog.format_version,
            coverage_scope=catalog.coverage_scope,
            access_mode=self._config.mode,
            outstanding_milestone_b_categories=catalog.outstanding_milestone_b_categories,
            read_blocked_modules=tuple(sorted(read_blocked)),
            source_read_only_warning=bool(self._config.source_read_only_reader()),
            reusable_selection=_filter_reusable_selection(self._registry, reusable_keys),
            categories=categories,
            datasets=datasets,
            limits={
                "maxActiveGenerations": 1,
                "maxAvailableArchives": 2,
                "maxConcurrentDownloads": 2,
                "maxRollingHourGenerations": 5,
                "maxRollingDayGenerations": 20,
                "artifactLifetimeMinutes": 15,
                "maxCsvRows": 1_000_000,
                "maxUncompressedMiB": 512,
                "maxZipMiB": 128,
            },
        )

    def preview(
        self,
        request: PreviewExportInput,
        credentials: ExportRequestCredentials,
    ) -> PreviewPayload:
        now_ms = self._config.now_ms()
        self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        read_blocked = self._read_blocked()
        plan = self._plan(request.selected_datasets, request.disclosures, request.format_version)
        included_descs = [self._registry.get(key).descriptor for key in plan.runnable_datasets]
        estimates = self._estimator.estimate_counts(
            included_descs, read_blocked_modules=read_blocked, disclosures=request.disclosures
        )
        applicable = set(plan.applicable_disclosures)
        ro_warn = bool(self._config.source_read_only_reader())
        return PreviewPayload(
            plan=plan,
            estimates=estimates,
            show_private_notes=DisclosureFlag.PRIVATE_NOTES in applicable,
            show_provider_references=DisclosureFlag.PROVIDER_REFERENCES in applicable,
            show_communication_content=DisclosureFlag.COMMUNICATION_CONTENT in applicable,
            show_unsent_drafts=DisclosureFlag.UNSENT_COMMUNICATION_DRAFTS in applicable,
            requires_sensitive_acknowledgement=request.disclosures.any_enabled(),
            disclaimers=_preview_disclaimers(plan),
            warnings=_preview_warnings(
                plan,
                estimates_available=estimates.estimates_available,
                source_read_only=ro_warn,
            ),
            source_read_only_warning=ro_warn,
        )

    def begin_generate_challenge(
        self,
        request: GenerateChallengeInput,
        credentials: ExportRequestCredentials,
    ) -> tuple[ExportChallengeResult, str | None, str]:
        now_ms = self._config.now_ms()
        self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        plan = self._plan(request.selected_datasets, request.disclosures, request.format_version)
        if request.disclosures.any_enabled() and not request.sensitive_acknowledged:
            raise ExportPlanError(
                "sensitive_acknowledgement_required",
                "Explicit acknowledgement is required when sensitive export options are enabled.",
            )
        challenge = self._auth.begin_generation_challenge(
            VerifyAndAdmitRequest(
                raw_request_key=request.raw_request_key,
                plan=plan,
                sensitive_acknowledged=request.sensitive_acknowledged,
                reserved_bytes=self._config.default_reserved_bytes,
                credentials=credentials,
            ),
            now_ms=now_ms,
        )
        reauth_url = (
            self._config.reauth_path_builder(challenge.challenge_id)
            if self._config.reauth_path_builder is not None
            else None
        )
        return challenge, reauth_url, plan.selection_digest

    def admit_export(
        self,
        request: AdmitExportInput,
        credentials: ExportRequestCredentials,
    ) -> ExportOperationRecord:
        now_ms = self._config.now_ms()
        self._auth.authenticate_primary(credentials, require_csrf=True, now_ms=now_ms)
        plan = self._plan(request.selected_datasets, request.disclosures, request.format_version)
        if (
            request.expected_selection_digest is not None
            and request.expected_selection_digest != plan.selection_digest
        ):
            raise ExportAuthError(
                "preview_changed",
                409,
                "Your export selection changed since preview; review again before preparing.",
            )
        if request.disclosures.any_enabled() and not request.sensitive_acknowledged:
            raise ExportPlanError(
                "sensitive_acknowledgement_required",
                "Explicit acknowledgement is required when sensitive export options are enabled.",
            )
        admitted = self._auth.admit_verified_export(
            VerifyAndAdmitRequest(
                raw_request_key=request.raw_request_key,
                plan=plan,
                sensitive_acknowledged=request.sensitive_acknowledged,
                reserved_bytes=self._config.default_reserved_bytes,
                credentials=credentials,
            ),
            now_ms=now_ms,
        )
        self.ensure_started()
        if not admitted.replayed:
            self._worker.enqueue(admitted.operation.operation_id)
        return admitted.operation

    def get_by_request_key(
        self,
        raw_request_key: str,
        credentials: ExportRequestCredentials,
    ) -> OperationDetailPayload:
        now_ms = self._config.now_ms()
        op = self._auth.get_by_request_key(raw_request_key, credentials, now_ms=now_ms)
        return self._attach_protected_summary(op, now_ms=now_ms)

    def list_recent(
        self,
        credentials: ExportRequestCredentials,
        *,
        limit: int = RECENT_OPERATIONS_LIMIT,
    ) -> tuple[ExportOperationRecord, ...]:
        now_ms = self._config.now_ms()
        return self._auth.list_recent(credentials, now_ms=now_ms, limit=limit)

    def get_operation(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
    ) -> OperationDetailPayload:
        now_ms = self._config.now_ms()
        op = self._auth.get_operation(operation_id, credentials, now_ms=now_ms)
        return self._attach_protected_summary(op, now_ms=now_ms)

    def _attach_protected_summary(
        self,
        op: ExportOperationRecord,
        *,
        now_ms: int,
    ) -> OperationDetailPayload:
        if op.artifact_state != ArtifactState.AVAILABLE:
            return OperationDetailPayload(operation=op, summary=None)
        transient = self._store.get_transient_result(
            op.workspace_id, op.operation_id, now_ms=now_ms
        )
        if transient is None:
            return OperationDetailPayload(operation=op, summary=None)
        artifact_handle, _sha256, ciphertext, nonce = transient
        if ciphertext is None or nonce is None:
            return OperationDetailPayload(operation=op, summary=None)
        try:
            parsed = self._spool.decrypt_summary(
                op.operation_id, artifact_handle, ciphertext, nonce
            )
        except Exception:
            return OperationDetailPayload(operation=op, summary=None)
        return OperationDetailPayload(
            operation=op, summary=dict(parsed) if isinstance(parsed, dict) else None
        )

    def cancel_operation(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
    ) -> ExportOperationRecord:
        now_ms = self._config.now_ms()
        return self._auth.cancel_operation(operation_id, credentials, now_ms=now_ms)

    def begin_download_challenge(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
    ) -> tuple[ExportChallengeResult, str | None]:
        now_ms = self._config.now_ms()
        challenge = self._auth.begin_download_challenge(operation_id, credentials, now_ms=now_ms)
        reauth_url = (
            self._config.reauth_path_builder(challenge.challenge_id)
            if self._config.reauth_path_builder is not None
            else None
        )
        return challenge, reauth_url

    def prepare_download(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
    ) -> PreparedDownloadStream:
        now_ms = self._config.now_ms()
        auth_res = self._auth.authorize_download(operation_id, credentials, now_ms=now_ms)
        principal = self._auth.authenticate_primary(
            credentials, require_csrf=True, now_ms=now_ms, operation_id=operation_id
        )

        def _check_still_authorized() -> None:
            current = self._auth.authenticate_primary(
                credentials,
                require_csrf=False,
                now_ms=self._config.now_ms(),
                operation_id=operation_id,
            )
            if (
                current.member_id != principal.member_id
                or current.workspace_generation != principal.workspace_generation
                or current.authority_revision != principal.authority_revision
            ):
                raise ExportAuthError(
                    "authorization_revoked",
                    403,
                    "Export authorization changed during download.",
                )

        return self._delivery.open_download_stream(
            StreamOpenContext(
                workspace_id=auth_res.operation.workspace_id,
                operation=auth_res.operation,
                principal=principal,
                check_still_authorized=_check_still_authorized,
                now_ms_fn=self._config.now_ms,
            )
        )

    def delete_artifact(
        self,
        operation_id: str,
        credentials: ExportRequestCredentials,
    ) -> ExportOperationRecord:
        now_ms = self._config.now_ms()
        updated = self._auth.delete_artifact(operation_id, credentials, now_ms=now_ms)
        self._delivery.signal_operation_revoked(updated.operation_id)
        if updated.artifact_handle is not None:
            self._cleanup.schedule(
                updated.workspace_id,
                updated.operation_id,
                artifact_handle=updated.artifact_handle,
                now_ms=now_ms,
            )
            self._cleanup.run_due(
                now_ms=now_ms,
                active_readers_fn=self._delivery.active_downloads_for_operation,
            )
        return self._auth.get_operation(operation_id, credentials, now_ms=now_ms)
