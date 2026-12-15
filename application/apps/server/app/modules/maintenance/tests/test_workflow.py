from __future__ import annotations

from app.modules.finance.tests.commands import expense_command

from app.modules.portfolio.tests.commands import archive_party, inventory_command

import json
import tempfile
import unittest
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.platform.testing_client import LocalApiClient as TestClient
from sqlalchemy import event, text

from app.bootstrap.api import create_app
from app.bootstrap.communication_context import SQLiteCommunicationContextOperations
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.communications.application.service import (
    CommunicationCommand,
    CommunicationService,
    LinkInput,
    ParticipantInput,
)
from app.modules.communications.infrastructure.link_reader import SQLiteCommunicationLinkReader
from app.modules.intake.infrastructure.source_reader import SQLiteIntakeSourceReader
from app.modules.communications.infrastructure.unit_of_work import SQLiteCommunicationUnitOfWork
from app.modules.files.application.ports import FileLink
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.finance.application.expense_service import ExpenseService
from app.modules.finance.domain.expense_models import ExpenseCreateCommand
from app.modules.finance.domain.models import VoidCommand
from app.modules.finance.infrastructure.expense_context_reader import SQLiteExpenseContextReader
from app.modules.finance.infrastructure.expense_unit_of_work import SQLiteExpenseUnitOfWork
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.leases.tests.commands import lease_command
from app.modules.leases.application.service import (
    LeaseCreateCommand,
    LeaseService,
    ParticipantCommand,
    TermCommand,
)
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.infrastructure.unit_of_work import SQLiteLeaseUnitOfWork
from app.modules.maintenance.application.file_links import MaintenanceFileLinkValidator
from app.modules.maintenance.application.service import MaintenanceService
from app.modules.maintenance.application.work_journal_service import WorkJournalService
from app.modules.maintenance.domain.audit_policy import MAINTENANCE_ACTIVITY_POLICY
from app.modules.maintenance.domain.models import (
    AppointmentCreate,
    AssignmentCreate,
    CostCreate,
    IssueCreate,
    MaintenanceConflictError,
    MaintenanceError,
    QuoteCreate,
    ReporterAttribution,
    ReporterCorrection,
)
from app.modules.maintenance.domain.work_journal import WorkJournalCreate
from app.modules.maintenance.infrastructure.file_link_facts import SQLiteMaintenanceFileLinkFacts
from app.modules.maintenance.infrastructure.unit_of_work import SQLiteMaintenanceUnitOfWork
from app.modules.parties.application.service import PartyCreateCommand, SharedPartyFactory
from app.modules.parties.infrastructure.unit_of_work import (
    SQLitePartyOperations,
    SQLitePartyReadOperations,
)
from app.modules.portfolio.application.service import (
    OwnershipInput,
    PortfolioService,
    PropertyCreateCommand,
)
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import (
    SQLitePortfolioLeaseOperations,
    SQLitePortfolioUnitOfWork,
)
from app.modules.tasks.infrastructure.context_reader import SQLiteTaskContextReader
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.tenants.application.service import TenantCreateCommand, TenantService
from app.modules.tenants.infrastructure.unit_of_work import (
    SQLiteTenantProfileAvailability,
    SQLiteTenantUnitOfWork,
)
from app.modules.vendors.application.service import ProviderProfileCommand, ProviderService
from app.modules.vendors.infrastructure.context_reader import SQLiteProviderContextReader
from app.modules.vendors.infrastructure.unit_of_work import SQLiteProviderUnitOfWork
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.application.service import WorkspaceError, WorkspaceService
from app.modules.workspace.tests.fast_encryption import fast_backup_encryption
from app.platform.config import LocalConfig
from app.platform.sqlite_engine import create_sqlite_engine


class MaintenanceWorkflowTests(unittest.TestCase):
    @staticmethod
    def _local_midday(value: date) -> datetime:
        return datetime.combine(value, time(12), tzinfo=ZoneInfo("America/Los_Angeles")).astimezone(
            UTC
        )

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.workspace = WorkspaceService(LocalConfig(root / "config.json", root / "workspace"))
        self.workspace.initialize()
        self.workspace.config.config_path.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}), encoding="utf-8"
        )
        database = self.workspace.paths.database
        recorder = AuditRecorder(SQLiteAuditRepository(database))
        self.party_operations = SQLitePartyOperations(database)
        self.portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(database, recorder, party_operations=self.party_operations),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        property_record = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Maintenance home",
                "1 Main Street",
                "Portland",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="OR",
            ),
        )
        self.property_id = property_record.id
        self.space_id = self.portfolio.get_property(property_record.id)["spaces"][0]["id"]
        self.expenses = ExpenseService(
            SQLiteExpenseUnitOfWork(
                database,
                recorder,
                SQLitePortfolioContextReader(),
                SQLiteProviderContextReader(),
                self.party_operations,
                SQLiteFileLinkReader(),
            ),
            now=lambda: datetime.now(UTC),
        )
        self.category_id = self.expenses.list_categories()[0]["id"]
        self.service = MaintenanceService(
            SQLiteMaintenanceUnitOfWork(
                database,
                recorder,
                SQLitePortfolioContextReader(),
                SQLiteExpenseContextReader(),
                SQLiteTaskContextReader(),
                SQLiteTaskTransactionOperations(),
                SQLiteFileLinkReader(),
                self.party_operations,
                SQLiteLeaseContextReader(),
                SQLiteCommunicationLinkReader(),
                SQLiteProviderContextReader(),
            )
        )
        self.journal = WorkJournalService(self.service.unit_of_work)

    def issue_revision(self, target_id, *, kind="issue"):
        """Read the explicit concurrency precondition for a test command call."""

        def read(tx):
            target = getattr(tx, kind)(target_id)
            issue_id = target_id if kind == "issue" else target["issue_id"]
            return tx.issue(issue_id)["revision"]

        return self.service.unit_of_work.read(read)

    def provider(self, status="neutral"):
        providers = ProviderService(
            SQLiteProviderUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
                self.party_operations,
                SQLitePortfolioLeaseOperations(self.workspace.paths.database),
            )
        )
        return providers.create(
            PartyCreateCommand("organization", "Fast Plumbing"),
            ProviderProfileCommand(
                status,
                selection_reason="Legacy concern" if status == "avoid" else None,
                official_ids=(
                    {"document_type": "license", "issuing_country": "US", "last_four": "TEST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )["party"]["id"]

    def issue(self):
        return self.service.create_issue(
            IssueCreate(
                self.property_id,
                None,
                "Drain leak",
                "Water is collecting below the sink.",
                "plumbing",
                None,
                "high",
                datetime.now(UTC).isoformat(),
                ReporterAttribution("manager", "local_operator"),
            ),
            str(uuid4()),
            expected_revision=0,
        )

    def expense(self):
        return expense_command(
            self.expenses,
            "record_expense",
            ExpenseCreateCommand(
                idempotency_key=str(uuid4()),
                property_id=self.property_id,
                space_id=self.space_id,
                category_id=self.category_id,
                paid_by_kind="local_operator",
                paid_on=datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat(),
                amount="42.00",
                currency_code="USD",
                description="Repair supply",
                payee_name="Local hardware",
            ),
        )

    def test_server_report_time_is_assigned_once_and_replayed(self):
        command = IssueCreate(
            self.property_id,
            None,
            "Server-timed issue",
            "Details",
            "plumbing",
            None,
            "normal",
            None,
            ReporterAttribution("manager", "local_operator"),
        )
        key = str(uuid4())
        stamp = datetime.now(UTC).isoformat()
        with patch("app.modules.maintenance.application.service._stamp", return_value=stamp):
            created = self.service.create_issue(command, key, expected_revision=0)
        self.assertEqual(stamp, created["reportedAtUtc"])
        self.assertEqual(stamp, created["createdAt"])
        self.assertEqual(created, self.service.create_issue(command, key, expected_revision=0))
        self.workspace.open()

    def test_lifecycle_parent_scoped_idempotency_and_projection(self) -> None:
        item = self.issue()
        self.assertEqual(item["status"], "open")
        started = self.service.transition(
            item["id"],
            "start",
            expected_revision=self.issue_revision(item["id"], kind="issue"),
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(started["status"], "in_progress")
        returned = self.service.transition(
            item["id"],
            "return_to_open",
            expected_revision=self.issue_revision(item["id"], kind="issue"),
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(returned["status"], "open")
        key = str(uuid4())
        command = AppointmentCreate(
            datetime.now(UTC).isoformat(),
            (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "Plumber visit",
        )
        first = self.service.create_appointment(
            item["id"],
            command,
            key,
            expected_revision=self.issue_revision(item["id"], kind="issue"),
        )
        second = self.service.create_appointment(
            item["id"], command, key, expected_revision=first["revision"] - 1
        )
        self.assertEqual(first["id"], second["id"])
        page = self.service.list_issues(priority="high", has_active_task=False)
        self.assertEqual(page["items"][0]["id"], item["id"])
        self.assertNotIn("description", page["items"][0])
        # Retained maintenance rows and their matching audit evidence survive
        # the same validation boundary used by workspace open and restore.
        self.workspace.open()

    def test_list_uses_stored_reporter_facts_without_detail_only_readers(self) -> None:
        self.issue()

        class FailingParties:
            def party_map(self, *_args):
                raise AssertionError("list must not read party state")

        class FailingCommunications:
            def summaries_for_entities(self, *_args):
                raise AssertionError("list must not read communications")

        self.service.unit_of_work.parties = FailingParties()
        self.service.unit_of_work.communications = FailingCommunications()
        page = self.service.list_issues()
        self.assertEqual(page["items"][0]["reporter"]["displayName"], "Local operator")
        self.assertNotIn("currentPartyState", page["items"][0]["reporter"])

    def test_reporter_correction_is_audited_and_tampering_is_rejected_on_open(self) -> None:
        issue = self.issue()
        corrected = self.service.correct_reporter(
            issue["id"],
            ReporterCorrection(
                ReporterAttribution("staff", "local_operator"), True, "Correct reporter role"
            ),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(corrected["reporter"]["role"], "staff")
        event = next(
            item
            for item in SQLiteAuditRepository(self.workspace.paths.database).history(
                "maintenance_issue", issue["id"]
            )
            if item.action == "reporter_corrected"
        )
        self.assertEqual(event.after_snapshot["reporterRole"], "staff")
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE maintenance_issues SET reporter_role='manager' WHERE id=:id"),
                    {"id": issue["id"]},
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_party_owner_and_archived_selection_preserve_auditable_attribution(self) -> None:
        local_today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        # Establish yesterday's relationship using the owning module's normal
        # creation path, then close it today through the normal lifecycle.
        with patch.object(
            self.portfolio,
            "_clock",
            return_value=self._local_midday(local_today - timedelta(days=1)),
        ):
            owned = inventory_command(
                self.portfolio,
                "create_property",
                PropertyCreateCommand(
                    "Owner home",
                    "2 Main Street",
                    "Portland",
                    "US",
                    "single_family_home",
                    (
                        OwnershipInput(
                            "client_owner",
                            inline_party=PartyCreateCommand("individual", "Casey Owner"),
                        ),
                    ),
                    region="OR",
                ),
            )
        owner_id = self.portfolio.get_property(owned.id)["ownerships"][0]["partyId"]
        active = self.service.create_issue(
            IssueCreate(
                owned.id,
                None,
                "Owner report",
                "The owner reported a plumbing concern.",
                "plumbing",
                None,
                "normal",
                self._local_midday(local_today - timedelta(days=1)).isoformat(),
                ReporterAttribution("owner", "party", owner_id),
            ),
            str(uuid4()),
            expected_revision=0,
        )
        self.assertEqual("Casey Owner", active["reporter"]["displayName"])

        inventory_command(
            self.portfolio,
            "replace_ownerships",
            owned.id,
            (OwnershipInput("local_operator"),),
            local_today.isoformat(),
        )
        archive_party(self.portfolio, owner_id, confirmed=True)
        reported = self._local_midday(local_today - timedelta(days=1))
        archived = self.service.create_issue(
            IssueCreate(
                owned.id,
                None,
                "Historical report",
                "The formerly active owner reported this historical issue.",
                "plumbing",
                None,
                "normal",
                reported.isoformat(),
                ReporterAttribution(
                    "owner", "party", owner_id, True, "Selected from prior ownership records"
                ),
            ),
            str(uuid4()),
            expected_revision=0,
        )
        event = SQLiteAuditRepository(self.workspace.paths.database).history(
            "maintenance_issue", archived["id"]
        )[0]
        self.assertEqual(
            "Selected from prior ownership records",
            event.after_snapshot["historicalSelectionReason"],
        )
        self.assertNotIn(
            "historicalSelectionReason",
            event.to_dict(
                __import__(
                    "app.modules.maintenance.domain.audit_policy",
                    fromlist=["MAINTENANCE_ACTIVITY_POLICY"],
                ).MAINTENANCE_ACTIVITY_POLICY
            )["after"],
        )

    def test_archived_party_correction_retains_context_but_redacts_activity(self) -> None:
        local_today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        reported_at = self._local_midday(local_today - timedelta(days=1))
        with patch.object(self.portfolio, "_clock", return_value=reported_at):
            owned = inventory_command(
                self.portfolio,
                "create_property",
                PropertyCreateCommand(
                    "Correction home",
                    "4 Main Street",
                    "Portland",
                    "US",
                    "single_family_home",
                    (
                        OwnershipInput(
                            "client_owner",
                            inline_party=PartyCreateCommand("individual", "Archived Owner"),
                        ),
                    ),
                    region="OR",
                ),
            )
        owner_id = self.portfolio.get_property(owned.id)["ownerships"][0]["partyId"]
        issue = self.service.create_issue(
            IssueCreate(
                owned.id,
                None,
                "Reporter correction",
                "Correct an issue reporter after historical ownership ends.",
                "plumbing",
                None,
                "normal",
                reported_at.isoformat(),
                ReporterAttribution("manager", "local_operator"),
            ),
            str(uuid4()),
            expected_revision=0,
        )
        inventory_command(
            self.portfolio,
            "replace_ownerships",
            owned.id,
            (OwnershipInput("local_operator"),),
            local_today.isoformat(),
        )
        archive_party(self.portfolio, owner_id, confirmed=True)
        self.service.correct_reporter(
            issue["id"],
            ReporterCorrection(
                ReporterAttribution(
                    "owner", "party", owner_id, True, "Historical owner was the reporter"
                ),
                True,
                "Corrected after reviewing prior ownership records",
            ),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
            idempotency_key=str(uuid4()),
        )
        event = next(
            item
            for item in SQLiteAuditRepository(self.workspace.paths.database).history(
                "maintenance_issue", issue["id"]
            )
            if item.action == "reporter_corrected"
        )
        self.assertEqual(
            "Historical owner was the reporter", event.after_snapshot["historicalSelectionReason"]
        )
        self.assertEqual(
            "Corrected after reviewing prior ownership records",
            event.after_snapshot["operatorNarrative"],
        )
        activity = event.to_dict(MAINTENANCE_ACTIVITY_POLICY)["after"]
        for key in (
            "historicalSelectionReason",
            "operatorNarrative",
            "reporterPartyId",
            "reporterDisplayNameSnapshot",
        ):
            self.assertNotIn(key, activity)

    def test_tenant_reporting_uses_lease_relationship_dates_and_reporter_affects_idempotency(
        self,
    ) -> None:
        database = self.workspace.paths.database
        tenants = TenantService(
            SQLiteTenantUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLiteTenantProfileAvailability(),
                self.party_operations,
                SQLitePartyReadOperations(self.party_operations),
            ),
            SharedPartyFactory(),
        )
        tenant = tenants.create(
            TenantCreateCommand(
                "individual",
                "Taylor Tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        leases = LeaseService(
            SQLiteLeaseUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLiteTenantProfileAvailability(),
                SQLitePortfolioLeaseOperations(database),
                SQLiteInspectionContextReader(),
            )
        )
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        lease = lease_command(
            leases,
            "create",
            LeaseCreateCommand(
                self.space_id,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(tenant["id"], "primary_tenant"),),
            ),
        )
        lease_command(
            leases,
            "execute",
            lease["id"],
            executed_on=today.isoformat(),
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(self.space_id)["revision"],
            idempotency_key=str(uuid4()),
        )
        command = IssueCreate(
            self.property_id,
            self.space_id,
            "Tenant report",
            "The tenant reported an active occupancy issue.",
            "plumbing",
            None,
            "normal",
            self._local_midday(today).isoformat(),
            ReporterAttribution("tenant", "party", tenant["id"]),
        )
        self.assertEqual(
            "tenant",
            self.service.create_issue(command, str(uuid4()), expected_revision=0)["reporter"][
                "role"
            ],
        )
        with self.assertRaises(MaintenanceConflictError):
            self.service.create_issue(
                IssueCreate(
                    self.property_id,
                    self.space_id,
                    "Too early",
                    "This predates the tenant occupancy period.",
                    "plumbing",
                    None,
                    "normal",
                    self._local_midday(today - timedelta(days=1)).isoformat(),
                    ReporterAttribution("tenant", "party", tenant["id"]),
                ),
                str(uuid4()),
                expected_revision=0,
            )
        key = str(uuid4())
        reported_at = self._local_midday(today).isoformat()
        original = self.service.create_issue(
            IssueCreate(
                self.property_id,
                None,
                "Idempotent report",
                "An operator report for idempotency verification.",
                "plumbing",
                None,
                "normal",
                reported_at,
                ReporterAttribution("manager", "local_operator"),
            ),
            key,
            expected_revision=0,
        )
        retry = self.service.create_issue(
            IssueCreate(
                self.property_id,
                None,
                "Idempotent report",
                "An operator report for idempotency verification.",
                "plumbing",
                None,
                "normal",
                reported_at,
                ReporterAttribution("manager", "local_operator"),
            ),
            key,
            expected_revision=0,
        )
        self.assertEqual(original["id"], retry["id"])
        with self.assertRaises(MaintenanceConflictError):
            self.service.create_issue(
                IssueCreate(
                    self.property_id,
                    None,
                    "Idempotent report",
                    "An operator report for idempotency verification.",
                    "plumbing",
                    None,
                    "normal",
                    reported_at,
                    ReporterAttribution("staff", "local_operator"),
                ),
                key,
                expected_revision=0,
            )

    def test_maintenance_issue_communications_are_created_corrected_listed_and_detailed(
        self,
    ) -> None:
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            party = client.post(
                "/api/parties",
                json={
                    "partyKind": "individual",
                    "displayName": "Communicating Tenant",
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "confirmedNewParty": True,
                },
            ).json()
            issue = client.post(
                "/api/maintenance-issues",
                json={
                    "propertyId": self.property_id,
                    "summary": "Communication link",
                    "expectedRevision": 0,
                    "description": "An issue with linked communications.",
                    "category": "plumbing",
                    "priority": "normal",
                    "reportedAtUtc": datetime.now(UTC).isoformat(),
                    "reporter": {"role": "manager", "subjectKind": "local_operator"},
                    "idempotencyKey": str(uuid4()),
                },
            ).json()
            payload = {
                "expectedRevision": 0,
                "direction": "inbound",
                "channel": "phone",
                "subject": "Initial repair call",
                "body": "The tenant reported a leak.",
                "occurredAtUtc": datetime.now(UTC).isoformat(),
                "occurredTimezone": "America/Los_Angeles",
                "record": True,
                "participants": [{"partyId": party["id"], "role": "reporter"}],
                "links": [{"entityType": "maintenance_issue", "entityId": issue["id"]}],
                "idempotencyKey": str(uuid4()),
            }
            created = client.post("/api/communications", json=payload)
            self.assertEqual(200, created.status_code, created.text)
            correction = {key: value for key, value in payload.items() if key != "record"}
            correction.update(
                expectedRevision=created.json()["revision"],
                subject="Corrected repair call",
                correctionReason="Clarified the subject",
                idempotencyKey=str(uuid4()),
            )
            corrected = client.post(
                f"/api/communications/{created.json()['id']}/correct", json=correction
            )
            self.assertEqual(200, corrected.status_code, corrected.text)
            listed = client.get(
                "/api/communications",
                params={"entityType": "maintenance_issue", "entityId": issue["id"]},
            )
            self.assertEqual(2, len(listed.json()["items"]))
            detail = client.get(f"/api/maintenance-issues/{issue['id']}")
            self.assertEqual(
                {"Initial repair call", "Corrected repair call"},
                {item["subject"] for item in detail.json()["communications"]},
            )

    @fast_backup_encryption()
    def test_reporter_attribution_survives_backup_restore(self) -> None:
        issue = self.issue()
        visit = self.service.create_appointment(
            issue["id"],
            AppointmentCreate(
                (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                None,
                "Start-only visit",
                scheduled_timezone="America/New_York",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"]),
        )
        party_property = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Communication party home",
                "3 Main Street",
                "Portland",
                "US",
                "single_family_home",
                (
                    OwnershipInput(
                        "client_owner",
                        inline_party=PartyCreateCommand("individual", "Backup Contact"),
                    ),
                ),
                region="OR",
            ),
        )
        party_id = self.portfolio.get_property(party_property.id)["ownerships"][0]["partyId"]
        communications = CommunicationService(
            SQLiteCommunicationUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
                SQLiteCommunicationContextOperations(
                    SQLiteTaskTransactionOperations(),
                    SQLiteIntakeSourceReader(),
                ),
            )
        )
        communication = communications.create(
            CommunicationCommand(
                "inbound",
                "phone",
                "Backup repair call",
                "A recorded maintenance communication.",
                self._local_midday(
                    datetime.now(ZoneInfo("America/Los_Angeles")).date()
                ).isoformat(),
                "America/Los_Angeles",
                (ParticipantInput(party_id, "reporter"),),
                (LinkInput("maintenance_issue", issue["id"]),),
                record=True,
            ),
            str(uuid4()),
            expected_revision=0,
        )
        journal_entry = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "work_completed",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Backup repair completed",
                outcome_status="completed",
                outcome_summary="The repair is complete.",
                follow_up_required=False,
                operator_verified=True,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        provider = self.provider()
        day = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()

        def offer(label, amount, replaces=None):
            return self.service.create_quote(
                issue["id"],
                QuoteCreate(
                    provider, label, "Backup quote", amount, day, replaces_quote_id=replaces
                ),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"]),
            )["id"]

        first = offer("Original", "1.00")
        self.service.decline_quote(
            first,
            "Not selected",
            True,
            expected_revision=self.issue_revision(issue["id"]),
            idempotency_key=str(uuid4()),
        )
        second = offer("Second", "2.00", first)
        self.service.withdraw_quote(
            second,
            "Changed",
            True,
            expected_revision=self.issue_revision(issue["id"]),
            idempotency_key=str(uuid4()),
        )
        third = offer("Current", "3.00", second)
        expected = [third, first, second]
        self.assertEqual([q["id"] for q in self.service.detail(issue["id"])["quotes"]], expected)
        for index, key in enumerate(expected):
            page = self.service.quote_comparison(issue["id"], 1, index)
            self.assertEqual([q["id"] for q in page["quotes"]], [key])
            self.assertEqual(page["nextOffset"], index + 1 if index < 2 else None)
        self.workspace.open(integrity_check=True)

        archive = Path(self.temp.name) / "maintenance.epm-backup"
        backups = BackupService(
            self.workspace,
            AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        backups.create_backup("a sufficiently long test passphrase", output_path=archive)
        restored_root = Path(self.temp.name) / "restored-maintenance"
        backups.restore(archive, "a sufficiently long test passphrase", restored_root)
        database = restored_root / "database" / "property-management.sqlite"
        restored = MaintenanceService(
            SQLiteMaintenanceUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLitePortfolioContextReader(),
                SQLiteExpenseContextReader(),
                SQLiteTaskContextReader(),
                SQLiteTaskTransactionOperations(),
                SQLiteFileLinkReader(),
                SQLitePartyOperations(database),
                SQLiteLeaseContextReader(),
                SQLiteCommunicationLinkReader(),
            )
        )
        detail = restored.detail(issue["id"])
        self.assertEqual(visit["id"], detail["appointments"][0]["id"])
        self.assertIsNone(detail["appointments"][0]["endsAtUtc"])
        self.assertEqual("America/New_York", detail["appointments"][0]["scheduledTimezone"])
        self.assertEqual("Local operator", detail["reporter"]["displayName"])
        self.assertEqual(
            ["Backup repair call"], [item["subject"] for item in detail["communications"]]
        )
        restored_journal = WorkJournalService(restored.unit_of_work)
        journal_page = restored_journal.issue_journal(issue["id"])
        self.assertEqual([journal_entry["id"]], [item["id"] for item in journal_page["items"]])
        self.assertEqual("work_completed", detail["actualWorkCompleted"]["effectiveKind"])
        restored_communications = CommunicationService(
            SQLiteCommunicationUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLiteCommunicationContextOperations(
                    SQLiteTaskTransactionOperations(),
                    SQLiteIntakeSourceReader(),
                ),
            )
        )
        listed, _ = restored_communications.list(
            entity_type="maintenance_issue", entity_id=issue["id"]
        )
        self.assertEqual([communication["id"]], [item["id"] for item in listed])

    def test_rescheduling_closed_issue_is_rejected(self):
        issue = self.issue()["id"]
        past = datetime.now(UTC) - timedelta(days=1)
        visit = self.service.create_appointment(
            issue,
            AppointmentCreate(past.isoformat(), None, "Inspection"),
            str(uuid4()),
            expected_revision=self.issue_revision(issue),
        )
        self.service.transition(
            issue,
            "resolve",
            "Fixed",
            True,
            expected_revision=self.issue_revision(issue),
            idempotency_key=str(uuid4()),
        )
        with self.assertRaisesRegex(MaintenanceConflictError, "active issue"):
            self.service.update_appointment(
                visit["id"],
                AppointmentCreate((past + timedelta(days=2)).isoformat(), None, "Inspection"),
                "Later",
                expected_revision=self.issue_revision(issue),
                idempotency_key=str(uuid4()),
            )

    def test_future_appointment_blocks_resolution(self) -> None:
        item = self.issue()
        self.service.create_appointment(
            item["id"],
            AppointmentCreate(
                (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                (datetime.now(UTC) + timedelta(days=1, hours=1)).isoformat(),
                "Inspection",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(item["id"], kind="issue"),
        )
        with self.assertRaises(MaintenanceConflictError):
            self.service.transition(
                item["id"],
                "resolve",
                "Confirmed repaired",
                True,
                expected_revision=self.issue_revision(item["id"], kind="issue"),
                idempotency_key=str(uuid4()),
            )

    def test_follow_up_uses_task_command_validation(self) -> None:
        item = self.issue()
        with self.assertRaises(MaintenanceError):
            self.service.create_follow_up(
                item["id"],
                "Call electrician",
                None,
                "normal",
                None,
                "America/Los_Angeles",
                str(uuid4()),
                expected_revision=self.issue_revision(item["id"], kind="issue"),
            )
        task = self.service.create_follow_up(
            item["id"],
            "Call electrician",
            None,
            "normal",
            None,
            None,
            str(uuid4()),
            expected_revision=self.issue_revision(item["id"], kind="issue"),
        )
        self.assertEqual(task["relatedEntityType"], "maintenance_issue")
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            response = client.get(f"/api/maintenance-issues/{item['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["tasks"][0]["deletedAtUtc"])

    def test_later_voided_expense_remains_visible_through_active_link(self) -> None:
        issue = self.issue()
        expense = self.expense()
        self.service.link_expense(
            issue["id"],
            expense["id"],
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        expense_command(
            self.expenses, "void_expense", expense["id"], VoidCommand(True, "Duplicate receipt")
        )
        detail = self.service.detail(issue["id"])
        self.assertEqual(detail["expenseLinks"][0]["expense"]["lifecycleStatus"], "voided")
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            response = client.get(f"/api/maintenance-issues/{issue['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json()["expenseLinks"][0]["expense"]["voidedAt"])
        self.workspace.open()

    def test_missing_expense_link_creation_audit_fails_workspace_validation(self) -> None:
        issue = self.issue()
        link = self.service.link_expense(
            issue["id"],
            self.expense()["id"],
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.archive_expense_link(
            link["id"],
            "Replaced by a corrected expense link",
            True,
            expected_revision=self.issue_revision(link["id"], kind="expense_link"),
            idempotency_key=str(uuid4()),
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                connection.execute(text("DROP TRIGGER audit_events_no_delete"))
                connection.execute(
                    text(
                        "DELETE FROM audit_events WHERE entity_type='maintenance_expense_link' AND entity_id=:id AND action='created'"
                    ),
                    {"id": link["id"]},
                )
                connection.execute(
                    text(
                        "CREATE TRIGGER audit_events_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"
                    )
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_follow_up_operation_immutability_and_trigger_validation(self) -> None:
        issue = self.issue()
        self.service.create_follow_up(
            issue["id"],
            "Call plumber",
            None,
            "normal",
            None,
            None,
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                key = connection.execute(
                    text("SELECT idempotency_key FROM maintenance_follow_up_operations")
                ).scalar_one()
                with self.assertRaises(Exception):
                    connection.execute(
                        text(
                            "UPDATE maintenance_follow_up_operations SET issue_id=:id WHERE idempotency_key=:key"
                        ),
                        {"id": issue["id"], "key": key},
                    )
                with self.assertRaises(Exception):
                    connection.execute(
                        text(
                            "DELETE FROM maintenance_follow_up_operations WHERE idempotency_key=:key"
                        ),
                        {"key": key},
                    )
                connection.execute(text("DROP TRIGGER maintenance_follow_up_operations_no_delete"))
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_append_only_work_journal_correction_and_terminal_history(self) -> None:
        issue = self.issue()
        start = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "work_started",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Work began",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        completed = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "work_completed",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Repair completed",
                outcome_status="completed",
                outcome_summary="Leak stopped",
                follow_up_required=False,
                operator_verified=True,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        correction = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "correction",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Corrected completion",
                outcome_status="partially_completed",
                outcome_summary="Leak reduced",
                follow_up_required=True,
                operator_verified=True,
                corrects_entry_id=completed["id"],
                corrected_entry_kind="work_completed",
                correction_reason="Initial observation overstated repair",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        page = self.journal.issue_journal(issue["id"])
        states = {item["id"]: item["isEffective"] for item in page["items"]}
        self.assertTrue(states[start["id"]])
        self.assertFalse(states[completed["id"]])
        self.assertTrue(states[correction["id"]])
        with self.assertRaises(MaintenanceConflictError):
            self.journal.record(
                issue["id"],
                WorkJournalCreate(
                    None,
                    "correction",
                    "operator_observation",
                    datetime.now(UTC).isoformat(),
                    "Second correction",
                    outcome_status="completed",
                    outcome_summary="No leak",
                    follow_up_required=False,
                    operator_verified=True,
                    corrects_entry_id=completed["id"],
                    corrected_entry_kind="work_completed",
                    correction_reason="Duplicate",
                ),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
        self.service.transition(
            issue["id"],
            "resolve",
            "Issue addressed",
            True,
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
            idempotency_key=str(uuid4()),
        )
        with self.assertRaises(MaintenanceConflictError):
            self.journal.record(
                issue["id"],
                WorkJournalCreate(
                    None, "general_note", "other_report", datetime.now(UTC).isoformat(), "Late note"
                ),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
        historical = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "general_note",
                "other_report",
                datetime.now(UTC).isoformat(),
                "Late note",
                historical_entry_confirmed=True,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertEqual(historical["entryKind"], "general_note")
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                with self.assertRaises(Exception):
                    connection.execute(
                        text("DELETE FROM maintenance_work_journal_entries WHERE id=:id"),
                        {"id": start["id"]},
                    )
        finally:
            engine.dispose()

    def test_invalid_archived_expense_link_reason_fails_workspace_validation(self) -> None:
        issue = self.issue()
        link = self.service.link_expense(
            issue["id"],
            self.expense()["id"],
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.archive_expense_link(
            link["id"],
            "No longer relevant",
            True,
            expected_revision=self.issue_revision(link["id"], kind="expense_link"),
            idempotency_key=str(uuid4()),
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            for invalid_reason in (" ", "x" * 1_001):
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            "UPDATE maintenance_issue_expense_links SET archive_reason=:reason WHERE id=:id"
                        ),
                        {"reason": invalid_reason, "id": link["id"]},
                    )
                with self.assertRaises(WorkspaceError):
                    self.workspace.open()
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            "UPDATE maintenance_issue_expense_links SET archive_reason='No longer relevant' WHERE id=:id"
                        ),
                        {"id": link["id"]},
                    )
        finally:
            engine.dispose()

    def test_selected_issue_statuses_filter_before_paging(self) -> None:
        opened = [self.issue() for _ in range(3)]
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            started = client.post(
                f"/api/maintenance-issues/{opened[0]['id']}/start",
                json={"expectedRevision": opened[0]["revision"], "idempotencyKey": str(uuid4())},
            )
            self.assertEqual(started.status_code, 200, started.text)
            terminal = self.issue()
            cancelled = client.post(
                f"/api/maintenance-issues/{terminal['id']}/cancel",
                json={
                    "expectedRevision": terminal["revision"],
                    "idempotencyKey": str(uuid4()),
                    "confirmed": True,
                    "reason": "Duplicate report",
                },
            )
            self.assertEqual(cancelled.status_code, 200, cancelled.text)
            path = "/api/maintenance-issues"
            query = {"statuses": ["open", "in_progress"], "pageSize": 2}
            first_page = client.get(path, params=query)
            self.assertEqual(first_page.status_code, 200, first_page.text)
            first = first_page.json()
            self.assertEqual(len(first["items"]), 2)
            self.assertIsNotNone(first["nextCursor"])
            second_page = client.get(path, params={**query, "cursor": first["nextCursor"]})
            self.assertEqual(second_page.status_code, 200, second_page.text)
            second = second_page.json()
            self.assertEqual(len(second["items"]), 1)
            self.assertIsNone(second["nextCursor"])
            self.assertEqual(
                {item["id"] for item in first["items"] + second["items"]},
                {item["id"] for item in opened},
            )
            self.assertEqual(client.get(path, params={"statuses": "unknown"}).status_code, 422)

    def test_documented_api_paths_and_category_detail_patch(self) -> None:
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            created = client.post(
                "/api/maintenance-issues",
                json={
                    "propertyId": self.property_id,
                    "summary": "Outlet",
                    "expectedRevision": 0,
                    "description": "Loose outlet cover.",
                    "category": "electrical",
                    "priority": "normal",
                    "reportedAtUtc": datetime.now(UTC).isoformat(),
                    "reporter": {"role": "manager", "subjectKind": "local_operator"},
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            changed = client.patch(
                f"/api/maintenance-issues/{created.json()['id']}",
                json={
                    "category": "other",
                    "categoryDetail": "Specialty fixture",
                    "expectedRevision": created.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(changed.status_code, 200, changed.text)
            self.assertEqual(changed.json()["categoryDetail"], "Specialty fixture")
            scheduled = client.post(
                f"/api/maintenance-issues/{created.json()['id']}/appointments",
                json={
                    "startsAtUtc": datetime.now(UTC).isoformat(),
                    "endsAtUtc": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                    "purpose": "Electrician visit",
                    "expectedRevision": changed.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(scheduled.status_code, 201, scheduled.text)
            self.assertTrue(
                client.get("/api/maintenance-issues", params={"hasEvidence": False}).json()["items"]
            )
            journal = client.post(
                f"/api/maintenance-issues/{created.json()['id']}/work-journal",
                json={
                    "entryKind": "work_completed",
                    "sourceKind": "operator_observation",
                    "occurredAtUtc": datetime.now(UTC).isoformat(),
                    "summary": "Outlet repaired",
                    "expectedRevision": scheduled.json()["revision"],
                    "outcomeStatus": "completed",
                    "outcomeSummary": "Cover secured.",
                    "followUpRequired": False,
                    "operatorVerified": True,
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(journal.status_code, 201, journal.text)
            detail = client.get(f"/api/maintenance-issues/{created.json()['id']}")
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertEqual(1, detail.json()["workJournalEntryCount"])
            self.assertEqual(
                "work_completed", detail.json()["actualWorkCompleted"]["effectiveKind"]
            )

    def test_quotes_assignments_replacement_and_avoid_override(self) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        quote = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Standard repair", "Replace the failed valve.", "125.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        assignment = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(provider, quote["id"]),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        replacement = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(
                provider,
                quote["id"],
                replaces_assignment_id=assignment["id"],
                replacement_confirmed=True,
                end_reason="Reissued authorization",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertEqual(replacement["replacesAssignmentId"], assignment["id"])
        self.assertEqual(self.service.quote_comparison(issue["id"])["quotes"][0]["id"], quote["id"])
        avoided = self.provider("avoid")
        with self.assertRaises(MaintenanceConflictError):
            self.service.create_assignment(
                issue["id"],
                AssignmentCreate(
                    avoided, selection_reason="Emergency", direct_assignment_confirmed=True
                ),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
        self.workspace.open()

    def test_current_provider_assignment_filter_checks_the_same_engagement(self) -> None:
        issue = self.issue()
        original, successor = self.provider(), self.provider()
        assignment = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(
                original, selection_reason="First visit", direct_assignment_confirmed=True
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.create_assignment(
            issue["id"],
            AssignmentCreate(
                successor,
                selection_reason="Replacement visit",
                direct_assignment_confirmed=True,
                replaces_assignment_id=assignment["id"],
                replacement_confirmed=True,
                end_reason="Original assignment ended",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )

        def filtered(provider, current=None):
            return self.service.list_issues(
                provider_party_id=provider, has_current_assignment=current
            )["items"]

        self.assertEqual(filtered(original, True), [])
        self.assertEqual([item["id"] for item in filtered(original)], [issue["id"]])
        self.assertEqual([item["id"] for item in filtered(successor, True)], [issue["id"]])

    def test_quote_schedule_dates_are_paired_and_persisted(self) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        quote = self.service.create_quote(
            issue["id"],
            QuoteCreate(
                provider,
                "Scheduled repair",
                "Repair the valve.",
                "125.00",
                today.isoformat(),
                earliest_work_start_on=(today + timedelta(days=2)).isoformat(),
                estimated_work_finish_on=(today + timedelta(days=4)).isoformat(),
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertEqual((today + timedelta(days=2)).isoformat(), quote["earliestWorkStartOn"])
        with self.assertRaises(MaintenanceError):
            QuoteCreate(
                provider,
                "Incomplete",
                "Scope.",
                "1.00",
                today.isoformat(),
                earliest_work_start_on=today.isoformat(),
            )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE maintenance_quotes SET earliest_work_start_on=:on WHERE id=:id",
                    ),
                    {"on": (today + timedelta(days=3)).isoformat(), "id": quote["id"]},
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_work_journal_audit_history_is_exact_and_orphans_fail_validation(self) -> None:
        issue = self.issue()
        entry = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "general_note",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Journal note",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                event = (
                    connection.execute(
                        text(
                            "SELECT occurred_at, before_snapshot, after_snapshot, changed_fields, reason, actor_kind, "
                            "actor_reference, correlation_id, schema_version FROM audit_events "
                            "WHERE entity_type='maintenance_work_journal_entry' AND entity_id=:id"
                        ),
                        {"id": entry["id"]},
                    )
                    .mappings()
                    .one()
                )
                connection.execute(
                    text(
                        "INSERT INTO audit_events (id, occurred_at, entity_type, entity_id, action, before_snapshot, "
                        "after_snapshot, changed_fields, reason, actor_kind, actor_reference, correlation_id, schema_version) "
                        "VALUES (:id, :occurred_at, 'maintenance_work_journal_entry', :entry_id, 'created', "
                        ":before_snapshot, :after_snapshot, :changed_fields, :reason, :actor_kind, :actor_reference, "
                        ":correlation_id, :schema_version)"
                    ),
                    {**dict(event), "id": str(uuid4()), "entry_id": entry["id"]},
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
            with engine.begin() as connection:
                connection.execute(text("DROP TRIGGER audit_events_no_delete"))
                connection.execute(
                    text(
                        "DELETE FROM audit_events WHERE entity_type='maintenance_work_journal_entry' AND entity_id=:id AND id != (SELECT min(id) FROM audit_events WHERE entity_type='maintenance_work_journal_entry' AND entity_id=:id)"
                    ),
                    {"id": entry["id"]},
                )
                connection.execute(
                    text(
                        "CREATE TRIGGER audit_events_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"
                    )
                )
                connection.execute(text("DROP TRIGGER audit_events_no_update"))
                connection.execute(
                    text(
                        "UPDATE audit_events SET after_snapshot='{}' WHERE entity_type='maintenance_work_journal_entry' AND entity_id=:id"
                    ),
                    {"id": entry["id"]},
                )
                connection.execute(
                    text(
                        "CREATE TRIGGER audit_events_no_update BEFORE UPDATE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"
                    )
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_missing_work_journal_audit_and_future_occurrence_fail_restore_validation(self) -> None:
        issue = self.issue()
        entry = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "general_note",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Journal note",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                connection.execute(text("DROP TRIGGER audit_events_no_delete"))
                connection.execute(
                    text(
                        "DELETE FROM audit_events WHERE entity_type='maintenance_work_journal_entry' AND entity_id=:id"
                    ),
                    {"id": entry["id"]},
                )
                connection.execute(
                    text(
                        "CREATE TRIGGER audit_events_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"
                    )
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

        # A separate clean workspace checks the retained future-occurrence
        # relationship rather than relying on command-time validation alone.
        fresh = tempfile.TemporaryDirectory()
        self.addCleanup(fresh.cleanup)
        other = WorkspaceService(
            LocalConfig(Path(fresh.name) / "config.json", Path(fresh.name) / "workspace")
        )
        other.initialize()
        other.config.config_path.write_text(
            json.dumps({"localWorkspacePath": str(other.paths.root)}), encoding="utf-8"
        )
        recorder = AuditRecorder(SQLiteAuditRepository(other.paths.database))
        portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(other.paths.database, recorder),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        property_record = inventory_command(
            portfolio,
            "create_property",
            PropertyCreateCommand(
                "Future validation home",
                "1 Main Street",
                "Portland",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="OR",
            ),
        )
        service = MaintenanceService(
            SQLiteMaintenanceUnitOfWork(
                other.paths.database,
                recorder,
                SQLitePortfolioContextReader(),
                SQLiteExpenseContextReader(),
                SQLiteTaskContextReader(),
                SQLiteTaskTransactionOperations(),
                SQLiteFileLinkReader(),
                SQLitePartyOperations(other.paths.database),
                SQLiteLeaseContextReader(),
                SQLiteCommunicationLinkReader(),
                SQLiteProviderContextReader(),
            )
        )
        second_issue = service.create_issue(
            IssueCreate(
                property_record.id,
                None,
                "Future entry",
                "Validate retained future occurrence.",
                "plumbing",
                None,
                "normal",
                datetime.now(UTC).isoformat(),
                ReporterAttribution("manager", "local_operator"),
            ),
            str(uuid4()),
            expected_revision=0,
        )
        second_entry = WorkJournalService(service.unit_of_work).record(
            second_issue["id"],
            WorkJournalCreate(
                None,
                "general_note",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Recorded note",
            ),
            str(uuid4()),
            expected_revision=second_issue["revision"],
        )
        second_engine = create_sqlite_engine(other.paths.database)
        try:
            with second_engine.begin() as connection:
                connection.execute(text("DROP TRIGGER maintenance_work_journal_entries_no_update"))
                connection.execute(
                    text(
                        "UPDATE maintenance_work_journal_entries SET occurred_at_utc=:at WHERE id=:id"
                    ),
                    {
                        "at": (datetime.now(UTC) + timedelta(minutes=6)).isoformat(),
                        "id": second_entry["id"],
                    },
                )
                connection.execute(
                    text(
                        "CREATE TRIGGER maintenance_work_journal_entries_no_update BEFORE UPDATE ON maintenance_work_journal_entries BEGIN SELECT RAISE(ABORT, 'maintenance work journal entries are immutable'); END"
                    )
                )
            with self.assertRaises(WorkspaceError):
                other.open()
        finally:
            second_engine.dispose()

    def test_orphaned_work_journal_audit_fails_restore_validation(self) -> None:
        issue = self.issue()
        entry = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "general_note",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Journal note",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                source = (
                    connection.execute(
                        text(
                            "SELECT occurred_at, before_snapshot, after_snapshot, changed_fields, reason, actor_kind, "
                            "actor_reference, correlation_id, schema_version FROM audit_events "
                            "WHERE entity_type='maintenance_work_journal_entry' AND entity_id=:id"
                        ),
                        {"id": entry["id"]},
                    )
                    .mappings()
                    .one()
                )
                connection.execute(
                    text(
                        "INSERT INTO audit_events (id, occurred_at, entity_type, entity_id, action, before_snapshot, "
                        "after_snapshot, changed_fields, reason, actor_kind, actor_reference, correlation_id, schema_version) "
                        "VALUES (:id, :occurred_at, 'maintenance_work_journal_entry', :entry_id, 'created', "
                        ":before_snapshot, :after_snapshot, :changed_fields, :reason, :actor_kind, :actor_reference, "
                        ":correlation_id, :schema_version)"
                    ),
                    {**dict(source), "id": str(uuid4()), "entry_id": str(uuid4())},
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_work_journal_link_rules_and_all_entry_evidence_count(self) -> None:
        issue = self.issue()
        entries = [
            self.journal.record(
                issue["id"],
                WorkJournalCreate(
                    None,
                    "general_note",
                    "operator_observation",
                    datetime.now(UTC).isoformat(),
                    f"Note {index}",
                ),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
            for index in range(11)
        ]
        engine = create_sqlite_engine(self.workspace.paths.database)
        file_id, link_id = str(uuid4()), str(uuid4())
        try:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO file_records (id, original_name, media_type, size_bytes, content_sha256, created_at) VALUES (:id, 'report.txt', 'text/plain', 1, :hash, :at)"
                    ),
                    {"id": file_id, "hash": "a" * 64, "at": datetime.now(UTC).isoformat()},
                )
                connection.execute(
                    text(
                        "INSERT INTO file_content_locations (file_id, storage_provider, storage_state, local_relative_path, verified_at) VALUES (:id, 'local', 'available', :path, :at)"
                    ),
                    {
                        "id": file_id,
                        "path": f"managed/{'a' * 64}",
                        "at": datetime.now(UTC).isoformat(),
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO file_links (id, file_id, entity_type, entity_id, purpose, created_at) VALUES (:id, :file, 'maintenance_work_journal_entry', :entry, 'supporting_document', :at)"
                    ),
                    {
                        "id": link_id,
                        "file": file_id,
                        "entry": entries[0]["id"],
                        "at": datetime.now(UTC).isoformat(),
                    },
                )
            detail = self.service.detail(issue["id"])
            self.assertEqual(1, detail["activeCompletionEvidenceCount"])
            journal_page = self.journal.issue_journal(issue["id"])
            linked = next(item for item in journal_page["items"] if item["id"] == entries[0]["id"])
            self.assertEqual(link_id, linked["files"][0]["id"])
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE file_links SET purpose='not_allowed' WHERE id=:id"),
                    {"id": link_id},
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_provider_work_journal_uses_assignment_snapshot_and_start_timing(self) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        quote = self.service.create_quote(
            issue["id"],
            QuoteCreate(
                provider,
                "Repair quote",
                "Repair the affected fixture.",
                "100.00",
                today,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        assignment = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(provider, quote["id"]),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.journal.record(
            issue["id"],
            WorkJournalCreate(
                assignment["id"],
                "work_started",
                "provider_report",
                datetime.now(UTC).isoformat(),
                "Provider started work",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        page = self.journal.provider_history(provider)
        item = page["items"][0]
        self.assertEqual("Fast Plumbing", item["providerDisplayNameSnapshot"])
        self.assertEqual(assignment["id"], item["assignmentId"])
        self.assertIsNotNone(item["recordedAssignmentToWorkStartSeconds"])

    def test_superseded_work_journal_entries_reject_new_evidence_at_creation_and_restore(
        self,
    ) -> None:
        issue = self.issue()
        original = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "work_completed",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "First completion",
                outcome_status="completed",
                outcome_summary="Original outcome",
                follow_up_required=False,
                operator_verified=True,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        correction = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "correction",
                "operator_observation",
                datetime.now(UTC).isoformat(),
                "Corrected completion",
                outcome_status="partially_completed",
                outcome_summary="Correction outcome",
                follow_up_required=True,
                operator_verified=True,
                corrects_entry_id=original["id"],
                corrected_entry_kind="work_completed",
                correction_reason="New evidence changed the conclusion",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        validator = MaintenanceFileLinkValidator(
            SQLiteMaintenanceFileLinkFacts(), SQLiteFileLinkReader()
        )
        engine = create_sqlite_engine(self.workspace.paths.database)
        file_id = str(uuid4())
        try:
            with engine.begin() as connection:
                with self.assertRaises(ValueError):
                    validator.validate_create(
                        connection,
                        FileLink(
                            id=str(uuid4()),
                            entity_type="maintenance_work_journal_entry",
                            entity_id=original["id"],
                            purpose="completion_photo",
                            created_at=datetime.now(UTC).isoformat(),
                            file_id=file_id,
                        ),
                    )
                connection.execute(
                    text(
                        "INSERT INTO file_records (id, original_name, media_type, size_bytes, content_sha256, created_at) VALUES (:id, 'new-proof.txt', 'text/plain', 1, :hash, :at)"
                    ),
                    {"id": file_id, "hash": "b" * 64, "at": datetime.now(UTC).isoformat()},
                )
                connection.execute(
                    text(
                        "INSERT INTO file_links (id, file_id, entity_type, entity_id, purpose, created_at) VALUES (:id, :file, 'maintenance_work_journal_entry', :entry, 'completion_photo', :at)"
                    ),
                    {
                        "id": str(uuid4()),
                        "file": file_id,
                        "entry": original["id"],
                        "at": (
                            datetime.fromisoformat(correction["recordedAtUtc"])
                            + timedelta(seconds=1)
                        ).isoformat(),
                    },
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_quote_replacement_is_single_use_and_audit_snapshots_detect_tampering(self) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        original = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Original", "Original scope.", "100.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.withdraw_quote(
            original["id"],
            "Provider corrected the offer.",
            True,
            expected_revision=self.issue_revision(original["id"], kind="quote"),
            idempotency_key=str(uuid4()),
        )
        self.service.create_quote(
            issue["id"],
            QuoteCreate(
                provider,
                "Replacement",
                "Corrected scope.",
                "120.00",
                today,
                replaces_quote_id=original["id"],
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        with self.assertRaisesRegex(MaintenanceConflictError, "already has a replacement") as error:
            self.service.create_quote(
                issue["id"],
                QuoteCreate(
                    provider,
                    "Duplicate",
                    "Duplicate scope.",
                    "130.00",
                    today,
                    replaces_quote_id=original["id"],
                ),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
        self.assertEqual("quote_replaced", error.exception.code)
        engine = create_sqlite_engine(self.workspace.paths.database)
        try:
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE maintenance_quotes SET amount_minor=999 WHERE id=:id"),
                    {"id": original["id"]},
                )
            with self.assertRaises(WorkspaceError):
                self.workspace.open()
        finally:
            engine.dispose()

    def test_currently_assigned_quote_cannot_be_withdrawn_until_assignment_ends(self) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        quote = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Assigned", "Assigned scope.", "150.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        assignment = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(provider, quote["id"]),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        with self.assertRaisesRegex(
            MaintenanceConflictError, "End or replace the current assignment"
        ) as error:
            self.service.withdraw_quote(
                quote["id"],
                "Provider withdrew offer.",
                True,
                expected_revision=self.issue_revision(quote["id"], kind="quote"),
                idempotency_key=str(uuid4()),
            )
        self.assertEqual("quote_assigned", error.exception.code)
        self.service.end_assignment(
            assignment["id"],
            "Switching providers.",
            True,
            expected_revision=self.issue_revision(assignment["id"], kind="assignment"),
            idempotency_key=str(uuid4()),
        )
        withdrawn = self.service.withdraw_quote(
            quote["id"],
            "Provider withdrew offer.",
            True,
            expected_revision=self.issue_revision(quote["id"], kind="quote"),
            idempotency_key=str(uuid4()),
        )
        self.assertIsNotNone(withdrawn["withdrawnAt"])

    def test_quote_comparison_orders_active_nonexpired_before_expired_and_withdrawn_and_surfaces_current_state(
        self,
    ) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
        expired = self.service.create_quote(
            issue["id"],
            QuoteCreate(
                provider,
                "Expired",
                "Expired scope.",
                "1.00",
                (today - timedelta(days=2)).isoformat(),
                (today - timedelta(days=1)).isoformat(),
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        valid = self.service.create_quote(
            issue["id"],
            QuoteCreate(
                provider, "Valid", "Valid scope.", "100.00", today.isoformat(), today.isoformat()
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        withdrawn = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Withdrawn", "Withdrawn scope.", "2.00", today.isoformat()),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.withdraw_quote(
            withdrawn["id"],
            "No longer offered.",
            True,
            expected_revision=self.issue_revision(withdrawn["id"], kind="quote"),
            idempotency_key=str(uuid4()),
        )
        archive_party(self.portfolio, provider, confirmed=True)
        comparison = self.service.quote_comparison(issue["id"])["quotes"]
        self.assertEqual(
            [valid["id"], expired["id"], withdrawn["id"]], [item["id"] for item in comparison]
        )
        self.assertEqual("archived", comparison[0]["currentPartyState"])
        detail = self.service.detail(issue["id"])
        self.assertEqual("archived", detail["quotes"][0]["currentPartyState"])

    def test_quotes_follow_current_property_zone_across_midnight(self):
        issue = self.issue()
        provider = self.provider()

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 10, 2, 5, tzinfo=UTC).astimezone(tz)

        with self.service.unit_of_work.engine.begin() as conn:
            conn.execute(
                text("UPDATE properties SET time_zone='America/New_York' WHERE id=:id"),
                {"id": self.property_id},
            )
        with (
            patch("app.modules.maintenance.application.service.datetime", Clock),
            patch("app.modules.maintenance.infrastructure.unit_of_work.datetime", Clock),
        ):

            def offer(label, amount, day):
                return self.service.create_quote(
                    issue["id"],
                    QuoteCreate(provider, label, "Zone check", amount, day, day),
                    str(uuid4()),
                    expected_revision=self.issue_revision(issue["id"]),
                )["id"]

            expired = offer("Yesterday", "1.00", "2026-10-01")
            valid = offer("Today", "5.00", "2026-10-02")
            self.assertEqual(self.service.detail(issue["id"])["quotes"][0]["id"], valid)
            self.assertEqual(self.service.quote_comparison(issue["id"])["quotes"][0]["id"], valid)
            with self.assertRaisesRegex(MaintenanceConflictError, "active compatible"):
                self.service.create_assignment(
                    issue["id"],
                    AssignmentCreate(provider, expired),
                    str(uuid4()),
                    expected_revision=self.issue_revision(issue["id"]),
                )

    def test_quote_comparison_uses_only_its_bounded_projection_and_document_counts(self) -> None:
        issue = self.issue()
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        quote = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Minimal", "Minimal comparison scope.", "75.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )

        class Unused:
            def __getattr__(self, _name):
                raise AssertionError("comparison must not load unrelated projections")

        class CountOnlyFiles:
            def __init__(self, delegate):
                self.delegate, self.calls = delegate, []

            def active_link_counts_for_entities(self, connection, entity_type, entity_ids):
                self.calls.append((entity_type, tuple(entity_ids)))
                return self.delegate.active_link_counts_for_entities(
                    connection, entity_type, entity_ids
                )

        files = CountOnlyFiles(self.service.unit_of_work.files)
        self.service.unit_of_work.files = files
        self.service.unit_of_work.finance = Unused()
        self.service.unit_of_work.tasks = Unused()
        self.service.unit_of_work.communications = Unused()
        comparison = self.service.quote_comparison(issue["id"])
        self.assertEqual(quote["id"], comparison["quotes"][0]["id"])
        self.assertEqual(0, comparison["quotes"][0]["documentCount"])
        self.assertEqual([("maintenance_quote", (quote["id"],))], files.calls)

    def test_default_list_projection_has_a_constant_budget_without_quote_assignment_file_or_provider_reads(
        self,
    ) -> None:
        issues = [self.issue() for _ in range(3)]
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        quote = self.service.create_quote(
            issues[0]["id"],
            QuoteCreate(provider, "Listed", "Listed quote scope.", "50.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issues[0]["id"], kind="issue"),
        )
        self.service.create_assignment(
            issues[0]["id"],
            AssignmentCreate(provider, quote["id"]),
            str(uuid4()),
            expected_revision=self.issue_revision(issues[0]["id"], kind="issue"),
        )

        class FileSpy:
            def __init__(self, delegate):
                self.delegate, self.calls = delegate, []

            def links_for_entities(self, connection, entity_type, entity_ids):
                self.calls.append(entity_type)
                return self.delegate.links_for_entities(connection, entity_type, entity_ids)

            def active_link_counts_for_entity_groups(self, connection, entity_ids_by_type):
                self.calls.append("summary_counts")
                return self.delegate.active_link_counts_for_entity_groups(
                    connection, entity_ids_by_type
                )

        class FailingProviders:
            def profile_contexts(self, *_args):
                raise AssertionError("list must not read provider state")

        class FailingFinance:
            def expense_contexts(self, *_args):
                raise AssertionError("list must not load expense contexts")

        spy = FileSpy(self.service.unit_of_work.files)
        self.service.unit_of_work.files = spy
        self.service.unit_of_work.providers = FailingProviders()
        self.service.unit_of_work.finance = FailingFinance()
        engine = self.service.unit_of_work.engine
        statements = []

        def capture(*args):
            if args[2].lstrip().upper().startswith("SELECT"):
                statements.append(args[2].upper())

        event.listen(engine, "before_cursor_execute", capture)
        try:
            first = len(statements)
            self.service.list_issues(page_size=1)
            one = len(statements) - first
            first = len(statements)
            self.service.list_issues(page_size=3)
            three = len(statements) - first
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        self.assertEqual(one, three)
        self.assertFalse(
            any(
                "MAINTENANCE_QUOTE" in statement
                and "SELECT" in statement
                and "SCOPE_SUMMARY" in statement
                for statement in statements
            )
        )
        self.assertFalse(
            any(
                "MAINTENANCE_ASSIGNMENT" in statement and "MAINTENANCE_QUOTE" in statement
                for statement in statements
            )
        )
        self.assertFalse(
            any(
                "EXPENSES" in statement or "EXPENSE_REFUNDS" in statement
                for statement in statements
            )
        )
        self.assertNotIn("maintenance_quote", spy.calls)
        self.assertNotIn("maintenance_assignment", spy.calls)
        self.assertEqual(2, spy.calls.count("summary_counts"))

    def test_quote_and_assignment_http_contract(self) -> None:
        provider = self.provider()
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            issue = client.post(
                "/api/maintenance-issues",
                json={
                    "propertyId": self.property_id,
                    "summary": "Faucet",
                    "expectedRevision": 0,
                    "description": "Faucet is dripping continuously.",
                    "category": "plumbing",
                    "priority": "normal",
                    "reportedAtUtc": datetime.now(UTC).isoformat(),
                    "reporter": {"role": "manager", "subjectKind": "local_operator"},
                    "idempotencyKey": str(uuid4()),
                },
            ).json()
            quote = client.post(
                f"/api/maintenance-issues/{issue['id']}/quotes",
                json={
                    "providerPartyId": provider,
                    "label": "Repair",
                    "expectedRevision": issue["revision"],
                    "scopeSummary": "Repair faucet cartridge.",
                    "amount": "85.00",
                    "receivedOn": datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat(),
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(quote.status_code, 201, quote.text)
            assignment = client.post(
                f"/api/maintenance-issues/{issue['id']}/assignments",
                json={
                    "providerPartyId": provider,
                    "quoteId": quote.json()["id"],
                    "expectedRevision": quote.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(assignment.status_code, 201, assignment.text)
            comparison = client.get(f"/api/maintenance-issues/{issue['id']}/quote-comparison")
            self.assertEqual(comparison.status_code, 200)
            self.assertNotIn("files", comparison.json()["quotes"][0])
            withdraw_path = f"/api/maintenance-quotes/{quote.json()['id']}/withdraw"
            withdrawal = {
                "confirmed": True,
                "reason": "Corrected quote.",
                "expectedRevision": assignment.json()["revision"],
                "idempotencyKey": str(uuid4()),
            }
            blocked = client.post(withdraw_path, json=withdrawal)
            self.assertEqual(blocked.status_code, 409, blocked.text)
            self.assertEqual(blocked.json()["detail"]["code"], "quote_assigned")
            ended = client.post(
                f"/api/maintenance-assignments/{assignment.json()['id']}/end",
                json={
                    **withdrawal,
                    "reason": "Replacement required.",
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(ended.status_code, 200, ended.text)
            withdrawn = client.post(
                withdraw_path,
                json={**withdrawal, "expectedRevision": ended.json()["revision"]},
            )
            self.assertEqual(withdrawn.status_code, 200, withdrawn.text)
            replacement = {
                "expectedRevision": withdrawn.json()["revision"],
                "providerPartyId": provider,
                "label": "Replacement",
                "scopeSummary": "Repair with corrected parts.",
                "amount": "90.00",
                "receivedOn": datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat(),
                "replacesQuoteId": quote.json()["id"],
                "idempotencyKey": str(uuid4()),
            }
            self.assertEqual(
                client.post(
                    f"/api/maintenance-issues/{issue['id']}/quotes", json=replacement
                ).status_code,
                201,
            )
            duplicate = {
                **replacement,
                "expectedRevision": replacement["expectedRevision"] + 1,
                "idempotencyKey": str(uuid4()),
            }
            response = client.post(f"/api/maintenance-issues/{issue['id']}/quotes", json=duplicate)
            self.assertEqual(response.status_code, 409, response.text)
            self.assertEqual(response.json()["detail"]["code"], "quote_replaced")

    def test_assignment_work_journal_passes_workspace_reopen_audit_validation(self) -> None:
        issue = self.issue()
        provider = self.provider()
        assignment = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(
                provider, selection_reason="Primary vendor", direct_assignment_confirmed=True
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.journal.record(
            issue["id"],
            WorkJournalCreate(
                assignment["id"],
                "work_started",
                "operator_observation",
                "2026-10-12T18:10:00Z",
                "Work started on site",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        # Reopen validates work-journal audit snapshots against retained rows (P0 #1).
        self.workspace.open()

    def test_duplicate_cost_replacement_returns_conflict_and_non_string_date_raises_domain_error(
        self,
    ) -> None:
        with self.assertRaises(MaintenanceError):
            CostCreate("operator_estimate", "Bad date", "50.00", 20261012)  # type: ignore[arg-type]
        issue = self.issue()
        cost = self.service.create_cost(
            issue["id"],
            CostCreate("operator_estimate", "Initial", "100.00", "2026-10-12"),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.void_cost(
            cost["id"],
            "Superseded",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.create_cost(
            issue["id"],
            CostCreate("operator_estimate", "Updated", "125.00", "2026-10-12", None, cost["id"]),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        with self.assertRaises(MaintenanceConflictError) as ctx:
            self.service.create_cost(
                issue["id"],
                CostCreate("operator_estimate", "Second", "130.00", "2026-10-12", None, cost["id"]),
                str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
        self.assertEqual(ctx.exception.code, "cost_replaced")

    def test_patch_trims_fields_and_actual_work_completed_tracks_latest_after_reopen(self) -> None:
        issue = self.issue()
        patched = self.service.patch_issue(
            issue["id"],
            {"summary": "  Trimmed summary  ", "description": "  Trimmed detail  "},
            idempotency_key=str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertEqual(patched["summary"], "Trimmed summary")
        self.assertEqual(patched["description"], "Trimmed detail")
        first = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "work_completed",
                "operator_observation",
                "2026-10-12T19:00:00Z",
                "First completion",
                outcome_status="completed",
                outcome_summary="First fix done",
                follow_up_required=False,
                operator_verified=True,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        second = self.journal.record(
            issue["id"],
            WorkJournalCreate(
                None,
                "work_completed",
                "operator_observation",
                "2026-10-13T19:00:00Z",
                "Second completion after reopen",
                outcome_status="completed",
                outcome_summary="Final fix done",
                follow_up_required=False,
                operator_verified=True,
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        detail = self.service.detail(issue["id"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(detail["actualWorkCompleted"]["id"], second["id"])

    def test_section5_appointment_links_cancel_guard_evidence_rollup_cost_summary_search_sort_and_quote_decline(
        self,
    ) -> None:
        issue = self.issue()
        second_issue = self.service.create_issue(
            IssueCreate(
                self.property_id,
                None,
                "Electrical breaker tripped",
                "Main panel breaker keeps tripping.",
                "electrical",
                None,
                "urgent",
                datetime.now(UTC).isoformat(),
                ReporterAttribution("manager", "local_operator"),
            ),
            str(uuid4()),
            expected_revision=0,
        )
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        q1 = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Option A", "Scope A", "200.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        q2 = self.service.create_quote(
            issue["id"],
            QuoteCreate(provider, "Option B", "Scope B", "350.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        declined = self.service.decline_quote(
            q2["id"],
            "Too expensive",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertIsNotNone(declined["declinedAt"])
        self.assertEqual(declined["declineReason"], "Too expensive")
        assignment = self.service.create_assignment(
            issue["id"],
            AssignmentCreate(provider, q1["id"]),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.service.create_cost(
            issue["id"],
            CostCreate("operator_estimate", "Budget", "180.00", today),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        future_start = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0).isoformat()
        future_end = (
            (datetime.now(UTC) + timedelta(days=3, hours=1)).replace(microsecond=0).isoformat()
        )
        notice_sent = datetime.now(UTC).replace(microsecond=0).isoformat()
        appt = self.service.create_appointment(
            issue["id"],
            AppointmentCreate(
                future_start,
                future_end,
                "Inspection visit",
                "Use side gate",
                "America/Los_Angeles",
                assignment_id=assignment["id"],
                entry_notice_sent_at=notice_sent,
                entry_notice_method="email",
                entry_notice_notes="24h notice sent to tenant",
            ),
            str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertEqual(appt["assignmentId"], assignment["id"])
        self.assertEqual(appt["providerPartyId"], provider)
        self.assertEqual(appt["entryNoticeMethod"], "email")
        # Cancel is guarded against future scheduled appointments (#3).
        with self.assertRaises(MaintenanceConflictError) as cancel_ctx:
            self.service.transition(
                issue["id"],
                "cancel",
                "No longer needed",
                True,
                idempotency_key=str(uuid4()),
                expected_revision=self.issue_revision(issue["id"], kind="issue"),
            )
        self.assertEqual(cancel_ctx.exception.code, "scheduled_appointment")
        # Cancel appointment, then resolve with end_open_assignment=True (#3).
        self.service.finish_appointment(
            appt["id"],
            cancelled=True,
            reason="Not needed",
            confirmed=True,
            idempotency_key=str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        resolved = self.service.transition(
            issue["id"],
            "resolve",
            "Completed repair",
            True,
            end_open_assignment=True,
            idempotency_key=str(uuid4()),
            expected_revision=self.issue_revision(issue["id"], kind="issue"),
        )
        self.assertEqual(resolved["status"], "resolved")
        self.assertTrue(all(item["endedAt"] is not None for item in resolved["assignments"]))
        # Cost summary rollup (#6).
        self.assertEqual(resolved["costSummary"]["latestEstimateMinor"], 18000)
        self.assertEqual(resolved["costSummary"]["acceptedQuoteMinor"], 20000)
        self.assertEqual(resolved["costSummary"]["linkedExpensesMinor"], 0)
        # Quote evidence counts in list_issues hasEvidence & evidenceCount (#4).
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            upload = client.post(
                "/api/files",
                files={"file": ("quote.txt", b"quote pdf bytes", "text/plain")},
                data={
                    "entity_type": "maintenance_quote",
                    "entity_id": q1["id"],
                    "purpose": "supporting_document",
                    "idempotency_key": str(uuid4()),
                },
            )
            self.assertEqual(upload.status_code, 201, upload.text)
        ev_list = self.service.list_issues(has_evidence=True)
        self.assertEqual([item["id"] for item in ev_list["items"]], [issue["id"]])
        self.assertEqual(ev_list["items"][0]["evidenceCount"], 1)
        # Search & sortBy (#6).
        found = self.service.list_issues(search="breaker")
        self.assertEqual([item["id"] for item in found["items"]], [second_issue["id"]])
        oldest = self.service.list_issues(sort_by="reported_oldest")
        self.assertEqual(len(oldest["items"]), 2)
        self.workspace.open()
