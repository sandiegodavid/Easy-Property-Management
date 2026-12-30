"""Package naming, inventory rows and human-readable README.txt generation for DATA-004."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.modules.exports.domain.contract_v1 import (
    MONEY_DISCLAIMER,
    PERSONAL_DATA_WARNING,
    REQUIRED_DISCLAIMER,
    SUMMARY_COLUMNS,
)
from app.modules.exports.domain.models import (
    CoverageScope,
    DatasetOutcomeStatus,
    DisclosureOptions,
    ExportDatasetDescriptor,
    Milestone,
    SelectionOrigin,
)

MONEY_DATASET_KEY = "money/financial_activity"

_SAFE_REASON_EXPLANATIONS: Mapping[str, str] = {
    "source_module_read_blocked": "Source module is currently read-blocked for data safety.",
    "source_read_blocked": "Source module is currently read-blocked for data safety.",
    "required_dependency_blocked": "Skipped because a required source dataset was read-blocked.",
    "dependency_blocked": "Skipped because a required source dataset was unavailable.",
    "dependency_failed": "Skipped because a required source dataset failed validation.",
    "dependency_unneeded": "Not needed because no referencing child rows existed in this snapshot.",
    "money_reconciliation_failed": (
        "Financial activity failed independent same-snapshot reconciliation and was withheld."
    ),
    "reader_error": "Source module reader encountered an error while reading this dataset.",
    "duplicate_row_key": "Source dataset produced duplicate business row keys and was withheld.",
    "missing_required_reference": (
        "Source dataset had a missing required reference and was withheld."
    ),
    "csv_row_limit_exceeded": "Dataset exceeded the 1,000,000-row per-CSV limit.",
    "uncompressed_size_limit_exceeded": (
        "Export package exceeded the 512 MiB uncompressed size limit."
    ),
    "prohibited_official_identifier": "Withheld because a required field matched a prohibited ID.",
    "prohibited_bank_or_card_data": "Withheld because a required field matched bank/card data.",
    "prohibited_credential_token": "Withheld because a required field matched a credential token.",
}


@dataclass(frozen=True)
class InventoryRow:
    """One deterministic inventory row for export_summary.csv."""

    dataset: str
    category: str
    selection: SelectionOrigin
    status: DatasetOutcomeStatus
    row_count: int | None
    file: str | None
    reason_code: str | None = None
    warning_count: int = 0

    def to_csv_dict(self) -> dict[str, object]:
        return {
            "dataset": self.dataset,
            "category": self.category,
            "selection": self.selection.value,
            "status": self.status.value,
            "row_count": self.row_count,
            "file": self.file,
            "reason_code": self.reason_code,
            "warning_count": self.warning_count,
        }


@dataclass(frozen=True)
class FinancialSummarySection:
    """Reconciled financial totals rendered ONLY when Money succeeds."""

    date_coverage_start: str | None
    date_coverage_end: str | None
    as_of_utc: str
    metrics: Mapping[str, str]
    caveats: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReadmeBuildInput:
    """Structured inputs for generating README.txt."""

    is_partial: bool
    workspace_display_name: str
    snapshot_at_utc: str
    completed_at_utc: str
    coverage_scope: CoverageScope
    format_version: str
    disclosures: DisclosureOptions
    inventory_rows: tuple[InventoryRow, ...]
    descriptors: tuple[ExportDatasetDescriptor, ...]
    warnings: tuple[str, ...] = ()
    outstanding_milestone_b_categories: tuple[str, ...] = ()
    financial_summary: FinancialSummarySection | None = None
    source_read_only_warning: bool = False


def build_download_filename(snapshot_at_utc: str, *, is_partial: bool) -> str:
    """Build fixed safe ZIP filename from snapshot UTC instant (no workspace name or ID)."""
    normalized = (
        snapshot_at_utc[:-1] + "+00:00" if snapshot_at_utc.endswith("Z") else snapshot_at_utc
    )
    parsed = datetime.fromisoformat(normalized).astimezone(UTC)
    stamp = parsed.strftime("%Y-%m-%d-%H%M%S-UTC")
    if is_partial:
        return f"Stedana-Export-PARTIAL-{stamp}.zip"
    return f"Stedana-Export-{stamp}.zip"


def _format_disclosures_summary(disclosures: DisclosureOptions) -> str:
    active = [flag.value for flag in disclosures.active_flags()]
    return ", ".join(active) if active else "none (all optional sensitive switches off)"


def _build_partial_warning_lines(inventory: Sequence[InventoryRow]) -> list[str]:
    included_labels = [
        row.dataset for row in inventory if row.status == DatasetOutcomeStatus.INCLUDED
    ]
    failed_or_skipped = [
        row
        for row in inventory
        if row.selection != SelectionOrigin.EXCLUDED
        and row.status in {DatasetOutcomeStatus.FAILED, DatasetOutcomeStatus.SKIPPED}
    ]
    lines = [
        "WARNING: THIS EXPORT IS INCOMPLETE (PARTIAL).",
        "Some selected records could not be verified or included in this snapshot.",
    ]
    if included_labels:
        lines.append(f"Included files: {', '.join(included_labels)}.")
    if failed_or_skipped:
        omissions = ", ".join(
            f"{row.dataset} ({row.status.value}: {row.reason_code or 'unavailable'})"
            for row in failed_or_skipped
        )
        lines.append(f"Missing or skipped: {omissions}.")
    if any(row.dataset == MONEY_DATASET_KEY for row in failed_or_skipped):
        lines.append("Financial activity is missing and no financial totals are available.")
    lines.append(
        "Retry failed categories for a new snapshot, or export all selected records again. "
        "Never merge separate export runs; for comparable figures across categories, "
        "regenerate the full selection."
    )
    return lines


def _build_money_summary_lines(
    data: ReadmeBuildInput,
    *,
    money_included: bool,
) -> list[str]:
    if not money_included or data.financial_summary is None:
        return []
    summary = data.financial_summary
    coverage = (
        f"{summary.date_coverage_start} to {summary.date_coverage_end}"
        if summary.date_coverage_start and summary.date_coverage_end
        else "no dated activity recorded"
    )
    lines = [
        "",
        "RECONCILED FINANCIAL SUMMARY (USD)",
        "----------------------------------",
        f"Activity date coverage: {coverage}",
        f"Current balances as of: {summary.as_of_utc}",
    ]
    for label, value in summary.metrics.items():
        lines.append(f"  - {label}: {value}")
    for caveat in summary.caveats:
        lines.append(f"  Note: {caveat}")
    return lines


def _build_inventory_and_dictionary_lines(data: ReadmeBuildInput) -> list[str]:
    desc_by_key = {desc.key: desc for desc in data.descriptors}
    auto_required = [
        row.dataset
        for row in data.inventory_rows
        if row.selection == SelectionOrigin.REQUIRED and row.status == DatasetOutcomeStatus.INCLUDED
    ]
    omitted = [
        row
        for row in data.inventory_rows
        if row.status in {DatasetOutcomeStatus.FAILED, DatasetOutcomeStatus.SKIPPED}
        and row.reason_code != "dependency_unneeded"
    ]
    unneeded = [
        row.dataset
        for row in data.inventory_rows
        if row.status == DatasetOutcomeStatus.SKIPPED and row.reason_code == "dependency_unneeded"
    ]
    lines = [
        "",
        "PACKAGE INVENTORY AND RELATIONSHIPS",
        "-----------------------------------",
        f"Inventory file: export_summary.csv ({', '.join(SUMMARY_COLUMNS)})",
        (
            f"Auto-included required parent files: {', '.join(auto_required)}"
            if auto_required
            else "Auto-included required parent files: none"
        ),
    ]
    if unneeded:
        lines.append(
            f"Unneeded required parent datasets (no referencing rows): {', '.join(unneeded)}"
        )
    if omitted:
        lines.append("Omitted / failed datasets:")
        for row in omitted:
            explanation = _SAFE_REASON_EXPLANATIONS.get(
                row.reason_code or "", "Dataset could not be included in this snapshot."
            )
            lines.append(
                f"  - {row.dataset} [{row.status.value}] ({row.reason_code or 'unavailable'}): "
                f"{explanation}"
            )
    else:
        lines.append("Omitted / failed datasets: none")

    lines.extend(["", "FILE AND COLUMN DICTIONARY", "--------------------------"])
    for row in data.inventory_rows:
        if row.status != DatasetOutcomeStatus.INCLUDED or row.dataset not in desc_by_key:
            continue
        desc = desc_by_key[row.dataset]
        lines.append(
            f"{desc.filename} ({row.selection.value}, {row.row_count} data rows, "
            f"{row.warning_count} warnings)"
        )
        lines.append(f"  Description: {desc.description}")
        lines.append(f"  Row key: {', '.join(desc.row_key)}")
        lines.append(f"  Columns: {', '.join(desc.column_names)}")
        if desc.dependencies:
            lines.append(f"  Required parent datasets: {', '.join(desc.dependencies)}")
    return lines


def _build_spreadsheet_guidance_lines() -> list[str]:
    return [
        "",
        "SPREADSHEET IMPORT AND FORMAT GUIDE",
        "-----------------------------------",
        "1. Unzip this archive to a local folder before opening any CSV file.",
        "2. Microsoft Excel: use Data -> From Text/CSV, select UTF-8 encoding and Comma delimiter.",
        "   Set ID, phone, postal code, code and date columns to Text before loading.",
        "3. Google Sheets: use File -> Import and disable automatic number/date conversion.",
        "4. Formatting rules:",
        "   - Booleans use TRUE / FALSE; blank cells indicate missing, inapplicable or withheld values.",
        "   - Known numeric zero is shown explicitly as 0 or 0.00.",
        "   - USD amounts use exact two-decimal format (e.g. 1000.00, -400.00) with no currency symbol.",
        "   - Percentages use two decimal places (60.00 = sixty percent).",
        "   - Dates use ISO YYYY-MM-DD; UTC instants end with Z; local date-times pair with an IANA zone.",
        "   - Derived fields ending in _at_export reflect the snapshot instant; last_included_on is the",
        "     inclusive final calendar day derived from ends_on_exclusive.",
        "   - Cells starting with spreadsheet formula triggers (=, +, -, @, tab, CR, LF) are prefixed",
        "     with a protective leading ASCII apostrophe (').",
        "   - Complete safe text fields are retained without silent truncation; cells longer than 32,767",
        "     characters carry an oversized_cell warning for Excel compatibility.",
        "   - Join tables by stable UUID columns, never by display labels. Unexpanded external IDs",
        "     refer to records outside your selected categories.",
    ]


def render_readme_txt(data: ReadmeBuildInput) -> bytes:
    """Render README.txt in strict compliance with DATA-004_CSV_CONTRACT.md Section 1 & 7."""
    money_row = next((row for row in data.inventory_rows if row.dataset == MONEY_DATASET_KEY), None)
    money_requested = money_row is not None and money_row.selection != SelectionOrigin.EXCLUDED
    money_included = money_row is not None and money_row.status == DatasetOutcomeStatus.INCLUDED
    status_header = "PARTIAL" if data.is_partial else "COMPLETE"
    has_active_milestone_b = any(desc.milestone == Milestone.B for desc in data.descriptors)
    if data.coverage_scope == CoverageScope.FULL_RECORDS:
        scope_label = "Full records (Release B)"
    elif has_active_milestone_b:
        scope_label = "Core records + available operational records"
    else:
        scope_label = "Core records (Release A)"

    lines: list[str] = [
        f"{status_header} — Stedana Workspace CSV Export",
        "=" * 48,
        f"Workspace: {data.workspace_display_name}",
        f"Snapshot time (UTC): {data.snapshot_at_utc}",
        f"Completed time (UTC): {data.completed_at_utc}",
        f"Coverage scope: {scope_label}",
        f"Format version: {data.format_version}",
        f"Selected optional disclosures: {_format_disclosures_summary(data.disclosures)}",
    ]
    if data.outstanding_milestone_b_categories:
        lines.append(
            "Not yet covered in Core records (planned for Milestone B): "
            + ", ".join(data.outstanding_milestone_b_categories)
        )
    if data.source_read_only_warning:
        lines.append(
            "Notice: This snapshot was generated while the workspace was in validated read-only mode."
        )
    if data.is_partial:
        lines.append("")
        lines.extend(_build_partial_warning_lines(data.inventory_rows))
    if data.warnings:
        lines.append("")
        lines.append("WARNINGS")
        lines.append("--------")
        for warning in data.warnings:
            lines.append(f"  - {warning}")

    lines.extend(_build_money_summary_lines(data, money_included=money_included))
    lines.extend(
        [
            "",
            "IMPORTANT DISCLAIMERS",
            "---------------------",
            REQUIRED_DISCLAIMER,
            "",
            PERSONAL_DATA_WARNING,
        ]
    )
    if money_requested:
        lines.extend(["", MONEY_DISCLAIMER])
    lines.extend(_build_inventory_and_dictionary_lines(data))
    lines.extend(_build_spreadsheet_guidance_lines())
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


@dataclass(frozen=True)
class ExportPackageSummary:
    """Short-lived encrypted display summary stored in export_transient_results."""

    is_partial: bool
    snapshot_at_utc: str
    completed_at_utc: str
    coverage_scope: str
    format_version: str
    warnings: tuple[str, ...] = ()
    financial_summary: FinancialSummarySection | None = None
    extra_notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "is_partial": self.is_partial,
            "snapshot_at_utc": self.snapshot_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "coverage_scope": self.coverage_scope,
            "format_version": self.format_version,
            "warnings": list(self.warnings),
            "extra_notes": list(self.extra_notes),
        }
        if self.financial_summary is not None:
            payload["financial_summary"] = {
                "date_coverage_start": self.financial_summary.date_coverage_start,
                "date_coverage_end": self.financial_summary.date_coverage_end,
                "as_of_utc": self.financial_summary.as_of_utc,
                "metrics": dict(self.financial_summary.metrics),
                "caveats": list(self.financial_summary.caveats),
            }
        return payload
