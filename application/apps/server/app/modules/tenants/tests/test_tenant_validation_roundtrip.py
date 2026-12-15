"""Round-trip hardening: tenant command branches vs workspace validation.

Every tenant profile command branch (create with contacts, effective patch,
no-op patch, archive, restore, designate) is executed through the real
service, and the full workspace schema/history validation runs after each
step. A writer branch whose audit evidence the tenant validator does not
expect (or vice versa) fails here instead of at the next server restart.
"""

from __future__ import annotations

import unittest

from app.modules.parties.application.service import ContactMethodCommand
from app.modules.portfolio.application.service import PartyCreateCommand, PortfolioService
from app.modules.portfolio.tests.commands import create_party
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import SQLitePortfolioUnitOfWork
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.tenants.application.service import (
    TenantCreateCommand,
    TenantProfilePatchCommand,
)
from app.modules.tenants.tests import test_tenants as fixtures
from app.platform.product_migrations import validate_latest_schema


class TenantValidationRoundtripTests(unittest.TestCase):
    def setUp(self) -> None:
        self._base = fixtures.TenantTests()
        self._base.setUp()
        self.addCleanup(self._base.doCleanups)

    def __getattr__(self, name: str):
        if "_base" not in self.__dict__:
            raise AttributeError(name)
        return getattr(self._base, name)

    def validate(self) -> None:
        validate_latest_schema(self.workspace.paths.database)

    def test_tenant_lifecycle_survives_workspace_validation(self) -> None:
        tenant = self.tenant_command(
            "create",
            TenantCreateCommand(
                "individual",
                "Roundtrip Renter",
                contacts=(
                    ContactMethodCommand("email", "roundtrip@example.test"),
                    ContactMethodCommand("phone", "+1 (503) 555-0142"),
                ),
                notes="Round-trip tenant",
            ),
        )
        self.validate()

        email = tenant["contactMethods"][0]
        self.tenant_command(
            "update_profile",
            tenant["id"],
            TenantProfilePatchCommand.from_mapping(
                {"preferredContactMethodId": email["id"], "doNotContact": True}
            ),
        )
        self.validate()

        # A patch that changes nothing writes an ineffective receipt; the
        # validator must accept it without any profile audit event.
        self.tenant_command(
            "update_profile",
            tenant["id"],
            TenantProfilePatchCommand.from_mapping({"doNotContact": True}),
        )
        self.validate()

        self.tenant_command("archive", tenant["id"], confirmed=True)
        self.validate()

        self.tenant_command("restore", tenant["id"])
        self.validate()

    def test_designate_then_archive_survives_workspace_validation(self) -> None:
        portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(self.audit),
                party_operations=SQLitePartyOperations(self.workspace.paths.database),
            ),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        party = create_party(portfolio, PartyCreateCommand("individual", "Designate Me"))
        self.tenant_command("designate", party.id, notes="Designated in round-trip")
        self.validate()

        self.tenant_command("archive", party.id, confirmed=True)
        self.validate()
