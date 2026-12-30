"""Frozen v1.0 workspace CSV export contract composition and digest helpers."""

from __future__ import annotations

from collections.abc import Iterable
import hashlib
import json

from app.modules.exports.domain.contract_v1_core import CORE_CATEGORIES_V1, CORE_DATASETS_V1
from app.modules.exports.domain.contract_v1_operations import (
    OPERATIONS_CATEGORIES_V1,
    OPERATIONS_DATASETS_V1,
)
from app.modules.exports.domain.models import (
    FORMAT_VERSION,
    ExportCategoryDescriptor,
    ExportDatasetDescriptor,
)

SUMMARY_FILENAME = "export_summary.csv"
README_FILENAME = "README.txt"
SUMMARY_COLUMNS: tuple[str, ...] = (
    "dataset",
    "category",
    "selection",
    "status",
    "row_count",
    "file",
    "reason_code",
    "warning_count",
)

# Canonical owning server modules permitted to own export datasets.
ALLOWED_OWNING_MODULES: frozenset[str] = frozenset(
    {
        "portfolio",
        "parties",
        "tenants",
        "vendors",
        "leases",
        "finance",
        "owner_accounting",
        "owner_management",
        "maintenance",
        "inspections",
        "tasks",
        "communications",
        "files",
        "operator",
    }
)

# Canonical Tier 2 module integrity keys referenced by dataset required_modules.
ALLOWED_REQUIRED_MODULES: frozenset[str] = ALLOWED_OWNING_MODULES | frozenset({"operator_coverage"})

REQUIRED_DISCLAIMER = (
    "This export contains the current recorded state of your selected business records at the "
    "time shown. It may include archived records, completed work and previously recorded "
    "transactions. Previous record versions, change history, audit logs, attachment contents, "
    "credentials and internal system data are excluded. Financial information is consolidated "
    "for spreadsheet analysis. This export cannot restore your workspace or reproduce every "
    "underlying business relationship. Use the encrypted workspace backup for complete recovery. "
    "The downloaded ZIP is not password-protected. Store it securely."
)

MONEY_DISCLAIMER = (
    "Scheduled amounts and estimates are not income, corrections can restate earlier periods, "
    "and these figures do not establish a bank balance, profit, tax position or an owner's "
    "entitlement."
)

PERSONAL_DATA_WARNING = (
    "Ordinary names, addresses and selected contact details are personal data even with every "
    "optional switch off. Free text may still contain personal information."
)

CATEGORIES_V1: tuple[ExportCategoryDescriptor, ...] = CORE_CATEGORIES_V1 + OPERATIONS_CATEGORIES_V1
DATASETS_V1: tuple[ExportDatasetDescriptor, ...] = CORE_DATASETS_V1 + OPERATIONS_DATASETS_V1


def frozen_contract_digest(datasets: Iterable[ExportDatasetDescriptor]) -> str:
    """Compute a deterministic SHA-256 hex digest over the frozen contract descriptors."""
    payload = {
        "format_version": FORMAT_VERSION,
        "summary_columns": list(SUMMARY_COLUMNS),
        "datasets": [item.to_contract_dict() for item in datasets],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
