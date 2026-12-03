"""Finance-owned record locations for independent Task attention."""

from app.modules.finance.application.prepaid_check_service import PrepaidCheckService
from app.modules.finance.domain.models import PrepaidCheck
from app.modules.finance.infrastructure.sqlalchemy_models import (
    PrepaidCheckModel,
    RentExpectationModel,
    RentReceiptModel,
)
from app.modules.finance.infrastructure.unit_of_work import _Tx
from app.modules.leases.application.location_ports import LeaseLocationRelation
from app.modules.leases.application.ports import LeaseContextReader
from app.modules.portfolio.application.ports import PortfolioContextReader
from sqlalchemy import literal, select, union_all


class SQLiteFinanceTaskLocations:
    def __init__(self, leases: LeaseLocationRelation):
        self.leases = leases

    def task_locations(self):
        locations = self.leases.locations()
        queries = []
        for kind, model in (
            ("rent_expectation", RentExpectationModel),
            ("rent_receipt", RentReceiptModel),
            ("prepaid_check", PrepaidCheckModel),
        ):
            source = model.__table__
            queries.append(
                select(
                    literal(kind).label("entity_type"),
                    source.c.id.label("entity_id"),
                    locations.c.property_id,
                    locations.c.space_id,
                    (locations.c.property_state == "archived").label("property_archived"),
                    literal(None).label("group_kind"),
                    literal(False).label("parent_active"),
                ).select_from(source.join(locations, source.c.lease_id == locations.c.lease_id))
            )
        return union_all(*queries).subquery("finance_task_locations")


class SQLitePrepaidCheckReminderTitles:
    def __init__(self, leases: LeaseContextReader, portfolio: PortfolioContextReader):
        self.leases = leases
        self.portfolio = portfolio

    def titles(self, connection, task_ids, instant):
        checks = PrepaidCheckModel.__table__
        rows = connection.execute(
            select(checks).where(
                checks.c.reminder_task_id.in_(task_ids), checks.c.status == "scheduled"
            )
        ).mappings()
        tx = _Tx(connection, None, self.leases, self.portfolio, None, None)
        return PrepaidCheckService.reminder_review_titles(
            tx, [PrepaidCheck(**row) for row in rows], instant
        )
