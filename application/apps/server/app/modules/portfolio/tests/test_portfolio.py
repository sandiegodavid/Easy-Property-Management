from __future__ import annotations

from app.modules.parties.application.errors import PartyConflictError
from app.modules.portfolio.tests.commands import archive_party, create_party, inventory_command

import json
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.platform.module_integrity import ModuleIntegrityReport
from app.platform.testing_client import LocalApiClient as TestClient
from sqlalchemy import event

from app.bootstrap.api import create_app
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.portfolio.application.ports import PortfolioConflictError
from app.modules.portfolio.application.service import (
    AvailabilityCommand,
    OccupancyCommand,
    OccupancyCorrectionCommand,
    OwnershipInput,
    PartyCreateCommand,
    PortfolioError,
    PortfolioService,
    PropertyCreateCommand,
    SpaceClassificationCommand,
    SpaceCreateCommand,
)
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.schema_validation import (
    _normalise_sql,
    validate_portfolio_data,
    validate_portfolio_structure,
)
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.portfolio.infrastructure.unit_of_work import SQLitePortfolioUnitOfWork
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig
from app.platform.migration_errors import MigrationSchemaError
from app.platform.sqlite_engine import create_sqlite_engine


class PortfolioTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.workspace = WorkspaceService(LocalConfig(root / "config.json", root / "workspace"))
        self.workspace.initialize()
        self.audit = SQLiteAuditRepository(self.workspace.paths.database)
        self.service = PortfolioService(
            SQLitePortfolioUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(self.audit),
                party_operations=SQLitePartyOperations(self.workspace.paths.database),
            ),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )

    def _status_mutation(self, operation, space_id, *args):
        return operation(
            space_id,
            *args,
            expected_revision=self.service.get_space_status(space_id)["revision"],
            idempotency_key=str(uuid4()),
        )

    def _change_occupancy(self, space_id, command):
        return self._status_mutation(self.service.change_occupancy, space_id, command)

    def _cancel_scheduled_occupancy(self, space_id, period_id):
        return self._status_mutation(self.service.cancel_scheduled_occupancy, space_id, period_id)

    def _replace_scheduled_occupancy(self, space_id, period_id, command):
        return self._status_mutation(
            self.service.replace_scheduled_occupancy, space_id, period_id, command
        )

    def _correct_occupancy(self, space_id, period_id, command):
        return self._status_mutation(self.service.correct_occupancy, space_id, period_id, command)

    def _reschedule_scheduled_occupancy(self, space_id, period_id, command):
        return self._status_mutation(
            self.service.reschedule_scheduled_occupancy, space_id, period_id, command
        )

    def _change_availability(self, space_id, command):
        return self._status_mutation(self.service.change_availability, space_id, command)

    def _classify_space(self, space_id, command):
        return self._status_mutation(self.service.classify_space, space_id, command)

    def _party(self):
        return create_party(self.service, PartyCreateCommand("individual", "Morgan Owner"))

    def _property(self, ownerships):
        return inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                "Maple duplex",
                "10 Maple Street",
                "Portland",
                "US",
                "single_family_home",
                tuple(ownerships),
                region="OR",
                postal_code="97201",
            ),
        )

    def test_subscription_recounts_restored_and_adopted_snapshots(self):
        import sqlite3
        from contextlib import closing
        from app.modules.portfolio.infrastructure.directory_reader import active_unit_count
        from app.platform.sqlite_engine import create_sqlite_engine

        self._property([OwnershipInput("local_operator")])
        original = self.workspace.paths.database
        copy = original.with_name("restored.sqlite")
        with closing(sqlite3.connect(original)) as source, closing(sqlite3.connect(copy)) as target:
            source.backup(target)
        self._property([OwnershipInput("local_operator")])
        with self.service.unit_of_work.engine.connect() as db:
            self.assertEqual(active_unit_count(db), 2)
        restored = create_sqlite_engine(copy, snapshot=True)
        try:
            with restored.connect() as db:
                self.assertEqual(active_unit_count(db), 1)
        finally:
            restored.dispose()

    def test_ownership_contexts_are_derived_from_relationships(self) -> None:
        self_owned = self._property([OwnershipInput("local_operator")])
        owner = self._party()
        managed = self._property([OwnershipInput("client_owner", owner.id)])
        mixed = self._property(
            [OwnershipInput("local_operator"), OwnershipInput("client_owner", owner.id)]
        )
        from app.modules.portfolio.infrastructure.directory_reader import active_unit_count

        with self.service.unit_of_work.engine.connect() as connection:
            units = active_unit_count(connection)
        self.assertEqual(units, 3)
        self.assertEqual(units, self.service.portfolio_status_summary()["activeSpaceCount"])
        self.assertEqual(self.service.get_property(self_owned.id)["ownershipContext"], "self_owned")
        self.assertEqual(
            self.service.get_property(managed.id)["ownershipContext"], "managed_for_owner"
        )
        self.assertEqual(self.service.get_property(mixed.id)["ownershipContext"], "mixed")
        self.assertEqual(
            [
                record["id"]
                for record in self.service.page_properties(ownership_context_filter="mixed")[
                    "items"
                ]
            ],
            [mixed.id],
        )

    def test_context_reader_uses_bounded_set_based_queries(self) -> None:
        owner = self._party()
        first = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                "Reader office",
                "20 Maple Street",
                "Portland",
                "US",
                "office",
                (OwnershipInput("client_owner", owner.id),),
                region="OR",
                postal_code="97201",
                inventory_layout="office_suites",
                spaces=(SpaceCreateCommand("Suite 100"), SpaceCreateCommand("Suite 200")),
            ),
        )
        second = self._property([OwnershipInput("local_operator")])
        first_spaces = [space["id"] for space in self.service.get_property(first.id)["spaces"]]
        reader = SQLitePortfolioContextReader()
        statements = []
        engine = self.service.unit_of_work.engine

        def capture(*args):
            if args[2].lstrip().upper().startswith("SELECT"):
                statements.append(args[2])

        event.listen(engine, "before_cursor_execute", capture)
        try:
            with engine.connect() as connection:

                def measured(operation):
                    start = len(statements)
                    result = operation()
                    return result, statements[start:]

                context, queries = measured(
                    lambda: reader.context_for_space(connection, first_spaces[0])
                )
                self.assertEqual(context["property_id"], first.id)
                self.assertEqual(context["property_name"], "Reader office")
                self.assertEqual(context["rental_kind"], "office_suite")
                self.assertEqual(len(queries), 1)

                contexts, queries = measured(
                    lambda: reader.contexts_for_spaces(connection, first_spaces)
                )
                self.assertEqual(set(contexts), set(first_spaces))
                self.assertEqual(contexts[first_spaces[0]], context)
                self.assertEqual(
                    {item["rental_name"] for item in contexts.values()},
                    {"Suite 100", "Suite 200"},
                )
                self.assertEqual(len(queries), 1)

                empty_spaces, queries = measured(
                    lambda: reader.contexts_for_spaces(connection, set())
                )
                self.assertEqual(empty_spaces, {})
                self.assertEqual(queries, [])

                property_only, queries = measured(
                    lambda: reader.contexts_for_property_spaces(
                        connection, {(first.id, None), (second.id, None), (first.id, None)}
                    )
                )
                self.assertEqual(set(property_only), {(first.id, None), (second.id, None)})
                self.assertEqual(len(queries), 1)

                mixed, queries = measured(
                    lambda: reader.contexts_for_property_spaces(
                        connection,
                        {
                            (first.id, first_spaces[0]),
                            (first.id, first_spaces[1]),
                            (second.id, None),
                        },
                    )
                )
                self.assertEqual(
                    set(mixed),
                    {(first.id, first_spaces[0]), (first.id, first_spaces[1]), (second.id, None)},
                )
                self.assertEqual(len(queries), 2)

                empty, queries = measured(
                    lambda: reader.contexts_for_property_spaces(connection, set())
                )
                self.assertEqual(empty, {})
                self.assertEqual(queries, [])

                owned, queries = measured(
                    lambda: reader.party_owned_property_on(
                        connection, first.id, owner.id, date.today().isoformat()
                    )
                )
                self.assertTrue(owned)
                self.assertEqual(len(queries), 1)
                self.assertIn("LIMIT", queries[0].upper())
        finally:
            event.remove(engine, "before_cursor_execute", capture)

    def test_property_time_zone_is_derived_and_recomputed_after_an_address_change(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        self.assertEqual(property.time_zone, "America/Los_Angeles")
        changed = inventory_command(
            self.service,
            "patch_property",
            property.id,
            {
                "addressLine1": "11 Broadway",
                "city": "New York",
                "region": "NY",
                "postalCode": "10001",
            },
        )
        self.assertEqual(changed.time_zone, "America/New_York")
        event = next(
            event
            for event in reversed(self.audit.history("property", property.id))
            if event.action == "updated"
        )
        self.assertEqual(event.after_snapshot["timeZone"], "America/New_York")

    def test_property_api_accepts_full_state_names_for_create_retry_and_edit(self) -> None:
        config = Path(self.temp.name) / "state-config.json"
        config.write_text(json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}))
        payload = {
            "displayName": "NY property",
            "addressLine1": "2345 Time Square Street",
            "city": "New York",
            "region": "New York",
            "postalCode": "10005",
            "countryCode": "US",
            "propertyType": "townhome",
            "ownerships": [{"ownerKind": "local_operator"}],
            "expectedPropertyRevision": 0,
            "idempotencyKey": str(uuid4()),
        }
        same_local_day = datetime(2026, 10, 1, 16, tzinfo=ZoneInfo("UTC"))
        with (
            patch.object(PortfolioService, "_instant", return_value=same_local_day),
            TestClient(create_app(config)) as client,
        ):
            created = client.post("/api/properties", json=payload)
            self.assertEqual(created.status_code, 201, created.text)
            original = created.json()
            self.assertEqual(original["timeZone"], "America/New_York")
            self.assertEqual(client.post("/api/properties", json=payload).json(), original)
            changed = client.patch(
                f"/api/properties/{original['id']}",
                json={
                    "city": "Austin",
                    "region": "Texas",
                    "postalCode": "78701",
                    "expectedPropertyRevision": original["propertyRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(changed.status_code, 200, changed.text)
            self.assertEqual(changed.json()["timeZone"], "America/Chicago")
            self.assertEqual(
                client.get(f"/api/properties/{original['id']}").json()["region"], "Texas"
            )
        self.workspace.open(integrity_check=True)

    def test_property_rejects_an_ambiguous_or_incomplete_address_time_zone(self) -> None:
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service,
                "create_property",
                PropertyCreateCommand(
                    "Unknown zone",
                    "10 Main",
                    "Portland",
                    "US",
                    "single_family_home",
                    (OwnershipInput("local_operator"),),
                ),
            )
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service,
                "create_property",
                PropertyCreateCommand(
                    "Ambiguous zone",
                    "10 Main",
                    "Bend",
                    "US",
                    "single_family_home",
                    (OwnershipInput("local_operator"),),
                    region="OR",
                ),
            )

    def test_time_zone_resolver_uses_local_postal_and_city_candidates(self) -> None:
        resolver = BundledAddressTimeZoneResolver()
        self.assertEqual(
            resolver.resolve(
                address_line_1="500 Congress Ave",
                city="Unincorporated",
                region="TX",
                postal_code="78701",
                country_code="US",
            ),
            "America/Chicago",
        )
        self.assertEqual(
            resolver.resolve(
                address_line_1="1 Main",
                city="El Paso",
                region="TX",
                postal_code="79901",
                country_code="US",
            ),
            "America/Denver",
        )
        self.assertEqual(
            resolver.resolve(
                address_line_1="1 Main",
                city="Toronto",
                region="ON",
                postal_code="M5V 2T6",
                country_code="CA",
            ),
            "America/Toronto",
        )
        self.assertEqual(
            resolver.candidates(
                address_line_1="1 Main",
                city="Iqaluit",
                region="NU",
                postal_code=None,
                country_code="CA",
            ),
            ("America/Cambridge_Bay", "America/Iqaluit", "America/Rankin_Inlet"),
        )
        with self.assertRaises(PortfolioError):
            resolver.resolve(
                address_line_1="1 Main",
                city="Iqaluit",
                region="NU",
                postal_code=None,
                country_code="CA",
            )
        for city, postal_code in (("El Paso", "78701"), ("Austin", "79901")):
            with (
                self.subTest(city=city, postal_code=postal_code),
                self.assertRaises(PortfolioError),
            ):
                resolver.resolve(
                    address_line_1="500 Congress Ave",
                    city=city,
                    region="TX",
                    postal_code=postal_code,
                    country_code="US",
                )

    def test_ownership_replacement_preserves_the_prior_relationship_and_correlation(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        owner = self._party()
        updated = inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("client_owner", owner.id),),
            "2099-01-01",
        )
        self.assertEqual(updated["ownershipContext"], "self_owned")
        self.assertEqual(len(updated["ownerships"]), 1)
        self.assertEqual(updated["ownerships"][0]["endsOn"], "2099-01-01")
        events = self.audit.history("property_ownership")
        replacement_events = [event for event in events if event.reason == "ownership_replaced"]
        self.assertEqual(len(replacement_events), 2)
        self.assertEqual(replacement_events[0].correlation_id, replacement_events[1].correlation_id)
        property_event = next(
            event
            for event in reversed(self.audit.history("property", property.id))
            if event.action == "ownership_changed"
        )
        self.assertEqual(property_event.action, "ownership_changed")
        self.assertEqual(property_event.after_snapshot["ownershipContext"], "managed_for_owner")

    def test_rejects_invalid_or_unknown_client_ownership(self) -> None:
        with self.assertRaises(PortfolioError):
            self._property([])
        with self.assertRaises(PortfolioError):
            self._property([OwnershipInput("client_owner", "missing")])
        with self.assertRaises(PortfolioError):
            self._property([OwnershipInput("local_operator"), OwnershipInput("local_operator")])

    def test_audit_failure_rolls_back_portfolio_creation(self) -> None:
        with patch.object(
            self.service.unit_of_work.recorder,
            "record_change",
            side_effect=sqlite3.DatabaseError("audit unavailable"),
        ):
            with self.assertRaises(sqlite3.DatabaseError):
                self._property([OwnershipInput("local_operator")])
        self.assertEqual(self.service.page_properties()["items"], [])

    def test_typed_api_creates_and_filters_a_managed_property(self) -> None:
        config = self.temp.name + "/config.local.json"
        Path(config).write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}), encoding="utf-8"
        )
        with TestClient(create_app(Path(config))) as client:
            party = client.post(
                "/api/parties",
                json={
                    "partyKind": "organization",
                    "displayName": "Northwest Holdings",
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(party.status_code, 201)
            property = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Pine office",
                    "addressLine1": "1 Pine Avenue",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "office",
                    "ownerships": [{"ownerKind": "client_owner", "partyId": party.json()["id"]}],
                },
            )
            self.assertEqual(property.status_code, 201)
            self.assertEqual(property.json()["ownershipContext"], "managed_for_owner")
            self.assertEqual(property.json()["timeZone"], "America/Los_Angeles")
            records = client.get(
                "/api/properties", params={"ownershipContext": "managed_for_owner"}
            )
            self.assertEqual(
                [item["id"] for item in records.json()["items"]], [property.json()["id"]]
            )
            invalid = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Bad",
                    "addressLine1": "1 Test",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "single_family_home",
                    "ownerships": [{"ownerKind": "client_owner"}],
                },
            )
            self.assertEqual(invalid.status_code, 422)
            inline = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Cedar home",
                    "addressLine1": "2 Cedar",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "single_family_home",
                    "ownerships": [
                        {
                            "ownerKind": "client_owner",
                            "inlineParty": {
                                "partyKind": "individual",
                                "displayName": "Casey Owner",
                            },
                        }
                    ],
                },
            )
            self.assertEqual(inline.status_code, 201)
            self.assertEqual(inline.json()["ownerships"][0]["party"]["displayName"], "Casey Owner")
            space_id = inline.json()["spaces"][0]["id"]
            self.assertEqual(client.get("/api/audit/events").status_code, 200)
            self.assertEqual(client.get(f"/api/audit/events/space/{space_id}").status_code, 200)
            self.assertEqual(
                client.post(
                    "/api/properties",
                    json={
                        "expectedPropertyRevision": 0,
                        "idempotencyKey": str(uuid4()),
                        "displayName": "Ignored",
                        "addressLine1": "3 Cedar",
                        "city": "Portland",
                        "countryCode": "US",
                        "propertyType": "single_family_home",
                        "ownershipContext": "mixed",
                        "ownerships": [{"ownerKind": "local_operator"}],
                    },
                ).status_code,
                422,
            )

    def test_party_archiving_requires_no_active_ownership(self) -> None:
        owner = self._party()
        property = self._property([OwnershipInput("client_owner", owner.id)])
        with self.assertRaises(PartyConflictError):
            archive_party(self.service, owner.id, confirmed=True)
        inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("local_operator"),),
            date.today().isoformat(),
        )
        self.assertIsNotNone(archive_party(self.service, owner.id, confirmed=True).archived_at)

    def test_party_with_future_ownership_cannot_be_archived_and_out_of_order_schedule_is_rejected(
        self,
    ) -> None:
        property = self._property([OwnershipInput("local_operator")])
        future_owner = self._party()
        inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("client_owner", future_owner.id),),
            "2030-01-01",
        )
        with self.assertRaises(PartyConflictError):
            archive_party(self.service, future_owner.id, confirmed=True)
        current_owner = self._party()
        property = self._property([OwnershipInput("client_owner", current_owner.id)])
        replacement = self._party()
        inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("client_owner", replacement.id),),
            "2030-01-01",
        )
        with self.assertRaises(PartyConflictError):
            archive_party(self.service, current_owner.id, confirmed=True)
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service,
                "replace_ownerships",
                property.id,
                (OwnershipInput("local_operator"),),
                "2029-01-01",
            )

    def test_direct_inline_owner_must_be_a_party_command(self) -> None:
        with self.assertRaises(PortfolioError):
            OwnershipInput("client_owner", inline_party=object())

    def test_direct_property_command_rejects_non_ownership_items(self) -> None:
        with self.assertRaises(PortfolioError):
            PropertyCreateCommand(
                "Maple duplex",
                "10 Maple Street",
                "Portland",
                "US",
                "single_family_home",
                (object(),),
                region="OR",
            )

    def test_same_date_future_ownership_replacement_is_rejected(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        first_owner = self._party()
        second_owner = self._party()
        inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("client_owner", first_owner.id),),
            "2030-01-01",
        )
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service,
                "replace_ownerships",
                property.id,
                (OwnershipInput("client_owner", second_owner.id),),
                "2030-01-01",
            )
        with self.assertRaises(PartyConflictError):
            archive_party(self.service, first_owner.id, confirmed=True)

    def test_retime_and_cancel_keep_neighboring_ownership_intervals_and_replay(self):
        property = self._property([OwnershipInput("local_operator")])
        first, last = self._party(), self._party()
        for owner, day in ((first, "2030-01-01"), (last, "2030-03-01")):
            inventory_command(
                self.service,
                "replace_ownerships",
                property.id,
                (OwnershipInput("client_owner", owner.id),),
                day,
            )
        revision = self.service.get_property(property.id)["propertyRevision"]
        command = dict(
            schedule_from="2030-01-01",
            schedule_action="reschedule",
            confirmed=True,
            expected_revision=revision,
            idempotency_key=str(uuid4()),
        )
        owners = (OwnershipInput("client_owner", first.id),)
        with self.assertRaises(PortfolioError):
            self.service.replace_ownerships(property.id, owners, "2030-03-02", **command)
        result = self.service.replace_ownerships(property.id, owners, "2030-02-01", **command)
        self.assertEqual(
            self.service.replace_ownerships(property.id, owners, "2030-02-01", **command),
            result,
        )
        self.service.replace_ownerships(
            property.id,
            owners,
            "2030-02-01",
            schedule_from="2030-02-01",
            schedule_action="cancel",
            confirmed=True,
            expected_revision=result["propertyRevision"],
            idempotency_key=str(uuid4()),
        )
        retained = self.service.unit_of_work.ownerships(property.id)
        self.assertEqual(len([row for row in retained if row.starts_on == row.ends_on]), 2)
        self.assertEqual(
            next(row.ends_on for row in retained if row.owner_kind == "local_operator"),
            "2030-03-01",
        )
        self.assertEqual(
            next(row.starts_on for row in retained if row.party_id == last.id), "2030-03-01"
        )
        self.assertIsNotNone(archive_party(self.service, first.id, confirmed=True).archived_at)
        with self.assertRaises(PartyConflictError):
            archive_party(self.service, last.id, confirmed=True)

    def test_schema_validation_rejects_changed_partial_index_predicate(self) -> None:
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute("DROP INDEX property_ownerships_one_active_operator")
            connection.execute(
                "CREATE UNIQUE INDEX property_ownerships_one_active_operator "
                "ON property_ownerships(property_id)"
            )
        engine = create_sqlite_engine(self.workspace.paths.database)
        with engine.connect() as connection:
            with self.assertRaises(MigrationSchemaError):
                validate_portfolio_structure(connection)
                validate_portfolio_data(connection)

    def test_schema_validation_rejects_index_on_the_wrong_table(self) -> None:
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute("DROP INDEX parties_active_name")
            connection.execute(
                "CREATE INDEX parties_active_name ON properties(archived_at, display_name)"
            )
        engine = create_sqlite_engine(self.workspace.paths.database)
        with engine.connect() as connection:
            with self.assertRaises(MigrationSchemaError):
                validate_portfolio_structure(connection)
                validate_portfolio_data(connection)

    def test_schema_validation_rejects_missing_spaces_foreign_key(self) -> None:
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute("PRAGMA foreign_keys = OFF")
            connection.execute("ALTER TABLE spaces RENAME TO spaces_with_foreign_key")
            connection.execute(
                "CREATE TABLE spaces ("
                "id TEXT PRIMARY KEY, property_id TEXT NOT NULL, space_kind TEXT NOT NULL, "
                "display_name TEXT NOT NULL, normalized_name TEXT NOT NULL, suite_or_floor TEXT, "
                "notes TEXT, status TEXT NOT NULL, status_revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
                "archived_at TEXT, archived_by_property_operation_id TEXT, "
                "CHECK(space_kind IN ('whole_home', 'whole_office', 'office_suite')), "
                "CHECK(status IN ('active', 'archived')), CHECK(length(trim(display_name)) > 0))"
            )
            connection.execute("INSERT INTO spaces SELECT * FROM spaces_with_foreign_key")
            connection.execute("DROP TABLE spaces_with_foreign_key")
            connection.execute(
                "CREATE INDEX spaces_property_status_name "
                "ON spaces(property_id, status, display_name)"
            )
            connection.execute(
                "CREATE UNIQUE INDEX spaces_one_active_name "
                "ON spaces(property_id, normalized_name) WHERE status = 'active'"
            )
        engine = create_sqlite_engine(self.workspace.paths.database)
        with engine.connect() as connection:
            with self.assertRaises(MigrationSchemaError):
                validate_portfolio_structure(connection)
                validate_portfolio_data(connection)

    def test_sql_normalization_preserves_constraint_grouping(self) -> None:
        expected = "(owner_kind = 'local_operator' AND party_id IS NULL) OR (owner_kind = 'client_owner' AND party_id IS NOT NULL)"
        incompatible = "owner_kind = 'local_operator' AND (party_id IS NULL OR owner_kind = 'client_owner') AND party_id IS NOT NULL"
        self.assertNotEqual(_normalise_sql(expected), _normalise_sql(incompatible))

    def test_residential_property_creates_one_whole_home_space(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        detail = self.service.get_property(property.id)
        self.assertEqual(detail["propertyType"], "single_family_home")
        self.assertEqual(detail["inventoryLayout"], "single_space")
        self.assertEqual(
            [(space["spaceKind"], space["displayName"]) for space in detail["spaces"]],
            [("whole_home", "Whole home")],
        )

    def test_office_suites_are_created_and_can_add_a_suite(self) -> None:
        office = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                "Pine offices",
                "1 Pine Avenue",
                "Portland",
                "US",
                "office",
                (OwnershipInput("local_operator"),),
                region="OR",
                inventory_layout="office_suites",
                spaces=(SpaceCreateCommand("Suite 100"), SpaceCreateCommand("Suite 200")),
            ),
        )
        added = inventory_command(
            self.service, "add_space", office.id, SpaceCreateCommand("Suite 300")
        )
        detail = self.service.get_property(office.id)
        self.assertEqual(added.space_kind, "office_suite")
        self.assertEqual(
            [space["displayName"] for space in detail["spaces"]],
            ["Suite 100", "Suite 200", "Suite 300"],
        )
        events = self.audit.history("space")
        self.assertEqual(len(events), 3)
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service,
                "create_property",
                PropertyCreateCommand(
                    "Invalid office",
                    "2 Pine Avenue",
                    "Portland",
                    "US",
                    "office",
                    (OwnershipInput("local_operator"),),
                    region="OR",
                    inventory_layout="office_suites",
                ),
            )

    def test_archiving_a_property_archives_its_spaces_atomically(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        archived = inventory_command(self.service, "archive_property", property.id, confirmed=True)
        self.assertEqual(archived.status, "archived")
        self.assertEqual(self.service.get_property(property.id)["spaces"][0]["status"], "archived")
        restored = inventory_command(self.service, "restore_property", property.id)
        self.assertEqual(restored.status, "active")
        self.assertEqual(self.service.get_property(property.id)["spaces"][0]["status"], "active")

    def test_space_names_are_case_insensitively_unique_and_retired_spaces_stay_archived(
        self,
    ) -> None:
        office = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                "Pine offices",
                "1 Pine Avenue",
                "Portland",
                "US",
                "office",
                (OwnershipInput("local_operator"),),
                region="OR",
                inventory_layout="office_suites",
                spaces=(SpaceCreateCommand("Suite 100"), SpaceCreateCommand("Suite 200")),
            ),
        )
        spaces = self.service.get_property(office.id)["spaces"]
        with self.assertRaises(PortfolioError):
            inventory_command(self.service, "add_space", office.id, SpaceCreateCommand("suite 100"))

        retired = inventory_command(self.service, "archive_space", spaces[0]["id"], confirmed=True)
        replacement = inventory_command(
            self.service, "add_space", office.id, SpaceCreateCommand("suite 100")
        )
        with self.assertRaises(PortfolioError):
            inventory_command(self.service, "restore_space", retired.id)
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service, "patch_space", spaces[1]["id"], {"displayName": "SUITE 100"}
            )

        inventory_command(self.service, "archive_property", office.id, confirmed=True)
        inventory_command(self.service, "restore_property", office.id)
        all_spaces = {item.id: item for item in self.service.unit_of_work.spaces(office.id)}
        self.assertEqual(all_spaces[retired.id].status, "archived")
        self.assertEqual(all_spaces[replacement.id].status, "active")

    def test_property_duplicate_review_is_address_scoped_and_rechecks_candidates(self) -> None:
        config = Path(self.temp.name) / "property-duplicates-api.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}), encoding="utf-8"
        )
        with TestClient(create_app(config)) as client:
            payload = {
                "expectedPropertyRevision": 0,
                "displayName": "First building",
                "addressLine1": "12 Main Street",
                "addressLine2": "Suite 1",
                "city": "Portland",
                "countryCode": "US",
                "region": "OR",
                "propertyType": "condo",
                "ownerships": [{"ownerKind": "local_operator"}],
            }

            def create(**changes):
                return client.post(
                    "/api/properties", json={**payload, "idempotencyKey": str(uuid4()), **changes}
                )

            first = create(duplicateReviewToken="check")
            self.assertEqual(first.status_code, 201, first.text)
            unrelated = create(addressLine2="Suite 2", duplicateReviewToken="check")
            self.assertEqual(unrelated.status_code, 201, unrelated.text)
            duplicate = {
                "displayName": "Separate property",
                "addressLine1": "12 MAIN  street",
                "addressLine2": "suite 1",
            }
            review = create(**duplicate, duplicateReviewToken="check")
            self.assertEqual(review.status_code, 400, review.text)
            previous = review.json()["detail"]
            self.assertEqual(previous["code"], "portfolio_duplicate_review")
            self.assertEqual([item["id"] for item in previous["candidates"]], [first.json()["id"]])
            archived = client.post(
                f"/api/properties/{first.json()['id']}/archive",
                json={
                    "confirmed": True,
                    "expectedPropertyRevision": first.json()["propertyRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(archived.status_code, 200, archived.text)
            changed = create(**duplicate, duplicateReviewToken=previous["reviewToken"])
            self.assertEqual(changed.status_code, 400, changed.text)
            current = changed.json()["detail"]
            self.assertEqual(current["candidates"][0]["status"], "archived")
            key = str(uuid4())
            confirmed = {
                **duplicate,
                "idempotencyKey": key,
                "duplicateReviewToken": current["reviewToken"],
            }
            first_commit = create(**confirmed)
            self.assertEqual(first_commit.status_code, 201, first_commit.text)
            self.assertEqual(create(**confirmed).json(), first_commit.json())

    def test_space_patch_archive_and_restore_api(self) -> None:
        config = Path(self.temp.name) / "space-api-config.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}),
            encoding="utf-8",
        )
        with TestClient(create_app(config)) as client:
            created = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Oak offices",
                    "addressLine1": "10 Oak Road",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "office",
                    "inventoryLayout": "office_suites",
                    "ownerships": [{"ownerKind": "local_operator"}],
                    "spaces": [{"displayName": "Suite A"}, {"displayName": "Suite B"}],
                },
            )
            self.assertEqual(created.status_code, 201)
            space_id = created.json()["spaces"][0]["id"]
            patched = client.patch(
                f"/api/spaces/{space_id}",
                json={
                    "displayName": "Suite 101",
                    "notes": "North wing",
                    "expectedPropertyRevision": 1,
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(patched.status_code, 200)
            self.assertEqual(patched.json()["displayName"], "Suite 101")
            self.assertEqual(
                client.post(
                    f"/api/spaces/{space_id}/archive",
                    json={
                        "confirmed": True,
                        "expectedPropertyRevision": 2,
                        "idempotencyKey": str(uuid4()),
                    },
                ).status_code,
                200,
            )
            self.assertEqual(
                client.post(
                    f"/api/spaces/{space_id}/restore",
                    json={"expectedPropertyRevision": 3, "idempotencyKey": str(uuid4())},
                ).status_code,
                200,
            )

    def test_partial_property_patch_normalizes_values_and_preserves_archival_time(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        archived = inventory_command(self.service, "archive_property", property.id, confirmed=True)
        updated = inventory_command(
            self.service,
            "patch_property",
            property.id,
            {"displayName": "  Updated Maple  ", "countryCode": "us"},
        )
        self.assertEqual(updated.display_name, "Updated Maple")
        self.assertEqual(updated.country_code, "US")
        self.assertEqual(updated.archived_at, archived.archived_at)

    def test_spaces_have_explicit_unknown_statuses_and_statuses_are_independent(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        initial = self.service.get_space_status(space_id)
        self.assertEqual(initial["currentOccupancy"]["occupancyStatus"], "unknown")
        self.assertEqual(initial["availability"]["availabilityStatus"], "unknown")
        changed = self._classify_space(
            space_id,
            SpaceClassificationCommand(
                occupancy=OccupancyCommand("vacant", date.today().isoformat()),
            ),
        )
        self.assertEqual(changed["currentOccupancy"]["occupancyStatus"], "vacant")
        self.assertEqual(changed["availability"]["availabilityStatus"], "unknown")

    def test_scheduled_transition_does_not_change_current_status_and_can_be_cancelled(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        scheduled = self._change_occupancy(space_id, OccupancyCommand("occupied", "2099-01-01"))
        self.assertEqual(scheduled["currentOccupancy"]["occupancyStatus"], "unknown")
        period_id = scheduled["scheduledOccupancy"]["id"]
        restored = self._cancel_scheduled_occupancy(space_id, period_id)
        self.assertIsNone(restored["scheduledOccupancy"])
        self.assertEqual(restored["currentOccupancy"]["occupancyStatus"], "unknown")

    def test_occupied_or_scheduled_space_cannot_be_archived(self) -> None:
        office = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                "Oak office",
                "1 Oak",
                "Portland",
                "US",
                "office",
                (OwnershipInput("local_operator"),),
                region="OR",
                inventory_layout="office_suites",
                spaces=(SpaceCreateCommand("A"), SpaceCreateCommand("B")),
            ),
        )
        space_id = self.service.get_property(office.id)["spaces"][0]["id"]
        self._classify_space(
            space_id,
            SpaceClassificationCommand(
                OccupancyCommand("occupied", date.today().isoformat()),
                AvailabilityCommand("not_available"),
            ),
        )
        with self.assertRaises(PortfolioError):
            inventory_command(self.service, "archive_space", space_id, confirmed=True)
        self._change_occupancy(space_id, OccupancyCommand("vacant", "2099-01-01"))
        with self.assertRaises(PortfolioError):
            inventory_command(self.service, "archive_space", space_id, confirmed=True)

    def test_availability_date_rules_and_property_summary(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        with self.assertRaisesRegex(PortfolioError, '"Available later" requires a date'):
            AvailabilityCommand("available_on")
        with self.assertRaisesRegex(PortfolioError, 'Only "Available later" may include'):
            AvailabilityCommand("available_now", "2099-01-01")
        with self.assertRaises(PortfolioError):
            self._change_availability(space_id, AvailabilityCommand("available_on", "2000-01-01"))
        self._change_availability(space_id, AvailabilityCommand("available_on", "2099-01-01"))
        detail = self.service.get_property(property.id)
        self.assertEqual(detail["statusSummary"]["availableLaterCount"], 1)
        self.assertEqual(
            self.service.page_properties(availability_filter="available_on")["items"][0]["id"],
            property.id,
        )

    def test_availability_becomes_available_now_on_its_date(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        self._change_availability(
            space_id,
            AvailabilityCommand("available_on", date.today().isoformat()),
        )
        status = self.service.get_space_status(space_id)
        self.assertEqual(status["availability"]["availabilityStatus"], "available_now")
        self.assertEqual(status["availability"]["availableOn"], date.today().isoformat())
        summary = self.service.get_property(property.id)["statusSummary"]
        self.assertEqual(summary["availableNowCount"], 1)
        self.assertEqual(summary["availableLaterCount"], 0)

    def test_availability_note_can_change_after_the_recorded_opening(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        today = self.service.get_space_status(space_id)["effectiveLocalDate"]
        self._change_availability(
            space_id, AvailabilityCommand("available_on", today, "Original note")
        )
        tomorrow = self.service._instant() + timedelta(days=1)
        with patch.object(self.service, "_instant", return_value=tomorrow):
            updated = self._change_availability(
                space_id, AvailabilityCommand("available_on", today, "Updated note")
            )
            self.assertEqual(updated["availability"]["availableOn"], today)
            self.assertEqual(updated["availability"]["effectiveStatus"], "available_now")
            self.assertEqual(updated["availability"]["note"], "Updated note")
            with self.assertRaisesRegex(PortfolioError, "A leasing date cannot be in the past"):
                self._change_availability(
                    space_id, AvailabilityCommand("available_on", "2000-01-01")
                )

    def test_current_occupancy_correction_and_future_reschedule_preserve_history(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        current_id = self.service.get_space_status(space_id)["currentOccupancy"]["id"]
        corrected = self._correct_occupancy(
            space_id,
            current_id,
            OccupancyCorrectionCommand(
                OccupancyCommand("vacant", date.today().isoformat(), "Corrected"), "Wrong entry"
            ),
        )
        self.assertEqual(corrected["currentOccupancy"]["occupancyStatus"], "vacant")
        scheduled = self._change_occupancy(
            space_id, OccupancyCommand("occupied", "2090-01-01", "Planned")
        )
        scheduled_id = scheduled["scheduledOccupancy"]["id"]
        rescheduled = self._reschedule_scheduled_occupancy(
            space_id,
            scheduled_id,
            OccupancyCommand("vacant", "2090-02-01", "Moved"),
        )
        self.assertEqual(rescheduled["scheduledOccupancy"]["startsOn"], "2090-02-01")
        periods = self.service.unit_of_work.space_statuses([space_id])[0][space_id]
        self.assertEqual(len([item for item in periods if item.record_state == "superseded"]), 2)

    def test_space_status_discloses_timezone_effective_date_and_attention_facts(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        status = self.service.get_space_status(space_id)
        self.assertIn("asOf", status)
        self.assertEqual(
            status["effectiveLocalDate"],
            datetime.fromisoformat(status["asOf"])
            .astimezone(ZoneInfo("America/Los_Angeles"))
            .date()
            .isoformat(),
        )
        self.assertEqual(
            {item["code"] for item in status["attentionReasons"]},
            {
                "occupancy_unknown",
                "availability_unknown",
            },
        )
        self.assertEqual(status["availability"]["recordedStatus"], "unknown")
        self.assertEqual(status["availability"]["effectiveStatus"], "unknown")

    def test_status_api_rejects_invalid_availability_and_returns_a_scheduled_transition(
        self,
    ) -> None:
        config = Path(self.temp.name) / "status-api-config.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}), encoding="utf-8"
        )
        with TestClient(create_app(config)) as client:
            created = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Status home",
                    "addressLine1": "9 Status Lane",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "single_family_home",
                    "ownerships": [{"ownerKind": "local_operator"}],
                    "spaces": [
                        {
                            "displayName": "Whole home",
                            "occupancy": {
                                "occupancyStatus": "vacant",
                                "effectiveOn": date.today().isoformat(),
                            },
                        }
                    ],
                },
            )
            self.assertEqual(created.status_code, 201)
            space_id = created.json()["spaces"][0]["id"]
            self.assertEqual(
                client.put(
                    f"/api/spaces/{space_id}/availability",
                    json={"availabilityStatus": "available_on"},
                ).status_code,
                422,
            )
            changed = client.put(
                f"/api/spaces/{space_id}/occupancy",
                json={
                    "occupancyStatus": "occupied",
                    "effectiveOn": "2099-01-01",
                    "expectedRevision": 0,
                    "idempotencyKey": "schedule-status",
                },
            )
            self.assertEqual(changed.status_code, 200)
            self.assertEqual(changed.json()["scheduledOccupancy"]["occupancyStatus"], "occupied")

    def test_future_initial_occupancy_is_rejected_without_creating_a_property(self) -> None:
        with self.assertRaises(PortfolioError):
            inventory_command(
                self.service,
                "create_property",
                PropertyCreateCommand(
                    "Future home",
                    "1 Future Way",
                    "Portland",
                    "US",
                    "single_family_home",
                    (OwnershipInput("local_operator"),),
                    region="OR",
                    spaces=(
                        SpaceCreateCommand(
                            "Whole home",
                            initial_occupancy=OccupancyCommand("occupied", "2099-01-01"),
                        ),
                    ),
                ),
            )
        self.assertEqual(self.service.page_properties()["items"], [])

    def test_normal_occupancy_change_rejects_same_day_overwrite(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        with self.assertRaises(PortfolioError):
            self._change_occupancy(
                space_id,
                OccupancyCommand("vacant", date.today().isoformat()),
            )

    def test_only_latest_scheduled_transition_can_be_cancelled(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        first = self._change_occupancy(space_id, OccupancyCommand("vacant", "2090-01-01"))
        first_id = first["scheduledOccupancy"]["id"]
        self._change_occupancy(space_id, OccupancyCommand("occupied", "2091-01-01"))
        with self.assertRaises(PortfolioError):
            self._cancel_scheduled_occupancy(space_id, first_id)
        self.assertEqual(
            self.service.get_space_status(space_id)["scheduledOccupancy"]["id"], first_id
        )

    def test_classification_is_atomic_and_uses_one_correlation_id(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        before_count = len(self.audit.history())
        result = self._classify_space(
            space_id,
            SpaceClassificationCommand(
                OccupancyCommand("vacant", date.today().isoformat(), "Ready"),
                AvailabilityCommand("available_now", note="List it"),
            ),
        )
        self.assertEqual(result["currentOccupancy"]["occupancyStatus"], "vacant")
        self.assertEqual(result["availability"]["availabilityStatus"], "available_now")
        events = self.audit.history()[before_count:]
        self.assertEqual(len(events), 2)
        self.assertEqual(len({event.correlation_id for event in events}), 1)

    def test_classification_rejects_past_leasing_date_without_changing_occupancy(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        before = self.service.get_space_status(space_id)
        today = date.fromisoformat(before["effectiveLocalDate"])
        with self.assertRaisesRegex(PortfolioError, "A leasing date cannot be in the past"):
            self._classify_space(
                space_id,
                SpaceClassificationCommand(
                    OccupancyCommand("vacant", today.isoformat()),
                    AvailabilityCommand("available_on", (today - timedelta(days=1)).isoformat()),
                ),
            )
        after = self.service.get_space_status(space_id)
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["currentOccupancy"], before["currentOccupancy"])
        self.assertEqual(after["availability"], before["availability"])

    def test_classification_audit_failure_rolls_back_both_statuses(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        command = SpaceClassificationCommand(
            OccupancyCommand("vacant", date.today().isoformat()),
            AvailabilityCommand("available_now"),
        )
        with patch.object(
            self.service.unit_of_work.recorder,
            "record_change",
            side_effect=sqlite3.DatabaseError("audit unavailable"),
        ):
            with self.assertRaises(sqlite3.DatabaseError):
                self._classify_space(space_id, command)
        status = self.service.get_space_status(space_id)
        self.assertEqual(status["currentOccupancy"]["occupancyStatus"], "unknown")
        self.assertEqual(status["availability"]["availabilityStatus"], "unknown")

    def test_filters_ignore_archived_spaces(self) -> None:
        office = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                "Filter office",
                "8 Filter",
                "Portland",
                "US",
                "office",
                (OwnershipInput("local_operator"),),
                region="OR",
                inventory_layout="office_suites",
                spaces=(SpaceCreateCommand("A"), SpaceCreateCommand("B")),
            ),
        )
        space_id = self.service.get_property(office.id)["spaces"][0]["id"]
        self._change_availability(space_id, AvailabilityCommand("available_now"))
        inventory_command(self.service, "archive_space", space_id, confirmed=True)
        self.assertEqual(
            self.service.page_properties(availability_filter="available_now")["items"], []
        )

    def test_needs_attention_query_accepts_true_and_false(self) -> None:
        config = Path(self.temp.name) / "attention-api-config.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}), encoding="utf-8"
        )
        with TestClient(create_app(config)) as client:
            created = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Attention home",
                    "addressLine1": "7 Review",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "single_family_home",
                    "ownerships": [{"ownerKind": "local_operator"}],
                },
            )
            self.assertEqual(created.status_code, 201)
            true_results = client.get("/api/properties", params={"needsAttention": "true"})
            false_results = client.get("/api/properties", params={"needsAttention": "false"})
            self.assertEqual(true_results.status_code, 200)
            self.assertEqual(false_results.status_code, 200)
            self.assertEqual(len(true_results.json()["items"]), 1)
            self.assertEqual(false_results.json()["items"], [])
            space_id = created.json()["spaces"][0]["id"]
            classified = client.put(
                f"/api/spaces/{space_id}/classification",
                json={
                    "occupancy": {
                        "occupancyStatus": "vacant",
                        "effectiveOn": date.today().isoformat(),
                    },
                    "availability": {"availabilityStatus": "available_now"},
                    "expectedRevision": 0,
                    "idempotencyKey": "classify-attention",
                },
            )
            self.assertEqual(classified.status_code, 200)
            self.assertEqual(classified.json()["currentOccupancy"]["occupancyStatus"], "vacant")
            self.assertEqual(
                len(
                    client.get("/api/properties", params={"needsAttention": "false"}).json()[
                        "items"
                    ]
                ),
                1,
            )

    def test_classification_can_complete_unknown_values_separately(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]

        availability_only = self._classify_space(
            space_id,
            SpaceClassificationCommand(
                availability=AvailabilityCommand("available_now"),
            ),
        )
        self.assertEqual(
            availability_only["currentOccupancy"]["occupancyStatus"],
            "unknown",
        )
        self.assertEqual(
            availability_only["availability"]["availabilityStatus"],
            "available_now",
        )

        occupancy_later = self._classify_space(
            space_id,
            SpaceClassificationCommand(
                occupancy=OccupancyCommand("vacant", date.today().isoformat()),
            ),
        )
        self.assertEqual(
            occupancy_later["currentOccupancy"]["occupancyStatus"],
            "vacant",
        )
        self.assertEqual(
            occupancy_later["availability"]["availabilityStatus"],
            "available_now",
        )

    def test_later_classification_preserves_historical_unknown_period(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute(
                "UPDATE space_occupancy_periods SET starts_on = ? WHERE space_id = ?",
                (yesterday, space_id),
            )

        self._classify_space(
            space_id,
            SpaceClassificationCommand(
                occupancy=OccupancyCommand("vacant", date.today().isoformat()),
            ),
        )
        periods = self.service.unit_of_work.space_statuses([space_id])[0][space_id]
        self.assertEqual(
            [(item.occupancy_status, item.starts_on, item.ends_on) for item in periods],
            [
                ("unknown", yesterday, date.today().isoformat()),
                ("vacant", date.today().isoformat(), None),
            ],
        )

    def test_normal_occupancy_change_rejects_historical_date(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        with self.assertRaisesRegex(PortfolioError, "cannot take effect in the past"):
            self._change_occupancy(
                space_id,
                OccupancyCommand(
                    "vacant",
                    (date.today() - timedelta(days=1)).isoformat(),
                ),
            )

    def test_status_exposes_all_scheduled_transitions_and_latest_can_be_cancelled(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        self._change_occupancy(
            space_id,
            OccupancyCommand("vacant", "2090-01-01"),
        )
        status = self._change_occupancy(
            space_id,
            OccupancyCommand("occupied", "2091-01-01"),
        )
        timeline = status["scheduledOccupancyTimeline"]
        self.assertEqual(
            [item["startsOn"] for item in timeline],
            ["2090-01-01", "2091-01-01"],
        )
        latest_id = timeline[-1]["id"]
        cancelled = self._cancel_scheduled_occupancy(space_id, latest_id)
        self.assertEqual(
            [item["startsOn"] for item in cancelled["scheduledOccupancyTimeline"]],
            ["2090-01-01"],
        )

    def test_scheduled_replacement_is_atomic_and_preserves_superseded_record(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        scheduled = self._change_occupancy(
            space_id,
            OccupancyCommand("vacant", "2090-01-01"),
        )
        old_id = scheduled["scheduledOccupancy"]["id"]
        replaced = self._replace_scheduled_occupancy(
            space_id,
            old_id,
            OccupancyCommand("occupied", "2090-01-01", "Corrected"),
        )
        replacement = replaced["scheduledOccupancy"]
        periods = self.service.unit_of_work.space_statuses([space_id])[0][space_id]
        old = next(item for item in periods if item.id == old_id)
        self.assertEqual(old.record_state, "superseded")
        self.assertEqual(old.superseded_by_id, replacement["id"])
        self.assertEqual(replacement["occupancyStatus"], "occupied")

    def test_portfolio_status_summary_aggregates_active_properties(self) -> None:
        first = self._property([OwnershipInput("local_operator")])
        self._property([OwnershipInput("local_operator")])
        first_space = self.service.get_property(first.id)["spaces"][0]["id"]
        self._classify_space(
            first_space,
            SpaceClassificationCommand(
                OccupancyCommand("vacant", date.today().isoformat()),
                AvailabilityCommand("available_now"),
            ),
        )
        summary = self.service.portfolio_status_summary()
        self.assertEqual(summary["activePropertyCount"], 2)
        self.assertEqual(summary["activeSpaceCount"], 2)
        self.assertEqual(summary["vacantCount"], 1)
        self.assertEqual(summary["unknownOccupancyCount"], 1)
        self.assertEqual(summary["availableNowCount"], 1)
        self.assertEqual(summary["needsAttentionPropertyCount"], 1)
        self.assertEqual(summary["unknownAvailabilityCount"], 1)
        scoped = self.service.portfolio_status_summary(first.id)
        self.assertEqual(scoped["activeSpaceCount"], 1)
        self.assertEqual(scoped["availableNowCount"], 1)
        self.assertEqual(scoped["unknownAvailabilityCount"], 0)

    def test_summary_is_one_aggregate_for_empty_and_large_inventory(self) -> None:
        engine = self.service.unit_of_work.engine

        def summary():
            queries = []

            def capture(_connection, _cursor, statement, _parameters, _context, _many):
                if statement.lstrip().upper().startswith("SELECT"):
                    queries.append(statement)

            event.listen(engine, "before_cursor_execute", capture)
            try:
                with patch.object(
                    self.service,
                    "page_properties",
                    side_effect=AssertionError("unbounded hydration"),
                ):
                    result = self.service.portfolio_status_summary()
            finally:
                event.remove(engine, "before_cursor_execute", capture)
            self.assertEqual(len(queries), 1)
            return result

        self.assertEqual(summary()["activeSpaceCount"], 0)
        self._property([OwnershipInput("local_operator")])
        self.assertEqual(summary()["activeSpaceCount"], 1)
        for _ in range(10):
            self._property([OwnershipInput("local_operator")])
        result = summary()
        self.assertEqual(result["activePropertyCount"], 11)
        self.assertEqual(result["unknownOccupancyCount"], 11)
        self.assertEqual(result["needsAttentionSpaceCount"], 11)

    def test_summary_uses_each_property_local_date_and_excludes_archived_inventory(self) -> None:
        captured = datetime.fromisoformat("2026-01-02T06:00:00+00:00")
        self.service._clock = lambda: captured
        west = self._property([OwnershipInput("local_operator")])
        east = self._property([OwnershipInput("local_operator")])
        inventory_command(
            self.service,
            "patch_property",
            east.id,
            {
                "addressLine1": "11 Broadway",
                "city": "New York",
                "region": "NY",
                "postalCode": "10001",
            },
        )
        archived = self._property([OwnershipInput("local_operator")])
        inventory_command(self.service, "archive_property", archived.id, confirmed=True)
        for property in (west, east):
            record = self.service.get_property(property.id)
            self._classify_space(
                record["spaces"][0]["id"],
                SpaceClassificationCommand(
                    OccupancyCommand("occupied", record["effectiveLocalDate"]),
                    AvailabilityCommand("available_on", "2026-01-02"),
                ),
            )
        result = self.service.portfolio_status_summary()
        self.assertEqual(result["activePropertyCount"], 2)
        self.assertEqual(result["activeSpaceCount"], 2)
        self.assertEqual(result["occupiedCount"], 2)
        self.assertEqual(result["availableNowCount"], 1)
        self.assertEqual(result["availableLaterCount"], 1)
        self.assertEqual(result["nearestAvailableOn"], "2026-01-02")
        self.assertEqual(result["needsAttentionSpaceCount"], 0)
        self.assertEqual(result["asOf"], captured.isoformat())

    def test_unit_capacity_recount_uses_staged_inventory_and_rolls_back(self):
        from dataclasses import replace
        from app.modules.hosted_access.application.standalone_policy import (
            StandaloneUnlimitedPolicy,
        )
        from app.modules.hosted_access.application.unit_capacity import CapacitySnapshot

        home = self._property([OwnershipInput("local_operator")])
        store = self.service.unit_of_work

        def stage(transaction):
            snapshot = CapacitySnapshot.capture(
                StandaloneUnlimitedPolicy(), transaction.active_unit_count
            )
            rental = transaction.spaces(home.id)[0]
            transaction.replace_space(
                replace(rental, status="archived", archived_at=rental.updated_at)
            )
            staged = snapshot.evaluate(transaction.active_unit_count(), now=100)
            self.assertEqual(staged, snapshot.preview(-1, now=100))
            self.assertEqual(staged.resulting, 0)
            raise RuntimeError("discard stage")

        with self.assertRaisesRegex(RuntimeError, "discard stage"):
            store.write(stage)
        self.assertEqual(store.read(lambda tx: tx.active_unit_count()), 1)

    def test_local_unit_capacity_counts_portfolio_without_reserving(self):
        self._property([OwnershipInput("local_operator")])
        config = Path(self.temp.name) / "capacity-config.json"
        config.write_text(json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}))
        app = create_app(config)
        with TestClient(app) as client:
            for _ in range(2):
                preview = client.get("/api/portfolio/unit-capacity?delta=100")
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.json()["current"], 1)
                self.assertEqual(preview.json()["resulting"], 101)
                self.assertIsNone(preview.json()["limit"])
                self.assertNotIn("X-EPM-Module-Degraded", preview.headers)
            invalid = client.get("/api/portfolio/unit-capacity?delta=-2")
            self.assertEqual(invalid.status_code, 422)
            self.assertEqual(invalid.json()["detail"]["code"], "invalid_unit_delta")
            for mode in ("read_only", "blocked"):
                report = ModuleIntegrityReport(
                    module="portfolio",
                    access_mode=mode,
                    diagnostic_code="test",
                    safe_summary="Test",
                    detected_at_utc="2026-12-23T00:00:00Z",
                    finding_digest="a" * 64,
                    findings=(),
                    suggested_actions=(),
                )
                app.state.workspace_runtime.replace_degraded_modules({"portfolio": report})
                response = client.get("/api/portfolio/unit-capacity?delta=1")
                if mode == "read_only":
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.json()["allowed"])
                    self.assertEqual(response.headers["X-EPM-Module-Degraded"], "portfolio")
                else:
                    self.assertEqual(response.status_code, 503)
                    detail = response.json()["detail"]
                    self.assertEqual(detail["code"], "module_degraded")
                    self.assertEqual(detail["accessMode"], "blocked")
                    self.assertNotIn("outcome", detail)

    def test_status_api_uses_typed_dates_and_exposes_summary_and_replacement(self) -> None:
        config = Path(self.temp.name) / "typed-status-api-config.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}),
            encoding="utf-8",
        )
        with TestClient(create_app(config)) as client:
            created = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Typed status home",
                    "addressLine1": "8 Contract Way",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "single_family_home",
                    "ownerships": [{"ownerKind": "local_operator"}],
                },
            )
            space_id = created.json()["spaces"][0]["id"]
            malformed_occupancy = client.put(
                f"/api/spaces/{space_id}/occupancy",
                json={"occupancyStatus": "vacant", "effectiveOn": "not-a-date"},
            )
            malformed_availability = client.put(
                f"/api/spaces/{space_id}/availability",
                json={"availabilityStatus": "available_on", "availableOn": "not-a-date"},
            )
            self.assertEqual(malformed_occupancy.status_code, 422)
            self.assertEqual(malformed_availability.status_code, 422)

            first = client.put(
                f"/api/spaces/{space_id}/occupancy",
                json={
                    "occupancyStatus": "vacant",
                    "effectiveOn": "2090-01-01",
                    "expectedRevision": 0,
                    "idempotencyKey": "first-transition",
                },
            )
            second = client.put(
                f"/api/spaces/{space_id}/occupancy",
                json={
                    "occupancyStatus": "occupied",
                    "effectiveOn": "2091-01-01",
                    "expectedRevision": 1,
                    "idempotencyKey": "second-transition",
                },
            )
            self.assertEqual(first.status_code, 200)
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()["revision"], 2)
            self.assertIsNotNone(second.json()["operationId"])
            timeline = second.json()["scheduledOccupancyTimeline"]
            self.assertEqual(len(timeline), 2)
            latest_id = timeline[-1]["id"]
            replacement = client.put(
                f"/api/spaces/{space_id}/occupancy/scheduled/{latest_id}/replace",
                json={
                    "occupancyStatus": "vacant",
                    "effectiveOn": "2091-01-01",
                    "expectedRevision": 2,
                    "idempotencyKey": "replace-transition",
                },
            )
            self.assertEqual(replacement.status_code, 200)
            replay = client.put(
                f"/api/spaces/{space_id}/occupancy/scheduled/{latest_id}/replace",
                json={
                    "occupancyStatus": "vacant",
                    "effectiveOn": "2091-01-01",
                    "expectedRevision": 2,
                    "idempotencyKey": "replace-transition",
                },
            )
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json()["operationId"], replacement.json()["operationId"])
            self.assertEqual(
                replacement.json()["scheduledOccupancyTimeline"][-1]["occupancyStatus"],
                "vacant",
            )
            breakdown = client.get("/api/portfolio/unit-breakdown")
            self.assertEqual(breakdown.status_code, 200)
            summary = client.get("/api/portfolio/status-summary")
            self.assertEqual(breakdown.json()["active"], summary.json()["activeSpaceCount"])
            self.assertEqual(summary.status_code, 200)
            self.assertEqual(summary.json()["activePropertyCount"], 1)

    def test_classification_rejects_explicit_unknown_targets(self) -> None:
        with self.assertRaisesRegex(PortfolioError, "occupied or vacant"):
            SpaceClassificationCommand(
                occupancy=OccupancyCommand("unknown", date.today().isoformat()),
            )
        with self.assertRaisesRegex(PortfolioError, "known status"):
            SpaceClassificationCommand(
                availability=AvailabilityCommand("unknown"),
            )

    def test_api_rejects_unknown_classification_and_maps_source_conflict(self) -> None:
        config = Path(self.temp.name) / "conflict-api-config.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}),
            encoding="utf-8",
        )
        with TestClient(create_app(config)) as client:
            created = client.post(
                "/api/properties",
                json={
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "displayName": "Conflict home",
                    "addressLine1": "9 Source Way",
                    "city": "Portland",
                    "countryCode": "US",
                    "region": "OR",
                    "propertyType": "single_family_home",
                    "ownerships": [{"ownerKind": "local_operator"}],
                },
            )
            space_id = created.json()["spaces"][0]["id"]
            unknown = client.put(
                f"/api/spaces/{space_id}/classification",
                json={
                    "occupancy": {
                        "occupancyStatus": "unknown",
                        "effectiveOn": date.today().isoformat(),
                    }
                },
            )
            self.assertEqual(unknown.status_code, 422)

            with sqlite3.connect(self.workspace.paths.database) as connection:
                connection.execute(
                    "UPDATE space_availability "
                    "SET source_kind = 'listing', source_id = 'listing-1' "
                    "WHERE space_id = ?",
                    (space_id,),
                )
            conflict = client.put(
                f"/api/spaces/{space_id}/availability",
                json={
                    "availabilityStatus": "available_now",
                    "expectedRevision": 0,
                    "idempotencyKey": "source-conflict",
                },
            )
            self.assertEqual(conflict.status_code, 409)

    def test_source_owned_classification_and_timeline_conflicts_raise_conflict(self) -> None:
        property = self._property([OwnershipInput("local_operator")])
        occupancy_space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute(
                "UPDATE space_occupancy_periods "
                "SET source_kind = 'lease', source_id = 'lease-1' "
                "WHERE space_id = ?",
                (occupancy_space_id,),
            )
        with self.assertRaises(PortfolioConflictError):
            self._classify_space(
                occupancy_space_id,
                SpaceClassificationCommand(
                    occupancy=OccupancyCommand("vacant", date.today().isoformat()),
                ),
            )

        property = self._property([OwnershipInput("local_operator")])
        availability_space_id = self.service.get_property(property.id)["spaces"][0]["id"]
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute(
                "UPDATE space_availability "
                "SET source_kind = 'listing', source_id = 'listing-1' "
                "WHERE space_id = ?",
                (availability_space_id,),
            )
        with self.assertRaises(PortfolioConflictError):
            self._classify_space(
                availability_space_id,
                SpaceClassificationCommand(
                    availability=AvailabilityCommand("available_now"),
                ),
            )

        scheduled = self._change_occupancy(
            availability_space_id,
            OccupancyCommand("vacant", "2090-01-01"),
        )
        with sqlite3.connect(self.workspace.paths.database) as connection:
            connection.execute(
                "UPDATE space_occupancy_periods "
                "SET source_kind = 'lease', source_id = 'lease-2' "
                "WHERE id = ?",
                (scheduled["scheduledOccupancy"]["id"],),
            )
        with self.assertRaises(PortfolioConflictError):
            self._change_occupancy(
                availability_space_id,
                OccupancyCommand("occupied", "2090-01-01"),
            )

    def test_initial_ownership_start_date_can_be_extended_earlier_without_prior_history(
        self,
    ) -> None:
        owner = create_party(self.service, PartyCreateCommand("individual", "Sam Rivera"))
        property = self._property([OwnershipInput("client_owner", party_id=owner.id)])
        earlier = (date.today() - timedelta(days=30)).isoformat()
        updated = inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("client_owner", party_id=owner.id),),
            earlier,
        )
        active = [item for item in updated["ownerships"] if item["endsOn"] is None]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["startsOn"], earlier)
        self.assertEqual(active[0]["partyId"], owner.id)

        # Scheduled future ownership changes still block earlier effective dates.
        future_date = (date.today() + timedelta(days=30)).isoformat()
        inventory_command(
            self.service,
            "replace_ownerships",
            property.id,
            (OwnershipInput("local_operator"),),
            future_date,
        )
        with self.assertRaisesRegex(
            PortfolioError,
            "Ownership changes cannot be scheduled before an existing future change.",
        ):
            inventory_command(
                self.service,
                "replace_ownerships",
                property.id,
                (OwnershipInput("client_owner", party_id=owner.id),),
                (date.today() - timedelta(days=45)).isoformat(),
            )

        # Prior ended ownership history also blocks backdating before it.
        property_with_history = self._property([OwnershipInput("local_operator")])
        inventory_command(
            self.service,
            "replace_ownerships",
            property_with_history.id,
            (OwnershipInput("local_operator"),),
            earlier,
        )
        inventory_command(
            self.service,
            "replace_ownerships",
            property_with_history.id,
            (OwnershipInput("client_owner", party_id=owner.id),),
            (date.today() - timedelta(days=10)).isoformat(),
        )
        with self.assertRaisesRegex(
            PortfolioError,
            "Ownership effective date cannot precede an active relationship.",
        ):
            inventory_command(
                self.service,
                "replace_ownerships",
                property_with_history.id,
                (OwnershipInput("client_owner", party_id=owner.id),),
                (date.today() - timedelta(days=20)).isoformat(),
            )

    def test_us_property_postal_code_validation(self):
        with self.assertRaisesRegex(
            PortfolioError,
            "US postal code must be 5 digits or ZIP\\+4",
        ):
            inventory_command(
                self.service,
                "create_property",
                PropertyCreateCommand(
                    display_name="Invalid ZIP",
                    property_type="single_family_home",
                    address_line_1="100 Main St",
                    city="Portland",
                    region="OR",
                    postal_code="ABCDE",
                    country_code="US",
                    ownerships=(OwnershipInput("local_operator"),),
                ),
            )
        for code in ("９４１０５", "94105-１２３４"):
            with self.assertRaisesRegex(PortfolioError, "US postal code"):
                inventory_command(
                    self.service,
                    "create_property",
                    PropertyCreateCommand(
                        display_name="Unicode",
                        property_type="single_family_home",
                        address_line_1="10 Main St",
                        city="Portland",
                        region="OR",
                        postal_code=code,
                        country_code="US",
                        ownerships=(OwnershipInput("local_operator"),),
                    ),
                )
        valid_five = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                display_name="Five Digit ZIP",
                property_type="single_family_home",
                address_line_1="101 Main St",
                city="Portland",
                region="OR",
                postal_code="97201",
                country_code="US",
                ownerships=(OwnershipInput("local_operator"),),
            ),
        )
        self.assertEqual(valid_five.postal_code, "97201")
        for code in ("９４１０５", "94105-１２３４"):
            with self.assertRaisesRegex(PortfolioError, "US postal code"):
                self.service.patch_property(
                    valid_five.id,
                    {"postalCode": code},
                    expected_revision=1,
                    idempotency_key=str(uuid4()),
                )
        valid_nine = inventory_command(
            self.service,
            "create_property",
            PropertyCreateCommand(
                display_name="ZIP+4",
                property_type="single_family_home",
                address_line_1="102 Main St",
                city="Portland",
                region="OR",
                postal_code="97201-1234",
                country_code="US",
                ownerships=(OwnershipInput("local_operator"),),
            ),
        )
        self.assertEqual(valid_nine.postal_code, "97201-1234")

    def test_source_timeline_rejects_missing_current_occupancy_period(self) -> None:
        from app.modules.portfolio.application.source_timeline import (
            PortfolioSourceTimelineService,
        )
        from app.modules.portfolio.domain.models import SpaceOccupancyPeriod

        future_only = SpaceOccupancyPeriod(
            id=str(uuid4()),
            space_id=str(uuid4()),
            occupancy_status="occupied",
            starts_on="2026-12-16",
            ends_on=None,
            record_state="valid",
            superseded_by_id=None,
            source_kind="lease",
            source_id=str(uuid4()),
            note=None,
            created_at="2026-12-15T00:00:00+00:00",
            ended_at=None,
            cancelled_at=None,
        )
        with self.assertRaisesRegex(PortfolioConflictError, "without a current occupancy period"):
            PortfolioSourceTimelineService._validate_timeline(
                (future_only,), effective_on="2026-12-15"
            )
