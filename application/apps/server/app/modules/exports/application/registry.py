"""Release-owned export dataset registry with build-time contract validation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import re

from app.modules.exports.application.ports import DatasetReaderPort, DatasetValidatorPort
from app.modules.exports.domain.contract_v1 import (
    ALLOWED_OWNING_MODULES,
    ALLOWED_REQUIRED_MODULES,
    CATEGORIES_V1,
    DATASETS_V1,
    frozen_contract_digest,
)
from app.modules.exports.domain.models import (
    FORMAT_VERSION,
    CoverageScope,
    DisclosureOptions,
    ExportCategoryDescriptor,
    ExportDatasetDescriptor,
    ExportPlanError,
    FieldSensitivity,
    Milestone,
    NormalizedExportPlan,
    RegistryValidationError,
)
from app.modules.exports.domain.selection import SelectionPlanContext, build_normalized_plan

_DATASET_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*\/[a-z][a-z0-9_]*$")
_COLUMN_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class ExportRegistryConfig:
    """Configuration options for constructing a validated ExportRegistry."""

    categories: tuple[ExportCategoryDescriptor, ...] = CATEGORIES_V1
    datasets: tuple[ExportDatasetDescriptor, ...] = DATASETS_V1
    active_milestones: frozenset[Milestone] = frozenset({Milestone.A})
    active_categories: frozenset[str] = frozenset()
    readers: Mapping[str, DatasetReaderPort] = field(default_factory=dict)
    validators: Mapping[str, Sequence[DatasetValidatorPort]] = field(default_factory=dict)
    require_readers: bool = False


def _is_entry_active(
    milestone: Milestone,
    category_key: str,
    active_milestones: frozenset[Milestone],
    active_categories: frozenset[str],
) -> bool:
    return milestone in active_milestones or category_key in active_categories


@dataclass(frozen=True)
class RegisteredDataset:
    """Pairs an immutable dataset contract descriptor with its module reader & validators."""

    descriptor: ExportDatasetDescriptor
    reader: DatasetReaderPort | None = None
    validators: tuple[DatasetValidatorPort, ...] = ()


@dataclass(frozen=True)
class CatalogCategoryView:
    """Catalog summary for a single export category."""

    key: str
    label: str
    milestone: Milestone
    available: bool
    description: str
    datasets: tuple[ExportDatasetDescriptor, ...]


@dataclass(frozen=True)
class ExportCatalogView:
    """Release-owned catalog metadata exposed to preview and picker consumers."""

    format_version: str
    contract_digest: str
    coverage_scope: CoverageScope
    categories: tuple[CatalogCategoryView, ...]
    outstanding_milestone_b_categories: tuple[str, ...]


def _index_categories(
    categories: Sequence[ExportCategoryDescriptor],
) -> dict[str, ExportCategoryDescriptor]:
    cat_map: dict[str, ExportCategoryDescriptor] = {}
    for cat in categories:
        if cat.key in cat_map:
            raise RegistryValidationError(
                "duplicate_category", f"Duplicate category key '{cat.key}'."
            )
        cat_map[cat.key] = cat
    return cat_map


def _validate_module_ownership(item: ExportDatasetDescriptor) -> None:
    if item.owning_module not in ALLOWED_OWNING_MODULES:
        raise RegistryValidationError(
            "unknown_owning_module",
            f"Dataset '{item.key}' declares unknown owning module '{item.owning_module}'.",
        )
    if not item.required_modules:
        raise RegistryValidationError(
            "empty_required_modules",
            f"Dataset '{item.key}' must declare at least one required module.",
        )
    if not item.source_tables:
        raise RegistryValidationError(
            "empty_source_tables",
            f"Dataset '{item.key}' must declare at least one source table.",
        )
    for mod in item.required_modules:
        if mod not in ALLOWED_REQUIRED_MODULES:
            raise RegistryValidationError(
                "unknown_required_module",
                f"Dataset '{item.key}' declares unknown required module '{mod}'.",
            )


def _validate_single_descriptor(
    item: ExportDatasetDescriptor,
    category_map: Mapping[str, ExportCategoryDescriptor],
) -> None:
    if not _DATASET_KEY_RE.match(item.key):
        raise RegistryValidationError("invalid_dataset_key", f"Invalid key '{item.key}'.")
    if not item.key.startswith(f"{item.category}/"):
        raise RegistryValidationError(
            "category_path_mismatch",
            f"Dataset '{item.key}' must live under category '{item.category}/'.",
        )
    cat = category_map.get(item.category)
    if cat is None:
        raise RegistryValidationError(
            "unknown_category", f"Dataset '{item.key}' references unknown category."
        )
    if cat.milestone != item.milestone:
        raise RegistryValidationError(
            "milestone_mismatch",
            f"Dataset '{item.key}' milestone differs from category '{item.category}'.",
        )
    _validate_module_ownership(item)


def _validate_declared_columns(item: ExportDatasetDescriptor) -> set[str]:
    if not item.fields:
        raise RegistryValidationError("empty_fields", f"Dataset '{item.key}' has no columns.")
    if not item.row_key:
        raise RegistryValidationError("empty_row_key", f"Dataset '{item.key}' has no row key.")
    if not item.order_by:
        raise RegistryValidationError(
            "empty_order_by", f"Dataset '{item.key}' must declare deterministic order_by columns."
        )
    col_names: set[str] = set()
    for col in item.fields:
        if not _COLUMN_NAME_RE.match(col.name):
            raise RegistryValidationError(
                "invalid_column_name",
                f"Dataset '{item.key}' declares invalid column '{col.name}'.",
            )
        if col.name in col_names:
            raise RegistryValidationError(
                "duplicate_column",
                f"Dataset '{item.key}' declares duplicate column '{col.name}'.",
            )
        if col.required_when_parent and col.sensitivity != FieldSensitivity.ORDINARY:
            raise RegistryValidationError(
                "sensitive_parent_column",
                f"Dataset '{item.key}' marks sensitive column '{col.name}' as required_when_parent.",
            )
        col_names.add(col.name)
    return col_names


def _validate_descriptor_fields(item: ExportDatasetDescriptor) -> None:
    col_names = _validate_declared_columns(item)
    for key_col in item.row_key:
        if key_col not in col_names:
            raise RegistryValidationError(
                "undeclared_row_key_column",
                f"Dataset '{item.key}' row_key references undeclared column '{key_col}'.",
            )
    for order_col in item.order_by:
        if order_col not in col_names:
            raise RegistryValidationError(
                "undeclared_order_column",
                f"Dataset '{item.key}' order_by references undeclared column '{order_col}'.",
            )
    if not set(item.row_key).issubset(item.order_by):
        raise RegistryValidationError(
            "order_by_missing_row_key",
            f"Dataset '{item.key}' order_by must include all row_key columns as a tie-breaker.",
        )
    for ref in item.expected_references:
        if ref.column not in col_names:
            raise RegistryValidationError(
                "undeclared_reference_column",
                f"Dataset '{item.key}' reference uses undeclared column '{ref.column}'.",
            )


def _index_descriptors(
    datasets: Sequence[ExportDatasetDescriptor],
    category_map: Mapping[str, ExportCategoryDescriptor],
) -> dict[str, ExportDatasetDescriptor]:
    descriptor_map: dict[str, ExportDatasetDescriptor] = {}
    seen_filenames: set[str] = set()
    for item in datasets:
        if item.key in descriptor_map:
            raise RegistryValidationError(
                "duplicate_dataset_key", f"Duplicate dataset key '{item.key}'."
            )
        normalized_file = item.filename.lower()
        if normalized_file in seen_filenames:
            raise RegistryValidationError(
                "duplicate_filename", f"Duplicate filename '{item.filename}'."
            )
        _validate_single_descriptor(item, category_map)
        _validate_descriptor_fields(item)
        descriptor_map[item.key] = item
        seen_filenames.add(normalized_file)
    return descriptor_map


def _validate_single_dependency(
    item: ExportDatasetDescriptor,
    dep: str,
    descriptors: Mapping[str, ExportDatasetDescriptor],
    active_milestones: frozenset[Milestone],
    active_categories: frozenset[str],
) -> None:
    if dep == item.key:
        raise RegistryValidationError(
            "dependency_cycle", f"Dataset '{item.key}' cannot depend on itself."
        )
    target = descriptors.get(dep)
    if target is None:
        raise RegistryValidationError(
            "unknown_dependency",
            f"Dataset '{item.key}' depends on unknown dataset '{dep}'.",
        )
    if item.milestone == Milestone.A and target.milestone != Milestone.A:
        raise RegistryValidationError(
            "cross_milestone_dependency",
            f"Milestone A dataset '{item.key}' cannot depend on Milestone B '{dep}'.",
        )
    item_active = _is_entry_active(
        item.milestone, item.category, active_milestones, active_categories
    )
    target_active = _is_entry_active(
        target.milestone, target.category, active_milestones, active_categories
    )
    if item_active and not target_active:
        raise RegistryValidationError(
            "inactive_dependency_for_active_milestone",
            f"Active dataset '{item.key}' depends on inactive dataset '{dep}'.",
        )
    if item.required_disclosure is None and target.required_disclosure is not None:
        raise RegistryValidationError(
            "opt_in_dependency_leak",
            f"Non-opt-in dataset '{item.key}' cannot depend on opt-in dataset '{dep}'.",
        )


def _validate_dataset_edges(
    item: ExportDatasetDescriptor,
    descriptors: Mapping[str, ExportDatasetDescriptor],
    active_milestones: frozenset[Milestone],
    active_categories: frozenset[str],
) -> set[str]:
    seen_deps: set[str] = set()
    for dep in item.dependencies:
        if dep in seen_deps:
            raise RegistryValidationError(
                "duplicate_dependency",
                f"Dataset '{item.key}' lists duplicate dependency '{dep}'.",
            )
        _validate_single_dependency(item, dep, descriptors, active_milestones, active_categories)
        seen_deps.add(dep)
    for ref in item.expected_references:
        ref_target = descriptors.get(ref.target_dataset)
        if ref_target is None:
            raise RegistryValidationError(
                "unknown_reference_target",
                f"Dataset '{item.key}' references unknown dataset '{ref.target_dataset}'.",
            )
        if item.milestone == Milestone.A and ref_target.milestone != Milestone.A:
            raise RegistryValidationError(
                "cross_milestone_reference",
                f"Milestone A dataset '{item.key}' cannot reference Milestone B '{ref.target_dataset}'.",
            )
    return seen_deps


def _validate_dependency_graph(
    descriptors: Mapping[str, ExportDatasetDescriptor],
    active_milestones: frozenset[Milestone],
    active_categories: frozenset[str],
) -> None:
    referenced_as_parent: set[str] = set()
    for item in descriptors.values():
        referenced_as_parent.update(
            _validate_dataset_edges(item, descriptors, active_milestones, active_categories)
        )
    for parent_key in referenced_as_parent:
        parent = descriptors[parent_key]
        if not parent.required_only_columns:
            raise RegistryValidationError(
                "missing_parent_columns",
                f"Parent dataset '{parent_key}' must declare required_when_parent columns.",
            )
        if not set(parent.row_key).issubset(parent.required_only_columns):
            raise RegistryValidationError(
                "parent_missing_row_key_columns",
                f"Parent dataset '{parent_key}' must mark all row_key columns required_when_parent.",
            )
    _assert_acyclic(descriptors)


def _assert_acyclic(descriptors: Mapping[str, ExportDatasetDescriptor]) -> None:
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        mark = state.get(node, 0)
        if mark == 1:
            raise RegistryValidationError(
                "dependency_cycle", f"Circular dependency detected involving '{node}'."
            )
        if mark == 2:
            return
        state[node] = 1
        for dep in descriptors[node].dependencies:
            visit(dep)
        state[node] = 2

    for key in descriptors:
        visit(key)


def _validate_bindings(
    descriptors: Mapping[str, ExportDatasetDescriptor],
    config: ExportRegistryConfig,
) -> tuple[dict[str, DatasetReaderPort], dict[str, tuple[DatasetValidatorPort, ...]]]:
    reader_map = dict(config.readers)
    for key in reader_map:
        if key not in descriptors:
            raise RegistryValidationError(
                "unknown_reader_dataset", f"Reader registered for unknown dataset '{key}'."
            )
    for key, item in descriptors.items():
        reader = reader_map.get(key)
        if reader is not None and reader.owning_module != item.owning_module:
            raise RegistryValidationError(
                "reader_owner_mismatch",
                f"Reader for '{key}' belongs to '{reader.owning_module}', expected '{item.owning_module}'.",
            )
        if (
            config.require_readers
            and _is_entry_active(
                item.milestone, item.category, config.active_milestones, config.active_categories
            )
            and reader is None
        ):
            raise RegistryValidationError(
                "missing_reader", f"Active dataset '{key}' is missing its registered reader."
            )
    validator_map = {key: tuple(items) for key, items in config.validators.items()}
    for key in validator_map:
        if key not in descriptors:
            raise RegistryValidationError(
                "unknown_validator_dataset",
                f"Validator registered for unknown dataset '{key}'.",
            )
    return reader_map, validator_map


class ExportRegistry:
    """Validated, immutable release registry for DATA-004 datasets and readers."""

    def __init__(self, config: ExportRegistryConfig | None = None) -> None:
        cfg = config or ExportRegistryConfig()
        cat_map = _index_categories(cfg.categories)
        for cat_key in cfg.active_categories:
            if cat_key not in cat_map:
                raise RegistryValidationError(
                    "unknown_active_category",
                    f"Active category '{cat_key}' is not defined in categories.",
                )
        descriptor_map = _index_descriptors(cfg.datasets, cat_map)
        _validate_dependency_graph(descriptor_map, cfg.active_milestones, cfg.active_categories)
        reader_map, validator_map = _validate_bindings(descriptor_map, cfg)

        self._categories = tuple(sorted(cfg.categories, key=lambda c: c.display_order))
        self._descriptors = descriptor_map
        self._active_milestones = cfg.active_milestones
        self._active_categories = cfg.active_categories
        self._registered = {
            key: RegisteredDataset(
                descriptor=item,
                reader=reader_map.get(key),
                validators=validator_map.get(key, ()),
            )
            for key, item in descriptor_map.items()
        }
        active_descriptors = tuple(
            item
            for item in cfg.datasets
            if _is_entry_active(
                item.milestone, item.category, cfg.active_milestones, cfg.active_categories
            )
        )
        self._contract_digest = frozen_contract_digest(active_descriptors)

    @property
    def active_milestones(self) -> frozenset[Milestone]:
        return self._active_milestones

    @property
    def active_categories(self) -> frozenset[str]:
        return self._active_categories

    @property
    def contract_digest(self) -> str:
        return self._contract_digest

    @property
    def coverage_scope(self) -> CoverageScope:
        all_active = all(
            _is_entry_active(
                cat.milestone, cat.key, self._active_milestones, self._active_categories
            )
            for cat in self._categories
        )
        return (
            CoverageScope.FULL_RECORDS
            if Milestone.B in self._active_milestones or all_active
            else CoverageScope.CORE_RECORDS
        )

    def get(self, key: str) -> RegisteredDataset:
        if key not in self._registered:
            raise KeyError(f"Unknown export dataset '{key}'.")
        return self._registered[key]

    def descriptors(self, *, active_only: bool = True) -> tuple[ExportDatasetDescriptor, ...]:
        if not active_only:
            return tuple(self._descriptors.values())
        return tuple(
            item
            for item in self._descriptors.values()
            if _is_entry_active(
                item.milestone, item.category, self._active_milestones, self._active_categories
            )
        )

    def default_selection_keys(self) -> tuple[str, ...]:
        """Return default all-available non-opt-in selectable dataset keys."""
        return tuple(
            item.key
            for item in self._descriptors.values()
            if _is_entry_active(
                item.milestone, item.category, self._active_milestones, self._active_categories
            )
            and item.selectable
            and item.required_disclosure is None
        )

    def expand_category(self, category_key: str) -> tuple[str, ...]:
        """Return available non-sensitive selectable dataset keys for a category."""
        cat = next((c for c in self._categories if c.key == category_key), None)
        if cat is None:
            raise ExportPlanError(
                "unknown_category",
                f"Unknown export category '{category_key}'.",
                {"category": category_key},
            )
        if not _is_entry_active(
            cat.milestone, cat.key, self._active_milestones, self._active_categories
        ):
            raise ExportPlanError(
                "unavailable_category",
                f"Category '{category_key}' is not available in this release.",
                {"category": category_key},
            )
        return tuple(
            item.key
            for item in self._descriptors.values()
            if item.category == category_key
            and item.selectable
            and item.required_disclosure is None
        )

    def catalog(self) -> ExportCatalogView:
        """Build catalog metadata including visible Milestone B outstanding coverage."""
        cat_views: list[CatalogCategoryView] = []
        outstanding: list[str] = []
        for cat in self._categories:
            available = _is_entry_active(
                cat.milestone, cat.key, self._active_milestones, self._active_categories
            )
            if not available:
                outstanding.append(cat.key)
            items = tuple(
                item
                for item in self._descriptors.values()
                if item.category == cat.key and item.selectable
            )
            cat_views.append(
                CatalogCategoryView(
                    key=cat.key,
                    label=cat.label,
                    milestone=cat.milestone,
                    available=available,
                    description=cat.description,
                    datasets=items,
                )
            )
        return ExportCatalogView(
            format_version=FORMAT_VERSION,
            contract_digest=self._contract_digest,
            coverage_scope=self.coverage_scope,
            categories=tuple(cat_views),
            outstanding_milestone_b_categories=tuple(outstanding),
        )

    def plan_selection(
        self,
        requested_keys: Sequence[str],
        *,
        disclosures: DisclosureOptions | None = None,
        read_blocked_modules: frozenset[str] = frozenset(),
    ) -> NormalizedExportPlan:
        """Normalize, validate and freeze an operator export selection."""
        context = SelectionPlanContext(
            categories=self._categories,
            descriptors=self._descriptors,
            active_milestones=self._active_milestones,
            active_categories=self._active_categories,
            contract_digest=self._contract_digest,
            read_blocked_modules=read_blocked_modules,
        )
        return build_normalized_plan(
            requested_keys,
            disclosures or DisclosureOptions(),
            context,
        )

    def _transitive_dependencies(self, key: str) -> frozenset[str]:
        visited: set[str] = set()
        stack = list(self._descriptors[key].dependencies)
        while stack:
            dep = stack.pop()
            if dep not in visited:
                visited.add(dep)
                stack.extend(self._descriptors[dep].dependencies)
        return frozenset(visited)

    def execution_order(self, dataset_keys: Sequence[str]) -> tuple[str, ...]:
        """Return dataset keys ordered children-before-parents across transitive dependencies."""
        unique_keys: list[str] = []
        seen: set[str] = set()
        for key in dataset_keys:
            if key not in self._descriptors:
                raise ExportPlanError(
                    "unknown_dataset",
                    f"Dataset '{key}' is not part of contract {FORMAT_VERSION}.",
                    {"dataset": key},
                )
            if key not in seen:
                unique_keys.append(key)
                seen.add(key)

        ancestors = {key: self._transitive_dependencies(key) for key in unique_keys}
        visited: set[str] = set()
        order: list[str] = []

        def visit(node: str) -> None:
            if node in visited:
                return
            visited.add(node)
            for other in unique_keys:
                if node in ancestors[other]:
                    visit(other)
            order.append(node)

        for key in unique_keys:
            visit(key)
        return tuple(order)
