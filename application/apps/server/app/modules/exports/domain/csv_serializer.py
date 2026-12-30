"""Streaming RFC 4180 UTF-8-BOM CRLF CSV serializer for DATA-004."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import BinaryIO

from app.modules.exports.domain.contract_v1 import SUMMARY_COLUMNS
from app.modules.exports.domain.formatting import (
    MAX_CSV_ROWS_INCLUDING_HEADER,
    MAX_UNCOMPRESSED_PACKAGE_BYTES,
    ExportSerializationError,
    assert_safe_text_characters,
    format_field_value,
    neutralize_formula_cell,
)
from app.modules.exports.domain.models import (
    DatasetOutcomeStatus,
    DisclosureOptions,
    ExportDatasetDescriptor,
    SelectionOrigin,
)

UTF8_BOM = b"\xef\xbb\xbf"
CRLF = "\r\n"
_VALID_SELECTIONS: frozenset[str] = frozenset(item.value for item in SelectionOrigin)
_VALID_STATUSES: frozenset[str] = frozenset(item.value for item in DatasetOutcomeStatus)


@dataclass
class PackageByteBudget:
    """Tracks cumulative uncompressed bytes written across all files in an export package."""

    max_bytes: int = MAX_UNCOMPRESSED_PACKAGE_BYTES
    used_bytes: int = 0

    def __post_init__(self) -> None:
        if self.max_bytes <= 0:
            raise ValueError("max_bytes must be positive.")

    def consume(self, byte_count: int) -> None:
        if byte_count < 0:
            raise ValueError("byte_count cannot be negative.")
        if self.used_bytes + byte_count > self.max_bytes:
            raise ExportSerializationError(
                "uncompressed_size_limit_exceeded",
                f"Export package exceeded uncompressed limit ({self.max_bytes} bytes).",
            )
        self.used_bytes += byte_count

    def release(self, byte_count: int) -> None:
        if byte_count < 0:
            raise ValueError("byte_count cannot be negative.")
        self.used_bytes = max(0, self.used_bytes - byte_count)


@dataclass(frozen=True)
class DatasetSerializationStats:
    """Final non-PII measurements for one streamed CSV dataset file."""

    dataset_key: str
    row_count: int
    uncompressed_bytes: int
    warning_count: int
    warning_counts_by_code: Mapping[str, int] = field(default_factory=dict)


def encode_csv_field(value: str) -> str:
    """RFC 4180 field encoder: quote when containing comma, quote, CR or LF."""
    if any(ch in value for ch in (",", '"', "\r", "\n")):
        escaped = value.replace('"', '""')
        return f'"{escaped}"'
    return value


def encode_csv_record(fields: Sequence[str]) -> bytes:
    """Encode one CSV record as UTF-8 bytes terminated by CRLF."""
    return (",".join(encode_csv_field(item) for item in fields) + CRLF).encode("utf-8")


class StreamingCsvDatasetWriter:
    """Streams one dataset CSV straight to a binary sink with bounded memory & strict policy."""

    def __init__(
        self,
        descriptor: ExportDatasetDescriptor,
        sink: BinaryIO,
        disclosures: DisclosureOptions,
        *,
        byte_budget: PackageByteBudget | None = None,
        max_rows_including_header: int = MAX_CSV_ROWS_INCLUDING_HEADER,
    ) -> None:
        if max_rows_including_header < 1:
            raise ValueError("max_rows_including_header must be >= 1.")
        self._descriptor = descriptor
        self._sink = sink
        self._disclosures = disclosures
        self._byte_budget = byte_budget
        self._max_rows_including_header = max_rows_including_header
        self._allowed_columns = frozenset(descriptor.column_names)
        self._header_written = False
        self._finished = False
        self._failed = False
        self._row_count = 0
        self._bytes_written = 0
        self._warning_counts: dict[str, int] = {}

    def _assert_open(self) -> None:
        if self._failed:
            raise ExportSerializationError(
                "writer_failed",
                "CSV writer failed on an earlier row and cannot continue or finish.",
            )
        if self._finished:
            raise ExportSerializationError("writer_closed", "CSV writer is already finished.")

    def _write_bytes(self, payload: bytes) -> None:
        if self._byte_budget is not None:
            self._byte_budget.consume(len(payload))
        self._sink.write(payload)
        self._bytes_written += len(payload)

    def write_header(self) -> None:
        self._assert_open()
        if self._header_written:
            return
        try:
            header_bytes = UTF8_BOM + encode_csv_record(self._descriptor.column_names)
            self._write_bytes(header_bytes)
            self._header_written = True
        except Exception:
            self._failed = True
            raise

    def write_row(
        self,
        row: Mapping[str, object],
        *,
        is_required_only_row: bool = False,
        is_unsent_draft: bool = False,
    ) -> None:
        self._assert_open()
        try:
            if not self._header_written:
                self.write_header()
            if self._row_count + 1 >= self._max_rows_including_header:
                raise ExportSerializationError(
                    "csv_row_limit_exceeded",
                    f"CSV dataset '{self._descriptor.key}' exceeded row bound "
                    f"({self._max_rows_including_header} rows including header).",
                )
            extra_keys = set(row.keys()) - self._allowed_columns
            if extra_keys:
                raise ExportSerializationError(
                    "undeclared_column",
                    f"Row contains undeclared column(s) for '{self._descriptor.key}'.",
                )

            encoded_cells: list[str] = []
            for field_desc in self._descriptor.fields:
                raw_val = row.get(field_desc.name)
                formatted = format_field_value(
                    field_desc,
                    raw_val,
                    self._disclosures,
                    is_required_only_row=is_required_only_row,
                    is_unsent_draft=is_unsent_draft,
                )
                encoded_cells.append(formatted.value)
                for warning in formatted.warnings:
                    self._warning_counts[warning.code] = (
                        self._warning_counts.get(warning.code, 0) + 1
                    )

            self._write_bytes(encode_csv_record(encoded_cells))
            self._row_count += 1
        except Exception:
            self._failed = True
            raise

    def finish(self) -> DatasetSerializationStats:
        self._assert_open()
        if not self._header_written:
            self.write_header()
        self._finished = True
        return DatasetSerializationStats(
            dataset_key=self._descriptor.key,
            row_count=self._row_count,
            uncompressed_bytes=self._bytes_written,
            warning_count=sum(self._warning_counts.values()),
            warning_counts_by_code=dict(self._warning_counts),
        )


def _is_non_negative_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _require_inv(condition: bool, message: str, *, field_name: str) -> None:
    if not condition:
        raise ExportSerializationError("invalid_inventory_row", message, field_name=field_name)


def _validate_inventory_row(row: Mapping[str, object]) -> None:
    dataset = row.get("dataset")
    category = row.get("category")
    selection = row.get("selection")
    status = row.get("status")
    row_count = row.get("row_count")
    file_path = row.get("file")
    warning_count = row.get("warning_count")

    _require_inv(
        isinstance(dataset, str) and bool(dataset),
        "Inventory row requires non-empty dataset.",
        field_name="dataset",
    )
    _require_inv(
        isinstance(category, str) and bool(category),
        "Inventory row requires non-empty category.",
        field_name="category",
    )
    _require_inv(
        selection in _VALID_SELECTIONS,
        "Inventory selection must be selected, required, or excluded.",
        field_name="selection",
    )
    _require_inv(
        status in _VALID_STATUSES,
        "Inventory status must be included, failed, skipped, or excluded.",
        field_name="status",
    )
    _require_inv(
        _is_non_negative_int(warning_count),
        "Inventory warning_count must be a non-negative integer.",
        field_name="warning_count",
    )
    if status == DatasetOutcomeStatus.INCLUDED.value:
        _require_inv(
            _is_non_negative_int(row_count),
            "Included inventory row requires a non-negative integer row_count.",
            field_name="row_count",
        )
        _require_inv(
            isinstance(file_path, str) and file_path.endswith(".csv"),
            "Included inventory row requires a relative .csv file path.",
            field_name="file",
        )
        return
    _require_inv(
        row_count in (None, ""),
        "Absent inventory row must leave row_count blank.",
        field_name="row_count",
    )
    _require_inv(
        file_path in (None, ""),
        "Absent inventory row must leave file path blank.",
        field_name="file",
    )


def serialize_inventory_csv(
    rows: Sequence[Mapping[str, object]],
    sink: BinaryIO,
    *,
    byte_budget: PackageByteBudget | None = None,
) -> int:
    """Serialize export_summary.csv using frozen SUMMARY_COLUMNS, UTF-8 BOM and CRLF."""
    allowed = frozenset(SUMMARY_COLUMNS)
    total_bytes = 0

    def _emit(payload: bytes) -> None:
        nonlocal total_bytes
        if byte_budget is not None:
            byte_budget.consume(len(payload))
        sink.write(payload)
        total_bytes += len(payload)

    _emit(UTF8_BOM + encode_csv_record(SUMMARY_COLUMNS))
    for row in rows:
        if set(row.keys()) - allowed:
            raise ExportSerializationError(
                "undeclared_column",
                "Inventory row contains undeclared column.",
            )
        _validate_inventory_row(row)
        cells: list[str] = []
        for col in SUMMARY_COLUMNS:
            val = row.get(col)
            if val is None or val == "":
                cells.append("")
            elif isinstance(val, int) and not isinstance(val, bool):
                cells.append(str(val))
            elif isinstance(val, str):
                assert_safe_text_characters(val, allow_multiline=False, field_name=col)
                cells.append(neutralize_formula_cell(val))
            else:
                raise ExportSerializationError(
                    "invalid_inventory_cell",
                    "Inventory CSV cell must be int, str, or None.",
                    field_name=col,
                )
        _emit(encode_csv_record(cells))
    return total_bytes
