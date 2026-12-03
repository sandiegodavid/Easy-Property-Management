"""Lease-owned location join composed with portfolio-owned relations."""

from sqlalchemy import case, func, select

from app.modules.leases.infrastructure.sqlalchemy_models import (
    LeaseModel,
    LeaseParticipantModel,
)
from app.modules.portfolio.application.location_ports import PortfolioLocationRelations


class SQLiteLeaseLocationRelation:
    def __init__(self, portfolio: PortfolioLocationRelations):
        self.portfolio = portfolio

    def locations(self):
        spaces, properties = self.portfolio.spaces(), self.portfolio.properties()
        return (
            select(
                LeaseModel.id.label("lease_id"),
                LeaseModel.space_id,
                properties.c.property_id,
                properties.c.property_name,
                spaces.c.rental_name,
                LeaseModel.contract_starts_on.label("lease_starts_on"),
                LeaseModel.contract_ends_on.label("lease_ends_on"),
                LeaseModel.status.label("lease_status"),
                LeaseModel.occupancy_starts_on,
                LeaseModel.actual_move_out_on,
                properties.c.property_state,
                properties.c.time_zone,
            )
            .select_from(
                LeaseModel.__table__.outerjoin(
                    spaces,
                    LeaseModel.space_id == spaces.c.space_id,
                ).outerjoin(properties, spaces.c.property_id == properties.c.property_id)
            )
            .subquery("lease_locations")
        )

    def tenant_properties(self):
        spaces, properties = self.portfolio.spaces(), self.portfolio.properties()
        participant = LeaseParticipantModel.__table__
        lease = LeaseModel.__table__
        status_rank = case(
            (lease.c.status == "executed", 0),
            (lease.c.status == "draft", 1),
            else_=2,
        )
        ranked = (
            select(
                participant.c.tenant_party_id,
                properties.c.property_name,
                func.min(status_rank).label("best_rank"),
            )
            .select_from(
                participant.join(lease, participant.c.lease_id == lease.c.id)
                .join(spaces, lease.c.space_id == spaces.c.space_id)
                .join(properties, spaces.c.property_id == properties.c.property_id)
            )
            .where(lease.c.status != "void")
            .group_by(participant.c.tenant_party_id, properties.c.property_name)
            .subquery("tenant_property_ranks")
        )
        best = (
            select(
                ranked.c.tenant_party_id,
                func.min(ranked.c.best_rank).label("min_rank"),
            )
            .group_by(ranked.c.tenant_party_id)
            .subquery("tenant_property_best")
        )
        ordered = (
            select(ranked.c.tenant_party_id, ranked.c.property_name)
            .join(
                best,
                (ranked.c.tenant_party_id == best.c.tenant_party_id)
                & (ranked.c.best_rank == best.c.min_rank),
            )
            .order_by(ranked.c.tenant_party_id, func.lower(ranked.c.property_name))
            .subquery("tenant_property_ordered")
        )
        return (
            select(
                ordered.c.tenant_party_id,
                func.group_concat(ordered.c.property_name, ", ").label("property_context"),
            )
            .group_by(ordered.c.tenant_party_id)
            .subquery("tenant_properties")
        )
