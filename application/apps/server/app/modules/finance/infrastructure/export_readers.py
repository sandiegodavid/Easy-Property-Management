"""Module-owned DATA-004 Money export reader, validator & reconciled summary builder."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
import threading
import weakref

from app.modules.exports.application.ports import (
    DatasetBatch,
    DatasetReaderPort,
    DatasetReadScope,
    DatasetValidationFinding,
    DatasetValidatorPort,
    SnapshotContext,
)
from app.modules.exports.application.reader_helpers import yield_byte_bounded_batches
from app.modules.exports.application.worker_ports import SnapshotReadHandle
from app.modules.exports.domain.formatting import ExportSerializationError
from app.modules.exports.domain.package_docs import FinancialSummarySection
from app.modules.finance.infrastructure.export_money_rows import (
    MoneyExportAccumulator,
    extract_financial_activity_rows,
)
from app.modules.finance.infrastructure.export_reconciliation import reconcile_money_export


@dataclass
class _MoneyRunRecord:
    accumulator: MoneyExportAccumulator
    summary: FinancialSummarySection | None = None


class MoneyExportCoordinator:
    """Thread-safe per-snapshot bridge between Money reader, reconciliation validator & summary."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._runs: dict[int, _MoneyRunRecord] = {}

    def record_accumulator(self, connection, acc: MoneyExportAccumulator) -> None:
        conn_id = id(connection)
        with self._lock:
            self._runs[conn_id] = _MoneyRunRecord(accumulator=acc)
        try:
            weakref.finalize(connection, self._drop_id, conn_id)
        except TypeError:
            pass

    def _drop_id(self, conn_id: int) -> None:
        with self._lock:
            self._runs.pop(conn_id, None)

    def get_record(self, connection) -> _MoneyRunRecord | None:
        with self._lock:
            return self._runs.get(id(connection))

    def store_summary(self, connection, summary: FinancialSummarySection) -> None:
        with self._lock:
            rec = self._runs.get(id(connection))
            if rec is not None:
                rec.summary = summary

    def pop_record(self, connection) -> _MoneyRunRecord | None:
        with self._lock:
            return self._runs.pop(id(connection), None)


class FinancialActivityExportReader:
    """Streams consolidated money/financial_activity.csv on a pinned read snapshot."""

    def __init__(self, coordinator: MoneyExportCoordinator) -> None:
        self._coordinator = coordinator

    @property
    def owning_module(self) -> str:
        return "finance"

    def read_batches(
        self,
        connection,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]:
        _ = scope
        rows, warning_keys, acc = extract_financial_activity_rows(connection, context)
        self._coordinator.record_accumulator(connection, acc)
        batch_limit = max(1, context.max_batch_rows)

        def _warn_optional(batch: Sequence[Mapping[str, object]]) -> tuple[str, ...]:
            return tuple(
                "optional_enrichment_unavailable"
                for item in batch
                if (
                    str(item["record_type"]),
                    str(item["record_id"]),
                    str(item["activity_type"]),
                )
                in warning_keys
            )

        try:
            for start in range(0, len(rows), batch_limit):
                chunk = rows[start : start + batch_limit]
                yield from yield_byte_bounded_batches(
                    chunk,
                    max_batch_bytes=context.max_batch_bytes,
                    ref_extractor=lambda _b: {},
                    warning_extractor=_warn_optional if warning_keys else None,
                )
        except Exception:
            self._coordinator.pop_record(connection)
            raise


class MoneyReconciliationValidator:
    """Same-snapshot Finance validator that fails closed on any discrepancy."""

    def __init__(
        self,
        coordinator: MoneyExportCoordinator,
        *,
        reconcile_fn=reconcile_money_export,
    ) -> None:
        self._coordinator = coordinator
        self._reconcile_fn = reconcile_fn

    def validate(
        self,
        connection,
        context: SnapshotContext,
        dataset_summary: Mapping[str, object],
    ) -> tuple[DatasetValidationFinding, ...]:
        rec = self._coordinator.get_record(connection)
        if rec is None:
            raise ExportSerializationError(
                "money_reconciliation_failed",
                "Exported financial activity totals are unavailable for reconciliation.",
            )
        if int(dataset_summary.get("row_count", -1)) != rec.accumulator.row_count:
            raise ExportSerializationError(
                "money_reconciliation_failed",
                "Serialized financial CSV row count does not match extracted contributions.",
            )
        try:
            summary = self._reconcile_fn(connection, context, rec.accumulator)
        except Exception:
            self._coordinator.pop_record(connection)
            raise
        self._coordinator.store_summary(connection, summary)
        return ()


def build_finance_export_components(
    *,
    reconcile_fn=reconcile_money_export,
) -> tuple[
    dict[str, DatasetReaderPort],
    dict[str, tuple[DatasetValidatorPort, ...]],
    Callable[[SnapshotReadHandle, SnapshotContext], FinancialSummarySection],
]:
    """Build coordinated Money reader, reconciliation validator, and summary builder."""
    coordinator = MoneyExportCoordinator()
    reader = FinancialActivityExportReader(coordinator)
    validator = MoneyReconciliationValidator(coordinator, reconcile_fn=reconcile_fn)

    def _build_summary(
        snapshot: SnapshotReadHandle,
        context: SnapshotContext,
    ) -> FinancialSummarySection:
        rec = coordinator.pop_record(snapshot.connection)
        if rec is None:
            raise ExportSerializationError(
                "money_reconciliation_failed",
                "Missing financial export accumulator during summary publication.",
            )
        if rec.summary is not None:
            return rec.summary
        return reconcile_fn(snapshot.connection, context, rec.accumulator)

    return (
        {"money/financial_activity": reader},
        {"money/financial_activity": (validator,)},
        _build_summary,
    )
