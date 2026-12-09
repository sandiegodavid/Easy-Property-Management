"""Round-trip hardening: provider command branches vs workspace validation.

Every provider branch family (profile lifecycle, child records, category
catalog, assignments — including the no-op and idempotent-retry branches) is
executed through the real service, and the full workspace schema/history
validation runs after each step. A writer branch whose audit evidence the
provider validators do not expect (or vice versa) fails here instead of at
the next server restart.
"""

from __future__ import annotations

import unittest

from app.modules.parties.application.service import PartyCreateCommand
from app.modules.vendors.application.service import (
    ProviderCategoryAssignmentCommand,
    ProviderCategoryCommand,
    ProviderCategoryPatchCommand,
    ProviderProfileCommand,
    ProviderProfilePatchCommand,
    ReferenceCommand,
    ReputationLinkCommand,
    ServiceAreaCommand,
    ServiceCommand,
    WorkHistoryCommand,
)
from app.modules.vendors.tests import test_vendors as fixtures
from app.platform.product_migrations import validate_latest_schema


class ProviderValidationRoundtripTests(unittest.TestCase):
    def setUp(self) -> None:
        self._base = fixtures.ProviderTests()
        self._base.setUp()
        self.addCleanup(self._base.doCleanups)

    def __getattr__(self, name: str):
        if "_base" not in self.__dict__:
            raise AttributeError(name)
        return getattr(self._base, name)

    def validate(self) -> None:
        validate_latest_schema(self.workspace.paths.database)

    def test_category_lifecycle_survives_workspace_validation(self) -> None:
        category = self.category_command(
            "create",
            ProviderCategoryCommand(
                "Roundtrip Restoration",
                8,
                "00000000-0000-4000-8000-000000000951",
                "Round-trip category",
            ),
        )
        category_id = category["id"]
        self.validate()

        self.category_command(
            "update",
            category_id,
            ProviderCategoryPatchCommand(display_name="Roundtrip Restoration Co"),
        )
        self.validate()

        # No-op category patch: no audit event, no revision change.
        self.category_command(
            "update",
            category_id,
            ProviderCategoryPatchCommand(display_name="Roundtrip Restoration Co"),
        )
        self.validate()

        self.category_command(
            "archive", category_id, confirmed=True, reason="Retired in round-trip"
        )
        self.validate()

        self.category_command("restore", category_id, confirmed=True)
        self.validate()

    def test_provider_children_and_assignments_survive_workspace_validation(self) -> None:
        category = self.category_command(
            "create",
            ProviderCategoryCommand(
                "Roundtrip Trades",
                8,
                "00000000-0000-4000-8000-000000000952",
            ),
        )
        created = self.provider_command(
            "create",
            PartyCreateCommand("organization", "Roundtrip Provider"),
            ProviderProfileCommand("preferred", notes="Round-trip provider"),
            services=(ServiceCommand("Painting"),),
            areas=(ServiceAreaCommand("Portland", "US"),),
            work_history=(WorkHistoryCommand("2025-01-01", "Prior painting"),),
            references=(ReferenceCommand(reference_name="A Reference"),),
            category_ids=(category["id"],),
        )
        party_id = created["party"]["id"]
        self.validate()

        # Effective profile patch, then a no-op patch.
        self.provider_command(
            "update_profile",
            party_id,
            ProviderProfilePatchCommand(notes="Updated in round-trip"),
        )
        self.validate()
        self.provider_command(
            "update_profile",
            party_id,
            ProviderProfilePatchCommand(notes="Updated in round-trip"),
        )
        self.validate()

        # Child lifecycle: add, no-op update, real update, archive, restore.
        service = self.child_command("add_service", party_id, ServiceCommand("Drywall"))["item"]
        self.validate()
        self.child_command("update_service", party_id, service["id"], ServiceCommand("Drywall"))
        self.validate()
        self.child_command(
            "update_service", party_id, service["id"], ServiceCommand("Drywall & paint")
        )
        self.validate()
        self.child_command("archive_service", party_id, service["id"], confirmed=True)
        self.validate()
        self.child_command("restore_service", party_id, service["id"])
        self.validate()

        # Reputation link lifecycle.
        link = self.child_command(
            "add_reputation_link",
            party_id,
            ReputationLinkCommand("google", "https://example.test/roundtrip-reviews"),
        )["item"]
        self.validate()
        self.child_command("archive_reputation_link", party_id, link["id"], confirmed=True)
        self.validate()
        self.child_command("restore_reputation_link", party_id, link["id"])
        self.validate()

        # Assignment lifecycle, including the idempotent archive retry.
        assignment_id = self.providers.detail(party_id)["categories"][0]["assignmentId"]
        self.assignment_command(
            "archive", party_id, assignment_id, confirmed=True, reason="Not offered"
        )
        self.validate()
        self.assignment_command(
            "archive", party_id, assignment_id, confirmed=True, reason="Not offered"
        )
        self.validate()
        self.assignment_command("restore", party_id, assignment_id, confirmed=True)
        self.validate()

        assigned = self.assignment_command(
            "assign",
            party_id,
            ProviderCategoryAssignmentCommand(
                self.providers.list_categories()[0]["id"],
                "00000000-0000-4000-8000-000000000953",
            ),
        )
        self.assertEqual(len(assigned["categories"]), 2)
        self.validate()

        # Profile archive/restore close the loop.
        self.provider_command("archive", party_id, confirmed=True)
        self.validate()
        self.provider_command("restore", party_id)
        self.validate()
