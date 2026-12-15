"""SQLite-backed INSP-001 workflow regressions."""

from __future__ import annotations

from app.modules.portfolio.tests.commands import inventory_command
from app.modules.inspections.tests.commands import inspection_command

import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

from app.platform.testing_client import LocalApiClient as TestClient
from sqlalchemy import event

from app.bootstrap.api import create_app
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.application.service import FileService
from app.modules.files.application.errors import FileError
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.finance.application.deposit_service import DepositService
from app.modules.finance.domain.deposit_models import (
    DeductionCommand,
    DepositAccountCreateCommand,
    SettlementCreateCommand,
)
from app.modules.finance.infrastructure.deposit_unit_of_work import SQLiteDepositUnitOfWork
from app.modules.finance.tests.commands import deposit_command
from app.modules.inspections.application.file_links import ConditionObservationFileLinkValidator
from app.modules.inspections.application.service import (
    AreaInput,
    InspectionConflictError,
    InspectionService,
    ObservationInput,
)
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.inspections.infrastructure.unit_of_work import SQLiteInspectionUnitOfWork
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.tests.commands import lease_command
from app.modules.leases.application.service import (
    LeaseCreateCommand,
    LeaseService,
    ParticipantCommand,
    TermCommand,
    TerminationCaseCommand,
    TerminationProposalCommand,
)
from app.modules.leases.infrastructure.unit_of_work import (
    SQLiteLeaseParticipationGuard,
    SQLiteLeaseUnitOfWork,
)
from app.modules.parties.application.service import SharedPartyFactory
from app.modules.parties.infrastructure.unit_of_work import (
    SQLitePartyOperations,
    SQLitePartyReadOperations,
)
from app.modules.portfolio.application.service import (
    OwnershipInput,
    PortfolioService,
    PropertyCreateCommand,
)
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.unit_of_work import (
    SQLitePortfolioLeaseOperations,
    SQLitePortfolioUnitOfWork,
)
from app.modules.tenants.application.service import TenantCreateCommand, TenantService
from app.modules.tenants.infrastructure.unit_of_work import (
    SQLiteTenantProfileAvailability,
    SQLiteTenantUnitOfWork,
)
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.tests.fast_encryption import fast_backup_encryption
from app.platform.config import LocalConfig


class InspectionWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.workspace = WorkspaceService(
            LocalConfig(
                root / "config.json", root / "workspace", backup_destination_path=root / "backups"
            )
        )
        self.workspace.initialize()
        self.audit = SQLiteAuditRepository(self.workspace.paths.database)
        self.recorder = AuditRecorder(self.audit)
        portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(self.workspace.paths.database, self.recorder),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        property_record = inventory_command(
            portfolio,
            "create_property",
            PropertyCreateCommand(
                "Home",
                "1 Main",
                "Portland",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="OR",
            ),
        )
        self.space_id = portfolio.get_property(property_record.id)["spaces"][0]["id"]
        self.portfolio = portfolio
        party_operations = SQLitePartyOperations(self.workspace.paths.database)
        tenants = TenantService(
            SQLiteTenantUnitOfWork(
                self.workspace.paths.database,
                self.recorder,
                SQLiteLeaseParticipationGuard(),
                party_operations,
                SQLitePartyReadOperations(party_operations),
            ),
            SharedPartyFactory(),
        )
        tenant = tenants.create(
            TenantCreateCommand(
                "individual",
                "Tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        co_tenant = tenants.create(
            TenantCreateCommand(
                "individual",
                "Co tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        today = date.today()
        self.leases = LeaseService(
            SQLiteLeaseUnitOfWork(
                self.workspace.paths.database,
                self.recorder,
                SQLiteTenantProfileAvailability(),
                SQLitePortfolioLeaseOperations(self.workspace.paths.database),
                SQLiteInspectionContextReader(),
            )
        )
        draft = lease_command(
            self.leases,
            "create",
            LeaseCreateCommand(
                self.space_id,
                "residential",
                today,
                today + timedelta(days=30),
                today,
                TermCommand(100000, "USD", "monthly", 1, 0),
                (
                    ParticipantCommand(tenant["id"], "primary_tenant"),
                    ParticipantCommand(co_tenant["id"], "co_tenant"),
                ),
            ),
        )
        self.lease = lease_command(
            self.leases,
            "execute",
            draft["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=portfolio.get_space_status(self.space_id)["revision"],
            idempotency_key=str(uuid4()),
        )
        self.files = FileService(
            self.workspace,
            FilesystemContentStore(self.workspace.paths.files),
            SQLiteFileUnitOfWork(self.workspace.paths.database, self.recorder),
            link_validators=(ConditionObservationFileLinkValidator(),),
        )
        self.inspections = InspectionService(
            SQLiteInspectionUnitOfWork(
                self.workspace.paths.database,
                self.recorder,
                lease_context_reader=SQLiteLeaseContextReader(),
                file_link_reader=SQLiteFileLinkReader(),
            ),
            self.files,
        )
        self.backups = BackupService(
            self.workspace,
            self.recorder,
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        self.checklist = (
            AreaInput("Kitchen", (ObservationInput("Floor", "good", is_completed=True),)),
        )

    def _terminate_and_create_post_report(self):
        move_out = date.today() + timedelta(days=1)
        case = lease_command(
            self.leases,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand("mutual", date.today(), move_out, move_out),
        )
        proposal = lease_command(
            self.leases,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(move_out, move_out),
        )
        lease_command(
            self.leases,
            "accept_termination_proposal",
            case["id"],
            proposal["proposals"][0]["id"],
            accepted_on=date.today(),
            confirmed=True,
        )

        class MoveOutDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(move_out.year, move_out.month, move_out.day, 12, 0, 0, tzinfo=tz)

        with patch("app.modules.leases.application.service.datetime", MoveOutDateTime):
            lease_command(
                self.leases,
                "complete_termination_case",
                case["id"],
                actual_move_out_on=move_out.isoformat(),
                confirmed=True,
                expected_revision=self.leases.unit_of_work.write(
                    lambda tx: tx.space(self.space_id).status_revision
                ),
            )
        inspection_clock = patch(
            "app.modules.inspections.application.service._now",
            return_value=MoveOutDateTime.now(UTC).isoformat(),
        )
        inspection_clock.start()
        self.addCleanup(inspection_clock.stop)
        return inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="post_move_out",
            walkthrough_on=move_out.isoformat(),
            conducted_by="Operator",
            areas=self.checklist,
        )

    def _finalize_pre(self):
        report = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="pre_move_in",
            walkthrough_on=date.today(),
            conducted_by="Operator",
            areas=self.checklist,
        )
        inspection_command(
            self.inspections, "acknowledge", report["id"], self._acknowledge_all(report)
        )
        return inspection_command(self.inspections, "finalize", report["id"], confirmed=True)

    @staticmethod
    def _acknowledge_all(report):
        return {
            item["leaseParticipantId"]: {"status": "acknowledged"}
            for item in report["acknowledgments"]
        }

    def test_pre_post_correction_and_pair_scoped_comparison_history(self):
        pre = self._finalize_pre()
        post = self._terminate_and_create_post_report()
        inspection_command(self.inspections, "acknowledge", post["id"], self._acknowledge_all(post))
        post = inspection_command(self.inspections, "finalize", post["id"], confirmed=True)
        pre_observation = pre["areas"][0]["observations"][0]["id"]
        post_observation = post["areas"][0]["observations"][0]["id"]
        inspection_command(
            self.inspections,
            "save_comparisons",
            self.lease["id"],
            [
                {
                    "pre_observation_id": pre_observation,
                    "post_observation_id": post_observation,
                    "comparison_state": "unchanged",
                    "operator_notes": None,
                }
            ],
        )
        correction = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="pre_move_in",
            walkthrough_on=date.today(),
            conducted_by="Operator",
            areas=self.checklist,
            correction_of=pre["id"],
            correction_reason="Corrected photo",
        )
        inspection_command(
            self.inspections, "acknowledge", correction["id"], self._acknowledge_all(correction)
        )
        correction = inspection_command(
            self.inspections, "finalize", correction["id"], confirmed=True
        )
        corrected_observation = correction["areas"][0]["observations"][0]["id"]
        current = inspection_command(
            self.inspections,
            "save_comparisons",
            self.lease["id"],
            [
                {
                    "pre_observation_id": corrected_observation,
                    "post_observation_id": post_observation,
                    "comparison_state": "normal_wear",
                    "operator_notes": None,
                }
            ],
        )
        self.assertEqual(current["comparisons"][0]["preReportId"], correction["id"])
        rows = self.inspections.unit_of_work.write(lambda tx: tx.comparisons(self.lease["id"]))
        self.assertEqual(len(rows), 2)
        self.assertGreaterEqual(len(self.audit.history("condition_comparison")), 2)

    def test_finalized_inspection_sources_require_explicit_finance_selection(self):
        pre = self._finalize_pre()
        post = self._terminate_and_create_post_report()
        inspection_command(self.inspections, "acknowledge", post["id"], self._acknowledge_all(post))
        post = inspection_command(self.inspections, "finalize", post["id"], confirmed=True)
        comparisons = inspection_command(
            self.inspections,
            "save_comparisons",
            self.lease["id"],
            [
                {
                    "pre_observation_id": pre["areas"][0]["observations"][0]["id"],
                    "post_observation_id": post["areas"][0]["observations"][0]["id"],
                    "comparison_state": "possible_tenant_damage",
                    "operator_notes": "Operator review, not a deduction decision",
                }
            ],
        )
        with sqlite3.connect(self.workspace.paths.database) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM security_deposit_deductions").fetchone()[
                    0
                ],
                0,
            )
        deposits = DepositService(
            SQLiteDepositUnitOfWork(
                self.workspace.paths.database,
                self.recorder,
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(self.workspace.paths.database),
                SQLiteInspectionContextReader(),
                SQLiteFileLinkReader(),
            ),
            now=lambda: (
                datetime.combine(
                    date.fromisoformat(post["walkthroughOn"]), datetime.min.time(), UTC
                )
                + timedelta(hours=12)
            ),
        )
        account = deposit_command(
            deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(self.lease["terms"][0]["id"]),
        )
        settlement = deposit_command(
            deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(post["walkthroughOn"]),
        )
        deduction = deposit_command(
            deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("damage", "1.00", "Reviewed damage", "Explicit operator decision"),
        )
        for kind, source_id in (
            ("inspection_comparison", comparisons["comparisons"][0]["id"]),
            ("inspection_observation", post["areas"][0]["observations"][0]["id"]),
        ):
            linked = deposit_command(
                deposits, "add_deduction_source", deduction["id"], kind, source_id
            )
            self.assertEqual(linked["sourceId"], source_id)
        detail = deposits.settlement(settlement["id"])
        self.assertEqual(detail["inspectionWarnings"], [])
        self.assertEqual(detail["status"], "draft")
        self.assertEqual(len(detail["deductions"][0]["sources"]), 2)

        from app.platform.product_migrations import validate_latest_schema

        comparison = comparisons["comparisons"][0]
        payload = {
            "pre_observation_id": comparison["preObservationId"],
            "post_observation_id": comparison["postObservationId"],
            "comparison_state": comparison["comparisonState"],
            "operator_notes": comparison["operatorNotes"],
        }
        same = inspection_command(self.inspections, "save_comparisons", self.lease["id"], [payload])
        self.assertEqual(same["comparisons"][0]["id"], comparison["id"])
        inspection_command(
            self.inspections,
            "save_comparisons",
            self.lease["id"],
            [{**payload, "comparison_state": "normal_wear", "operator_notes": None}],
        )
        inspect = self.inspections.comparison(self.lease["id"])
        self.assertNotEqual(inspect["comparisons"][0]["id"], comparison["id"])
        self.assertEqual(inspect["previousComparisons"][0]["id"], comparison["id"])
        historical = deposits.settlement(settlement["id"])
        self.assertTrue(
            any(value.startswith("historical_source:") for value in historical["sourceWarnings"])
        )
        validate_latest_schema(self.workspace.paths.database)
        backup = self.backups.create_backup("inspection evidence backup passphrase")
        restored = Path(self.temp.name) / "comparison-restore"
        self.backups.restore(backup.archive_path, "inspection evidence backup passphrase", restored)
        validate_latest_schema(restored / "database" / "property-management.sqlite")

    def test_context_reader_returns_inspection_facts_in_one_query_per_context(self):
        reader = SQLiteInspectionContextReader()
        draft = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="pre_move_in",
            walkthrough_on=date.today(),
            conducted_by="Operator",
            areas=self.checklist,
        )
        observation_id = draft["areas"][0]["observations"][0]["id"]
        with self.inspections.unit_of_work.engine.connect() as connection:
            self.assertEqual(
                reader.observation_context(connection, observation_id)["status"], "draft"
            )
        pre = inspection_command(
            self.inspections, "acknowledge", draft["id"], self._acknowledge_all(draft)
        )
        pre = inspection_command(self.inspections, "finalize", pre["id"], confirmed=True)
        post = self._terminate_and_create_post_report()
        post = inspection_command(
            self.inspections, "acknowledge", post["id"], self._acknowledge_all(post)
        )
        post = inspection_command(self.inspections, "finalize", post["id"], confirmed=True)
        comparison = inspection_command(
            self.inspections,
            "save_comparisons",
            self.lease["id"],
            [
                {
                    "pre_observation_id": pre["areas"][0]["observations"][0]["id"],
                    "post_observation_id": post["areas"][0]["observations"][0]["id"],
                    "comparison_state": "unchanged",
                    "operator_notes": None,
                }
            ],
        )["comparisons"][0]

        statements = []
        engine = self.inspections.unit_of_work.engine

        def capture(*args):
            if args[2].lstrip().upper().startswith("SELECT"):
                statements.append(args[2])

        event.listen(engine, "before_cursor_execute", capture)
        try:
            with engine.connect() as connection:
                start = len(statements)
                observation = reader.observation_context(connection, observation_id)
                self.assertEqual(len(statements) - start, 1)
                self.assertEqual(observation["lease_id"], self.lease["id"])
                self.assertEqual(observation["status"], "finalized")

                start = len(statements)
                comparison_context = reader.comparison_contexts(connection, [comparison["id"]])[
                    comparison["id"]
                ]
                self.assertEqual(len(statements) - start, 1)
                self.assertEqual(comparison_context["comparison_state"], "unchanged")
                self.assertEqual(
                    (comparison_context["pre_status"], comparison_context["post_status"]),
                    ("finalized", "finalized"),
                )

                self.assertEqual(reader.comparison_contexts(connection, ["missing"]), {})
                self.assertIsNone(reader.observation_context(connection, "missing"))
                self.assertEqual(
                    reader.finalized_report_kinds(connection, self.lease["id"]),
                    {"pre_move_in", "post_move_out"},
                )
        finally:
            event.remove(engine, "before_cursor_execute", capture)

    def test_configured_generic_file_api_rejects_inspection_evidence_links(self):
        config = Path(self.temp.name) / "api-config.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(Path(self.temp.name) / "api-workspace")}),
            encoding="utf-8",
        )
        with TestClient(create_app(config)) as client:
            self.assertEqual(client.post("/api/workspace/initialize").status_code, 201)
            response = client.post(
                "/api/files",
                data={
                    "entity_type": "condition_observation",
                    "entity_id": "00000000-0000-4000-8000-000000000000",
                    "purpose": "condition_photo",
                    "idempotency_key": str(uuid4()),
                },
                files={"file": ("evidence.txt", b"evidence", "text/plain")},
            )
        self.assertEqual(response.status_code, 409)
        self.assertIn("attached by its owning workflow", response.json()["detail"]["message"])

    def test_post_move_out_draft_precedes_confirmed_move_out_but_cannot_finalize(self):
        report = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="post_move_out",
            walkthrough_on=date.today(),
            conducted_by="Operator",
            areas=self.checklist,
        )
        self.assertEqual(report["status"], "draft")
        inspection_command(
            self.inspections, "acknowledge", report["id"], self._acknowledge_all(report)
        )
        with self.assertRaises(InspectionConflictError):
            inspection_command(self.inspections, "finalize", report["id"], confirmed=True)

    @fast_backup_encryption()
    def test_archived_photo_resets_decisions_once_and_preserves_target(self):
        template = inspection_command(
            self.inspections,
            "create_template",
            display_name="Move-in checklist",
            applicability="residential",
            areas=self.checklist,
        )
        pre = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="pre_move_in",
            walkthrough_on=date.today(),
            conducted_by="Operator",
            template_id=template["id"],
        )
        self.assertEqual(pre["areas"][0]["observations"][0]["itemName"], "Floor")
        pre = inspection_command(self.inspections, "replace_areas", pre["id"], self.checklist)
        observation_id = pre["areas"][0]["observations"][0]["id"]
        evidence_source = Path(self.temp.name) / "move-in-photo.txt"
        evidence_source.write_bytes(b"move-in evidence")
        evidence = inspection_command(
            self.inspections,
            "attach_evidence",
            observation_id,
            evidence_source,
            "move-in-photo.txt",
            "text/plain",
            "condition_photo",
        )
        self.assertEqual(evidence["links"][0]["entityType"], "condition_observation")
        pre = inspection_command(
            self.inspections, "acknowledge", pre["id"], self._acknowledge_all(pre)
        )
        from uuid import uuid4

        def archive():
            return self.files.archive_command(
                evidence["links"][0]["id"],
                confirmed=True,
                reason="Wrong photo",
                expected_revision=1,
                idempotency_key=key,
            )

        key = str(uuid4())
        self.assertEqual(archive(), archive())
        current = self.inspections.unit_of_work.report_view(pre["id"])
        self.assertEqual(current["revision"], pre["revision"] + 1)
        observation = current["areas"][0]["observations"][0]
        self.assertTrue(observation["hasRetainedEvidence"])
        self.assertEqual(observation["files"], [])
        self.assertEqual({item["status"] for item in current["acknowledgments"]}, {"pending"})
        from app.modules.inspections.application.service import InspectionRevisionConflict

        with self.assertRaises(InspectionRevisionConflict):
            self.inspections.finalize(
                pre["id"],
                expected_revision=pre["revision"],
                idempotency_key=str(uuid4()),
                confirmed=True,
            )
        with self.assertRaisesRegex(InspectionConflictError, "archived evidence"):
            inspection_command(self.inspections, "replace_areas", pre["id"], self.checklist)
        backup = self.backups.create_backup("a long test backup passphrase")
        restored = Path(self.temp.name) / "archived-photo"
        self.backups.restore(backup.archive_path, "a long test backup passphrase", restored)
        with sqlite3.connect(restored / "database" / "property-management.sqlite") as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM condition_observations WHERE id=?", (observation_id,)
                ).fetchone()[0],
                1,
            )

    @fast_backup_encryption()
    def test_inspection_dataset_evidence_and_correlated_audit_round_trip_through_backup(self):
        template = inspection_command(
            self.inspections,
            "create_template",
            display_name="Move-in checklist",
            applicability="residential",
            areas=self.checklist,
        )
        pre = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="pre_move_in",
            walkthrough_on=date.today(),
            conducted_by="Operator",
            template_id=template["id"],
        )
        self.assertEqual(pre["areas"][0]["observations"][0]["itemName"], "Floor")
        pre = inspection_command(self.inspections, "replace_areas", pre["id"], self.checklist)
        observation_id = pre["areas"][0]["observations"][0]["id"]
        evidence_source = Path(self.temp.name) / "move-in-photo.txt"
        evidence_source.write_bytes(b"move-in evidence")
        evidence = inspection_command(
            self.inspections,
            "attach_evidence",
            observation_id,
            evidence_source,
            "move-in-photo.txt",
            "text/plain",
            "condition_photo",
        )
        self.assertEqual(evidence["links"][0]["entityType"], "condition_observation")
        pre = inspection_command(
            self.inspections, "acknowledge", pre["id"], self._acknowledge_all(pre)
        )
        pre = inspection_command(self.inspections, "finalize", pre["id"], confirmed=True)
        with self.assertRaises(FileError) as conflict:
            self.files.archive_link(
                evidence["links"][0]["id"], confirmed=True, reason="Incorrect association"
            )
        self.assertEqual(conflict.exception.code, "file_lifecycle_conflict")
        self.assertIsNone(self.files.get(evidence["id"]).links[0]["archivedAt"])
        post = self._terminate_and_create_post_report()
        post = inspection_command(
            self.inspections, "acknowledge", post["id"], self._acknowledge_all(post)
        )
        post = inspection_command(self.inspections, "finalize", post["id"], confirmed=True)
        comparisons = inspection_command(
            self.inspections,
            "save_comparisons",
            self.lease["id"],
            [
                {
                    "pre_observation_id": pre["areas"][0]["observations"][0]["id"],
                    "post_observation_id": post["areas"][0]["observations"][0]["id"],
                    "comparison_state": "unchanged",
                    "operator_notes": None,
                }
            ],
        )
        attachment_events = self.audit.history(entity_id=observation_id, action="evidence_attached")
        file_events = self.audit.history(entity_type="file", entity_id=evidence["id"])
        link_events = self.audit.history(
            entity_type="file_link", entity_id=evidence["links"][0]["id"]
        )
        self.assertEqual(
            {event.correlation_id for event in attachment_events + file_events + link_events},
            {attachment_events[0].correlation_id},
        )

        backup = self.backups.create_backup("a long test backup passphrase")
        restored_path = Path(self.temp.name) / "restored-workspace"
        self.backups.restore(backup.archive_path, "a long test backup passphrase", restored_path)
        with sqlite3.connect(
            restored_path / "database" / "property-management.sqlite"
        ) as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM condition_checklist_templates").fetchone()[
                    0
                ],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM condition_checklist_template_items"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM condition_reports").fetchone()[0], 2
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM condition_report_acknowledgments"
                ).fetchone()[0],
                4,
            )
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM condition_comparisons").fetchone()[0],
                len(comparisons["comparisons"]),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM audit_events WHERE correlation_id=?",
                    (attachment_events[0].correlation_id,),
                ).fetchone()[0],
                4,
            )
        restored_workspace = WorkspaceService(
            LocalConfig(Path(self.temp.name) / "restored-config.json", restored_path)
        )
        restored_database = restored_workspace.paths.database
        restored_inspections = InspectionService(
            SQLiteInspectionUnitOfWork(
                restored_database,
                AuditRecorder(SQLiteAuditRepository(restored_database)),
                lease_context_reader=SQLiteLeaseContextReader(),
                file_link_reader=SQLiteFileLinkReader(),
            )
        )
        restored_files = FileService(
            restored_workspace,
            FilesystemContentStore(restored_workspace.paths.files),
            SQLiteFileUnitOfWork(
                restored_database, AuditRecorder(SQLiteAuditRepository(restored_database))
            ),
        )
        restored_pre = restored_inspections.get(pre["id"])
        restored_observation = restored_pre["areas"][0]["observations"][0]
        self.assertEqual(restored_observation["id"], observation_id)
        self.assertEqual(restored_observation["files"][0]["id"], evidence["id"])
        self.assertEqual(restored_observation["files"][0]["storageState"], "available")
        restored_file = restored_files.get(evidence["id"])
        self.assertEqual(restored_file.content_sha256, evidence["contentSha256"])
        self.assertEqual(restored_file.storage_state, "available")
        self.assertEqual(restored_file.links, tuple(evidence["links"]))
        self.assertEqual(
            restored_files.content_path(restored_file).read_bytes(), b"move-in evidence"
        )
        for original in (template, pre, evidence, post, comparisons):
            self.assertEqual(
                restored_inspections.recover_command(operation_id=original["operationId"]),
                original,
            )
        self.assertEqual(restored_pre["revision"], comparisons["revision"])

    def test_patch_observation_updates_status_completion_and_preserves_evidence(self):
        pre = inspection_command(
            self.inspections,
            "create",
            self.lease["id"],
            report_kind="pre_move_in",
            walkthrough_on=date.today(),
            conducted_by="Operator",
        )
        pre = inspection_command(self.inspections, "replace_areas", pre["id"], self.checklist)
        observation_id = pre["areas"][0]["observations"][0]["id"]
        evidence_source = Path(self.temp.name) / "obs-photo.txt"
        evidence_source.write_bytes(b"photo bytes")
        evidence = inspection_command(
            self.inspections,
            "attach_evidence",
            observation_id,
            evidence_source,
            "obs-photo.txt",
            "text/plain",
            "condition_photo",
        )

        # Updating an observation in place succeeds even when evidence is attached.
        key = str(uuid4())
        patched = self.inspections.patch_observation(
            observation_id,
            expected_revision=evidence["revision"],
            idempotency_key=key,
            condition_state="fair",
            cleanliness_state="needs_cleaning",
            cleanliness_state_provided=True,
            is_completed=False,
            notes="Scuff near entrance",
            notes_provided=True,
        )
        obs = patched["areas"][0]["observations"][0]
        self.assertEqual(obs["id"], observation_id)
        self.assertEqual(obs["conditionState"], "fair")
        self.assertEqual(obs["cleanlinessState"], "needs_cleaning")
        self.assertFalse(obs["isCompleted"])
        self.assertIsNone(obs["completedAt"])
        self.assertEqual(obs["notes"], "Scuff near entrance")
        self.assertEqual(obs["files"][0]["id"], evidence["id"])

        # Idempotent replay returns the exact same result.
        replayed = self.inspections.patch_observation(
            observation_id,
            expected_revision=evidence["revision"],
            idempotency_key=key,
            condition_state="fair",
            cleanliness_state="needs_cleaning",
            cleanliness_state_provided=True,
            is_completed=False,
            notes="Scuff near entrance",
            notes_provided=True,
        )
        self.assertEqual(replayed, patched)

        # Closing the observation again sets isCompleted and completedAt.
        closed = self.inspections.patch_observation(
            observation_id,
            expected_revision=patched["revision"],
            idempotency_key=str(uuid4()),
            is_completed=True,
        )
        closed_obs = closed["areas"][0]["observations"][0]
        self.assertTrue(closed_obs["isCompleted"])
        self.assertIsNotNone(closed_obs["completedAt"])
        self.assertEqual(closed_obs["notes"], "Scuff near entrance")

        # Finalized reports reject observation patches.
        acked = inspection_command(
            self.inspections, "acknowledge", closed["id"], self._acknowledge_all(closed)
        )
        finalized = inspection_command(self.inspections, "finalize", acked["id"], confirmed=True)
        with self.assertRaises(InspectionConflictError):
            self.inspections.patch_observation(
                observation_id,
                expected_revision=finalized["revision"],
                idempotency_key=str(uuid4()),
                is_completed=False,
            )

    def test_archived_template_can_be_restored(self):
        created = inspection_command(
            self.inspections,
            "create_template",
            display_name="Restorable Template",
            applicability="residential",
            areas=self.checklist,
        )
        archived = self.inspections.patch_template(
            created["id"],
            expected_revision=created["revision"],
            idempotency_key=str(uuid4()),
            archived=True,
        )
        self.assertIsNotNone(archived["archivedAt"])

        restored = self.inspections.patch_template(
            created["id"],
            expected_revision=archived["revision"],
            idempotency_key=str(uuid4()),
            archived=False,
        )
        self.assertIsNone(restored["archivedAt"])
