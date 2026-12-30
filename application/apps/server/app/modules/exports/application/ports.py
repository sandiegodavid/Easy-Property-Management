"""Consumer-neutral application ports for DATA-004 dataset readers and validators."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.modules.exports.domain.models import DisclosureOptions, SelectionOrigin

DEFAULT_ORDINARY_BATCH_ROWS = 500
DEFAULT_LINK_BATCH_ROWS = 1_000
DEFAULT_NARRATIVE_BATCH_ROWS = 100
MAX_DECODED_BATCH_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class SnapshotContext:
    """Immutable pinned-snapshot context passed to source-owned module readers."""

    workspace_id: str
    workspace_generation: str
    as_of_utc: str
    format_version: str
    disclosures: DisclosureOptions
    read_blocked_modules: frozenset[str] = frozenset()
    max_batch_rows: int = DEFAULT_ORDINARY_BATCH_ROWS
    max_batch_bytes: int = MAX_DECODED_BATCH_BYTES


@dataclass(frozen=True)
class DatasetReadScope:
    """Execution scope for a single dataset within a pinned snapshot run."""

    dataset_key: str
    selection_origin: SelectionOrigin
    required_keys: frozenset[tuple[str, ...]] | None = None

    @property
    def is_required_only(self) -> bool:
        return self.selection_origin == SelectionOrigin.REQUIRED


@dataclass(frozen=True)
class DatasetBatch:
    """Bounded chunk of projected rows emitted by a source-owned module reader."""

    rows: tuple[Mapping[str, object], ...]
    referenced_keys_by_dataset: Mapping[str, frozenset[tuple[str, ...]]] = field(
        default_factory=dict
    )
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatasetValidationFinding:
    """Non-PII validation outcome produced by a dataset or reconciliation validator."""

    code: str
    dataset_key: str
    is_fatal: bool
    count: int = 1


class DatasetReaderPort(Protocol):
    """Module-owned streaming projection reader operating on the caller's read connection."""

    @property
    def owning_module(self) -> str: ...

    def read_batches(
        self,
        connection: Any,
        context: SnapshotContext,
        scope: DatasetReadScope,
    ) -> Iterator[DatasetBatch]: ...


class DatasetValidatorPort(Protocol):
    """Post-stage validator (e.g. referential integrity or independent Money reconciliation)."""

    def validate(
        self,
        connection: Any,
        context: SnapshotContext,
        staged_summary: Mapping[str, object],
    ) -> tuple[DatasetValidationFinding, ...]: ...
