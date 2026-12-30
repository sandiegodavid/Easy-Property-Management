"""Single-query 409 optimistic-concurrency attribution from audit_events + member profiles."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

_UUID_SEGMENT = r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"

_PATH_ENTITY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"^/api/properties/{_UUID_SEGMENT}(?:/|$)"), "property"),
    (re.compile(rf"^/api/spaces/{_UUID_SEGMENT}(?:/|$)"), "space"),
    (re.compile(rf"^/api/parties/{_UUID_SEGMENT}(?:/|$)"), "party"),
    (re.compile(rf"^/api/tenants/{_UUID_SEGMENT}(?:/|$)"), "tenant_profile"),
    (re.compile(rf"^/api/providers/{_UUID_SEGMENT}(?:/|$)"), "provider_profile"),
    (re.compile(rf"^/api/provider-categories/{_UUID_SEGMENT}(?:/|$)"), "provider_category"),
    (re.compile(rf"^/api/leases/{_UUID_SEGMENT}(?:/|$)"), "lease"),
    (re.compile(rf"^/api/termination-cases/{_UUID_SEGMENT}(?:/|$)"), "lease_termination_case"),
    (re.compile(rf"^/api/tasks/{_UUID_SEGMENT}(?:/|$)"), "task"),
    (re.compile(rf"^/api/communications/{_UUID_SEGMENT}(?:/|$)"), "communication"),
    (re.compile(rf"^/api/maintenance-issues/{_UUID_SEGMENT}(?:/|$)"), "maintenance_issue"),
    (
        re.compile(rf"^/api/maintenance-appointments/{_UUID_SEGMENT}(?:/|$)"),
        "maintenance_appointment",
    ),
    (re.compile(rf"^/api/maintenance-quotes/{_UUID_SEGMENT}(?:/|$)"), "maintenance_quote"),
    (
        re.compile(rf"^/api/maintenance-assignments/{_UUID_SEGMENT}(?:/|$)"),
        "maintenance_assignment",
    ),
    (
        re.compile(rf"^/api/maintenance-cost-contexts/{_UUID_SEGMENT}(?:/|$)"),
        "maintenance_cost_context",
    ),
    (
        re.compile(rf"^/api/maintenance-expense-links/{_UUID_SEGMENT}(?:/|$)"),
        "maintenance_expense_link",
    ),
    (re.compile(rf"^/api/condition-reports/{_UUID_SEGMENT}(?:/|$)"), "condition_report"),
    (re.compile(rf"^/api/condition-observations/{_UUID_SEGMENT}(?:/|$)"), "condition_observation"),
    (
        re.compile(rf"^/api/condition-checklist-templates/{_UUID_SEGMENT}(?:/|$)"),
        "condition_checklist_template",
    ),
    (re.compile(rf"^/api/rent-expectations/{_UUID_SEGMENT}(?:/|$)"), "rent_expectation"),
    (re.compile(rf"^/api/rent-receipts/{_UUID_SEGMENT}(?:/|$)"), "rent_receipt"),
    (re.compile(rf"^/api/prepaid-checks/{_UUID_SEGMENT}(?:/|$)"), "prepaid_check"),
    (re.compile(rf"^/api/late-fee-assessments/{_UUID_SEGMENT}(?:/|$)"), "late_fee_assessment"),
    (re.compile(rf"^/api/late-fee-receipts/{_UUID_SEGMENT}(?:/|$)"), "late_fee_receipt"),
    (re.compile(rf"^/api/expenses/{_UUID_SEGMENT}(?:/|$)"), "expense"),
    (re.compile(rf"^/api/expense-refunds/{_UUID_SEGMENT}(?:/|$)"), "expense_refund"),
    (re.compile(rf"^/api/expense-categories/{_UUID_SEGMENT}(?:/|$)"), "expense_category"),
    (re.compile(rf"^/api/security-deposits/{_UUID_SEGMENT}(?:/|$)"), "security_deposit_account"),
    (
        re.compile(rf"^/api/security-deposit-settlements/{_UUID_SEGMENT}(?:/|$)"),
        "security_deposit_settlement",
    ),
    (
        re.compile(rf"^/api/security-deposit-receipts/{_UUID_SEGMENT}(?:/|$)"),
        "security_deposit_receipt",
    ),
    (
        re.compile(rf"^/api/security-deposit-deductions/{_UUID_SEGMENT}(?:/|$)"),
        "security_deposit_deduction",
    ),
    (
        re.compile(rf"^/api/security-deposit-credits/{_UUID_SEGMENT}(?:/|$)"),
        "security_deposit_credit",
    ),
    (
        re.compile(rf"^/api/security-deposit-refunds/{_UUID_SEGMENT}(?:/|$)"),
        "security_deposit_refund",
    ),
    (re.compile(rf"^/api/owner-rent-reports/{_UUID_SEGMENT}(?:/|$)"), "owner_rent_report"),
    (re.compile(rf"^/api/owner-concerns/{_UUID_SEGMENT}(?:/|$)"), "owner_concern"),
    (re.compile(rf"^/api/intake/sources/{_UUID_SEGMENT}(?:/|$)"), "intake_source"),
    (re.compile(rf"^/api/files/{_UUID_SEGMENT}(?:/|$)"), "file"),
    (re.compile(rf"^/api/file-links/{_UUID_SEGMENT}(?:/|$)"), "file_link"),
    (re.compile(rf"^/api/operator/recovery/{_UUID_SEGMENT}(?:/|$)"), "operator_recovery"),
    (re.compile(rf"^/api/ai/drafts/{_UUID_SEGMENT}(?:/|$)"), "ai_draft"),
)

_conflict_db_path: ContextVar[Path | None] = ContextVar("conflict_db_path", default=None)
_conflict_request_path: ContextVar[str | None] = ContextVar("conflict_request_path", default=None)


@contextmanager
def conflict_database_scope(database_path: Path, *, request_path: str | None = None):
    """Bind the active business SQLite path & request path for 409 conflict attribution."""
    db_token = _conflict_db_path.set(database_path)
    path_token = _conflict_request_path.set(request_path)
    try:
        yield
    finally:
        _conflict_request_path.reset(path_token)
        _conflict_db_path.reset(db_token)


def current_conflict_database_path() -> Path | None:
    return _conflict_db_path.get()


def infer_conflict_entity(request_path: str | None = None) -> tuple[str | None, str | None]:
    path = request_path if request_path is not None else _conflict_request_path.get()
    if not path:
        return None, None
    for pattern, entity_type in _PATH_ENTITY_PATTERNS:
        match = pattern.match(path)
        if match is not None:
            return entity_type, match.group(1)
    return None, None


def resolve_conflict_attribution(
    entity_type: str | None = None,
    entity_id: str | None = None,
    *,
    database_path: Path | None = None,
) -> dict[str, str]:
    """Return optional lastUpdatedByDisplayName & lastUpdatedAt in 1 indexed read."""
    path = database_path or _conflict_db_path.get()
    if not entity_type or not entity_id:
        inferred_type, inferred_id = infer_conflict_entity()
        entity_type = entity_type or inferred_type
        entity_id = entity_id or inferred_id
    if path is None or not entity_type or not entity_id or not path.exists():
        return {}
    uri = f"{path.resolve().as_uri()}?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                "SELECT a.occurred_at, p.display_name "
                "FROM audit_events a "
                "LEFT JOIN workspace_member_profiles p ON p.member_id = a.actor_reference "
                "WHERE a.entity_type = ? AND a.entity_id = ? "
                "ORDER BY a.occurred_at DESC, a.id DESC LIMIT 1",
                (entity_type, entity_id),
            ).fetchone()
    except sqlite3.Error:
        return {}
    if row is None:
        return {}
    result: dict[str, str] = {}
    if row["display_name"]:
        result["lastUpdatedByDisplayName"] = str(row["display_name"])
    if row["occurred_at"]:
        result["lastUpdatedAt"] = str(row["occurred_at"])
    return result
