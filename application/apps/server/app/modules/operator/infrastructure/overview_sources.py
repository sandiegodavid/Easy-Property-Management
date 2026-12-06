"""Compose source-owned relations/read ports; never query foreign ORM models."""

from dataclasses import dataclass
from sqlalchemy import literal, select, union_all

from app.modules.communications.application.summary_ports import CommunicationSummaryReader
from app.modules.leases.application.location_ports import LeaseLocationRelation
from app.modules.leases.application.summary_ports import LeaseSummaryReader
from app.modules.maintenance.application.summary_ports import IssueSummaryReader
from app.modules.owner_management.application.summary_ports import OwnerConcernSummaryReader
from app.modules.portfolio.application.owner_read_ports import OwnerContextReader
from app.modules.portfolio.application.location_ports import PortfolioLocationRelations
from app.modules.tasks.application.summary_ports import TaskSummaryReader
from app.platform.context_reads import ContextScope
from app.modules.finance.application.context_relations import FinanceContextRelations


@dataclass(frozen=True)
class OverviewSources:
    portfolio: OwnerContextReader
    locations: PortfolioLocationRelations
    lease_locations: LeaseLocationRelation
    leases: LeaseSummaryReader
    issues: IssueSummaryReader
    communications: CommunicationSummaryReader
    tasks: TaskSummaryReader
    concerns: OwnerConcernSummaryReader
    finance_references: FinanceContextRelations

    def scope(self, connection, subject, instant, *, property_links_only=False):
        properties = self.portfolio.property_scope(connection, subject, as_of=instant)
        spaces, leases, issues, concerns = (
            self.locations.spaces(),
            self.lease_locations.locations(),
            self.issues.locations(),
            self.concerns.locations(),
        )
        queries = [
            select(
                literal("property").label("entity_type"),
                properties.c.property_id.label("entity_id"),
            )
        ]
        for kind, relation, id_column in (
            ("space", spaces, "space_id"),
            ("lease", leases, "lease_id"),
            ("maintenance_issue", issues, "issue_id"),
            ("owner_concern", concerns, "concern_id"),
        ):
            query = select(literal(kind), relation.c[id_column]).where(
                relation.c.property_id.in_(select(properties.c.property_id))
            )
            if kind == "owner_concern" and subject.kind == "owner":
                query = query.where(relation.c.owner_party_id == subject.id)
            queries.append(query)
        party_id = subject.id if subject.kind == "owner" and not property_links_only else None
        if party_id:
            queries.append(select(literal("party"), literal(party_id)))
        for relation in (
            self.leases.references(properties),
            self.finance_references.references(properties),
        ):
            queries.append(select(relation.c.entity_type, relation.c.entity_id))
        refs = union_all(*queries).cte("context_references")
        return ContextScope(
            properties,
            refs,
            party_id,
            subject.id if subject.kind == "owner" and property_links_only else None,
        )

    def page(self, connection, section, subject, window, *, property_links_only=False):
        if section in {"properties", "relationships", "spaces"}:
            return getattr(self.portfolio, section)(connection, subject, window)
        readers = {
            "leases": self.leases,
            "maintenance": self.issues,
            "communications": self.communications,
            "tasks": self.tasks,
            "concerns": self.concerns,
        }
        scope = self.scope(
            connection, subject, window.as_of, property_links_only=property_links_only
        )
        if section in {"communications", "tasks"}:
            tasks = self.tasks.references(scope)
            references = union_all(select(scope.references), select(tasks)).cte(
                "context_with_task_references"
            )
            scope = ContextScope(
                scope.properties, references, scope.party_id, scope.direct_owner_id
            )
        if section == "tasks":
            communications = self.communications.references(scope)
            references = union_all(select(scope.references), select(communications)).cte(
                "task_context_references"
            )
            scope = ContextScope(
                scope.properties, references, scope.party_id, scope.direct_owner_id
            )
        if section == "leases" and subject.kind == "property":
            return self.leases.page(connection, scope, window, property_id=subject.id)
        return readers[section].page(connection, scope, window)
