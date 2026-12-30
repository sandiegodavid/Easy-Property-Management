"""Logical records only. The projections never resolve a storage path or object."""

from app.modules.exports.application.operational_reader import OperationalReader
from app.modules.files.application.upload_verifier import recorded_media_category


def _current(table, field):
    return f"NOT EXISTS (SELECT 1 FROM {table} n WHERE n.{field}=t.id)"


_TARGETS = {
    "lease": ("leases", "leases", "1"),
    "lease_termination_case": ("leases", "lease_termination_cases", "1"),
    "expense": ("finance", "expenses", "t.voided_at IS NULL"),
    "security_deposit_receipt": ("finance", "security_deposit_receipts", "t.voided_at IS NULL"),
    "security_deposit_refund": ("finance", "security_deposit_refunds", "t.voided_at IS NULL"),
    "security_deposit_settlement": (
        "finance",
        "security_deposit_settlements",
        "t.status IN ('approved','completed') AND t.approved_at IS NOT NULL AND t.voided_at IS NULL",
    ),
    "security_deposit_deduction": (
        "finance",
        "security_deposit_deductions",
        "EXISTS (SELECT 1 FROM security_deposit_settlements s WHERE s.id=t.settlement_id AND s.status IN ('approved','completed') AND s.approved_at IS NOT NULL AND s.voided_at IS NULL)",
    ),
    "maintenance_issue": ("maintenance", "maintenance_issues", "1"),
    "maintenance_appointment": ("maintenance", "maintenance_appointments", "1"),
    "maintenance_quote": (
        "maintenance",
        "maintenance_quotes",
        _current("maintenance_quotes", "replaces_quote_id"),
    ),
    "maintenance_assignment": (
        "maintenance",
        "maintenance_assignments",
        _current("maintenance_assignments", "replaces_assignment_id"),
    ),
    "maintenance_work_journal_entry": (
        "maintenance",
        "maintenance_work_journal_entries",
        _current("maintenance_work_journal_entries", "corrects_entry_id"),
    ),
    "maintenance_cost_context": (
        "maintenance",
        "maintenance_cost_contexts",
        "t.voided_at IS NULL AND "
        + _current("maintenance_cost_contexts", "replaces_cost_context_id"),
    ),
    "condition_observation": (
        "inspections",
        "condition_observations",
        "EXISTS (SELECT 1 FROM condition_areas a JOIN condition_reports r ON r.id=a.condition_report_id WHERE a.id=t.condition_area_id AND r.status IN ('draft','finalized'))",
    ),
    "owner_concern": (
        "owner_management",
        "owner_concerns",
        _current("owner_concerns", "replaces_concern_id"),
    ),
    "owner_rent_report": (
        "owner_accounting",
        "owner_rent_reports",
        _current("owner_rent_reports", "replaces_report_id")
        + " AND t.status='verified' AND EXISTS (SELECT 1 FROM rent_receipts rr WHERE rr.id=t.verified_receipt_id AND rr.voided_at IS NULL)",
    ),
}


def _allowed(ctx, policies):
    branches = []
    for kind, (module, table, current) in _TARGETS.items():
        if module in ctx.read_blocked_modules or (
            kind == "owner_rent_report" and "finance" in ctx.read_blocked_modules
        ):
            continue
        # Only application-defined policy constants enter the SQL expression.
        purposes = sorted(policies.get(kind).allowed_purposes(kind))
        if not purposes or not all(p.replace("_", "").isalnum() for p in purposes):
            continue
        values = ", ".join(f"'{p}'" for p in purposes)
        branches.append(
            f"WHEN '{kind}' THEN l.purpose IN ({values}) AND EXISTS (SELECT 1 FROM {table} t WHERE t.id=l.entity_id AND {current})"
        )
    return f"CASE l.entity_type {' '.join(branches)} ELSE 0 END" if branches else "0"


class MetadataReader(OperationalReader):
    def _project(self, raw):
        return super()._project(
            {
                **raw,
                "media_type": raw["media_type"].partition(";")[0].strip().lower(),
                "category": recorded_media_category(raw["media_type"], raw["original_filename"]),
            }
        )


def build_document_export_readers(policies):
    def metadata(ctx):
        return f"""SELECT f.id file_id,f.media_type,f.size_bytes,f.created_at uploaded_at_utc,
        COALESCE(s.storage_state,'unknown') availability_at_export,f.original_name original_filename
        FROM file_records f LEFT JOIN file_content_locations s ON s.file_id=f.id
        LEFT JOIN (SELECT l.file_id, MAX({_allowed(ctx, policies)}) eligible
                   FROM file_links l GROUP BY l.file_id) links ON links.file_id=f.id
        WHERE links.file_id IS NULL OR links.eligible=1"""

    def links(ctx):
        return f"""SELECT l.id link_id,l.file_id,l.entity_type,l.entity_id,l.purpose,l.archived_at archived_at_utc
        FROM file_links l WHERE {_allowed(ctx, policies)}"""

    return {
        "documents/files": MetadataReader("documents/files", metadata),
        "documents/file_links": OperationalReader("documents/file_links", links),
    }
