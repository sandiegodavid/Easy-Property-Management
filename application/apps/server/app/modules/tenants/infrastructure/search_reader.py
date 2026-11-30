"""Tenant identity metadata only; excludes contacts, notes and applicant evidence."""

from sqlalchemy import func, literal, or_, select

from app.modules.parties.application.identity_relations import PartyIdentityRelations
from app.modules.tenants.infrastructure.sqlalchemy_models import TenantProfileModel
from app.platform.sql_metadata_search import metadata_page


class SQLiteTenantSearchReader:
    def __init__(self, parties: PartyIdentityRelations, tenant_locations=None):
        self.parties = parties
        self.tenant_locations = tenant_locations

    def search(self, connection, term, window):
        tenant, party = TenantProfileModel.__table__, self.parties.identities()
        if self.tenant_locations is not None:
            properties = self.tenant_locations.tenant_properties()
            selection = select(
                tenant.c.party_id.label("id"),
                party.c.display_name.label("label"),
                func.coalesce(properties.c.property_context, literal("Tenant")).label("context"),
                or_(tenant.c.archived_at.is_not(None), party.c.archived_at.is_not(None)).label(
                    "archived"
                ),
                literal("tenant").label("entity_type"),
            ).select_from(
                tenant.join(party, tenant.c.party_id == party.c.party_id).outerjoin(
                    properties, tenant.c.party_id == properties.c.tenant_party_id
                )
            )
        else:
            selection = select(
                tenant.c.party_id.label("id"),
                party.c.display_name.label("label"),
                literal("Tenant").label("context"),
                or_(tenant.c.archived_at.is_not(None), party.c.archived_at.is_not(None)).label(
                    "archived"
                ),
                literal("tenant").label("entity_type"),
            ).join(party, tenant.c.party_id == party.c.party_id)
        return metadata_page(connection, selection, term, window)
