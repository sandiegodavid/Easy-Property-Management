"""Compose DASH source readers without opening or initializing a workspace."""

from app.bootstrap.operator_coverage import compose_coverage_sources
from app.modules.audit.infrastructure.read_marker import SQLiteAuditReadMarker
from app.modules.communications.infrastructure.task_attention_locations import (
    SQLiteCommunicationTaskLocations,
)
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.finance.infrastructure.attention_reader import SQLiteRentAttentionReader
from app.modules.finance.infrastructure.deposit_attention_reader import SQLiteDepositAttentionReader
from app.modules.finance.infrastructure.late_fee_attention_reader import (
    SQLiteLateFeeAttentionReader,
)
from app.modules.finance.infrastructure.money_context_reader import SQLiteMoneyContextReader
from app.modules.finance.infrastructure.task_attention_locations import (
    SQLiteFinanceTaskLocations,
    SQLitePrepaidCheckReminderTitles,
)
from app.modules.inspections.infrastructure.attention_reader import (
    SQLiteInspectionAttentionReader,
)
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.leases.infrastructure.attention_reader import SQLiteLeaseAttentionReader
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.infrastructure.location_relation import SQLiteLeaseLocationRelation
from app.modules.maintenance.infrastructure.attention_reader import (
    SQLiteIssueTaskLocations,
    SQLiteMaintenanceAttentionReader,
)
from app.modules.operator.application.home_ports import HomeSources
from app.modules.operator.infrastructure.coverage_attention_reader import (
    SQLiteCoverageAttentionReader,
)
from app.modules.operator.infrastructure.home_task_relations import HomeTaskRelations
from app.modules.owner_accounting.infrastructure.attention_reader import (
    SQLiteOwnerReportAttentionReader,
)
from app.modules.owner_management.infrastructure.attention_reader import (
    SQLiteConcernTaskLocations,
    SQLiteOwnerConcernAttentionReader,
)
from app.modules.portfolio.infrastructure.attention_reader import SQLitePortfolioAttentionReader
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.location_relations import SQLitePortfolioLocationRelations
from app.modules.tasks.infrastructure.attention_reader import SQLiteTaskAttentionReader


def compose_task_locations():
    locations = SQLitePortfolioLocationRelations()
    leases = SQLiteLeaseLocationRelation(locations)
    issues = SQLiteIssueTaskLocations(locations)
    concerns = SQLiteConcernTaskLocations(locations)
    finance = SQLiteFinanceTaskLocations(leases)
    references = HomeTaskRelations(locations, leases, issues, concerns, additional=(finance,))
    return HomeTaskRelations(
        locations,
        leases,
        issues,
        concerns,
        additional=(finance, SQLiteCommunicationTaskLocations(references)),
    )


def compose_home_sources():
    locations = SQLitePortfolioLocationRelations()
    leases = SQLiteLeaseLocationRelation(locations)
    portfolio = SQLitePortfolioAttentionReader()
    portfolio_context = SQLitePortfolioContextReader()
    lease_context = SQLiteLeaseContextReader(portfolio_context)
    check_titles = SQLitePrepaidCheckReminderTitles(lease_context, portfolio_context)
    tasks = SQLiteTaskAttentionReader(
        compose_task_locations(), related_titles={"prepaid_check": check_titles.titles}
    )
    issues = SQLiteMaintenanceAttentionReader(locations, tasks)
    concerns = SQLiteOwnerConcernAttentionReader(locations, tasks)
    rent = SQLiteRentAttentionReader(leases)
    return HomeSources(
        tasks,
        issues,
        rent,
        SQLiteLeaseAttentionReader(leases, portfolio),
        SQLiteOwnerReportAttentionReader(locations),
        concerns,
        SQLiteCoverageAttentionReader(compose_coverage_sources()),
        portfolio,
        SQLiteMoneyContextReader(locations, leases, SQLiteAuditReadMarker()),
        SQLiteLateFeeAttentionReader(leases, rent),
        SQLiteDepositAttentionReader(
            leases,
            lease_context,
            portfolio_context,
            SQLiteInspectionContextReader(),
            SQLiteFileLinkReader(),
        ),
        inspections=SQLiteInspectionAttentionReader(leases),
    )
