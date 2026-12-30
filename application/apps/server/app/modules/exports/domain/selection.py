"""Pure selection graph expansion, disclosure validation and Tier 2 withholding."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json

from app.modules.exports.domain.models import (
    FORMAT_VERSION,
    BlockedDatasetPlan,
    CoverageScope,
    DisclosureFlag,
    DisclosureOptions,
    ExportCategoryDescriptor,
    ExportDatasetDescriptor,
    ExportPlanError,
    Milestone,
    NormalizedExportPlan,
    SelectionOrigin,
)


@dataclass(frozen=True)
class SelectionPlanContext:
    """Immutable release context needed to validate and freeze a selection plan."""

    categories: tuple[ExportCategoryDescriptor, ...]
    descriptors: Mapping[str, ExportDatasetDescriptor]
    active_milestones: frozenset[Milestone]
    contract_digest: str
    read_blocked_modules: frozenset[str] = frozenset()
    active_categories: frozenset[str] = frozenset()


def _is_dataset_active(
    descriptor: ExportDatasetDescriptor,
    context: SelectionPlanContext,
) -> bool:
    return (
        descriptor.milestone in context.active_milestones
        or descriptor.category in context.active_categories
    )


def _is_category_active(
    category: ExportCategoryDescriptor,
    context: SelectionPlanContext,
) -> bool:
    return (
        category.milestone in context.active_milestones or category.key in context.active_categories
    )


@dataclass(frozen=True)
class SelectionDigestInputs:
    """Canonical inputs bound into a plan's selection_digest."""

    contract_digest: str
    requested_datasets: tuple[str, ...]
    selected_datasets: tuple[str, ...]
    required_datasets: tuple[str, ...]
    blocked_datasets: tuple[BlockedDatasetPlan, ...]
    disclosures: DisclosureOptions


def compute_selection_digest(inputs: SelectionDigestInputs) -> str:
    """Compute a canonical SHA-256 digest binding the frozen plan, blocked state and disclosures."""
    payload = {
        "format_version": FORMAT_VERSION,
        "contract_digest": inputs.contract_digest,
        "requested_datasets": list(inputs.requested_datasets),
        "selected_datasets": list(inputs.selected_datasets),
        "required_datasets": list(inputs.required_datasets),
        "blocked_datasets": [
            {
                "dataset_key": item.dataset_key,
                "reason_code": item.reason_code,
                "blocked_by_module": item.blocked_by_module,
                "blocked_by_dependency": item.blocked_by_dependency,
            }
            for item in inputs.blocked_datasets
        ],
        "disclosures": inputs.disclosures.to_dict(),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def expand_required_dependencies(
    selected_keys: Iterable[str],
    descriptors: Mapping[str, ExportDatasetDescriptor],
) -> frozenset[str]:
    """Walk required parent edges only, returning minimal auto-included dependency keys."""
    selected = frozenset(selected_keys)
    visited: set[str] = set()
    stack = list(selected)
    while stack:
        key = stack.pop()
        for dep in descriptors[key].dependencies:
            if dep not in visited:
                visited.add(dep)
                stack.append(dep)
    return frozenset(visited - selected)


def applicable_disclosures_for_selection(
    selected_keys: Iterable[str],
    descriptors: Mapping[str, ExportDatasetDescriptor],
) -> tuple[DisclosureFlag, ...]:
    """Return disclosure switches applicable to the runnable selected datasets."""
    selected = tuple(descriptors[key] for key in selected_keys)
    applicable: list[DisclosureFlag] = []
    if any(item.has_private_fields for item in selected):
        applicable.append(DisclosureFlag.PRIVATE_NOTES)
    if any(item.has_communication_content_fields for item in selected):
        applicable.append(DisclosureFlag.COMMUNICATION_CONTENT)
    if any(item.supports_unsent_drafts for item in selected):
        applicable.append(DisclosureFlag.UNSENT_COMMUNICATION_DRAFTS)
    if any(item.required_disclosure == DisclosureFlag.PROVIDER_REFERENCES for item in selected):
        applicable.append(DisclosureFlag.PROVIDER_REFERENCES)
    return tuple(applicable)


def _validate_single_key(
    key: str,
    context: SelectionPlanContext,
    disclosures: DisclosureOptions,
) -> None:
    descriptor = context.descriptors.get(key)
    if descriptor is None:
        raise ExportPlanError(
            "unknown_dataset",
            f"Dataset '{key}' is not part of contract {FORMAT_VERSION}.",
            {"dataset": key},
        )
    if not _is_dataset_active(descriptor, context):
        raise ExportPlanError(
            "unavailable_dataset",
            f"Dataset '{key}' is not available in this release.",
            {"dataset": key, "milestone": descriptor.milestone.value},
        )
    if not descriptor.selectable:
        raise ExportPlanError(
            "dataset_not_selectable",
            f"Dataset '{key}' is included automatically only when referenced.",
            {"dataset": key},
        )
    if descriptor.required_disclosure and not disclosures.is_enabled(
        descriptor.required_disclosure
    ):
        raise ExportPlanError(
            "disclosure_required",
            f"Dataset '{key}' requires opt-in '{descriptor.required_disclosure.value}'.",
            {"dataset": key, "disclosure": descriptor.required_disclosure.value},
        )


def _validate_requested_keys(
    requested_keys: Sequence[str],
    context: SelectionPlanContext,
    disclosures: DisclosureOptions,
) -> set[str]:
    if not requested_keys:
        raise ExportPlanError("empty_selection", "Select at least one dataset to export.")
    seen: set[str] = set()
    for key in requested_keys:
        if key in seen:
            raise ExportPlanError(
                "duplicate_dataset",
                f"Dataset '{key}' was requested more than once.",
                {"dataset": key},
            )
        _validate_single_key(key, context, disclosures)
        seen.add(key)
    return seen


def _validate_disclosures(
    disclosures: DisclosureOptions,
    applicable: tuple[DisclosureFlag, ...],
) -> None:
    applicable_set = frozenset(applicable)
    for flag in disclosures.active_flags():
        if flag not in applicable_set:
            raise ExportPlanError(
                "inapplicable_disclosure",
                f"Disclosure option '{flag.value}' does not apply to the chosen datasets.",
                {"disclosure": flag.value},
            )


def _find_blocked_reason(
    key: str,
    descriptors: Mapping[str, ExportDatasetDescriptor],
    read_blocked_modules: frozenset[str],
    memo: dict[str, tuple[str | None, str | None]],
) -> tuple[str | None, str | None]:
    if key in memo:
        return memo[key]
    descriptor = descriptors[key]
    for module_name in descriptor.required_modules:
        if module_name in read_blocked_modules:
            memo[key] = (module_name, None)
            return memo[key]
    for dep in descriptor.dependencies:
        dep_mod, _ = _find_blocked_reason(dep, descriptors, read_blocked_modules, memo)
        if dep_mod is not None:
            memo[key] = (dep_mod, dep)
            return memo[key]
    memo[key] = (None, None)
    return memo[key]


def _resolve_blocked_datasets(
    canonical_order: tuple[str, ...],
    selected_set: set[str],
    context: SelectionPlanContext,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[BlockedDatasetPlan, ...]]:
    memo: dict[str, tuple[str | None, str | None]] = {}
    runnable_selected: list[str] = []
    blocked: list[BlockedDatasetPlan] = []
    for key in canonical_order:
        if key not in selected_set:
            continue
        blocked_mod, blocked_dep = _find_blocked_reason(
            key, context.descriptors, context.read_blocked_modules, memo
        )
        if blocked_mod is None:
            runnable_selected.append(key)
        else:
            reason = (
                "required_dependency_blocked"
                if blocked_dep is not None
                else "source_module_read_blocked"
            )
            blocked.append(
                BlockedDatasetPlan(
                    dataset_key=key,
                    selection_origin=SelectionOrigin.SELECTED,
                    reason_code=reason,
                    blocked_by_module=blocked_mod,
                    blocked_by_dependency=blocked_dep,
                )
            )
    # Recompute required dependencies ONLY from runnable selected datasets so blocked
    # selections never leave orphan helper tables behind.
    required_set = expand_required_dependencies(runnable_selected, context.descriptors)
    runnable_required = tuple(key for key in canonical_order if key in required_set)
    return tuple(runnable_selected), runnable_required, tuple(blocked)


def build_normalized_plan(
    requested_keys: Sequence[str],
    disclosures: DisclosureOptions,
    context: SelectionPlanContext,
) -> NormalizedExportPlan:
    """Validate and freeze an operator export selection into a deterministic plan."""
    selected_set = _validate_requested_keys(requested_keys, context, disclosures)
    canonical_order = tuple(
        key for key, item in context.descriptors.items() if _is_dataset_active(item, context)
    )
    ordered_requested = tuple(key for key in canonical_order if key in selected_set)

    # Resolve Tier 2 read_blocked withholding before determining applicable disclosures
    # so blocked datasets never advertise or accept disclosures with zero runnable targets.
    runnable_selected, runnable_required, blocked = _resolve_blocked_datasets(
        canonical_order, selected_set, context
    )
    applicable = applicable_disclosures_for_selection(runnable_selected, context.descriptors)
    _validate_disclosures(disclosures, applicable)

    included_set = set(runnable_selected) | set(runnable_required)
    blocked_keys = {item.dataset_key for item in blocked}
    excluded = tuple(
        key for key in canonical_order if key not in included_set and key not in blocked_keys
    )
    outstanding_b = tuple(
        cat.key for cat in context.categories if not _is_category_active(cat, context)
    )
    coverage_scope = (
        CoverageScope.FULL_RECORDS
        if Milestone.B in context.active_milestones or not outstanding_b
        else CoverageScope.CORE_RECORDS
    )
    selection_digest = compute_selection_digest(
        SelectionDigestInputs(
            contract_digest=context.contract_digest,
            requested_datasets=ordered_requested,
            selected_datasets=runnable_selected,
            required_datasets=runnable_required,
            blocked_datasets=blocked,
            disclosures=disclosures,
        )
    )
    return NormalizedExportPlan(
        format_version=FORMAT_VERSION,
        contract_digest=context.contract_digest,
        coverage_scope=coverage_scope,
        selected_datasets=runnable_selected,
        required_datasets=runnable_required,
        excluded_datasets=excluded,
        blocked_datasets=blocked,
        disclosures=disclosures,
        applicable_disclosures=applicable,
        selection_digest=selection_digest,
        outstanding_milestone_b_categories=outstanding_b,
    )
