from __future__ import annotations

from app.modules.finance.tests.commands import deposit_command, prepaid_command

from app.modules.finance.tests.commands import rent_command


from app.modules.portfolio.tests.commands import inventory_command

import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from app.platform.testing_client import LocalApiClient as TestClient
from sqlalchemy import event, exc, text

from app.bootstrap.api import create_app
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.application.service import FileService
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.finance.api.deposit_router import (
    DepositResponse,
    ReceiptResponse,
    SettlementResponse,
)
from app.modules.finance.api.router import ExpectationResponse
from app.modules.finance.application.deposit_file_links import DepositFileLinkValidator
from app.modules.finance.application.deposit_service import DepositService
from app.modules.finance.application.expense_service import ExpenseService
from app.modules.finance.application.ports import LeaseTermFinanceSnapshot
from app.modules.finance.application.prepaid_check_service import PrepaidCheckService
from app.modules.finance.application.service import (
    FinanceService,
    _boundary_extension_piece,
    _plan_credit_allocations,
    _schedule,
)
from app.modules.finance.domain.deposit_models import (
    CreditCommand,
    DeductionCommand,
    DepositAccountCreateCommand,
    DepositReceiptCommand,
    DepositRefundCommand,
    SettlementCreateCommand,
    signed_money,
)
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    PrepaidCheckCommand,
    PrepaidCheckTransitionCommand,
    ReceiptAllocationCommand,
    RecordReceiptCommand,
    RentExpectation,
    RentReceipt,
    SynchronizeExpectationsCommand,
    VoidCommand,
)
from app.modules.finance.domain.expense_models import ExpenseCreateCommand
from app.modules.finance.infrastructure.expense_unit_of_work import SQLiteExpenseUnitOfWork
from app.modules.finance.infrastructure.deposit_unit_of_work import SQLiteDepositUnitOfWork
from app.modules.finance.infrastructure.file_link_facts import SQLiteDepositFileLinkFacts
from app.modules.finance.infrastructure.unit_of_work import SQLiteFinanceUnitOfWork
from app.modules.finance.infrastructure.recovery_reader import SQLiteFinanceRecoveryReader
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.leases.tests.commands import lease_command
from app.modules.leases.application.service import (
    LeaseCreateCommand,
    LeaseService,
    ParticipantCommand,
    TermCommand,
)
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.infrastructure.unit_of_work import (
    SQLiteLeaseParticipationGuard,
    SQLiteLeaseUnitOfWork,
)
from app.modules.leases.infrastructure.recovery_reader import SQLiteLeaseRecoveryReader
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
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import (
    SQLitePortfolioLeaseOperations,
    SQLitePortfolioUnitOfWork,
)
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.tenants.application.service import TenantCreateCommand, TenantService
from app.modules.tenants.infrastructure.unit_of_work import (
    SQLiteTenantProfileAvailability,
    SQLiteTenantUnitOfWork,
)
from app.modules.vendors.infrastructure.context_reader import SQLiteProviderContextReader
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.application.service import WorkspaceService
from app.modules.workspace.tests.fast_encryption import fast_backup_encryption
from app.platform.config import LocalConfig
from app.platform.product_migrations import ProductSchemaError, validate_latest_schema


class FinanceWorkflowTests(unittest.TestCase):
    def test_deduction_source_preview_is_bounded_read_only_and_checks_membership(self):
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(self.lease["terms"][0]["id"]),
        )
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                self.lease["terms"][0]["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                self.lease["terms"][0]["effectiveOn"],
            ),
        )
        source = expectations[0]
        revision = self.deposits.revision(account["id"])
        statements = []

        def count(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        engine = self.deposits.unit_of_work.engine
        event.listen(engine, "before_cursor_execute", count)
        try:
            preview = self.deposits.source_preview(account["id"], "rent_expectation", source["id"])
        finally:
            event.remove(engine, "before_cursor_execute", count)
        self.assertLessEqual(len(statements), 3)
        self.assertEqual(preview["outstandingAmount"], "1000.00")
        self.assertTrue(preview["active"])
        self.assertEqual(self.deposits.revision(account["id"]), revision)
        with TestClient(create_app(self.config)) as client:
            response = client.get(
                f"/api/security-deposits/{account['id']}/deduction-source-preview",
                params={"sourceKind": "rent_expectation", "sourceId": source["id"]},
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), preview)
            self.assertEqual(
                client.get(
                    f"/api/security-deposits/{account['id']}/deduction-source-preview",
                    params={"sourceKind": "expense", "sourceId": str(uuid4())},
                ).status_code,
                404,
            )
        # Simulate a source relationship corrupted outside supported commands.
        raw = self.finance.unit_of_work.engine.raw_connection()
        try:
            raw.execute("PRAGMA foreign_keys = OFF")
            raw.execute(
                "UPDATE rent_expectations SET lease_id = ? WHERE id = ?",
                (str(uuid4()), source["id"]),
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(FinanceConflictError):
            self.deposits.source_preview(account["id"], "rent_expectation", source["id"])

    def test_interest_credit_rounds_half_up_once_and_requires_override_context(self):
        inputs = {
            "kind": "interest",
            "amount": "0.01",
            "description": "Reviewed interest",
            "calculator_principal": "1.00",
            "annual_rate_basis_points": 50,
            "starts_on": "2025-01-01",
            "ends_on": "2026-01-01",
        }
        credit = CreditCommand(**inputs)
        self.assertEqual(credit.calculated_amount_minor, 1)
        with self.assertRaises(FinanceError):
            CreditCommand(**{**inputs, "amount": "0.02"})
        self.assertEqual(
            CreditCommand(
                **{
                    **inputs,
                    "amount": "0.02",
                    "override_reason": "Operator applied documented adjustment",
                }
            ).calculated_amount_minor,
            1,
        )
        for changes in (
            {"ends_on": "2025-01-01"},
            {"annual_rate_basis_points": 0},
            {"annual_rate_basis_points": 100001},
            {"starts_on": "1900-01-01", "ends_on": "2026-01-01"},
        ):
            with self.subTest(changes=changes), self.assertRaises(FinanceError):
                CreditCommand(**{**inputs, **changes})

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.config = root / "config.json"
        self.config.write_text(
            json.dumps({"localWorkspacePath": str(root / "workspace")}), encoding="utf-8"
        )
        self.workspace = WorkspaceService(LocalConfig(self.config, root / "workspace"))
        self.workspace.initialize()
        db = self.workspace.paths.database
        recorder = AuditRecorder(SQLiteAuditRepository(db))
        party_operations = SQLitePartyOperations(db)
        portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(db, recorder),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        property_record = inventory_command(
            portfolio,
            "create_property",
            PropertyCreateCommand(
                "Rent home",
                "1 Main Street",
                "Portland",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="OR",
            ),
        )
        space_id = portfolio.get_property(property_record.id)["spaces"][0]["id"]
        tenant = TenantService(
            SQLiteTenantUnitOfWork(
                db,
                recorder,
                SQLiteLeaseParticipationGuard(),
                party_operations,
                SQLitePartyReadOperations(party_operations),
            ),
            SharedPartyFactory(),
        ).create(
            TenantCreateCommand(
                "individual",
                "Rent Tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        leases = LeaseService(
            SQLiteLeaseUnitOfWork(
                db,
                recorder,
                SQLiteTenantProfileAvailability(),
                SQLitePortfolioLeaseOperations(db),
                SQLiteInspectionContextReader(),
            )
        )
        # Start the ordinary monthly fixture on a due date. A one-day initial
        # stub is intentionally invalid and is covered by its dedicated test.
        today = date.today()
        if today.day != 1:
            today = date(
                today.year + (today.month == 12), 1 if today.month == 12 else today.month + 1, 1
            )
        lease = lease_command(
            leases,
            "create",
            LeaseCreateCommand(
                space_id,
                "residential",
                today,
                today + timedelta(days=getattr(self, "term_duration_days", 90)),
                today,
                TermCommand(
                    100_000,
                    "USD",
                    "monthly",
                    1,
                    getattr(self, "agreed_deposit_minor", 0),
                    getattr(self, "term_clauses", {}),
                ),
                (ParticipantCommand(tenant["id"], "primary_tenant"),),
            ),
        )
        self.lease = lease_command(
            leases,
            "execute",
            lease["id"],
            executed_on=date.today(),
            confirmed=True,
            expected_revision=portfolio.get_space_status(space_id)["revision"],
            idempotency_key=str(uuid4()),
        )
        self.finance = FinanceService(
            SQLiteFinanceUnitOfWork(
                db,
                recorder,
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                party_operations,
            ),
            now=lambda: datetime.now(UTC),
        )
        self.file_reader = SQLiteFileLinkReader()
        self.deposits = DepositService(
            SQLiteDepositUnitOfWork(
                db,
                recorder,
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                party_operations,
                SQLiteInspectionContextReader(),
                self.file_reader,
            ),
            now=lambda: datetime.now(UTC),
        )
        self.files = FileService(
            self.workspace,
            FilesystemContentStore(self.workspace.paths.files),
            SQLiteFileUnitOfWork(db, recorder),
            link_validators=(
                DepositFileLinkValidator(SQLiteDepositFileLinkFacts(), self.file_reader),
            ),
        )

    def test_money_property_contexts_are_bounded_and_set_based(self):
        engine = self.finance.unit_of_work.engine
        with engine.connect() as connection:
            property_id = connection.execute(text("SELECT id FROM properties")).scalar_one()
        statements = []

        def count(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(engine, "before_cursor_execute", count)
        try:
            self.assertEqual(
                self.finance.money_property_contexts([], []),
                {
                    "propertyNames": {},
                    "leaseProperties": {},
                },
            )
            self.assertEqual(len(statements), 0)
            result = self.finance.money_property_contexts([property_id, str(uuid4())], [])
            self.assertEqual(result["propertyNames"], {property_id: "Rent home"})
            self.assertEqual(len(statements), 1)
            statements.clear()
            result = self.finance.money_property_contexts([], [self.lease["id"]] * 25)
            self.assertEqual(result["propertyNames"], {property_id: "Rent home"})
            self.assertEqual(result["leaseProperties"], {self.lease["id"]: property_id})
            self.assertEqual(len(statements), 3)
            statements.clear()
            with self.assertRaises(FinanceError):
                self.finance.money_property_contexts([property_id] * 26, [])
            with self.assertRaises(FinanceError):
                self.finance.money_property_contexts(["invalid"], [])
            self.assertEqual(len(statements), 0)
        finally:
            event.remove(engine, "before_cursor_execute", count)

    def test_security_deposit_account_receipt_and_zero_settlement_lifecycle(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        DepositResponse.model_validate(account)
        receipt = deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "10.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Correction deposit received",
            ),
        )
        self.assertEqual(receipt["amount"], "10.00")
        ReceiptResponse.model_validate(receipt)
        # The draft lifecycle is auditable and its timing override is explicit.
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        self.assertEqual(settlement["status"], "draft")
        SettlementResponse.model_validate(settlement)

    def test_rejected_current_snapshot_does_not_query_rent_responsibility(self):
        term_id = self.lease["terms"][0]["id"]
        engine = self.finance.unit_of_work.engine
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE leases SET status='draft', executed_on=NULL WHERE id=:id"),
                {"id": self.lease["id"]},
            )
        statements = []

        def capture(*args):
            if args[2].lstrip().upper().startswith("SELECT"):
                statements.append(args[2])

        event.listen(engine, "before_cursor_execute", capture)
        try:
            self.assertIsNone(
                self.finance.unit_of_work.read(
                    lambda tx: tx.lease_term_snapshot(self.lease["id"], term_id)
                )
            )
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        self.assertEqual(len(statements), 2)
        self.assertFalse(any("LEASE_TERMINATION" in statement.upper() for statement in statements))

    def test_historical_snapshot_batch_never_falls_back_to_single_space_reads(self):
        term_id = self.lease["terms"][0]["id"]
        unit_of_work = self.finance.unit_of_work
        original_portfolio = unit_of_work.portfolio_operations

        class MissingBatchPortfolioContext:
            single_reads = 0

            def contexts_for_spaces(self, connection, space_ids):
                return {}

            def context_for_space(self, connection, space_id):
                self.single_reads += 1
                raise AssertionError("batch snapshots must not use single-space reads")

        missing_context = MissingBatchPortfolioContext()
        unit_of_work.portfolio_operations = missing_context
        statements = []

        def capture(*args):
            if args[2].lstrip().upper().startswith("SELECT"):
                statements.append(args[2])

        event.listen(unit_of_work.engine, "before_cursor_execute", capture)
        try:
            snapshots = unit_of_work.read(
                lambda tx: tx.historical_term_snapshots([(self.lease["id"], term_id)])
            )
        finally:
            event.remove(unit_of_work.engine, "before_cursor_execute", capture)
            unit_of_work.portfolio_operations = original_portfolio
        self.assertEqual(snapshots, {})
        self.assertEqual(missing_context.single_reads, 0)
        self.assertEqual(len(statements), 3)

    def test_deduction_evidence_must_be_available_and_archived_before_deletion(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Documented test closure",
            ),
        )
        deduction = deposit_command(
            self.deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("damage", "1.00", "Wall repair", "Photo evidence"),
        )
        draft_line = self.deposits.settlement(settlement["id"])["deductions"][0]
        self.assertEqual(draft_line["evidenceIssues"][0]["code"], "missing")
        source = Path(self.temp.name) / "damage-photo.txt"
        source.write_bytes(b"damage")
        stored = self.files.add(
            source,
            source.name,
            "text/plain",
            entity_type="security_deposit_deduction",
            entity_id=deduction["id"],
            purpose="supporting_document",
        )
        link_id = self.files.get(stored.id).links[0]["id"]
        evidence = self.deposits.settlement(settlement["id"])["deductions"][0]["evidence"][0]
        self.assertEqual(evidence["originalName"], source.name)
        self.assertTrue(evidence["available"])
        with self.assertRaisesRegex(FinanceConflictError, "Archive deduction evidence"):
            deposit_command(self.deposits, "delete_deduction", deduction["id"])

        with self.files.unit_of_work.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE file_content_locations SET storage_state='quarantined' WHERE file_id=:id"
                ),
                {"id": stored.id},
            )
        with self.assertRaisesRegex(FinanceConflictError, "requires at least one source"):
            deposit_command(
                self.deposits,
                "approve_settlement",
                settlement["id"],
                True,
                zero_dollar_closure_confirmed=True,
            )

        evidence = self.deposits.settlement(settlement["id"])["deductions"][0]["evidence"][0]
        self.assertEqual(evidence["storageState"], "quarantined")
        self.assertFalse(evidence["available"])
        issues = self.deposits.settlement(settlement["id"])["deductions"][0]["evidenceIssues"]
        self.assertEqual(
            issues,
            [
                {
                    "code": "file_unavailable",
                    "label": source.name,
                    "message": "The attached file is unavailable.",
                    "blocking": True,
                }
            ],
        )

        self.files.archive_link(link_id, confirmed=True, reason="Evidence was attached in error.")
        self.assertEqual(
            deposit_command(self.deposits, "delete_deduction", deduction["id"]),
            {
                "deleted": True,
                "id": deduction["id"],
            },
        )

    def test_prepaid_check_deposit_is_correlated_with_one_expectation(self):
        term = self.lease["terms"][0]
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        expectation = next(item for item in expectations if not item["isProrated"])
        db = self.workspace.paths.database

        def clock():
            return datetime.combine(
                date.fromisoformat(expectation["periodStartsOn"]), datetime.min.time(), UTC
            ) + timedelta(hours=12)

        prepaid = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                db,
                AuditRecorder(SQLiteAuditRepository(db)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(db),
                SQLiteTaskTransactionOperations(),
            ),
            now=clock,
        )
        check = prepaid_command(
            prepaid,
            "create",
            PrepaidCheckCommand(
                expectation["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=1)).isoformat(),
                "Check •••• 1234",
                str(uuid4()),
            ),
        )
        self.assertEqual(check["depositEligibility"], "eligible")
        deposited = prepaid_command(
            prepaid, "deposit", check["id"], PrepaidCheckTransitionCommand(str(uuid4()), True)
        )
        self.assertEqual(deposited["status"], "deposited")
        self.assertIsNotNone(deposited["receiptId"])
        self.assertEqual(self.finance.expectation(expectation["id"])["settlementStatus"], "paid")
        with TestClient(create_app(self.config)) as client:
            response = client.get(f"/api/prepaid-checks/{check['id']}")
            malformed = client.get("/api/prepaid-checks/not-a-uuid")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["receiptId"], deposited["receiptId"])
        self.assertEqual(malformed.status_code, 422)

    def test_voided_prepaid_check_can_be_replaced_once(self):
        term = self.lease["terms"][0]
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        expectation = next(item for item in expectations if not item["isProrated"])
        db = self.workspace.paths.database
        prepaid = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                db,
                AuditRecorder(SQLiteAuditRepository(db)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(db),
                SQLiteTaskTransactionOperations(),
            ),
            now=lambda: (
                datetime.combine(
                    date.fromisoformat(expectation["periodStartsOn"]), datetime.min.time(), UTC
                )
                + timedelta(hours=12)
            ),
        )
        check = prepaid_command(
            prepaid,
            "create",
            PrepaidCheckCommand(
                expectation["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=3)).isoformat(),
                None,
                str(uuid4()),
            ),
        )
        prepaid_command(
            prepaid,
            "void",
            check["id"],
            PrepaidCheckTransitionCommand(str(uuid4()), True, "Replacement check received"),
        )
        replacement = prepaid_command(
            prepaid,
            "replace",
            check["id"],
            PrepaidCheckCommand(
                expectation["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=4)).isoformat(),
                None,
                str(uuid4()),
            ),
            confirmed=True,
            reason="Replacement check issued",
        )
        self.assertEqual(replacement["status"], "scheduled")
        self.assertEqual(prepaid.get(check["id"])["status"], "replaced")

    def test_prepaid_check_rejects_prorated_expectations_and_requires_explicit_replacement(self):
        term = self.lease["terms"][0]
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        # A 60-day horizon can contain two complete periods when the fixture
        # starts on the first of a month. Shorten the period after the final
        # persisted complete occurrence, never an immutable stored schedule.
        complete = max(
            (item for item in expectations if not item["isProrated"]),
            key=lambda item: item["periodEndsOn"],
        )
        boundary = date.fromisoformat(complete["periodEndsOn"]) + timedelta(days=15)
        prorated = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                boundary.isoformat(),
                None,
                boundary.isoformat(),
                "Approved short responsibility boundary",
                True,
            ),
        )[0]
        prepaid = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(self.workspace.paths.database),
                SQLiteTaskTransactionOperations(),
            ),
            now=lambda: (
                datetime.combine(
                    date.fromisoformat(complete["periodStartsOn"]), datetime.min.time(), UTC
                )
                + timedelta(hours=12)
            ),
        )
        with self.assertRaises(FinanceConflictError):
            prepaid_command(
                prepaid,
                "create",
                PrepaidCheckCommand(
                    prorated["id"],
                    self.lease["participants"][0]["tenantPartyId"],
                    date.today().isoformat(),
                    (date.today() + timedelta(days=2)).isoformat(),
                    None,
                    str(uuid4()),
                ),
            )
        check = prepaid_command(
            prepaid,
            "create",
            PrepaidCheckCommand(
                complete["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=2)).isoformat(),
                None,
                str(uuid4()),
            ),
        )
        prepaid_command(
            prepaid,
            "void",
            check["id"],
            PrepaidCheckTransitionCommand(str(uuid4()), True, "Printed check was spoiled"),
        )
        with self.assertRaises(FinanceConflictError):
            prepaid_command(
                prepaid,
                "create",
                PrepaidCheckCommand(
                    complete["id"],
                    self.lease["participants"][0]["tenantPartyId"],
                    date.today().isoformat(),
                    (date.today() + timedelta(days=3)).isoformat(),
                    None,
                    str(uuid4()),
                ),
            )
        replacement = prepaid_command(
            prepaid,
            "replace",
            check["id"],
            PrepaidCheckCommand(
                complete["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=3)).isoformat(),
                None,
                str(uuid4()),
            ),
            confirmed=True,
            reason="A corrected printed check was received",
        )
        self.assertEqual(replacement["reminderStatus"], "pending")
        self.assertEqual(
            prepaid.get(check["id"])["replacementReason"], "A corrected printed check was received"
        )

    def test_prepaid_check_can_adopt_one_compatible_existing_receipt(self):
        term = self.lease["terms"][0]
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        expectation = next(item for item in expectations if not item["isProrated"])

        def clock():
            return datetime.combine(
                max(
                    date.fromisoformat(expectation["periodStartsOn"]),
                    date.today() + timedelta(days=2),
                ),
                datetime.min.time(),
                UTC,
            ) + timedelta(hours=12)

        prepaid = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(self.workspace.paths.database),
                SQLiteTaskTransactionOperations(),
            ),
            now=clock,
        )
        self.finance.now = clock
        check_date = (date.today() + timedelta(days=1)).isoformat()
        check = prepaid_command(
            prepaid,
            "create",
            PrepaidCheckCommand(
                expectation["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                check_date,
                "Check •••• 4321",
                str(uuid4()),
            ),
        )

        def record_check_receipt(received_on, reference=None):
            return rent_command(
                self.finance,
                "record_receipt",
                RecordReceiptCommand(
                    self.lease["id"],
                    str(uuid4()),
                    received_on,
                    expectation["expectedAmountMinor"],
                    "USD",
                    (
                        ReceiptAllocationCommand(
                            expectation["id"], expectation["expectedAmountMinor"]
                        ),
                    ),
                    "check",
                    masked_reference=reference,
                ),
            )

        for received_on, reference in (
            (date.today().isoformat(), None),
            (check_date, "Check •••• 9876"),
        ):
            with self.subTest(received_on=received_on, reference=reference):
                incompatible = record_check_receipt(received_on, reference)
                view = prepaid.get(check["id"])
                self.assertEqual(view["nextDepositAction"], "receipt_mismatch")
                self.assertEqual(view["receiptToReview"]["id"], incompatible["id"])
                with self.assertRaises(FinanceConflictError) as rejected:
                    prepaid_command(
                        prepaid,
                        "deposit",
                        check["id"],
                        PrepaidCheckTransitionCommand(
                            str(uuid4()), True, existing_receipt_id=incompatible["id"]
                        ),
                    )
                self.assertEqual(rejected.exception.code, "prepaid_check_receipt_mismatch")
                rent_command(
                    self.finance,
                    "void_receipt",
                    incompatible["id"],
                    VoidCommand(True, "Correct recorded check"),
                )

        receipt = record_check_receipt(check_date, "Check ** 4321")
        with self.assertRaises(FinanceConflictError) as rejected:
            prepaid_command(
                prepaid,
                "deposit",
                check["id"],
                PrepaidCheckTransitionCommand(
                    str(uuid4()),
                    True,
                    occurred_on=(date.fromisoformat(check_date) + timedelta(days=1)).isoformat(),
                    existing_receipt_id=receipt["id"],
                ),
            )
        self.assertEqual(rejected.exception.code, "prepaid_check_receipt_mismatch")
        deposited = prepaid_command(
            prepaid,
            "deposit",
            check["id"],
            PrepaidCheckTransitionCommand(str(uuid4()), True, existing_receipt_id=receipt["id"]),
        )
        self.assertEqual(deposited["receiptId"], receipt["id"])
        self.assertEqual(deposited["depositedOn"], check_date)

    def test_prepaid_check_restore_rejects_one_way_replacement_lineage(self):
        term = self.lease["terms"][0]
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        expectation = next(item for item in expectations if not item["isProrated"])
        prepaid = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                self.workspace.paths.database,
                AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(self.workspace.paths.database),
                SQLiteTaskTransactionOperations(),
            ),
            now=lambda: (
                datetime.combine(
                    date.fromisoformat(expectation["periodStartsOn"]), datetime.min.time(), UTC
                )
                + timedelta(hours=12)
            ),
        )
        original = prepaid_command(
            prepaid,
            "create",
            PrepaidCheckCommand(
                expectation["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=2)).isoformat(),
                None,
                str(uuid4()),
            ),
        )
        prepaid_command(
            prepaid,
            "void",
            original["id"],
            PrepaidCheckTransitionCommand(str(uuid4()), True, "Spoiled"),
        )
        prepaid_command(
            prepaid,
            "replace",
            original["id"],
            PrepaidCheckCommand(
                expectation["id"],
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                (date.today() + timedelta(days=3)).isoformat(),
                None,
                str(uuid4()),
            ),
            confirmed=True,
            reason="Reissued",
        )
        connection = sqlite3.connect(self.workspace.paths.database)
        try:
            connection.execute("PRAGMA ignore_check_constraints = ON")
            connection.execute(
                "UPDATE prepaid_checks SET status = 'voided', replaced_by_prepaid_check_id = NULL, replacement_reason = NULL WHERE id = ?",
                (original["id"],),
            )
            connection.commit()
        finally:
            connection.close()
        with self.assertRaises(ProductSchemaError):
            validate_latest_schema(self.workspace.paths.database)

    def test_signed_deposit_variance_is_not_distorted_for_underfunded_accounts(self):
        self.assertEqual(signed_money(-1), "-0.01")
        self.assertEqual(signed_money(-50), "-0.50")
        self.assertEqual(signed_money(-100), "-1.00")
        self.assertEqual(signed_money(-12_345), "-123.45")

    def test_account_reload_includes_the_current_settlement_state(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        reloaded = self.deposits.account_for_lease(self.lease["id"])
        self.assertEqual(reloaded["settlementId"], settlement["id"])
        self.assertEqual(reloaded["settlementStatus"], "draft")
        self.assertIn(reloaded["deadlineState"], {"due", "due_today", "overdue"})
        self.assertTrue(reloaded["unresolvedBalance"])

    def test_later_source_lifecycle_changes_warn_without_invalidating_approval(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        deduction = deposit_command(
            self.deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("unpaid_rent", "1.00", "Rent", "Review"),
        )
        source = deposit_command(
            self.deposits,
            "add_deduction_source",
            deduction["id"],
            "rent_expectation",
            expectation["id"],
        )
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        rent_command(
            self.finance,
            "void_expectation",
            expectation["id"],
            VoidCommand(True, "Corrected rent expectation"),
        )
        validate_latest_schema(self.workspace.paths.database)
        detail = self.deposits.settlement(approved["id"])
        self.assertIn(f"historical_source:{source['id']}", detail["sourceWarnings"])

    def test_completed_settlement_refund_must_be_corrected_through_settlement_replacement(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        refund = deposit_command(
            self.deposits,
            "record_refund",
            approved["id"],
            DepositRefundCommand(
                str(uuid4()),
                self.lease["participants"][0]["tenantPartyId"],
                date.today().isoformat(),
                "1.00",
                "USD",
            ),
        )
        deposit_command(self.deposits, "complete_settlement", approved["id"], False)
        with self.assertRaises(FinanceConflictError):
            deposit_command(
                self.deposits, "void_refund", refund["id"], VoidCommand(True, "Incorrect payment")
            )

        deposit_command(
            self.deposits, "void_settlement", approved["id"], VoidCommand(True, "Correction")
        )
        successor = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        self.assertIsNone(successor["replacesSettlementId"])
        deposit_command(self.deposits, "approve_settlement", successor["id"], True)
        deposit_command(self.deposits, "complete_settlement", successor["id"], False)
        self.assertEqual(
            self.deposits.settlement(approved["id"])["refundVoidBlockedBySettlementId"],
            successor["id"],
        )
        with self.assertRaises(FinanceConflictError):
            deposit_command(
                self.deposits, "void_refund", refund["id"], VoidCommand(True, "Incorrect payment")
            )
        self.assertEqual(self.deposits.account(account["id"])["activeRefundedAmount"], "1.00")
        deposit_command(
            self.deposits, "void_settlement", successor["id"], VoidCommand(True, "Correction")
        )
        deposit_command(
            self.deposits, "void_refund", refund["id"], VoidCommand(True, "Incorrect payment")
        )
        self.assertEqual(self.deposits.account(account["id"])["activeRefundedAmount"], "0.00")

    def test_rent_expectation_source_snapshots_active_outstanding_balance(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "10.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        deduction = deposit_command(
            self.deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("unpaid_rent", "1.00", "Rent", "Review"),
        )
        source = deposit_command(
            self.deposits,
            "add_deduction_source",
            deduction["id"],
            "rent_expectation",
            expectation["id"],
        )
        self.assertNotEqual(source["outstandingAmount"], "0.00")
        reviewed = self.deposits.settlement(settlement["id"])["approvalFingerprint"]
        revision = self.deposits.revision(account["id"])
        rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                expectation["expectedAmountMinor"],
                "USD",
                (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
                "cash",
            ),
        )
        self.assertEqual(self.deposits.revision(account["id"]), revision)
        with self.assertRaises(FinanceConflictError) as stale:
            self.deposits.approve_settlement(
                settlement["id"],
                True,
                expected_revision=revision,
                idempotency_key=str(uuid4()),
                approval_fingerprint=reviewed,
            )
        self.assertEqual(stale.exception.code, "deposit_approval_changed")
        changed = self.deposits.settlement(settlement["id"])
        self.assertEqual(changed["status"], "draft")
        changed_source = changed["deductions"][0]["sources"][0]
        self.assertEqual(changed_source["reviewedAmount"], source["outstandingAmount"])
        self.assertEqual(changed_source["currentAmount"], "0.00")
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        self.assertEqual(approved["deductions"][0]["sources"][0]["outstandingAmount"], "0.00")

    def test_restore_validation_rejects_orphaned_deposit_foreign_key(self):
        raw = self.finance.unit_of_work.engine.raw_connection()
        try:
            raw.execute("PRAGMA foreign_keys = OFF")
            raw.execute(
                "INSERT INTO security_deposit_accounts (id, lease_id, lease_term_id, property_id, space_id, agreed_amount_minor, currency_code, created_at, updated_at) VALUES ('00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000004', '00000000-0000-0000-0000-000000000005', 0, 'USD', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(ProductSchemaError):
            validate_latest_schema(self.workspace.paths.database)

    def test_zero_dollar_closure_requires_distinct_approval_confirmation(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        with self.assertRaises(FinanceConflictError):
            deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        approved = deposit_command(
            self.deposits,
            "approve_settlement",
            settlement["id"],
            True,
            zero_dollar_closure_confirmed=True,
        )
        self.assertEqual(approved["status"], "approved")
        completed = deposit_command(self.deposits, "complete_settlement", approved["id"], True)
        self.assertEqual(completed["status"], "completed")

    def test_empty_settlement_requires_zero_dollar_confirmation_when_deposit_was_expected(self):
        term = self.lease["terms"][0]
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE lease_term_versions SET agreed_security_deposit_minor = 10000 WHERE id = :id"
                ),
                {"id": term["id"]},
            )
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        with self.assertRaises(FinanceConflictError):
            deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        approved = deposit_command(
            self.deposits,
            "approve_settlement",
            settlement["id"],
            True,
            zero_dollar_closure_confirmed=True,
        )
        self.assertEqual(approved["receiptTotal"], "0.00")

    def test_deposit_receipt_and_refund_checks_reject_voids_without_reasons(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        receipt = deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        recipient_id = self.lease["participants"][0]["tenantPartyId"]
        refund = deposit_command(
            self.deposits,
            "record_refund",
            approved["id"],
            DepositRefundCommand(
                str(uuid4()),
                recipient_id,
                date.today().isoformat(),
                "1.00",
                "USD",
            ),
        )
        with self.assertRaises(exc.IntegrityError):
            with self.finance.unit_of_work.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE security_deposit_receipts SET voided_at = :stamp, void_reason = NULL WHERE id = :id"
                    ),
                    {"id": receipt["id"], "stamp": datetime.now(UTC).isoformat()},
                )
        with self.assertRaises(exc.IntegrityError):
            with self.finance.unit_of_work.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE security_deposit_refunds SET voided_at = :stamp, void_reason = NULL WHERE id = :id"
                    ),
                    {"id": refund["id"], "stamp": datetime.now(UTC).isoformat()},
                )

    def test_deposit_database_rejects_invalid_persisted_dates_and_aggregate_amounts(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        receipt = deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        with self.assertRaises(exc.IntegrityError):
            with self.finance.unit_of_work.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE security_deposit_receipts SET received_on = '1899-12-31' WHERE id = :id"
                    ),
                    {"id": receipt["id"]},
                )
        with self.assertRaises(exc.IntegrityError):
            with self.finance.unit_of_work.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE security_deposit_settlements SET settlement_due_on = '2026-02-30' WHERE id = :id"
                    ),
                    {"id": settlement["id"]},
                )
        with self.assertRaises(exc.IntegrityError):
            with self.finance.unit_of_work.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE security_deposit_settlements SET receipt_total_minor = 10000000000, credit_total_minor = 0, deduction_total_minor = 0, refund_due_minor = 10000000000, approved_at = :stamp WHERE id = :id"
                    ),
                    {"id": settlement["id"], "stamp": datetime.now(UTC).isoformat()},
                )

    def test_restore_rejects_removed_receipt_capture_from_voided_approved_settlement(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        deposit_command(
            self.deposits,
            "void_settlement",
            approved["id"],
            VoidCommand(True, "Settlement correction"),
        )
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.execute(
                text("DELETE FROM security_deposit_settlement_receipts WHERE settlement_id = :id"),
                {"id": approved["id"]},
            )
        with self.assertRaises(ProductSchemaError):
            validate_latest_schema(self.workspace.paths.database)

    def test_restore_rejects_missing_rent_snapshot_from_voided_approved_settlement(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        deduction = deposit_command(
            self.deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("unpaid_rent", "1.00", "Rent", "Review"),
        )
        source = deposit_command(
            self.deposits,
            "add_deduction_source",
            deduction["id"],
            "rent_expectation",
            expectation["id"],
        )
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        deposit_command(
            self.deposits,
            "void_settlement",
            approved["id"],
            VoidCommand(True, "Settlement correction"),
        )
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE security_deposit_deduction_sources SET outstanding_amount_minor = NULL WHERE id = :id"
                ),
                {"id": source["id"]},
            )
        with self.assertRaises(ProductSchemaError):
            validate_latest_schema(self.workspace.paths.database)

    def test_restore_rejects_removed_source_from_voided_approved_deduction(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "1.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        deduction = deposit_command(
            self.deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("unpaid_rent", "1.00", "Rent", "Review"),
        )
        source = deposit_command(
            self.deposits,
            "add_deduction_source",
            deduction["id"],
            "rent_expectation",
            expectation["id"],
        )
        approved = deposit_command(self.deposits, "approve_settlement", settlement["id"], True)
        deposit_command(
            self.deposits,
            "void_settlement",
            approved["id"],
            VoidCommand(True, "Settlement correction"),
        )
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.execute(
                text("DELETE FROM security_deposit_deduction_sources WHERE id = :id"),
                {"id": source["id"]},
            )
        with self.assertRaises(ProductSchemaError):
            validate_latest_schema(self.workspace.paths.database)

    def test_restore_accepts_expense_reuse_within_settlement_correction_lineage(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "2.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        with self.finance.unit_of_work.engine.begin() as connection:
            category_id = connection.execute(
                text(
                    "SELECT id FROM expense_categories WHERE archived_at IS NULL ORDER BY display_order, id LIMIT 1"
                )
            ).scalar_one()
        database = self.workspace.paths.database
        expenses = ExpenseService(
            SQLiteExpenseUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLitePortfolioContextReader(),
                SQLiteProviderContextReader(),
                SQLitePartyOperations(database),
                self.file_reader,
            )
        )
        expense_id = expenses.record_expense(
            ExpenseCreateCommand(
                str(uuid4()),
                account["propertyId"],
                category_id,
                "local_operator",
                date.today().isoformat(),
                "1.00",
                "USD",
                "Repair expense",
                space_id=account["spaceId"],
                payee_name="Repair shop",
            ),
            expected_revision=0,
        )["id"]

        def settlement(replaces_settlement_id=None, *, duplicate_use_confirmed=False):
            item = deposit_command(
                self.deposits,
                "create_settlement",
                account["id"],
                SettlementCreateCommand(
                    date.today().isoformat(),
                    eligibility_override_confirmed=True,
                    eligibility_override_reason="Early documented closure",
                    replaces_settlement_id=replaces_settlement_id,
                ),
            )
            deduction = deposit_command(
                self.deposits,
                "add_deduction",
                item["id"],
                DeductionCommand("damage", "1.00", "Repair", "Documented cost"),
            )
            source = deposit_command(
                self.deposits,
                "add_deduction_source",
                deduction["id"],
                "expense",
                expense_id,
                duplicate_use_confirmed=duplicate_use_confirmed,
            )
            return deposit_command(self.deposits, "approve_settlement", item["id"], True), source

        first, _ = settlement()
        deposit_command(
            self.deposits,
            "void_settlement",
            first["id"],
            VoidCommand(True, "Settlement correction"),
        )
        settlement(first["id"])
        validate_latest_schema(self.workspace.paths.database)

    def test_security_deposit_http_responses_validate_the_persisted_detail_shape(self):
        term = self.lease["terms"][0]
        account = deposit_command(
            self.deposits,
            "create_account",
            self.lease["id"],
            DepositAccountCreateCommand(term["id"]),
        )
        settlement = deposit_command(
            self.deposits,
            "create_settlement",
            account["id"],
            SettlementCreateCommand(
                date.today().isoformat(),
                eligibility_override_confirmed=True,
                eligibility_override_reason="Early documented closure",
            ),
        )
        deduction = deposit_command(
            self.deposits,
            "add_deduction",
            settlement["id"],
            DeductionCommand("damage", "1.00", "Wall repair", "Inspection estimate"),
        )
        recorded = deposit_command(
            self.deposits,
            "record_receipt",
            account["id"],
            DepositReceiptCommand(
                str(uuid4()),
                date.today().isoformat(),
                "2.00",
                "USD",
                "local_operator",
                overage_confirmed=True,
                overage_reason="Documented receipt",
            ),
        )
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            account_response = client.get("/api/security-deposits")
            lease_account_response = client.get(f"/api/leases/{self.lease['id']}/security-deposit")
            detail_response = client.get(f"/api/security-deposit-settlements/{settlement['id']}")
            receipts_response = client.get(f"/api/security-deposits/{account['id']}/receipts")
            deduction_response = client.patch(
                f"/api/security-deposit-deductions/{deduction['id']}",
                json={
                    "category": "damage",
                    "amount": "1.00",
                    "description": "Wall repair",
                    "rationale": "Inspection estimate",
                    "expectedRevision": self.deposits.revision(account["id"]),
                    "idempotencyKey": str(uuid4()),
                },
            )
        self.assertEqual(account_response.status_code, 200, account_response.text)
        self.assertEqual(lease_account_response.status_code, 200, lease_account_response.text)
        self.assertEqual(detail_response.status_code, 200, detail_response.text)
        self.assertEqual(receipts_response.status_code, 200, receipts_response.text)
        self.assertEqual(deduction_response.status_code, 200, deduction_response.text)
        self.assertEqual(receipts_response.json()[0]["id"], recorded["id"])
        self.assertEqual(lease_account_response.json()["settlementId"], settlement["id"])
        self.assertEqual(detail_response.json()["deductions"][0]["sources"], [])
        self.assertEqual(detail_response.json()["deductions"][0]["evidence"], [])

    def test_synchronize_is_idempotent_and_receipt_settles_expectation(self):
        term = self.lease["terms"][0]
        command = SynchronizeExpectationsCommand(
            term["id"],
            (date.today() + timedelta(days=60)).isoformat(),
            date.today().replace(day=1).isoformat(),
        )
        rows = rent_command(self.finance, "synchronize", self.lease["id"], command)
        self.assertTrue(rows)
        self.assertEqual([], rent_command(self.finance, "synchronize", self.lease["id"], command))
        expectation = rows[0]
        receipt = rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                expectation["expectedAmountMinor"],
                "USD",
                (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
                "cash",
            ),
        )
        self.assertEqual(receipt["allocations"][0]["expectationId"], expectation["id"])
        view = self.finance.expectation(expectation["id"])
        self.assertEqual(view["settlementStatus"], "paid")
        self.assertEqual(view["allocationSummaries"][0]["receiptId"], receipt["id"])
        self.assertEqual(view["allocationSummaries"][0]["receiptLifecycleStatus"], "active")
        self.assertNotIn("voidedAt", view["allocationSummaries"][0])
        ExpectationResponse.model_validate(view)
        rent_command(self.finance, "void_receipt", receipt["id"], VoidCommand(True, "Correction"))
        voided = rent_command(
            self.finance, "void_expectation", expectation["id"], VoidCommand(True, "Duplicate")
        )
        self.assertEqual(voided["allocationCount"], 1)
        self.assertEqual(voided["allocationSummaries"][0]["receiptLifecycleStatus"], "voided")

    def test_exit_review_uses_the_same_gap_and_coverage_as_term_review(self):
        term = self.lease["terms"][0]
        lease_id = self.lease["id"]
        command = SynchronizeExpectationsCommand(
            term["id"], self.lease["contractEndsOn"], self.lease["contractStartsOn"]
        )
        rows = rent_command(self.finance, "synchronize", lease_id, command)
        self.assertGreater(len(rows), 1)
        rent_command(
            self.finance, "void_expectation", rows[0]["id"], VoidCommand(True, "Review gap")
        )
        baseline = self.finance.rent_coverage(lease_id, term["id"])
        summary = self.finance.lease_exit_review(lease_id, [term["id"]])
        coverage = summary["terms"][0]
        for field in ("hasPeriods", "coveredThrough", "firstUncoveredOn"):
            self.assertEqual(coverage[field], baseline[field])
        self.assertEqual(summary["chargesBeyondEnd"], baseline["chargesBeyondEnd"])
        self.assertEqual(summary["scheduledChecks"], 0)
        self.assertIsNone(summary["deposit"])
        proposed = date.fromisoformat(rows[0]["periodEndsOn"])
        proposed_review = self.finance.lease_exit_review(
            lease_id, [term["id"]], proposed_rent_through=proposed
        )
        self.assertEqual(proposed_review["terms"][0]["responsibilityThrough"], proposed)
        self.assertEqual(proposed_review["chargesBeyondEnd"], len(rows) - 1)
        self.assertEqual(set(proposed_review["affectedPeriodIds"]), {row["id"] for row in rows[1:]})
        self.assertEqual(self.finance.lease_exit_review(lease_id, [term["id"]]), summary)

    def _record_first_period_receipt(self, *, extra_credit=0):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        command = RecordReceiptCommand(
            self.lease["id"],
            str(uuid4()),
            date.today().isoformat(),
            expectation["expectedAmountMinor"] + extra_credit,
            "USD",
            (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
            "cash",
            allow_unapplied_credit=extra_credit > 0,
        )
        result = self.finance.record_receipt(
            command,
            expected_revision=self.finance.rent_ledger_revision(self.lease["id"])[
                "rentLedgerRevision"
            ],
        )
        return expectation, command, result

    def test_workspace_validation_allows_unapplied_credit_and_rejects_overspent_receipt(self):
        _, _, result = self._record_first_period_receipt(extra_credit=100)
        validate_latest_schema(self.workspace.paths.database)
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE rent_receipt_allocations SET amount_minor=amount_minor+101 WHERE receipt_id=?",
                (result["id"],),
            )
        with self.assertRaisesRegex(ProductSchemaError, "Rent allocations"):
            validate_latest_schema(self.workspace.paths.database)

    def test_workspace_validation_checks_rent_dates_and_null_fallback(self):
        _, command, receipt = self._record_first_period_receipt()
        received = command.received_on
        earlier = (date.fromisoformat(received) - timedelta(days=1)).isoformat()
        for received_on, applied_on, error in (
            ("9999-02-31", None, "invalid"),
            (received.replace("-", ""), None, "canonical"),
            (received, "9999-02-31", "invalid"),
            (received, "99991231", "canonical"),
            (received, earlier, "precedes"),
            (received, received, None),
            (received, None, None),
        ):
            with self.subTest(received=received_on, applied=applied_on):
                with self.finance.unit_of_work.engine.begin() as connection:
                    connection.exec_driver_sql(
                        "UPDATE rent_receipts SET received_on=? WHERE id=?",
                        (received_on, receipt["id"]),
                    )
                    connection.exec_driver_sql(
                        "UPDATE rent_receipt_allocations SET applied_on=? WHERE receipt_id=?",
                        (applied_on, receipt["id"]),
                    )
                if error:
                    with self.assertRaisesRegex(ProductSchemaError, error):
                        validate_latest_schema(self.workspace.paths.database)
                else:
                    validate_latest_schema(self.workspace.paths.database)

    def test_ops_recovery_reader_returns_finance_owned_rent_receipt(self):
        expectation, command, result = self._record_first_period_receipt()
        reader = SQLiteFinanceRecoveryReader(SQLiteLeaseRecoveryReader())
        with self.finance.unit_of_work.engine.connect() as connection:
            outcome = reader.outcome(connection, command.idempotency_key, family="finance")
            state = reader.state(connection, self.lease["id"])
            active_expectations = reader.active_expectation_ids(
                connection, self.lease["id"], [expectation["id"]]
            )
        self.assertEqual(outcome.action, "record_receipt")
        self.assertEqual(outcome.source_id, self.lease["id"])
        self.assertEqual(outcome.result.target_id, result["id"])
        self.assertEqual(outcome.result.revision, result["rentLedgerRevision"])
        self.assertEqual(state["revision"], result["rentLedgerRevision"])
        self.assertEqual(active_expectations, {expectation["id"]})

    def test_receipt_payment_method_is_immutable_and_idempotency_sensitive(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        key = str(uuid4())
        command = RecordReceiptCommand(
            self.lease["id"],
            key,
            date.today().isoformat(),
            expectation["expectedAmountMinor"],
            "USD",
            (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
            "check",
            "Personal check",
            "Check •••• 9182",
        )
        receipt = rent_command(self.finance, "record_receipt", command)
        self.assertEqual(receipt["paymentMethodKind"], "check")
        self.assertEqual(receipt["maskedReference"], "Check •••• 9182")
        self.assertEqual(rent_command(self.finance, "record_receipt", command)["id"], receipt["id"])
        with self.assertRaises(FinanceConflictError):
            rent_command(
                self.finance,
                "record_receipt",
                RecordReceiptCommand(
                    self.lease["id"],
                    key,
                    date.today().isoformat(),
                    expectation["expectedAmountMinor"],
                    "USD",
                    (
                        ReceiptAllocationCommand(
                            expectation["id"], expectation["expectedAmountMinor"]
                        ),
                    ),
                    "cash",
                ),
            )

    def test_payment_method_suggestion_has_a_fixed_read_query_budget(self):
        statements = []

        def count(_connection, _cursor, sql, _parameters, _context, _many):
            statements.append(sql)

        engine = self.finance.unit_of_work.engine
        event.listen(engine, "before_cursor_execute", count)
        try:
            self.assertIsNone(self.finance.payment_method_suggestion(self.lease["id"]))
        finally:
            event.remove(engine, "before_cursor_execute", count)
        selects = [sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]
        self.assertLessEqual(len(selects), 4)
        self.assertTrue(any("LIMIT" in sql and "rent_receipts" in sql for sql in selects))
        self.assertFalse(
            any(
                sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
                for sql in statements
            )
        )

    def test_payment_method_validation_and_suggestion_route(self):
        with self.assertRaises(FinanceError):
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                100,
                "USD",
                (ReceiptAllocationCommand(str(uuid4()), 100),),
                "other",
            )
        with self.assertRaises(FinanceError):
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                100,
                "USD",
                (ReceiptAllocationCommand(str(uuid4()), 100),),
                "bank_transfer",
                masked_reference="123456789",
            )
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            empty = client.get(
                f"/api/leases/{self.lease['id']}/rent-receipts/payment-method-suggestion"
            )
        self.assertEqual(empty.status_code, 204, empty.text)
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                expectation["expectedAmountMinor"],
                "USD",
                (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
                "other",
                other_payment_method_note="Money order",
            ),
        )
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            suggested = client.get(
                f"/api/leases/{self.lease['id']}/rent-receipts/payment-method-suggestion"
            )
        self.assertEqual(suggested.status_code, 200, suggested.text)
        self.assertEqual(suggested.json()["paymentMethodKind"], "other")
        self.assertEqual(suggested.json()["otherPaymentMethodNote"], "Money order")

    def test_receipt_http_contract_requires_and_returns_payment_method_snapshot(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        payload = {
            "leaseId": self.lease["id"],
            "idempotencyKey": str(uuid4()),
            "expectedRevision": self.finance.rent_ledger_revision(self.lease["id"])[
                "rentLedgerRevision"
            ],
            "receivedOn": date.today().isoformat(),
            "amountMinor": expectation["expectedAmountMinor"],
            "currencyCode": "USD",
            "allocations": [
                {
                    "expectationId": expectation["id"],
                    "amountMinor": expectation["expectedAmountMinor"],
                }
            ],
            "paymentMethodKind": "online_payment",
            "paymentMethodLabel": "Tenant portal",
            "maskedReference": "•••• 4421",
            "otherPaymentMethodNote": None,
        }
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            invalid = client.post(
                "/api/rent-receipts", json={**payload, "paymentMethodKind": "other"}
            )
            created = client.post("/api/rent-receipts", json=payload)
            listed = client.get("/api/rent-receipts")
            detail = client.get(f"/api/rent-receipts/{created.json()['id']}").json()
            self.assertEqual(
                detail["outstandingAfterReversal"],
                {expectation["id"]: expectation["expectedAmountMinor"]},
            )
            self.assertEqual(detail["impactRevision"], payload["expectedRevision"] + 1)
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["paymentMethodKind"], "online_payment")
        self.assertEqual(created.json()["maskedReference"], "•••• 4421")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["items"][0]["paymentMethodLabel"], "Tenant portal")

    def test_duplicate_receipt_requires_explicit_transactional_review(self):
        term = self.lease["terms"][0]
        rows = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=90)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        first, second = rows[:2]
        rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                100,
                "USD",
                (ReceiptAllocationCommand(first["id"], 100),),
                "cash",
            ),
        )
        with self.assertRaises(FinanceConflictError):
            rent_command(
                self.finance,
                "record_receipt",
                RecordReceiptCommand(
                    self.lease["id"],
                    str(uuid4()),
                    date.today().isoformat(),
                    100,
                    "USD",
                    (ReceiptAllocationCommand(second["id"], 100),),
                    "online_payment",
                ),
            )
        confirmed = rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                100,
                "USD",
                (ReceiptAllocationCommand(second["id"], 100),),
                "online_payment",
                duplicate_confirmed=True,
                duplicate_reason="Separate same-day payment.",
            ),
        )
        event = SQLiteAuditRepository(self.workspace.paths.database).history(
            "rent_receipt",
            confirmed["id"],
            action="recorded",
        )[0]
        self.assertTrue(event.after_snapshot["duplicateConfirmed"])
        self.assertEqual(event.after_snapshot["duplicateReason"], "Separate same-day payment.")

    def test_safe_masked_reference_rejects_corrupted_workspace_data(self):
        with self.assertRaises(FinanceError):
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                100,
                "USD",
                (ReceiptAllocationCommand(str(uuid4()), 100),),
                "online_payment",
                masked_reference="access_token=sk-live-secret",
            )
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        receipt = rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                expectation["expectedAmountMinor"],
                "USD",
                (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
                "check",
                masked_reference="Check •••• 9182",
            ),
        )
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE rent_receipts SET masked_reference = '4111111111111111' WHERE id = :id"
                ),
                {"id": receipt["id"]},
            )
        with self.assertRaises(ProductSchemaError):
            validate_latest_schema(self.workspace.paths.database)

    def test_suggestion_skips_voided_receipts_and_activity_hides_method_details(self):
        stamp = datetime.now(UTC).isoformat()
        first = RentReceipt(
            str(uuid4()),
            self.lease["id"],
            str(uuid4()),
            "2026-01-01",
            100,
            "USD",
            "cash",
            "Cash drawer",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            stamp,
        )
        latest = RentReceipt(
            str(uuid4()),
            self.lease["id"],
            str(uuid4()),
            "2026-01-02",
            100,
            "USD",
            "check",
            "Personal check",
            "Check •••• 9182",
            None,
            None,
            None,
            None,
            None,
            None,
            stamp,
        )
        self.finance.unit_of_work.write(
            lambda tx: (tx.insert_receipt(first), tx.insert_receipt(latest))
        )
        self.assertEqual(
            self.finance.payment_method_suggestion(self.lease["id"])["paymentMethodKind"], "check"
        )
        rent_command(
            self.finance, "void_receipt", latest.id, VoidCommand(True, "Corrected receipt")
        )
        self.assertEqual(
            self.finance.payment_method_suggestion(self.lease["id"])["paymentMethodKind"], "cash"
        )
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        created = rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                expectation["expectedAmountMinor"],
                "USD",
                (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
                "other",
                payment_method_label="Internal transfer",
                masked_reference="•••• 1234",
                other_payment_method_note="Recorded from portal receipt",
            ),
        )
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            activity = client.get("/api/audit/events").json()["events"]
            contextual = client.get(f"/api/audit/events/rent_receipt/{created['id']}").json()[
                "events"
            ]
        event = next(item for item in activity if item["entityId"] == created["id"])
        self.assertNotIn("paymentMethodLabel", event["after"])
        self.assertNotIn("maskedReference", event["after"])
        self.assertNotIn("otherPaymentMethodNote", event["after"])
        self.assertEqual(contextual[-1]["after"]["maskedReference"], "•••• 1234")

    @fast_backup_encryption()
    def test_receipt_method_snapshot_survives_encrypted_backup_and_restore(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        receipt = rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                date.today().isoformat(),
                expectation["expectedAmountMinor"],
                "USD",
                (ReceiptAllocationCommand(expectation["id"], expectation["expectedAmountMinor"]),),
                "check",
                "Personal check",
                "Check •••• 9182",
            ),
        )
        backups = BackupService(
            self.workspace,
            AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database)),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        root = self.workspace.paths.root.parent
        archive = backups.create_backup(
            "a sufficiently long backup passphrase",
            output_path=root / "fin006.epm-backup",
        )
        restored_path = root / "restored-fin006"
        backups.restore(
            archive.archive_path, "a sufficiently long backup passphrase", restored_path
        )
        database = restored_path / "database" / "property-management.sqlite"
        restored = FinanceService(
            SQLiteFinanceUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(database),
            )
        )
        restored_receipt = restored.receipt(receipt["id"])
        self.assertEqual(restored_receipt["paymentMethodKind"], "check")
        self.assertEqual(restored_receipt["maskedReference"], "Check •••• 9182")

    def test_replacement_chain_filter_returns_complete_lineage(self):
        term = self.lease["terms"][0]
        expectation = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]

        def record(replaces=None, *, received_on=None):
            return rent_command(
                self.finance,
                "record_receipt",
                RecordReceiptCommand(
                    self.lease["id"],
                    str(uuid4()),
                    received_on or date.today().isoformat(),
                    expectation["expectedAmountMinor"],
                    "USD",
                    (
                        ReceiptAllocationCommand(
                            expectation["id"], expectation["expectedAmountMinor"]
                        ),
                    ),
                    "cash",
                    replaces_receipt_id=replaces,
                ),
            )

        first = record(received_on=(date.today() - timedelta(days=1)).isoformat())
        rent_command(self.finance, "void_receipt", first["id"], VoidCommand(True, "Correction"))
        second = record(first["id"])
        rent_command(self.finance, "void_receipt", second["id"], VoidCommand(True, "Correction"))
        third = record(second["id"])
        lineage = self.finance.list_receipts(replaces_receipt_id=first["id"], include_voided=True)
        self.assertEqual(
            {item["id"] for item in lineage["items"]}, {first["id"], second["id"], third["id"]}
        )
        first_page = self.finance.list_receipts(
            newest_first=True, include_voided=True, replaces_receipt_id=first["id"], page_size=2
        )
        self.assertEqual(
            [item["id"] for item in first_page["items"]], sorted([second["id"], third["id"]])
        )
        next_page = self.finance.list_receipts(
            newest_first=True,
            include_voided=True,
            replaces_receipt_id=first["id"],
            page_size=2,
            cursor=first_page["nextCursor"],
        )
        self.assertEqual([item["id"] for item in next_page["items"]], [first["id"]])

        voided_only = self.finance.list_receipts(
            replaces_receipt_id=third["id"], voided_only=True, newest_first=True, page_size=1
        )
        self.assertEqual([item["id"] for item in voided_only["items"]], [second["id"]])
        older_voided = self.finance.list_receipts(
            replaces_receipt_id=third["id"],
            voided_only=True,
            newest_first=True,
            page_size=1,
            cursor=voided_only["nextCursor"],
        )
        self.assertEqual([item["id"] for item in older_voided["items"]], [first["id"]])
        self.assertIsNone(older_voided["nextCursor"])

    def test_schedule_uses_horizon_only_for_complete_periods_and_correct_stub_denominator(self):
        snapshot = LeaseTermFinanceSnapshot(
            "term",
            "lease",
            "executed",
            "property",
            "space",
            "America/Los_Angeles",
            "2026-01-15",
            None,
            3_100,
            "USD",
            "monthly",
            1,
            None,
            None,
        )
        command = SynchronizeExpectationsCommand(str(uuid4()), "2026-02-15", "2026-02-01")
        rows = _schedule(snapshot, command, datetime(2026, 1, 1, tzinfo=UTC))
        self.assertEqual(
            [
                (
                    row.period_starts_on,
                    row.period_ends_on,
                    row.expected_amount_minor,
                    row.proration_denominator_days,
                )
                for row in rows
            ],
            [("2026-01-15", "2026-01-31", 1_700, 31)],
        )

    def test_schedule_intersects_actual_move_out_with_term_boundary(self):
        snapshot = LeaseTermFinanceSnapshot(
            "term",
            "lease",
            "terminated",
            "property",
            "space",
            "America/Los_Angeles",
            "2026-01-01",
            "2026-04-01",
            3_100,
            "USD",
            "monthly",
            1,
            "2026-02-10",
            None,
        )
        rows = _schedule(
            snapshot,
            SynchronizeExpectationsCommand(str(uuid4()), "2026-04-01", "2026-01-01"),
            datetime(2026, 1, 1, tzinfo=UTC),
        )
        self.assertEqual(rows[-1].period_ends_on, "2026-02-09")
        normally_ended = _schedule(
            replace(snapshot, lease_status="ended"),
            SynchronizeExpectationsCommand(str(uuid4()), "2026-04-01", "2026-01-01"),
            datetime(2026, 1, 1, tzinfo=UTC),
        )
        self.assertEqual(normally_ended[-1].period_ends_on, "2026-03-31")

    def test_shortened_first_stub_is_emitted_and_one_day_stub_is_rejected(self):
        snapshot = LeaseTermFinanceSnapshot(
            "term",
            "lease",
            "executed",
            "property",
            "space",
            "America/Los_Angeles",
            "2026-01-15",
            None,
            31_000,
            "USD",
            "monthly",
            1,
            None,
            None,
        )
        command = SynchronizeExpectationsCommand(
            str(uuid4()), "2026-02-15", "2026-02-01", "2026-01-20", "Approved early boundary", True
        )
        rows = _schedule(snapshot, command, datetime(2026, 1, 1, tzinfo=UTC))
        self.assertEqual(
            [(row.period_starts_on, row.period_ends_on, row.expected_amount_minor) for row in rows],
            [("2026-01-15", "2026-01-20", 6_000)],
        )
        one_day = SynchronizeExpectationsCommand(
            str(uuid4()), "2026-02-15", "2026-02-01", "2026-01-15", "Approved early boundary", True
        )
        with self.assertRaises(FinanceError):
            _schedule(snapshot, one_day, datetime(2026, 1, 1, tzinfo=UTC))

    def test_boundary_extension_piece_uses_full_rent_and_has_stable_interval_identity(self):
        snapshot = LeaseTermFinanceSnapshot(
            "term",
            "lease",
            "executed",
            "property",
            "space",
            "America/Los_Angeles",
            "2026-06-01",
            None,
            100_000,
            "USD",
            "monthly",
            1,
            None,
            None,
        )
        original = _schedule(
            snapshot,
            SynchronizeExpectationsCommand(
                str(uuid4()), "2026-07-31", "2026-06-01", "2026-06-11", "Initial boundary", True
            ),
            datetime(2026, 6, 1, tzinfo=UTC),
        )[0]
        extended = _schedule(
            snapshot,
            SynchronizeExpectationsCommand(
                str(uuid4()), "2026-07-31", "2026-06-01", "2026-06-16", "Extended boundary", True
            ),
            datetime(2026, 6, 1, tzinfo=UTC),
        )[0]
        supplement = _boundary_extension_piece(original, extended)
        self.assertEqual(
            (original.period_starts_on, original.period_ends_on, original.expected_amount_minor),
            ("2026-06-01", "2026-06-11", 36_667),
        )
        self.assertEqual(
            (
                supplement.period_starts_on,
                supplement.period_ends_on,
                supplement.expected_amount_minor,
            ),
            ("2026-06-12", "2026-06-16", 16_666),
        )
        repeated = _boundary_extension_piece(original, extended)
        self.assertEqual(
            (repeated.period_starts_on, repeated.period_ends_on, repeated.due_on),
            (supplement.period_starts_on, supplement.period_ends_on, supplement.due_on),
        )

    def test_synchronizing_an_extended_boundary_creates_one_correct_supplement(self):
        term = self.lease["terms"][0]
        start = date.fromisoformat(term["effectiveOn"])
        anchor = start.replace(day=1)
        regular_due = date(start.year, start.month, 1)
        if regular_due < start:
            regular_due = date(
                start.year + (start.month == 12), 1 if start.month == 12 else start.month + 1, 1
            )
        initial_boundary = regular_due + timedelta(days=10)
        extended_boundary = regular_due + timedelta(days=15)
        initial = SynchronizeExpectationsCommand(
            term["id"],
            (start + timedelta(days=60)).isoformat(),
            anchor.isoformat(),
            initial_boundary.isoformat(),
            "Initial responsibility boundary",
            True,
        )
        rent_command(self.finance, "synchronize", self.lease["id"], initial)
        extended = SynchronizeExpectationsCommand(
            term["id"],
            (start + timedelta(days=60)).isoformat(),
            None,
            extended_boundary.isoformat(),
            "Extended responsibility boundary",
            True,
        )
        supplement = rent_command(self.finance, "synchronize", self.lease["id"], extended)
        self.assertEqual(len(supplement), 1)
        next_regular_due = date(
            regular_due.year + (regular_due.month == 12),
            1 if regular_due.month == 12 else regular_due.month + 1,
            1,
        )
        denominator = (next_regular_due - regular_due).days

        def cumulative(days):
            return int(
                (Decimal(100_000) * Decimal(days) / Decimal(denominator)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )

        self.assertEqual(supplement[0]["expectedAmountMinor"], cumulative(16) - cumulative(11))
        self.assertEqual(rent_command(self.finance, "synchronize", self.lease["id"], extended), [])
        second_extension = SynchronizeExpectationsCommand(
            term["id"],
            (start + timedelta(days=60)).isoformat(),
            None,
            (regular_due + timedelta(days=20)).isoformat(),
            "Second responsibility extension",
            True,
        )
        second_supplement = rent_command(
            self.finance, "synchronize", self.lease["id"], second_extension
        )
        self.assertEqual(len(second_supplement), 1)
        self.assertEqual(
            second_supplement[0]["expectedAmountMinor"], cumulative(21) - cumulative(16)
        )
        self.assertEqual(
            rent_command(self.finance, "synchronize", self.lease["id"], second_extension), []
        )
        full_interval = SynchronizeExpectationsCommand(
            term["id"],
            (start + timedelta(days=60)).isoformat(),
            None,
            (next_regular_due - timedelta(days=1)).isoformat(),
            "Responsibility through the complete period",
            True,
        )
        final_supplement = rent_command(
            self.finance, "synchronize", self.lease["id"], full_interval
        )
        self.assertEqual(len(final_supplement), 1)
        first_interval = self.finance.list_expectations(lease_id=self.lease["id"], page_size=100)[
            "items"
        ]
        covered = [
            item
            for item in first_interval
            if item["periodStartsOn"] >= regular_due.isoformat()
            and item["periodEndsOn"] <= (next_regular_due - timedelta(days=1)).isoformat()
        ]
        self.assertEqual(sum(item["expectedAmountMinor"] for item in covered), 100_000)
        self.assertEqual(
            rent_command(self.finance, "synchronize", self.lease["id"], full_interval), []
        )

    def test_horizon_does_not_prorate_first_stub_without_a_boundary(self):
        snapshot = LeaseTermFinanceSnapshot(
            "term",
            "lease",
            "executed",
            "property",
            "space",
            "America/Los_Angeles",
            "2026-01-15",
            None,
            31_000,
            "USD",
            "monthly",
            1,
            None,
            None,
        )
        horizon_only = SynchronizeExpectationsCommand(str(uuid4()), "2026-01-20", "2026-02-01")
        self.assertEqual(_schedule(snapshot, horizon_only, datetime(2026, 1, 1, tzinfo=UTC)), [])

    def test_derived_expectation_filter_scans_beyond_early_nonmatches(self):
        term = self.lease["terms"][0]
        start = date.today()
        created = datetime.now(UTC).isoformat()
        rows = []
        for offset in range(3):
            period_start = start + timedelta(days=offset * 3)
            record = RentExpectation(
                str(uuid4()),
                self.lease["id"],
                term["id"],
                period_start.isoformat(),
                (period_start + timedelta(days=2)).isoformat(),
                period_start.isoformat(),
                100,
                "USD",
                "monthly",
                start.replace(day=1).isoformat(),
                False,
                None,
                None,
                None,
                None,
                None,
                None,
                created,
            )
            rows.append(record)
        self.finance.unit_of_work.write(lambda tx: [tx.insert_expectation(row) for row in rows])
        rent_command(
            self.finance,
            "record_receipt",
            RecordReceiptCommand(
                self.lease["id"],
                str(uuid4()),
                start.isoformat(),
                100,
                "USD",
                (ReceiptAllocationCommand(rows[2].id, 100),),
                "cash",
            ),
        )
        page = self.finance.list_expectations(lease_id=self.lease["id"], status="paid", page_size=1)
        self.assertEqual([item["id"] for item in page["items"]], [rows[2].id])

    def test_conflicting_anchor_is_rejected_after_first_schedule(self):
        term = self.lease["terms"][0]
        rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        with self.assertRaises(FinanceConflictError):
            rent_command(
                self.finance,
                "synchronize",
                self.lease["id"],
                SynchronizeExpectationsCommand(
                    term["id"],
                    (date.today() + timedelta(days=60)).isoformat(),
                    (date.today() + timedelta(days=7)).isoformat(),
                ),
            )

    def test_historical_expectation_remains_presentable_after_lease_void(self):
        term = self.lease["terms"][0]
        item = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                term["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )[0]
        with self.finance.unit_of_work.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE leases SET status='void', actual_move_out_on=NULL, end_reason=NULL WHERE id=:id"
                ),
                {"id": self.lease["id"]},
            )
        self.assertEqual(self.finance.expectation(item["id"])["id"], item["id"])


@fast_backup_encryption()
def test_partial_quotes_and_zero_charge_extension_preserve_coverage():
    fixture = FinanceWorkflowTests()
    fixture.term_clauses = {"proration_method": "none"}
    fixture.setUp()
    try:
        term = fixture.lease["terms"][0]
        starts = date.fromisoformat(term["effectiveOn"])
        through = (starts + timedelta(days=40)).isoformat()
        lease_id = fixture.lease["id"]
        first = SynchronizeExpectationsCommand(
            term["id"],
            through,
            starts.isoformat(),
            (starts + timedelta(days=14)).isoformat(),
            "First fifteen days",
            True,
        )
        charge = rent_command(fixture.finance, "synchronize", lease_id, first)[0]
        assert charge["expectedAmountMinor"] == 100_000
        assert charge["isPartialPeriod"] and not charge["isProrated"]
        extend = SynchronizeExpectationsCommand(
            term["id"],
            through,
            None,
            (starts + timedelta(days=15)).isoformat(),
            "One more covered day",
            True,
        )
        preview = fixture.finance.preview_schedule(lease_id, extend)
        assert preview["items"] == []
        assert len(preview["coverageExtensions"]) == 1
        extend = replace(extend, schedule_review_fingerprint=preview["scheduleReviewFingerprint"])
        revision = preview["rentLedgerRevision"]
        key = str(uuid4())
        stale = replace(
            extend, responsibility_ends_on_override=(starts + timedelta(days=16)).isoformat()
        )
        with fixture.assertRaisesRegex(FinanceConflictError, "Rent schedule changed"):
            fixture.finance.synchronize(
                lease_id, stale, expected_revision=revision, idempotency_key=key
            )
        saved = fixture.finance.synchronize(
            lease_id, extend, expected_revision=revision, idempotency_key=key
        )
        assert saved["items"] == []
        assert (
            fixture.finance.synchronize(
                lease_id, extend, expected_revision=revision, idempotency_key=key
            )
            == saved
        )
        assert (
            saved["coverageExtensions"][0]["periodStartsOn"]
            == extend.responsibility_ends_on_override
        )
        assert (
            fixture.finance.rent_coverage(lease_id, term["id"])["coveredThrough"].isoformat()
            == extend.responsibility_ends_on_override
        )
        shorten = replace(
            first,
            responsibility_ends_on_override=(starts - timedelta(days=1)).isoformat(),
        )
        with fixture.assertRaisesRegex(
            FinanceConflictError, "Recorded rent extends beyond"
        ) as rejected:
            fixture.finance.preview_schedule(lease_id, shorten)
        blocker = rejected.exception.details["scheduleBlocker"]
        assert blocker["proposedResponsibilityEndsOn"] == shorten.responsibility_ends_on_override
        assert blocker["affectedRecordCount"] == 2
        assert [(row["kind"], row["expectationId"]) for row in blocker["affectedRecords"]] == [
            ("charge", charge["id"]),
            ("coverage_extension", charge["id"]),
        ]
        with fixture.assertRaisesRegex(FinanceConflictError, "Recorded rent extends beyond"):
            rent_command(fixture.finance, "synchronize", lease_id, shorten)
        assert (
            fixture.finance.rent_coverage(lease_id, term["id"])["coveredThrough"].isoformat()
            == extend.responsibility_ends_on_override
        )
        note = "Insurance certificate reviewed."
        with TestClient(create_app(fixture.config)) as client:
            note_url = f"/api/leases/{lease_id}/operating-notes"
            request = {
                "category": "insurance",
                "effectiveOn": starts.isoformat(),
                "note": note,
                "expectedLeaseRevision": fixture.lease["leaseRevision"],
                "idempotencyKey": str(uuid4()),
            }
            recorded = client.post(note_url, json=request)
            assert recorded.is_success, recorded.text
            assert client.post(note_url, json=request).json() == recorded.json()
            note_id = client.get(note_url).json()["items"][0]["id"]
        validate_latest_schema(fixture.workspace.paths.database)
        backups = BackupService(
            fixture.workspace,
            AuditRecorder(SQLiteAuditRepository(fixture.workspace.paths.database)),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        root = fixture.workspace.paths.root.parent
        passphrase = "a sufficiently long backup passphrase"
        archive = backups.create_backup(passphrase, output_path=root / "lease-coverage.epm-backup")
        destination = root / "restored-coverage"
        backups.restore(archive.archive_path, passphrase, destination)
        restored = destination / "database" / "property-management.sqlite"
        validate_latest_schema(restored)
        with sqlite3.connect(restored) as connection:
            assert connection.execute(
                "SELECT period_ends_on FROM rent_coverage_extensions WHERE id = ?",
                (saved["coverageExtensions"][0]["id"],),
            ).fetchone() == (extend.responsibility_ends_on_override,)
            assert connection.execute(
                "SELECT proration_method FROM lease_term_versions WHERE id = ?", (term["id"],)
            ).fetchone() == ("none",)
            assert connection.execute(
                "SELECT note FROM lease_operating_notes WHERE id = ?", (note_id,)
            ).fetchone() == (note,)

    finally:
        fixture.doCleanups()


def test_ensure_respects_and_replays_explicit_stop_date():
    fixture = FinanceWorkflowTests()
    fixture.term_clauses = {"proration_method": "none"}
    fixture.term_duration_days = 74
    fixture.setUp()
    try:
        lease_id = fixture.lease["id"]
        term = fixture.lease["terms"][0]
        last_day = date.fromisoformat(term["endsOn"]) - timedelta(days=1)
        rent_command(
            fixture.finance,
            "synchronize",
            lease_id,
            SynchronizeExpectationsCommand(
                term["id"],
                last_day.isoformat(),
                term["effectiveOn"],
                (last_day - timedelta(days=2)).isoformat(),
                "Initial partial end",
                True,
            ),
        )
        key = str(uuid4())
        update = fixture.finance.ensure_rent_schedule(lease_id, idempotency_key=key)
        assert update["status"] == "up_to_date"
        assert update["createdCount"] == 0
        assert not update.get("coverageExtensions")
        assert (
            max(
                row["periodEndsOn"]
                for row in fixture.finance.list_expectations(lease_id=lease_id)["items"]
            )
            == (last_day - timedelta(days=2)).isoformat()
        )
        assert fixture.finance.ensure_rent_schedule(lease_id, idempotency_key=key) == update
        no_op_key = str(uuid4())
        no_op = fixture.finance.ensure_rent_schedule(lease_id, idempotency_key=no_op_key)
        assert no_op["status"] == "up_to_date"
        assert no_op["rentLedgerRevision"] == update["rentLedgerRevision"]
        assert fixture.finance.ensure_rent_schedule(lease_id, idempotency_key=no_op_key) == no_op
    finally:
        fixture.doCleanups()


def test_monthly_proration_methods_use_the_documented_partial_amounts():
    snapshot = LeaseTermFinanceSnapshot(
        "term",
        "lease",
        "executed",
        "property",
        "space",
        "America/Los_Angeles",
        "2026-01-01",
        None,
        300_000,
        "USD",
        "monthly",
        1,
        None,
        None,
    )
    command = SynchronizeExpectationsCommand(
        str(uuid4()), "2026-01-31", "2026-01-01", "2026-01-15", "Partial", True
    )
    for method, amount in (
        ("actual_days", 145_161),
        ("thirty_day_month", 150_000),
        ("none", 300_000),
    ):
        item = _schedule(
            replace(snapshot, proration_method=method), command, datetime(2026, 1, 1, tzinfo=UTC)
        )[0]
        assert item.expected_amount_minor == amount
        assert item.is_partial_period
    thirty = _schedule(
        replace(snapshot, proration_method="thirty_day_month"),
        replace(command, responsibility_ends_on_override="2026-01-30"),
        datetime(2026, 1, 1, tzinfo=UTC),
    )[0]
    assert (thirty.proration_numerator_days, thirty.proration_denominator_days) == (30, 30)
    assert thirty.expected_amount_minor == 300_000


def test_lease_scoped_deposit_receipt_auto_creates_account_idempotently_and_rolls_back_on_error():
    fixture = FinanceWorkflowTests("test_duplicate_receipt_requires_explicit_transactional_review")
    fixture.setUp()
    try:
        lease_id = fixture.lease["id"]
        agreed_minor = fixture.lease["terms"][0]["agreedSecurityDepositMinor"]
        amount = f"{(agreed_minor or 100_000) / 100:.2f}"
        overage = (
            {"overageConfirmed": True, "overageReason": "Initial deposit recorded."}
            if agreed_minor == 0
            else {}
        )
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with TestClient(create_app(fixture.config)) as client:
            # 1. Invalid receipt (future date) rolls back account creation completely.
            bad = client.post(
                f"/api/leases/{lease_id}/security-deposit/receipts",
                json={
                    "receivedOn": tomorrow,
                    "amount": amount,
                    "currencyCode": "USD",
                    "receivedByKind": "local_operator",
                    **overage,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bad.status_code == 422, bad.text
            assert client.get(f"/api/leases/{lease_id}/security-deposit").status_code == 404

            # 2. Valid lease-scoped deposit receipt atomically creates the account + receipt.
            key = str(uuid4())
            payload = {
                "receivedOn": today,
                "amount": amount,
                "currencyCode": "USD",
                "receivedByKind": "local_operator",
                **overage,
                "expectedRevision": 0,
                "idempotencyKey": key,
            }
            created = client.post(f"/api/leases/{lease_id}/security-deposit/receipts", json=payload)
            assert created.status_code == 201, created.text
            receipt = created.json()
            assert receipt["accountId"]
            assert receipt["amount"] == amount

            account = client.get(f"/api/leases/{lease_id}/security-deposit")
            assert account.status_code == 200, account.text
            assert account.json()["id"] == receipt["accountId"]
            assert account.json()["activeReceivedAmount"] == amount

            # 3. Replaying with the same idempotencyKey returns the exact original receipt.
            replayed = client.post(
                f"/api/leases/{lease_id}/security-deposit/receipts", json=payload
            )
            assert replayed.status_code == 201, replayed.text
            assert replayed.json()["id"] == receipt["id"]
            assert replayed.json()["accountId"] == receipt["accountId"]

        # 4. Command and audit history validation (used by backup/restore) passes.
        from app.modules.finance.infrastructure.command_validation import validate_finance_commands

        with fixture.finance.unit_of_work.engine.connect() as connection:
            validate_finance_commands(connection)
    finally:
        fixture.doCleanups()


@fast_backup_encryption()
def test_fin011_rent_workflow_real_world_gaps_end_to_end():
    from app.modules.finance.infrastructure.command_validation import validate_finance_commands

    fixture = FinanceWorkflowTests("test_account_reload_includes_the_current_settlement_state")
    fixture.setUp()
    try:
        app = create_app(fixture.config)
        with TestClient(app) as client:
            lease_id = fixture.lease["id"]
            term_id = fixture.lease["terms"][0]["id"]
            today = date.today()
            first_of_month = date(today.year, today.month, 1)

            # Synchronize two rent periods ($2,000 each)
            term_start = date.fromisoformat(fixture.lease["terms"][0]["effectiveOn"])
            m1 = (
                date(term_start.year + 1, 1, 1)
                if term_start.month == 12
                else date(term_start.year, term_start.month + 1, 1)
            )
            m2 = date(m1.year + 1, 1, 1) if m1.month == 12 else date(m1.year, m1.month + 1, 1)
            rev = client.get(f"/api/leases/{lease_id}/rent-ledger").json()["rentLedgerRevision"]
            sync = client.post(
                f"/api/leases/{lease_id}/rent-expectations/synchronize",
                json={
                    "leaseTermId": term_id,
                    "throughOn": (m2 - timedelta(days=1)).isoformat(),
                    "scheduleAnchorOn": term_start.isoformat(),
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert sync.status_code == 201, sync.text
            rev = sync.json()["rentLedgerRevision"]
            items = sync.json()["items"]
            assert len(items) >= 2
            exp1, exp2 = items[0], items[1]
            expected1 = exp1["expectedAmountMinor"]

            # --- Slice 1: Credits & one-off charges ---
            future = client.post(
                f"/api/rent-expectations/{exp1['id']}/adjustments",
                json={
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": rev,
                    "adjustmentKind": "credit",
                    "category": "concession",
                    "amountMinor": 15000,
                    "effectiveOn": (today + timedelta(days=1)).isoformat(),
                    "reason": "Future credit",
                },
            )
            assert future.status_code == 422
            assert (
                client.get(f"/api/rent-expectations/{exp1['id']}").json()["outstandingAmountMinor"]
                == expected1
            )
            credit_key = str(uuid4())
            credit_payload = {
                "adjustmentKind": "credit",
                "category": "repair_credit",
                "amountMinor": 15_000,
                "effectiveOn": today.isoformat(),
                "reason": "AC outage 3 days",
                "notes": "Approved by owner",
                "expectedRevision": rev,
                "idempotencyKey": credit_key,
            }
            created_credit = client.post(
                f"/api/rent-expectations/{exp1['id']}/adjustments", json=credit_payload
            )
            assert created_credit.status_code == 201, created_credit.text
            body = created_credit.json()
            assert body["creditsMinor"] == 15_000
            assert body["netExpectedAmountMinor"] == expected1 - 15_000
            assert body["outstandingAmountMinor"] == expected1 - 15_000
            rev = body["rentLedgerRevision"]

            # Idempotent replay
            replay_credit = client.post(
                f"/api/rent-expectations/{exp1['id']}/adjustments", json=credit_payload
            )
            assert replay_credit.status_code == 201
            assert replay_credit.json()["rentLedgerRevision"] == rev

            # Reject credit exceeding remaining balance
            too_big = client.post(
                f"/api/rent-expectations/{exp1['id']}/adjustments",
                json={
                    "adjustmentKind": "credit",
                    "category": "concession",
                    "amountMinor": expected1,
                    "effectiveOn": today.isoformat(),
                    "reason": "Too big",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert too_big.status_code == 409

            # Block voiding expectation while active adjustments exist
            void_exp_blocked = client.post(
                f"/api/rent-expectations/{exp1['id']}/void",
                json={
                    "confirmed": True,
                    "voidReason": "Try void",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert void_exp_blocked.status_code == 409

            # Add one-off charge and then void it
            charge_res = client.post(
                f"/api/rent-expectations/{exp1['id']}/adjustments",
                json={
                    "adjustmentKind": "charge",
                    "category": "nsf_fee",
                    "amountMinor": 5_000,
                    "effectiveOn": today.isoformat(),
                    "reason": "NSF bank fee",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert charge_res.status_code == 201, charge_res.text
            assert charge_res.json()["chargesMinor"] == 5_000
            assert charge_res.json()["netExpectedAmountMinor"] == expected1 - 10_000
            rev = charge_res.json()["rentLedgerRevision"]
            charge_adj_id = [
                a["id"] for a in charge_res.json()["adjustments"] if a["adjustmentKind"] == "charge"
            ][0]

            void_adj = client.post(
                f"/api/rent-adjustments/{charge_adj_id}/void",
                json={
                    "confirmed": True,
                    "voidReason": "Waived NSF fee",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert void_adj.status_code == 200, void_adj.text
            assert void_adj.json()["chargesMinor"] == 0
            assert void_adj.json()["netExpectedAmountMinor"] == expected1 - 15_000
            rev = void_adj.json()["rentLedgerRevision"]

            # --- Slice 2: Bounced / NSF payment reversal ---
            net1 = expected1 - 15_000
            paid_res = client.post(
                "/api/rent-receipts",
                json={
                    "leaseId": lease_id,
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": rev,
                    "receivedOn": today.isoformat(),
                    "amountMinor": net1,
                    "currencyCode": "USD",
                    "allocations": [{"expectationId": exp1["id"], "amountMinor": net1}],
                    "paymentMethodKind": "check",
                },
            )
            assert paid_res.status_code == 201, paid_res.text
            receipt1_id = paid_res.json()["id"]
            rev = paid_res.json()["rentLedgerRevision"]

            # Reject returnedOn before receivedOn
            bad_nsf = client.post(
                f"/api/rent-receipts/{receipt1_id}/return-nsf",
                json={
                    "confirmed": True,
                    "returnedOn": (today - timedelta(days=1)).isoformat(),
                    "reason": "Bounced",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bad_nsf.status_code == 422

            nsf_res = client.post(
                f"/api/rent-receipts/{receipt1_id}/return-nsf",
                json={
                    "confirmed": True,
                    "returnedOn": today.isoformat(),
                    "reason": "Insufficient funds — bank return R01",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert nsf_res.status_code == 200, nsf_res.text
            assert nsf_res.json()["reversalKind"] == "nsf_returned"
            assert nsf_res.json()["returnedOn"] == today.isoformat()
            rev = nsf_res.json()["rentLedgerRevision"]

            # Period 1 reopened
            exp1_after_nsf = client.get(f"/api/rent-expectations/{exp1['id']}").json()
            assert exp1_after_nsf["settlementStatus"] == "unpaid"
            assert exp1_after_nsf["outstandingAmountMinor"] == net1

            # --- Slice 3: Overpayment & explicit 1-click credit application ---
            # Overpayment rejected without allowUnappliedCredit
            over_rejected = client.post(
                "/api/rent-receipts",
                json={
                    "leaseId": lease_id,
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": rev,
                    "receivedOn": today.isoformat(),
                    "amountMinor": net1 + 15_000,
                    "currencyCode": "USD",
                    "allocations": [{"expectationId": exp1["id"], "amountMinor": net1}],
                    "paymentMethodKind": "bank_transfer",
                    "allowUnappliedCredit": False,
                },
            )
            assert over_rejected.status_code == 400

            # Overpayment accepted with allowUnappliedCredit=True
            over_ok = client.post(
                "/api/rent-receipts",
                json={
                    "leaseId": lease_id,
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": rev,
                    "receivedOn": today.isoformat(),
                    "amountMinor": net1 + 15_000,
                    "currencyCode": "USD",
                    "allocations": [{"expectationId": exp1["id"], "amountMinor": net1}],
                    "paymentMethodKind": "bank_transfer",
                    "allowUnappliedCredit": True,
                },
            )
            assert over_ok.status_code == 201, over_ok.text
            assert over_ok.json()["unappliedAmountMinor"] == 15_000
            rev = over_ok.json()["rentLedgerRevision"]

            listed = client.get(f"/api/rent-expectations?leaseId={lease_id}").json()
            assert listed["unappliedCreditMinor"] == 15_000

            early_credit = client.post(
                f"/api/leases/{lease_id}/rent-credits/apply",
                json={
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": rev,
                    "appliedOn": (today - timedelta(days=1)).isoformat(),
                    "allocations": [{"expectationId": exp2["id"], "amountMinor": 15_000}],
                },
            )
            assert early_credit.status_code == 409
            assert "received on or before" in early_credit.text
            assert (
                client.get(f"/api/leases/{lease_id}/rent-credits").json()["availableMinor"]
                == 15_000
            )

            preview = client.post(
                f"/api/leases/{lease_id}/rent-credits/preview",
                json={
                    "appliedOn": today.isoformat(),
                    "allocations": [{"expectationId": exp2["id"], "amountMinor": 15_000}],
                },
            )
            assert preview.status_code == 200, preview.text
            assert preview.json()["allocations"] == [
                {
                    "receiptId": over_ok.json()["id"],
                    "expectationId": exp2["id"],
                    "amountMinor": 15_000,
                    "receivedOn": today.isoformat(),
                }
            ]
            assert (
                client.get(f"/api/leases/{lease_id}/rent-ledger").json()["rentLedgerRevision"]
                == rev
            )

            # Apply $150 credit to exp2
            apply_res = client.post(
                f"/api/leases/{lease_id}/rent-credits/apply",
                json={
                    "appliedOn": today.isoformat(),
                    "allocations": [{"expectationId": exp2["id"], "amountMinor": 15_000}],
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert apply_res.status_code == 201, apply_res.text
            assert apply_res.json()["appliedAmountMinor"] == 15_000
            assert apply_res.json()["remainingUnappliedCreditMinor"] == 0
            rev = apply_res.json()["rentLedgerRevision"]

            exp2_after_credit = client.get(f"/api/rent-expectations/{exp2['id']}").json()
            assert exp2_after_credit["receivedAmountMinor"] == 15_000
            assert (
                exp2_after_credit["outstandingAmountMinor"] == exp2["expectedAmountMinor"] - 15_000
            )

            # Applying again with 0 credit fails with 409
            apply_again = client.post(
                f"/api/leases/{lease_id}/rent-credits/apply",
                json={
                    "appliedOn": today.isoformat(),
                    "allocations": [{"expectationId": exp2["id"], "amountMinor": 100}],
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert apply_again.status_code == 409

            # The first insert in this application must roll back when the
            # only retained receipt was already used for the second period.
            exp1_charge = client.post(
                f"/api/rent-expectations/{exp1['id']}/adjustments",
                json={
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": rev,
                    "adjustmentKind": "charge",
                    "category": "other",
                    "amountMinor": 5000,
                    "effectiveOn": today.isoformat(),
                    "reason": "One-off rent charge",
                },
            )
            assert exp1_charge.status_code == 201, exp1_charge.text
            first, already_applied = sorted((exp1["id"], exp2["id"]))
            retained = client.post(
                "/api/rent-receipts",
                json={
                    "leaseId": lease_id,
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": exp1_charge.json()["rentLedgerRevision"],
                    "receivedOn": today.isoformat(),
                    "amountMinor": 2000,
                    "currencyCode": "USD",
                    "paymentMethodKind": "cash",
                    "allowUnappliedCredit": True,
                    "allocations": [{"expectationId": already_applied, "amountMinor": 500}],
                },
            )
            assert retained.status_code == 201, retained.text
            before = client.get(f"/api/rent-expectations/{first}").json()["outstandingAmountMinor"]
            failed_split = client.post(
                f"/api/leases/{lease_id}/rent-credits/apply",
                json={
                    "idempotencyKey": str(uuid4()),
                    "expectedRevision": retained.json()["rentLedgerRevision"],
                    "appliedOn": today.isoformat(),
                    "allocations": [
                        {"expectationId": first, "amountMinor": 500},
                        {"expectationId": already_applied, "amountMinor": 500},
                    ],
                },
            )
            assert failed_split.status_code == 409
            assert "already allocated" in failed_split.text
            current = client.get(f"/api/rent-expectations/{first}").json()
            assert current["outstandingAmountMinor"] == before
            stored_receipt = client.get(f"/api/rent-receipts/{retained.json()['id']}").json()
            assert stored_receipt["unappliedAmountMinor"] == 1500
            assert len(stored_receipt["allocations"]) == 1

            # --- Slice 4 & 5: Recurring add-on charges + Auto-schedule ---
            tenant_id = fixture.lease["participants"][0]["tenantPartyId"]
            prop2 = client.post(
                "/api/properties",
                json={
                    "displayName": "Oak Duplex 4B",
                    "propertyType": "single_family_home",
                    "addressLine1": "402 Oak St",
                    "city": "Portland",
                    "region": "OR",
                    "countryCode": "US",
                    "ownerships": [{"ownerKind": "local_operator"}],
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert prop2.status_code == 201, prop2.text
            space2_id = prop2.json()["spaces"][0]["id"]
            lease2_res = client.post(
                "/api/leases",
                json={
                    "expectedLeaseRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "spaceId": space2_id,
                    "leaseKind": "residential",
                    "contractStartsOn": first_of_month.isoformat(),
                    "contractEndsOn": None,
                    "occupancyStartsOn": today.isoformat(),
                    "initialTerm": {
                        "baseRentMinor": 200_000,
                        "currencyCode": "USD",
                        "paymentFrequency": "monthly",
                        "paymentDueDay": 1,
                        "agreedSecurityDepositMinor": 200_000,
                        "recurringCharges": [
                            {
                                "chargeKind": "pet_rent",
                                "label": "Pet rent (1 dog)",
                                "amountMinor": 5_000,
                                "prorate": True,
                            },
                            {
                                "chargeKind": "parking",
                                "label": "Garage #4",
                                "amountMinor": 10_000,
                                "prorate": False,
                            },
                        ],
                    },
                    "participants": [
                        {"tenantPartyId": tenant_id, "participantRole": "primary_tenant"}
                    ],
                },
            )
            assert lease2_res.status_code == 201, lease2_res.text
            lease2 = lease2_res.json()
            assert len(lease2["terms"][0]["recurringCharges"]) == 2
            exec2 = client.post(
                f"/api/leases/{lease2['id']}/execute",
                json={
                    "expectedLeaseRevision": lease2["leaseRevision"],
                    "expectedRevision": 0,
                    "confirmed": True,
                    "idempotencyKey": str(uuid4()),
                    "executedOn": today.isoformat(),
                },
            )
            assert exec2.status_code == 200, exec2.text

            # Auto-ensure schedule generates rolling periods with itemized recurring charges
            ensure_key = str(uuid4())
            ensured = client.post(
                f"/api/leases/{lease2['id']}/rent-expectations/ensure",
                json={"idempotencyKey": ensure_key},
            )
            assert ensured.status_code == 200, ensured.text
            assert ensured.json()["status"] == "synchronized"
            assert ensured.json()["createdCount"] >= 2
            first_period = ensured.json()["items"][0]
            assert first_period["expectedAmountMinor"] == 215_000
            assert first_period["recurringChargesMinor"] == 15_000
            assert len(first_period["chargeBreakdown"]) == 3

            replay = client.post(
                f"/api/leases/{lease2['id']}/rent-expectations/ensure",
                json={"idempotencyKey": ensure_key},
            )
            assert replay.status_code == 200
            assert replay.json() == ensured.json()

            # Second ensure is a no-op
            ensured2 = client.post(
                f"/api/leases/{lease2['id']}/rent-expectations/ensure",
                json={"idempotencyKey": str(uuid4())},
            )
            assert ensured2.status_code == 200
            assert ensured2.json()["status"] == "up_to_date"
            assert ensured2.json()["createdCount"] == 0

            # Historical lease guardrail: lease with occupancyStartsOn < today & 0 periods returns needsTrackingStart
            prop3 = client.post(
                "/api/properties",
                json={
                    "displayName": "Oak Duplex 5C",
                    "propertyType": "single_family_home",
                    "addressLine1": "503 Oak St",
                    "city": "Portland",
                    "region": "OR",
                    "countryCode": "US",
                    "ownerships": [{"ownerKind": "local_operator"}],
                    "expectedPropertyRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert prop3.status_code == 201, prop3.text
            space3_id = prop3.json()["spaces"][0]["id"]
            past_start = (today - timedelta(days=45)).isoformat()
            lease3_res = client.post(
                "/api/leases",
                json={
                    "expectedLeaseRevision": 0,
                    "idempotencyKey": str(uuid4()),
                    "spaceId": space3_id,
                    "leaseKind": "residential",
                    "contractStartsOn": past_start,
                    "contractEndsOn": None,
                    "occupancyStartsOn": past_start,
                    "initialTerm": {
                        "baseRentMinor": 180_000,
                        "currencyCode": "USD",
                        "paymentFrequency": "monthly",
                        "paymentDueDay": 1,
                        "agreedSecurityDepositMinor": 180_000,
                    },
                    "participants": [
                        {"tenantPartyId": tenant_id, "participantRole": "primary_tenant"}
                    ],
                },
            )
            assert lease3_res.status_code == 201, lease3_res.text
            lease3 = lease3_res.json()
            exec3 = client.post(
                f"/api/leases/{lease3['id']}/execute",
                json={
                    "expectedLeaseRevision": lease3["leaseRevision"],
                    "expectedRevision": 0,
                    "confirmed": True,
                    "idempotencyKey": str(uuid4()),
                    "executedOn": past_start,
                },
            )
            assert exec3.status_code == 200, exec3.text
            ensured_hist = client.post(
                f"/api/leases/{lease3['id']}/rent-expectations/ensure",
                json={"idempotencyKey": str(uuid4())},
            )
            assert ensured_hist.status_code == 200
            assert ensured_hist.json()["status"] == "needs_tracking_start"
            assert ensured_hist.json()["needsTrackingStart"] is True
            assert ensured_hist.json()["createdCount"] == 0

        # Validate full command & audit history (backup/restore invariant)
        with fixture.finance.unit_of_work.engine.connect() as connection:
            validate_finance_commands(connection)
        backups = BackupService(
            fixture.workspace,
            AuditRecorder(SQLiteAuditRepository(fixture.workspace.paths.database)),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        root = fixture.workspace.paths.root.parent
        password = "a sufficiently long backup passphrase"
        archive = backups.create_backup(password, output_path=root / "fin011.epm-backup")
        restored_path = root / "restored-fin011"
        backups.restore(archive.archive_path, password, restored_path)
        database = restored_path / "database" / "property-management.sqlite"
        restored = FinanceService(
            SQLiteFinanceUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(database),
            )
        )
        assert restored.receipt(receipt1_id)["reversalKind"] == "nsf_returned"
        assert restored.expectation(exp1["id"])["creditsMinor"] == 15_000
        restored_allocation = next(
            row
            for row in restored.expectation(exp2["id"])["allocationSummaries"]
            if row["receiptId"] == over_ok.json()["id"]
        )
        assert restored_allocation["appliedOn"] == today.isoformat()
        assert (
            restored.command_operation(ensure_key)["operationId"] == ensured.json()["operationId"]
        )

    finally:
        fixture.doCleanups()


def test_deposit_audit_fixes_recovery_validation_and_file_link_immutability():
    from app.modules.finance.infrastructure.command_validation import validate_finance_commands
    from app.modules.operator.application.recovery_schemas import validate_payload

    # 1. Incomplete autosave forms: DeductionForm & CreditForm accept partial amount,
    #    SettlementCreateForm rejects explicit null deadlineOverrideConfirmed.
    assert validate_payload("finance.deposit_deduction.create", 1, {"amount": "12."}) == {
        "amount": "12."
    }
    assert validate_payload(
        "finance.deposit_credit.create", 1, {"amount": "5", "calculatorPrincipal": "2000."}
    ) == {"amount": "5", "calculatorPrincipal": "2000."}
    try:
        validate_payload(
            "finance.deposit_settlement.create", 1, {"deadlineOverrideConfirmed": None}
        )
    except Exception as exc:
        assert "deadlineOverrideConfirmed" in str(exc) or "Recovery payload" in str(exc)
    else:
        raise AssertionError(
            "Expected SettlementCreateForm to reject null deadlineOverrideConfirmed"
        )

    # 2. Full recovery save -> prepare_attempt -> dispatch -> reconcile for create_for_lease
    #    (both receipt and settlement), plus patch_settlement whitespace, overage symmetry,
    #    post-approval file-link archival block, and complete_settlement confirmed=False block.
    fixture = FinanceWorkflowTests("test_duplicate_receipt_requires_explicit_transactional_review")
    fixture.setUp()
    try:
        lease_id = fixture.lease["id"]
        agreed_minor = fixture.lease["terms"][0]["agreedSecurityDepositMinor"]
        today = date.today().isoformat()
        with TestClient(create_app(fixture.config)) as client:
            # 2a. Receipt create_for_lease via OPS recovery + reconcile
            rec_id = str(uuid4())
            amount = f"{(agreed_minor or 100_000) / 100:.2f}"
            overage = (
                {"overageConfirmed": True, "overageReason": "Initial deposit."}
                if agreed_minor == 0
                else {}
            )
            receipt_payload = {
                "leaseId": lease_id,
                "receivedOn": today,
                "amount": amount,
                "currencyCode": "USD",
                "receivedByKind": "local_operator",
                "expectedRevision": 0,
                **overage,
            }
            saved = client.put(
                f"/api/operator/recovery/{rec_id}",
                json={
                    "formKey": "finance.deposit_receipt.create_for_lease",
                    "schemaVersion": 1,
                    "sourceKind": None,
                    "sourceId": None,
                    "payload": receipt_payload,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert saved.status_code == 200, saved.text
            attempt_key = str(uuid4())
            attempt = client.post(
                f"/api/operator/recovery/{rec_id}/attempt",
                json={
                    "attemptKey": attempt_key,
                    "expectedRevision": saved.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert attempt.status_code == 200, attempt.text
            dispatched = client.post(
                f"/api/leases/{lease_id}/security-deposit/receipts",
                json={
                    "receivedOn": today,
                    "amount": amount,
                    "currencyCode": "USD",
                    "receivedByKind": "local_operator",
                    "expectedRevision": 0,
                    "idempotencyKey": attempt_key,
                    **overage,
                },
            )
            assert dispatched.status_code == 201, dispatched.text
            reconciled = client.post(
                f"/api/operator/recovery/{rec_id}/reconcile",
                json={
                    "expectedRevision": attempt.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert reconciled.status_code == 200, reconciled.text
            assert reconciled.json()["status"] == "reconciled"
            account_id = dispatched.json()["accountId"]

            # 2b. Reject overageConfirmed=True when receipts do not exceed agreed deposit.
            if agreed_minor > 0:
                acct_rev = client.get(f"/api/security-deposits/{account_id}").json()[
                    "depositAccountRevision"
                ]
                void_r = client.post(
                    f"/api/security-deposits/{account_id}/receipts/{dispatched.json()['id']}/void",
                    json={
                        "confirmed": True,
                        "reason": "Test overage symmetry",
                        "expectedRevision": acct_rev,
                        "idempotencyKey": str(uuid4()),
                    },
                )
                assert void_r.status_code == 200, void_r.text
                acct_rev = void_r.json()["depositAccountRevision"]
                bad_overage = client.post(
                    f"/api/security-deposits/{account_id}/receipts",
                    json={
                        "receivedOn": today,
                        "amount": "10.00",
                        "currencyCode": "USD",
                        "receivedByKind": "local_operator",
                        "overageConfirmed": True,
                        "overageReason": "Not actually an overage",
                        "expectedRevision": acct_rev,
                        "idempotencyKey": str(uuid4()),
                    },
                )
                assert bad_overage.status_code == 409, bad_overage.text
                # Re-record deposit receipt so settlement has funds
                re_rec = client.post(
                    f"/api/security-deposits/{account_id}/receipts",
                    json={
                        "receivedOn": today,
                        "amount": amount,
                        "currencyCode": "USD",
                        "receivedByKind": "local_operator",
                        "expectedRevision": acct_rev,
                        "idempotencyKey": str(uuid4()),
                    },
                )
                assert re_rec.status_code == 201, re_rec.text

            # 2c. Settlement create, patch whitespace -> None, deduction + file link, approve,
            #     verify file-link archive & create blocked after approval, and complete(confirmed=False) blocked.
            acct_rev = client.get(f"/api/security-deposits/{account_id}").json()[
                "depositAccountRevision"
            ]
            settle = client.post(
                f"/api/security-deposits/{account_id}/settlements",
                json={
                    "settlementDueOn": (date.today() + timedelta(days=14)).isoformat(),
                    "legalRuleReference": "Rule 1",
                    "reviewNotes": "Initial note",
                    "eligibilityOverrideConfirmed": True,
                    "eligibilityOverrideReason": "Testing early settlement",
                    "expectedRevision": acct_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert settle.status_code == 201, settle.text
            settlement_id = settle.json()["id"]
            acct_rev = settle.json()["depositAccountRevision"]

            patched = client.patch(
                f"/api/security-deposit-settlements/{settlement_id}",
                json={
                    "legalRuleReference": "   ",
                    "reviewNotes": "   ",
                    "expectedRevision": acct_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert patched.status_code == 200, patched.text
            assert patched.json()["legalRuleReference"] is None
            assert patched.json()["reviewNotes"] is None
            acct_rev = patched.json()["depositAccountRevision"]

            ded = client.post(
                f"/api/security-deposit-settlements/{settlement_id}/deductions",
                json={
                    "category": "cleaning",
                    "amount": "50.00",
                    "description": "Carpet cleaning",
                    "rationale": "Stained carpet",
                    "expectedRevision": acct_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert ded.status_code == 201, ded.text
            ded_id = ded.json()["id"]
            acct_rev = ded.json()["depositAccountRevision"]

            uploaded = client.post(
                "/api/files",
                data={
                    "entity_type": "security_deposit_deduction",
                    "entity_id": ded_id,
                    "purpose": "invoice",
                    "idempotency_key": str(uuid4()),
                },
                files={"file": ("invoice.txt", b"cleaning invoice", "text/plain")},
            )
            assert uploaded.status_code == 201, uploaded.text
            settlement_view = client.get(
                f"/api/security-deposit-settlements/{settlement_id}"
            ).json()
            link_id = settlement_view["deductions"][0]["evidence"][0]["linkId"]
            fp = settlement_view["approvalFingerprint"]
            approved = client.post(
                f"/api/security-deposit-settlements/{settlement_id}/approve",
                json={
                    "confirmed": True,
                    "approvalFingerprint": fp,
                    "expectedRevision": acct_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert approved.status_code == 200, approved.text
            acct_rev = approved.json()["depositAccountRevision"]

            # Archiving deduction file link after approval MUST be blocked.
            archive_blocked = client.post(
                f"/api/file-links/{link_id}/archive",
                json={"reason": "Should fail after approval"},
            )
            assert archive_blocked.status_code in {400, 409, 422}, archive_blocked.text

            # Completing with confirmed=False MUST be rejected even when refundDue > 0.
            bad_complete = client.post(
                f"/api/security-deposit-settlements/{settlement_id}/complete",
                json={
                    "confirmed": False,
                    "expectedRevision": acct_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bad_complete.status_code == 409, bad_complete.text

            # Void settlement and verify replacement deadlineState is populated in list_accounts.
            voided_s = client.post(
                f"/api/security-deposit-settlements/{settlement_id}/void",
                json={
                    "confirmed": True,
                    "reason": "Need replacement",
                    "expectedRevision": acct_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert voided_s.status_code == 200, voided_s.text
            listed = client.get("/api/security-deposits", params={"leaseId": lease_id})
            assert listed.status_code == 200, listed.text
            assert listed.json()["items"][0]["deadlineState"] is not None

        with fixture.finance.unit_of_work.engine.connect() as connection:
            validate_finance_commands(connection)
    finally:
        fixture.doCleanups()

    # 3. Settlement create_for_lease via OPS recovery + reconcile (fresh workspace/lease)
    fixture2 = FinanceWorkflowTests("test_duplicate_receipt_requires_explicit_transactional_review")
    fixture2.setUp()
    try:
        lease_id = fixture2.lease["id"]
        due_on = (date.today() + timedelta(days=14)).isoformat()
        with TestClient(create_app(fixture2.config)) as client:
            rec_id = str(uuid4())
            settle_payload = {
                "leaseId": lease_id,
                "settlementDueOn": due_on,
                "eligibilityOverrideConfirmed": True,
                "eligibilityOverrideReason": "Early move-out review",
                "expectedRevision": 0,
            }
            saved = client.put(
                f"/api/operator/recovery/{rec_id}",
                json={
                    "formKey": "finance.deposit_settlement.create_for_lease",
                    "schemaVersion": 1,
                    "sourceKind": None,
                    "sourceId": None,
                    "payload": settle_payload,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert saved.status_code == 200, saved.text
            attempt_key = str(uuid4())
            attempt = client.post(
                f"/api/operator/recovery/{rec_id}/attempt",
                json={
                    "attemptKey": attempt_key,
                    "expectedRevision": saved.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert attempt.status_code == 200, attempt.text
            dispatched = client.post(
                f"/api/leases/{lease_id}/security-deposit/settlements",
                json={
                    "settlementDueOn": due_on,
                    "eligibilityOverrideConfirmed": True,
                    "eligibilityOverrideReason": "Early move-out review",
                    "expectedRevision": 0,
                    "idempotencyKey": attempt_key,
                },
            )
            assert dispatched.status_code == 201, dispatched.text
            reconciled = client.post(
                f"/api/operator/recovery/{rec_id}/reconcile",
                json={
                    "expectedRevision": attempt.json()["revision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert reconciled.status_code == 200, reconciled.text
            assert reconciled.json()["status"] == "reconciled"
    finally:
        fixture2.doCleanups()


def test_fin013_deposit_workflow_real_world_gaps_end_to_end():
    from app.modules.finance.infrastructure.command_validation import validate_finance_commands

    fixture = FinanceWorkflowTests("test_duplicate_receipt_requires_explicit_transactional_review")
    fixture.setUp()
    try:
        lease_id = fixture.lease["id"]
        term_id = fixture.lease["terms"][0]["id"]
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        due_on = (date.today() + timedelta(days=14)).isoformat()

        with TestClient(create_app(fixture.config)) as client:
            # --- Slice 1: NSF / returned deposit receipt ---
            overage = {"overageConfirmed": True, "overageReason": "Initial deposit."}
            r1 = client.post(
                f"/api/leases/{lease_id}/security-deposit/receipts",
                json={
                    "receivedOn": today,
                    "amount": "500.00",
                    "currencyCode": "USD",
                    "receivedByKind": "local_operator",
                    **overage,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert r1.status_code == 201, r1.text
            account_id = r1.json()["accountId"]
            rev = r1.json()["depositAccountRevision"]

            bad_nsf = client.post(
                f"/api/security-deposits/{account_id}/receipts/{r1.json()['id']}/return-nsf",
                json={
                    "returnedOn": tomorrow,
                    "reason": "NSF check",
                    "confirmed": True,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert bad_nsf.status_code == 422, bad_nsf.text

            nsf = client.post(
                f"/api/security-deposits/{account_id}/receipts/{r1.json()['id']}/return-nsf",
                json={
                    "returnedOn": today,
                    "reason": "Insufficient funds",
                    "confirmed": True,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert nsf.status_code == 200, nsf.text
            assert nsf.json()["reversalKind"] == "nsf_return"
            assert nsf.json()["returnedOn"] == today
            rev = nsf.json()["depositAccountRevision"]

            # Replacement receipt ($500.00)
            r2 = client.post(
                f"/api/security-deposits/{account_id}/receipts",
                json={
                    "receivedOn": today,
                    "amount": "500.00",
                    "currencyCode": "USD",
                    "receivedByKind": "local_operator",
                    "replacesReceiptId": r1.json()["id"],
                    **overage,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert r2.status_code == 201, r2.text
            rev = r2.json()["depositAccountRevision"]

            # --- Slice 2: Rent deduction with applyToLedger=True & void reversal ---
            term_start = date.fromisoformat(fixture.lease["terms"][0]["effectiveOn"])
            rent_rev = client.get(f"/api/leases/{lease_id}/rent-ledger").json()[
                "rentLedgerRevision"
            ]
            sync = client.post(
                f"/api/leases/{lease_id}/rent-expectations/synchronize",
                json={
                    "leaseTermId": term_id,
                    "throughOn": (term_start + timedelta(days=45)).isoformat(),
                    "scheduleAnchorOn": term_start.isoformat(),
                    "expectedRevision": rent_rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert sync.status_code == 201, sync.text
            exp = sync.json()["items"][0]
            orig_outstanding = exp["outstandingAmountMinor"]

            s1 = client.post(
                f"/api/security-deposits/{account_id}/settlements",
                json={
                    "settlementDueOn": due_on,
                    "eligibilityOverrideConfirmed": True,
                    "eligibilityOverrideReason": "Testing FIN-013",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert s1.status_code == 201, s1.text
            s1_id = s1.json()["id"]
            rev = s1.json()["depositAccountRevision"]

            d1 = client.post(
                f"/api/security-deposit-settlements/{s1_id}/deductions",
                json={
                    "category": "unpaid_rent",
                    "amount": "300.00",
                    "description": "Unpaid rent applied",
                    "rationale": "Apply held deposit to open rent period",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert d1.status_code == 201, d1.text
            rev = d1.json()["depositAccountRevision"]

            src = client.post(
                f"/api/security-deposit-deductions/{d1.json()['id']}/sources",
                json={
                    "sourceKind": "rent_expectation",
                    "sourceId": exp["id"],
                    "applyToLedger": True,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert src.status_code == 201, src.text
            assert src.json()["applyToLedger"] is True
            rev = src.json()["depositAccountRevision"]

            fp1 = client.get(f"/api/security-deposit-settlements/{s1_id}").json()[
                "approvalFingerprint"
            ]
            app1 = client.post(
                f"/api/security-deposit-settlements/{s1_id}/approve",
                json={
                    "confirmed": True,
                    "approvalFingerprint": fp1,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert app1.status_code == 200, app1.text
            assert app1.json()["refundDue"] == "200.00"
            assert app1.json()["tenantOwes"] == "0.00"
            rev = app1.json()["depositAccountRevision"]

            exp_after_approve = client.get(f"/api/rent-expectations/{exp['id']}").json()
            assert exp_after_approve["outstandingAmountMinor"] == orig_outstanding - 30_000

            # --- Slice 5: Notice, Dispute & Refund delivery status ---
            notice = client.post(
                f"/api/security-deposit-settlements/{s1_id}/notice",
                json={
                    "forwardingAddress": "123 Forwarding Ln, Portland OR",
                    "noticeSentOn": today,
                    "noticeDeliveryMethod": "certified_mail",
                    "noticeReference": "USPS-9400-1234",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert notice.status_code == 200, notice.text
            assert notice.json()["forwardingAddress"] == "123 Forwarding Ln, Portland OR"
            assert notice.json()["noticeDeliveryMethod"] == "certified_mail"
            rev = notice.json()["depositAccountRevision"]

            dispute_open = client.post(
                f"/api/security-deposit-settlements/{s1_id}/dispute",
                json={
                    "disputeStatus": "open",
                    "disputeRecordedOn": today,
                    "disputeNotes": "Tenant contests rent deduction",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert dispute_open.status_code == 200, dispute_open.text
            assert dispute_open.json()["disputeStatus"] == "open"
            rev = dispute_open.json()["depositAccountRevision"]

            queued = client.get("/api/security-deposits", params={"leaseId": lease_id}).json()
            assert queued["items"][0]["queueStage"] == "needs_review"
            assert queued["items"][0]["queueReason"] == "open_dispute"

            participant = fixture.lease["participants"][0]["tenantPartyId"]
            refund = client.post(
                f"/api/security-deposit-settlements/{s1_id}/refunds",
                json={
                    "recipientPartyId": participant,
                    "paidOn": today,
                    "amount": "200.00",
                    "currencyCode": "USD",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert refund.status_code == 201, refund.text
            assert refund.json()["deliveryStatus"] == "issued"
            rev = refund.json()["depositAccountRevision"]

            deliv = client.post(
                f"/api/security-deposits/{account_id}/refunds/{refund.json()['id']}/delivery-status",
                json={
                    "deliveryStatus": "returned_unclaimed",
                    "updatedOn": today,
                    "notes": "Returned by postal service",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert deliv.status_code == 200, deliv.text
            assert deliv.json()["deliveryStatus"] == "returned_unclaimed"
            rev = deliv.json()["depositAccountRevision"]

            # Void refund + void settlement -> verify rent adjustment is atomically reversed!
            vr = client.post(
                f"/api/security-deposit-refunds/{refund.json()['id']}/void",
                json={
                    "confirmed": True,
                    "reason": "Re-evaluating settlement",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert vr.status_code == 200, vr.text
            rev = vr.json()["depositAccountRevision"]

            vs = client.post(
                f"/api/security-deposit-settlements/{s1_id}/void",
                json={
                    "confirmed": True,
                    "reason": "Switching to deficiency test",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert vs.status_code == 200, vs.text
            rev = vs.json()["depositAccountRevision"]

            exp_after_void = client.get(f"/api/rent-expectations/{exp['id']}").json()
            assert exp_after_void["outstandingAmountMinor"] == orig_outstanding

            # --- Slice 3: Deficiency balance (deductions > held deposit) ---
            s2 = client.post(
                f"/api/security-deposits/{account_id}/settlements",
                json={
                    "settlementDueOn": due_on,
                    "eligibilityOverrideConfirmed": True,
                    "eligibilityOverrideReason": "Testing deficiency",
                    "replacesSettlementId": s1_id,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert s2.status_code == 201, s2.text
            s2_id = s2.json()["id"]
            rev = s2.json()["depositAccountRevision"]

            d2 = client.post(
                f"/api/security-deposit-settlements/{s2_id}/deductions",
                json={
                    "category": "damage",
                    "amount": "700.00",
                    "description": "Major drywall repair",
                    "rationale": "Exceeds held $500 deposit",
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert d2.status_code == 201, d2.text
            rev = d2.json()["depositAccountRevision"]

            up2 = client.post(
                "/api/files",
                data={
                    "entity_type": "security_deposit_deduction",
                    "entity_id": d2.json()["id"],
                    "purpose": "invoice",
                    "idempotency_key": str(uuid4()),
                },
                files={"file": ("repair.txt", b"repair invoice", "text/plain")},
            )
            assert up2.status_code == 201, up2.text

            fp2 = client.get(f"/api/security-deposit-settlements/{s2_id}").json()[
                "approvalFingerprint"
            ]
            # Without deficiencyAcknowledged=True -> 409
            blocked_def = client.post(
                f"/api/security-deposit-settlements/{s2_id}/approve",
                json={
                    "confirmed": True,
                    "approvalFingerprint": fp2,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert blocked_def.status_code == 409, blocked_def.text

            # With deficiencyAcknowledged=True -> 200, refundDue=0.00, tenantOwes=200.00
            ok_def = client.post(
                f"/api/security-deposit-settlements/{s2_id}/approve",
                json={
                    "confirmed": True,
                    "deficiencyAcknowledged": True,
                    "approvalFingerprint": fp2,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert ok_def.status_code == 200, ok_def.text
            assert ok_def.json()["refundDue"] == "0.00"
            assert ok_def.json()["tenantOwes"] == "200.00"
            assert ok_def.json()["deficiencyAcknowledged"] is True
            rev = ok_def.json()["depositAccountRevision"]

            comp = client.post(
                f"/api/security-deposit-settlements/{s2_id}/complete",
                json={
                    "confirmed": True,
                    "expectedRevision": rev,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert comp.status_code == 200, comp.text
            assert comp.json()["status"] == "completed"

        with fixture.finance.unit_of_work.engine.connect() as connection:
            validate_finance_commands(connection)
    finally:
        fixture.doCleanups()


def test_credit_plan_reroutes_flexible_receipt_when_another_can_fund_only_one_period():
    first = SimpleNamespace(id="earlier")
    second = SimpleNamespace(id="later")
    targets = [
        SimpleNamespace(expectation_id="a", amount_minor=100),
        SimpleNamespace(expectation_id="b", amount_minor=100),
    ]
    assert _plan_credit_allocations([(first, 100), (second, 100)], targets, {("later", "b")}) == [
        ("later", "a", 100),
        ("earlier", "b", 100),
    ]
