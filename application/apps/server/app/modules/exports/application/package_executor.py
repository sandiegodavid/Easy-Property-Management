"""Two-phase ExportJobExecutorPort bridging readers, serializer, encrypted spool & README."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
import io

from app.modules.exports.application.authorization import ExportAuthError
from app.modules.exports.application.ports import (
    DatasetReadScope,
    SnapshotContext,
)
from app.modules.exports.application.registry import ExportRegistry
from app.modules.exports.application.spool_ports import (
    MAX_ZIP_PACKAGE_BYTES,
    EncryptedSpoolPort,
    ZipEntryExpectation,
)
from app.modules.exports.application.store_ports import DatasetOutcomeUpdate
from app.modules.exports.application.worker_ports import (
    ExportCanceledError,
    ExportCapacityExhaustedError,
    ExportDeadlineExceededError,
    ExportExecutionError,
    ExportInterruptedError,
    ExportQueryBudgetExceededError,
    SealedExportArtifact,
    SnapshotReadHandle,
    StagedExportResult,
)
from app.modules.exports.domain.contract_v1 import README_FILENAME, SUMMARY_FILENAME
from app.modules.exports.domain.csv_serializer import (
    MAX_CSV_ROWS_INCLUDING_HEADER,
    MAX_UNCOMPRESSED_PACKAGE_BYTES,
    DatasetSerializationStats,
    PackageByteBudget,
    StreamingCsvDatasetWriter,
    serialize_inventory_csv,
)
from app.modules.exports.domain.formatting import ExportSerializationError
from app.modules.exports.domain.lifecycle import (
    DatasetExecutionStatus,
    ExportOperationRecord,
)
from app.modules.exports.domain.models import (
    CoverageScope,
    DatasetOutcomeStatus,
    DisclosureOptions,
    ExportDatasetDescriptor,
    SelectionOrigin,
)
from app.modules.exports.domain.package_docs import (
    MONEY_DATASET_KEY,
    ExportPackageSummary,
    FinancialSummarySection,
    InventoryRow,
    ReadmeBuildInput,
    render_readme_txt,
)

MAX_SUMMARY_WARNINGS = 64

_GLOBAL_ABORT_ERRORS = (
    ExportCanceledError,
    ExportInterruptedError,
    ExportDeadlineExceededError,
    ExportCapacityExhaustedError,
    ExportQueryBudgetExceededError,
    ExportAuthError,
)


@dataclass(frozen=True)
class PackageExecutorConfig:
    workspace_display_name: str
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_PACKAGE_BYTES
    max_zip_bytes: int = MAX_ZIP_PACKAGE_BYTES
    max_csv_rows_including_header: int = MAX_CSV_ROWS_INCLUDING_HEADER
    source_read_only_warning: bool = False
    workspace_display_name_reader: Callable[[], str] | None = None
    source_read_only_warning_reader: Callable[[], bool] | None = None
    read_blocked_modules: frozenset[str] = frozenset()
    read_blocked_modules_reader: Callable[[], frozenset[str]] | None = None
    utc_now_fn: Callable[[], datetime] = lambda: datetime.now(UTC)


@dataclass
class _StagedPackageState:
    staging_token: str
    snapshot_at_utc: str
    disclosures: DisclosureOptions
    byte_budget: PackageByteBudget
    included_stats: dict[str, DatasetSerializationStats] = field(default_factory=dict)
    dataset_outcomes: dict[str, DatasetOutcomeUpdate] = field(default_factory=dict)
    dataset_origins: dict[str, SelectionOrigin] = field(default_factory=dict)
    seen_keys_by_dataset: dict[str, set[tuple[str, ...]]] = field(default_factory=dict)
    child_refs_by_dataset: dict[str, dict[str, set[tuple[str, ...]]]] = field(default_factory=dict)
    warnings_by_dataset: dict[str, list[str]] = field(default_factory=dict)
    financial_summary: FinancialSummarySection | None = None


@dataclass
class _StageRunEnv:
    snapshot: SnapshotReadHandle
    context: SnapshotContext
    state: _StagedPackageState
    check_guard: Callable[[], None]


def _parse_disclosures(data: Mapping[str, bool]) -> DisclosureOptions:
    return DisclosureOptions(
        include_private_notes=bool(data.get("include_private_notes", False)),
        include_communication_content=bool(data.get("include_communication_content", False)),
        include_unsent_communication_drafts=bool(
            data.get("include_unsent_communication_drafts", False)
        ),
        include_provider_references=bool(data.get("include_provider_references", False)),
    )


def _safe_dependency_reason_code(failed_dep: str) -> str:
    """Format a safe exports.sqlite CODE token (`[a-z0-9_]`, <= 80 chars)."""
    sanitized = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in failed_dep.lower())
    return f"missing_{sanitized}"[:80]


def _extract_row_key(
    descriptor: ExportDatasetDescriptor, row: Mapping[str, object]
) -> tuple[str, ...]:
    parts: list[str] = []
    for col in descriptor.row_key:
        val = row.get(col)
        if val is None or val == "":
            raise ExportSerializationError(
                "missing_row_key",
                f"Dataset '{descriptor.key}' emitted a row missing key column '{col}'.",
                field_name=col,
            )
        parts.append(str(val))
    return tuple(parts)


def _collect_bounded_warnings(state: _StagedPackageState) -> tuple[str, ...]:
    """Return deduplicated, bounded warnings from surviving included datasets only."""
    ordered: list[str] = []
    seen: set[str] = set()
    truncated = False
    for ds_key in sorted(state.included_stats):
        for code in state.warnings_by_dataset.get(ds_key, ()):
            if code in seen:
                continue
            if len(ordered) >= MAX_SUMMARY_WARNINGS:
                truncated = True
                break
            seen.add(code)
            ordered.append(code)
    if truncated:
        ordered.append("additional_warnings_omitted")
    return tuple(ordered)


class ExportPackageExecutor:
    """Executes snapshot staging inside the read lock and ZIP sealing after releasing it."""

    def __init__(
        self,
        registry: ExportRegistry,
        spool: EncryptedSpoolPort,
        config: PackageExecutorConfig,
        *,
        money_summary_builder: Callable[
            [SnapshotReadHandle, SnapshotContext], FinancialSummarySection | None
        ]
        | None = None,
    ) -> None:
        self._registry = registry
        self._spool = spool
        self._config = config
        self._money_summary_builder = money_summary_builder
        self._staged_by_op: dict[str, _StagedPackageState] = {}
        self._staging_tokens_by_op: dict[str, str] = {}

    def _discard_included_dataset(self, state: _StagedPackageState, ds_key: str) -> None:
        self._spool.discard_staged_dataset(state.staging_token, ds_key)
        removed = state.included_stats.pop(ds_key, None)
        if removed is not None:
            state.byte_budget.release(removed.uncompressed_bytes)
        state.seen_keys_by_dataset.pop(ds_key, None)
        state.child_refs_by_dataset.pop(ds_key, None)
        state.warnings_by_dataset.pop(ds_key, None)

    def _stage_single_dataset(
        self,
        descriptor: ExportDatasetDescriptor,
        scope: DatasetReadScope,
        env: _StageRunEnv,
    ) -> tuple[
        DatasetSerializationStats,
        set[tuple[str, ...]],
        dict[str, set[tuple[str, ...]]],
        list[str],
    ]:
        reader = self._registry.get(descriptor.key).reader
        if reader is None:
            raise ExportExecutionError(
                "missing_dataset_reader",
                f"No registered reader for dataset '{descriptor.key}'.",
            )
        sink = self._spool.open_staging_writer(env.state.staging_token, descriptor.key)
        bytes_before = env.state.byte_budget.used_bytes
        writer = StreamingCsvDatasetWriter(
            descriptor,
            sink,
            env.context.disclosures,
            byte_budget=env.state.byte_budget,
            max_rows_including_header=self._config.max_csv_rows_including_header,
        )
        seen_keys: set[tuple[str, ...]] = set()
        referenced_parents: dict[str, set[tuple[str, ...]]] = {}
        reader_warnings: list[str] = []
        env.snapshot.query_budget.enter_dataset(descriptor.key)
        try:
            writer.write_header()
            for batch in reader.read_batches(env.snapshot.connection, env.context, scope):
                env.check_guard()
                reader_warnings.extend(batch.warnings)
                for target_ds, keys in batch.referenced_keys_by_dataset.items():
                    referenced_parents.setdefault(target_ds, set()).update(keys)
                for row in batch.rows:
                    row_key = _extract_row_key(descriptor, row)
                    if row_key in seen_keys:
                        raise ExportSerializationError(
                            "duplicate_row_key",
                            f"Dataset '{descriptor.key}' emitted duplicate row key.",
                        )
                    seen_keys.add(row_key)
                    is_draft = bool(
                        descriptor.supports_unsent_drafts and row.get("status") == "draft"
                    )
                    writer.write_row(
                        row,
                        is_required_only_row=scope.is_required_only,
                        is_unsent_draft=is_draft,
                    )
            stats = writer.finish()
            sink.close()
        except Exception:
            if hasattr(sink, "abort"):
                sink.abort()
            else:
                sink.close()
            self._spool.discard_staged_dataset(env.state.staging_token, descriptor.key)
            env.state.byte_budget.release(env.state.byte_budget.used_bytes - bytes_before)
            raise
        finally:
            env.snapshot.query_budget.leave_dataset()

        try:
            self._run_dataset_validators(
                descriptor, env, stats.row_count, seen_keys, reader_warnings
            )
        except Exception:
            self._spool.discard_staged_dataset(env.state.staging_token, descriptor.key)
            env.state.byte_budget.release(stats.uncompressed_bytes)
            raise

        all_warnings = list(reader_warnings)
        all_warnings.extend(stats.warning_counts_by_code.keys())
        if reader_warnings:
            stats = DatasetSerializationStats(
                dataset_key=stats.dataset_key,
                row_count=stats.row_count,
                uncompressed_bytes=stats.uncompressed_bytes,
                warning_count=stats.warning_count + len(reader_warnings),
                warning_counts_by_code=stats.warning_counts_by_code,
            )
        return stats, seen_keys, referenced_parents, all_warnings

    def _run_dataset_validators(
        self,
        descriptor: ExportDatasetDescriptor,
        env: _StageRunEnv,
        row_count: int,
        seen_keys: set[tuple[str, ...]],
        reader_warnings: list[str],
    ) -> None:
        summary = {"row_count": row_count, "seen_keys": seen_keys}
        for validator in self._registry.get(descriptor.key).validators:
            env.check_guard()
            findings = validator.validate(env.snapshot.connection, env.context, summary)
            for finding in findings:
                if finding.is_fatal:
                    raise ExportSerializationError(
                        finding.code, f"Validator failed '{descriptor.key}'."
                    )
                reader_warnings.append(finding.code)

    def _find_missing_parent_reference(
        self,
        ds_key: str,
        pending_keys: set[str],
        state: _StagedPackageState,
    ) -> tuple[str, str] | None:
        desc = self._registry.get(ds_key).descriptor
        child_refs = state.child_refs_by_dataset.get(ds_key, {})
        for dep in desc.dependencies:
            demanded = child_refs.get(dep)
            if dep in pending_keys and dep not in state.included_stats:
                outcome = state.dataset_outcomes.get(dep)
                if (
                    not demanded
                    and outcome is not None
                    and outcome.reason_code == "dependency_unneeded"
                ):
                    continue
                return ("dependency_failed", dep)
            if not demanded:
                continue
            parent_keys = state.seen_keys_by_dataset.get(dep, set())
            if not demanded.issubset(parent_keys):
                return ("missing_required_reference", dep)
        return None

    def _resolve_dependencies_and_prune(
        self,
        pending_keys: set[str],
        state: _StagedPackageState,
    ) -> None:
        # Fixed-point pass 1: fail/skip datasets with missing/failed parents or missing parent rows.
        changed = True
        while changed:
            changed = False
            for key in list(state.included_stats.keys()):
                defect = self._find_missing_parent_reference(key, pending_keys, state)
                if defect is None:
                    continue
                reason, dep = defect
                self._discard_included_dataset(state, key)
                status = (
                    DatasetExecutionStatus.FAILED
                    if reason == "missing_required_reference"
                    else DatasetExecutionStatus.SKIPPED
                )
                state.dataset_outcomes[key] = DatasetOutcomeUpdate(
                    dataset_key=key,
                    outcome_status=status,
                    row_count=None,
                    reason_code=reason,
                    dependency_reason_code=_safe_dependency_reason_code(dep),
                )
                changed = True

        # Fixed-point pass 2: prune multi-level unused REQUIRED parent chains completely.
        pruned = True
        while pruned:
            pruned = False
            needed_parents: set[str] = set()
            for key in state.included_stats:
                needed_parents.update(self._registry.get(key).descriptor.dependencies)
            for key in list(state.included_stats.keys()):
                if (
                    state.dataset_origins.get(key) == SelectionOrigin.REQUIRED
                    and key not in needed_parents
                ):
                    self._discard_included_dataset(state, key)
                    state.dataset_outcomes[key] = DatasetOutcomeUpdate(
                        dataset_key=key,
                        outcome_status=DatasetExecutionStatus.SKIPPED,
                        row_count=None,
                        reason_code="dependency_unneeded",
                    )
                    pruned = True

    def stage_snapshot(
        self,
        operation: ExportOperationRecord,
        snapshot: SnapshotReadHandle,
        *,
        check_guard: Callable[[], None],
    ) -> StagedExportResult:
        disclosures = _parse_disclosures(operation.disclosures)
        staging_token = self._spool.create_staging(operation.operation_id)
        self._staging_tokens_by_op[operation.operation_id] = staging_token
        state = _StagedPackageState(
            staging_token=staging_token,
            snapshot_at_utc=snapshot.as_of_utc,
            disclosures=disclosures,
            byte_budget=PackageByteBudget(max_bytes=self._config.max_uncompressed_bytes),
        )
        pending_keys: set[str] = set()
        for ds_rec in operation.datasets:
            state.dataset_origins[ds_rec.dataset_key] = SelectionOrigin(ds_rec.selection_origin)
            if ds_rec.outcome_status == DatasetExecutionStatus.PENDING:
                pending_keys.add(ds_rec.dataset_key)

        blocked_mods = (
            self._config.read_blocked_modules_reader()
            if self._config.read_blocked_modules_reader is not None
            else self._config.read_blocked_modules
        )
        context = SnapshotContext(
            workspace_id=operation.workspace_id,
            workspace_generation=str(operation.workspace_generation),
            as_of_utc=snapshot.as_of_utc,
            format_version=operation.accepted_version,
            disclosures=disclosures,
            read_blocked_modules=frozenset(blocked_mods),
        )
        env = _StageRunEnv(snapshot=snapshot, context=context, state=state, check_guard=check_guard)
        referenced_keys: dict[str, set[tuple[str, ...]]] = {}
        for ds_key in self._registry.execution_order(sorted(pending_keys)):
            check_guard()
            self._execute_dataset_step(ds_key, env, referenced_keys)

        self._resolve_dependencies_and_prune(pending_keys, state)
        self._build_money_summary_if_included(env)

        self._staged_by_op[operation.operation_id] = state
        return self._summarize_staged_result(operation, pending_keys, state)

    def _execute_dataset_step(
        self,
        ds_key: str,
        env: _StageRunEnv,
        referenced_keys: dict[str, set[tuple[str, ...]]],
    ) -> None:
        descriptor = self._registry.get(ds_key).descriptor
        origin = env.state.dataset_origins[ds_key]
        req_keys = (
            frozenset(referenced_keys.get(ds_key, set()))
            if origin == SelectionOrigin.REQUIRED
            else None
        )
        if origin == SelectionOrigin.REQUIRED and not req_keys:
            env.state.dataset_outcomes[ds_key] = DatasetOutcomeUpdate(
                dataset_key=ds_key,
                outcome_status=DatasetExecutionStatus.SKIPPED,
                row_count=None,
                reason_code="dependency_unneeded",
            )
            return
        scope = DatasetReadScope(
            dataset_key=ds_key, selection_origin=origin, required_keys=req_keys
        )
        try:
            stats, seen_keys, child_refs, ds_warnings = self._stage_single_dataset(
                descriptor, scope, env
            )
        except _GLOBAL_ABORT_ERRORS:
            raise
        except ExportSerializationError as exc:
            if exc.code == "uncompressed_size_limit_exceeded":
                raise ExportExecutionError(exc.code, exc.message) from exc
            env.state.dataset_outcomes[ds_key] = DatasetOutcomeUpdate(
                dataset_key=ds_key,
                outcome_status=DatasetExecutionStatus.FAILED,
                row_count=None,
                reason_code=exc.code,
            )
            return
        except Exception:
            env.state.dataset_outcomes[ds_key] = DatasetOutcomeUpdate(
                dataset_key=ds_key,
                outcome_status=DatasetExecutionStatus.FAILED,
                row_count=None,
                reason_code="reader_error",
            )
            return

        env.state.included_stats[ds_key] = stats
        env.state.seen_keys_by_dataset[ds_key] = seen_keys
        env.state.child_refs_by_dataset[ds_key] = child_refs
        env.state.warnings_by_dataset[ds_key] = ds_warnings
        env.state.dataset_outcomes[ds_key] = DatasetOutcomeUpdate(
            dataset_key=ds_key,
            outcome_status=DatasetExecutionStatus.INCLUDED,
            row_count=stats.row_count,
            warning_count=stats.warning_count,
        )
        for parent_ds, keys in child_refs.items():
            referenced_keys.setdefault(parent_ds, set()).update(keys)

    def _build_money_summary_if_included(self, env: _StageRunEnv) -> None:
        if MONEY_DATASET_KEY not in env.state.included_stats or self._money_summary_builder is None:
            return
        try:
            env.state.financial_summary = self._money_summary_builder(env.snapshot, env.context)
        except _GLOBAL_ABORT_ERRORS:
            raise
        except Exception:
            self._discard_included_dataset(env.state, MONEY_DATASET_KEY)
            env.state.financial_summary = None
            env.state.dataset_outcomes[MONEY_DATASET_KEY] = DatasetOutcomeUpdate(
                dataset_key=MONEY_DATASET_KEY,
                outcome_status=DatasetExecutionStatus.FAILED,
                row_count=None,
                reason_code="money_reconciliation_failed",
            )

    def _summarize_staged_result(
        self,
        operation: ExportOperationRecord,
        pending_keys: set[str],
        state: _StagedPackageState,
    ) -> StagedExportResult:
        updates = tuple(state.dataset_outcomes[k] for k in sorted(pending_keys))
        selected_included = sum(
            1
            for k in state.included_stats
            if state.dataset_origins.get(k) == SelectionOrigin.SELECTED
        )
        has_incomplete = any(
            u.outcome_status == DatasetExecutionStatus.FAILED
            or (
                state.dataset_origins.get(u.dataset_key) == SelectionOrigin.SELECTED
                and u.outcome_status == DatasetExecutionStatus.SKIPPED
            )
            for u in updates
        ) or any(
            d.selection_origin == SelectionOrigin.SELECTED
            and d.outcome_status == DatasetExecutionStatus.SKIPPED
            for d in operation.datasets
        )
        first_fail = next(
            (u.reason_code for u in updates if u.outcome_status == DatasetExecutionStatus.FAILED),
            None,
        )
        return StagedExportResult(
            staging_token=state.staging_token,
            dataset_updates=updates,
            total_rows=sum(s.row_count for s in state.included_stats.values()),
            is_partial=has_incomplete,
            has_runnable_output=selected_included >= 1,
            reason_code=first_fail if selected_included == 0 or has_incomplete else None,
        )

    def _build_inventory_rows(
        self,
        operation: ExportOperationRecord,
        state: _StagedPackageState,
    ) -> tuple[InventoryRow, ...]:
        ds_by_key = {d.dataset_key: d for d in operation.datasets}
        rows: list[InventoryRow] = []
        for desc in self._registry.descriptors(active_only=True):
            rec = ds_by_key.get(desc.key)
            update = state.dataset_outcomes.get(desc.key)
            if update is not None:
                status = DatasetOutcomeStatus(update.outcome_status.value)
                selection = state.dataset_origins[desc.key]
                row_count = update.row_count
                warning_count = update.warning_count
                reason_code = update.reason_code
            elif rec is not None:
                status = DatasetOutcomeStatus(rec.outcome_status.value)
                selection = SelectionOrigin(rec.selection_origin)
                row_count = rec.row_count
                warning_count = rec.warning_count
                reason_code = rec.reason_code
            else:
                status = DatasetOutcomeStatus.EXCLUDED
                selection = SelectionOrigin.EXCLUDED
                row_count = None
                warning_count = 0
                reason_code = None
            file_path = desc.filename if status == DatasetOutcomeStatus.INCLUDED else None
            rows.append(
                InventoryRow(
                    dataset=desc.key,
                    category=desc.category,
                    selection=selection,
                    status=status,
                    row_count=row_count if status == DatasetOutcomeStatus.INCLUDED else None,
                    file=file_path,
                    reason_code=reason_code,
                    warning_count=warning_count,
                )
            )
        return tuple(rows)

    def _render_package_docs(
        self,
        operation: ExportOperationRecord,
        staged: StagedExportResult,
        state: _StagedPackageState,
        completed_utc: str,
    ) -> tuple[bytes, bytes, tuple[InventoryRow, ...], tuple[str, ...]]:
        inventory_rows = self._build_inventory_rows(operation, state)
        warnings = _collect_bounded_warnings(state)
        active_descriptors = self._registry.descriptors(active_only=True)
        catalog_view = self._registry.catalog()
        coverage_scope = CoverageScope(operation.coverage_scope)
        try:
            inv_buf = io.BytesIO()
            serialize_inventory_csv(
                [row.to_csv_dict() for row in inventory_rows],
                inv_buf,
                byte_budget=state.byte_budget,
            )
            inventory_bytes = inv_buf.getvalue()
            display_name = (
                self._config.workspace_display_name_reader()
                if self._config.workspace_display_name_reader is not None
                else self._config.workspace_display_name
            )
            ro_warning = (
                bool(self._config.source_read_only_warning_reader())
                if self._config.source_read_only_warning_reader is not None
                else self._config.source_read_only_warning
            )
            readme_bytes = render_readme_txt(
                ReadmeBuildInput(
                    is_partial=staged.is_partial,
                    workspace_display_name=display_name,
                    snapshot_at_utc=state.snapshot_at_utc,
                    completed_at_utc=completed_utc,
                    coverage_scope=coverage_scope,
                    format_version=operation.accepted_version,
                    disclosures=state.disclosures,
                    inventory_rows=inventory_rows,
                    descriptors=active_descriptors,
                    warnings=warnings,
                    outstanding_milestone_b_categories=(
                        catalog_view.outstanding_milestone_b_categories
                    ),
                    financial_summary=state.financial_summary,
                    source_read_only_warning=ro_warning,
                )
            )
            state.byte_budget.consume(len(readme_bytes))
        except ExportSerializationError as exc:
            raise ExportExecutionError(exc.code, exc.message) from exc
        return readme_bytes, inventory_bytes, inventory_rows, warnings

    def seal_and_verify(
        self,
        operation: ExportOperationRecord,
        staged: StagedExportResult,
        *,
        check_guard: Callable[[], None],
    ) -> SealedExportArtifact:
        state = self._staged_by_op.get(operation.operation_id)
        if state is None:
            raise ExportExecutionError("staging_state_missing", "Staged state not found for seal.")

        completed_utc = self._config.utc_now_fn().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        readme_bytes, inventory_bytes, inventory_rows, warnings = self._render_package_docs(
            operation, staged, state, completed_utc
        )
        entries: list[tuple[str, object]] = [
            (README_FILENAME, (readme_bytes,)),
            (SUMMARY_FILENAME, (inventory_bytes,)),
        ]
        expectations: list[ZipEntryExpectation] = [
            ZipEntryExpectation(archive_path=README_FILENAME),
            ZipEntryExpectation(
                archive_path=SUMMARY_FILENAME,
                expected_csv_header=(
                    "dataset",
                    "category",
                    "selection",
                    "status",
                    "row_count",
                    "file",
                    "reason_code",
                    "warning_count",
                ),
                expected_data_rows=len(inventory_rows),
            ),
        ]
        for desc in self._registry.descriptors(active_only=True):
            stats = state.included_stats.get(desc.key)
            if stats is None:
                continue
            entries.append(
                (desc.filename, self._spool.iter_staged_dataset(state.staging_token, desc.key))
            )
            expectations.append(
                ZipEntryExpectation(
                    archive_path=desc.filename,
                    expected_csv_header=desc.column_names,
                    expected_data_rows=stats.row_count,
                )
            )

        sealed = self._spool.seal_and_verify_zip(
            operation.operation_id,
            entries,
            expectations=expectations,
            max_zip_bytes=self._config.max_zip_bytes,
            check_guard=check_guard,
        )
        summary_doc = ExportPackageSummary(
            is_partial=staged.is_partial,
            snapshot_at_utc=state.snapshot_at_utc,
            completed_at_utc=completed_utc,
            coverage_scope=CoverageScope(operation.coverage_scope).value,
            format_version=operation.accepted_version,
            warnings=warnings,
            financial_summary=state.financial_summary,
        )
        summary_blob, summary_nonce = self._spool.encrypt_summary(
            operation.operation_id, sealed.artifact_handle, summary_doc.to_dict()
        )
        return SealedExportArtifact(
            artifact_handle=sealed.artifact_handle,
            artifact_sha256=sealed.artifact_sha256,
            package_bytes=sealed.package_bytes,
            total_rows=staged.total_rows,
            is_partial=staged.is_partial,
            dataset_updates=staged.dataset_updates,
            encrypted_summary_blob=summary_blob,
            summary_nonce=summary_nonce,
            reason_code=staged.reason_code,
            measurements={
                "uncompressed_bytes": state.byte_budget.used_bytes,
                "encrypted_bytes": sealed.encrypted_bytes,
            },
        )

    def cleanup_staging(self, operation_id: str, staging_token: str | None) -> bool:
        token = staging_token or self._staging_tokens_by_op.get(operation_id)
        cleaned = self._spool.cleanup_staging(token)
        if cleaned:
            self._staged_by_op.pop(operation_id, None)
            self._staging_tokens_by_op.pop(operation_id, None)
        return cleaned

    def cleanup_artifact(self, operation_id: str, artifact_handle: str | None) -> bool:
        _ = operation_id
        return self._spool.cleanup_artifact(artifact_handle)
