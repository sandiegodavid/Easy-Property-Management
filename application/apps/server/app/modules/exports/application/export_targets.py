"""Closed set of business targets shared by operational export edges."""


def communication_statuses(ctx):
    if ctx.disclosures.include_unsent_communication_drafts:
        return "('recorded','draft')"
    return "('recorded')"


def permitted_target(ctx, kind, identifier):
    conditions = {
        "party": ("parties", "parties", "1"),
        "property": ("portfolio", "properties", "1"),
        "space": ("portfolio", "spaces", "1"),
        "lease": ("leases", "leases", "1"),
        "rent_expectation": ("finance", "rent_expectations", "1"),
        "rent_receipt": ("finance", "rent_receipts", "1"),
        "expense": ("finance", "expenses", "1"),
        "prepaid_check": ("finance", "prepaid_checks", "t.status != 'replaced'"),
        "renewal_option": ("leases", "lease_renewal_options", "1"),
        "task": ("tasks", "tasks", "t.deleted_at_utc IS NULL"),
        "maintenance_issue": ("maintenance", "maintenance_issues", "1"),
        "owner_concern": (
            "owner_management",
            "owner_concerns",
            "NOT EXISTS (SELECT 1 FROM owner_concerns n WHERE n.replaces_concern_id=t.id)",
        ),
        "communication": (
            "communications",
            "communications",
            f"t.status IN {communication_statuses(ctx)}",
        ),
        "condition_observation": (
            "inspections",
            "condition_observations",
            "EXISTS (SELECT 1 FROM condition_areas a JOIN condition_reports r ON r.id=a.condition_report_id WHERE a.id=t.condition_area_id AND r.status IN ('draft','finalized'))",
        ),
    }
    branches = [
        f"WHEN '{name}' THEN EXISTS (SELECT 1 FROM {table} t WHERE t.id={identifier} AND {predicate})"
        for name, (module, table, predicate) in conditions.items()
        if module not in ctx.read_blocked_modules
    ]
    return f"CASE {kind} {' '.join(branches)} ELSE 0 END" if branches else "0"
