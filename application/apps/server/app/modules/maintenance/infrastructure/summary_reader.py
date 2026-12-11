"""Issue-owned bounded summaries and metadata-only context references."""

from sqlalchemy import select
from app.modules.maintenance.infrastructure.sqlalchemy_models import (
    MaintenanceIssueExpenseLinkModel,
    MaintenanceIssueModel,
)
from app.platform.sql_context_reads import bounded_page


class SQLiteIssueSummaryReader:
    def locations(self):
        issue = MaintenanceIssueModel.__table__
        return select(issue.c.id.label("issue_id"), issue.c.property_id).subquery("issue_locations")

    def page(self, connection, scope, window):
        issue = MaintenanceIssueModel.__table__
        selection = select(
            issue.c.id,
            issue.c.property_id,
            issue.c.space_id,
            issue.c.summary,
            issue.c.status,
            issue.c.priority,
            issue.c.category,
            issue.c.reported_at_utc.label("sort_key"),
        ).where(issue.c.property_id.in_(select(scope.properties.c.property_id)))
        if not window.include_history:
            selection = selection.where(issue.c.status.in_(("open", "in_progress")))
        return bounded_page(connection, selection, window, descending=True)


def active_issue_links_for_expense(expense_id):
    return select(MaintenanceIssueExpenseLinkModel.id).where(
        MaintenanceIssueExpenseLinkModel.expense_id == expense_id,
        MaintenanceIssueExpenseLinkModel.archived_at.is_(None),
    )


def open_issues_for_observations(connection, observation_ids):
    rows = connection.execute(
        select(MaintenanceIssueModel.inspection_observation_id, MaintenanceIssueModel.id)
        .where(
            MaintenanceIssueModel.inspection_observation_id.in_(observation_ids),
            MaintenanceIssueModel.status.in_(("open", "in_progress")),
        )
        .order_by(MaintenanceIssueModel.created_at.desc(), MaintenanceIssueModel.id)
    )
    issues = {}
    for observation_id, record_id in rows:
        issues.setdefault(observation_id, record_id)
    return issues
