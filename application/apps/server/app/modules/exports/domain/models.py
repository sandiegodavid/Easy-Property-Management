"""Frozen domain types for DATA-004 workspace CSV export."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

FORMAT_VERSION = "1.0"


class Milestone(StrEnum):
    """Release milestones defined by DATA-004."""

    A = "A"
    B = "B"


class CoverageScope(StrEnum):
    """Visible coverage label distinguishing Release A from Release B."""

    CORE_RECORDS = "core_records"
    FULL_RECORDS = "full_records"


class FieldSensitivity(StrEnum):
    """Disclosure gate applied to an individual CSV column."""

    ORDINARY = "ordinary"
    PRIVATE_NOTE = "private_note"
    COMMUNICATION_CONTENT = "communication_content"


class FieldKind(StrEnum):
    """Semantic CSV formatting and validation kind."""

    ID = "id"
    CODE = "code"
    TEXT = "text"
    BOOL = "bool"
    INT = "int"
    DECIMAL = "decimal"
    MONEY = "money"
    PERCENT = "percent"
    DATE = "date"
    UTC_TIMESTAMP = "utc_timestamp"
    LOCAL_DATETIME = "local_datetime"
    TIMEZONE = "timezone"
    PUBLIC_URL = "public_url"
    MASKED_REFERENCE = "masked_reference"


class DisclosureFlag(StrEnum):
    """Explicit opt-in switches (all OFF by default)."""

    PRIVATE_NOTES = "include_private_notes"
    COMMUNICATION_CONTENT = "include_communication_content"
    UNSENT_COMMUNICATION_DRAFTS = "include_unsent_communication_drafts"
    PROVIDER_REFERENCES = "include_provider_references"


class SelectionOrigin(StrEnum):
    """Inventory selection column values in export_summary.csv."""

    SELECTED = "selected"
    REQUIRED = "required"
    EXCLUDED = "excluded"


class DatasetOutcomeStatus(StrEnum):
    """Inventory status column values in export_summary.csv."""

    INCLUDED = "included"
    FAILED = "failed"
    SKIPPED = "skipped"
    EXCLUDED = "excluded"


class RegistryValidationError(ValueError):
    """Raised at build time when a dataset registry violates contract invariants."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class ExportPlanError(ValueError):
    """Raised when an operator selection or disclosure combination is invalid."""

    def __init__(
        self,
        code: str,
        message: str,
        details: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details: Mapping[str, object] = dict(details or {})


@dataclass(frozen=True)
class ExportFieldDescriptor:
    """Immutable column contract for a single CSV column."""

    name: str
    kind: FieldKind
    sensitivity: FieldSensitivity = FieldSensitivity.ORDINARY
    required_when_parent: bool = False
    nullable: bool = True
    optional_enrichment: bool = False
    description: str = ""

    def to_contract_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind.value,
            "sensitivity": self.sensitivity.value,
            "required_when_parent": self.required_when_parent,
            "nullable": self.nullable,
            "optional_enrichment": self.optional_enrichment,
        }


@dataclass(frozen=True)
class ExportReferenceExpectation:
    """Declared referential-integrity edge validated in the source snapshot."""

    column: str
    target_dataset: str
    required_for_meaning: bool = True
    allow_blank: bool = False

    def to_contract_dict(self) -> dict[str, object]:
        return {
            "column": self.column,
            "target_dataset": self.target_dataset,
            "required_for_meaning": self.required_for_meaning,
            "allow_blank": self.allow_blank,
        }


@dataclass(frozen=True)
class ExportCategoryDescriptor:
    """Top-level selectable category grouping datasets in deterministic order."""

    key: str
    label: str
    milestone: Milestone
    display_order: int
    description: str


@dataclass(frozen=True)
class ExportDatasetDescriptor:
    """Release-owned contract descriptor for one CSV file."""

    key: str
    category: str
    milestone: Milestone
    label: str
    description: str
    owning_module: str
    required_modules: tuple[str, ...]
    source_tables: tuple[str, ...]
    row_key: tuple[str, ...]
    order_by: tuple[str, ...]
    fields: tuple[ExportFieldDescriptor, ...]
    dependencies: tuple[str, ...] = ()
    expected_references: tuple[ExportReferenceExpectation, ...] = ()
    selectable: bool = True
    required_disclosure: DisclosureFlag | None = None
    supports_unsent_drafts: bool = False
    is_financial: bool = False

    @property
    def filename(self) -> str:
        return f"{self.key}.csv"

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(col.name for col in self.fields)

    @property
    def private_note_columns(self) -> tuple[str, ...]:
        return tuple(
            col.name for col in self.fields if col.sensitivity == FieldSensitivity.PRIVATE_NOTE
        )

    @property
    def communication_content_columns(self) -> tuple[str, ...]:
        return tuple(
            col.name
            for col in self.fields
            if col.sensitivity == FieldSensitivity.COMMUNICATION_CONTENT
        )

    @property
    def required_only_columns(self) -> tuple[str, ...]:
        return tuple(col.name for col in self.fields if col.required_when_parent)

    @property
    def has_private_fields(self) -> bool:
        return bool(self.private_note_columns)

    @property
    def has_communication_content_fields(self) -> bool:
        return bool(self.communication_content_columns)

    def to_contract_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "filename": self.filename,
            "category": self.category,
            "milestone": self.milestone.value,
            "owning_module": self.owning_module,
            "required_modules": list(self.required_modules),
            "row_key": list(self.row_key),
            "order_by": list(self.order_by),
            "dependencies": list(self.dependencies),
            "expected_references": [ref.to_contract_dict() for ref in self.expected_references],
            "selectable": self.selectable,
            "required_disclosure": (
                self.required_disclosure.value if self.required_disclosure else None
            ),
            "supports_unsent_drafts": self.supports_unsent_drafts,
            "is_financial": self.is_financial,
            "fields": [col.to_contract_dict() for col in self.fields],
        }


@dataclass(frozen=True)
class DisclosureOptions:
    """Explicit opt-in switches; all default to False and reset on reuse/retry."""

    include_private_notes: bool = False
    include_communication_content: bool = False
    include_unsent_communication_drafts: bool = False
    include_provider_references: bool = False

    def is_enabled(self, flag: DisclosureFlag) -> bool:
        mapping = {
            DisclosureFlag.PRIVATE_NOTES: self.include_private_notes,
            DisclosureFlag.COMMUNICATION_CONTENT: self.include_communication_content,
            DisclosureFlag.UNSENT_COMMUNICATION_DRAFTS: self.include_unsent_communication_drafts,
            DisclosureFlag.PROVIDER_REFERENCES: self.include_provider_references,
        }
        return mapping[flag]

    def active_flags(self) -> tuple[DisclosureFlag, ...]:
        return tuple(flag for flag in DisclosureFlag if self.is_enabled(flag))

    def any_enabled(self) -> bool:
        return bool(self.active_flags())

    @classmethod
    def reset_sensitive(cls) -> DisclosureOptions:
        return cls()

    def to_dict(self) -> dict[str, bool]:
        return {
            DisclosureFlag.PRIVATE_NOTES.value: self.include_private_notes,
            DisclosureFlag.COMMUNICATION_CONTENT.value: self.include_communication_content,
            DisclosureFlag.UNSENT_COMMUNICATION_DRAFTS.value: (
                self.include_unsent_communication_drafts
            ),
            DisclosureFlag.PROVIDER_REFERENCES.value: self.include_provider_references,
        }


@dataclass(frozen=True)
class BlockedDatasetPlan:
    """Dataset withheld or skipped during planning due to Tier 2 read_blocked modules."""

    dataset_key: str
    selection_origin: SelectionOrigin
    reason_code: str
    blocked_by_module: str | None = None
    blocked_by_dependency: str | None = None


@dataclass(frozen=True)
class NormalizedExportPlan:
    """Frozen, immutable execution plan shared by preview, verification and worker."""

    format_version: str
    contract_digest: str
    coverage_scope: CoverageScope
    selected_datasets: tuple[str, ...]
    required_datasets: tuple[str, ...]
    excluded_datasets: tuple[str, ...]
    blocked_datasets: tuple[BlockedDatasetPlan, ...]
    disclosures: DisclosureOptions
    applicable_disclosures: tuple[DisclosureFlag, ...]
    selection_digest: str
    outstanding_milestone_b_categories: tuple[str, ...] = field(default_factory=tuple)

    @property
    def runnable_datasets(self) -> tuple[str, ...]:
        return self.selected_datasets + self.required_datasets

    @property
    def has_runnable_selection(self) -> bool:
        return bool(self.selected_datasets)
