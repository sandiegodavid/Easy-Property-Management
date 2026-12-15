"""SQLite command-safety proofs for Expense, prepaid and Deposit consumers."""

import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.platform.testing_client import LocalApiClient as TestClient
from sqlalchemy import event, text

from app.bootstrap.api import create_app
from app.modules.finance.api.deposit_router import DepositResponse
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.finance.application.prepaid_check_service import PrepaidCheckService
from app.modules.finance.domain.deposit_models import (
    CreditCommand,
    DeductionCommand,
    DepositAccountCreateCommand,
    DepositReceiptCommand,
    SettlementCreateCommand,
)
from app.modules.finance.domain.expense_models import ExpensePatchCommand, RefundCreateCommand
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceValidationError,
    PrepaidCheckCommand,
    PrepaidCheckTransitionCommand,
    RentAdjustmentCommand,
    SynchronizeExpectationsCommand,
    VoidCommand,
)
from app.modules.finance.infrastructure.unit_of_work import SQLiteFinanceUnitOfWork
from app.modules.finance.tests import test_expenses as expenses
from app.modules.finance.tests import test_finance as finance
from app.modules.finance.tests.commands import rent_command
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.workspace.application.backup_service import BackupService
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.platform.module_integrity import IntegrityFinding
from app.platform.remediation_registry import (
    RemediationCommand,
    RemediationError,
    execute_remediation,
)
from app.modules.workspace.tests.fast_encryption import fast_backup_encryption
from app.platform.sqlite_engine import create_sqlite_engine
from pathlib import Path
import json
from app.platform.migration_errors import MigrationSchemaError
from app.platform.product_migrations import validate_latest_schema


class ExpenseCommandTests(unittest.TestCase):
    command = expenses.ExpenseWorkflowTests.command

    def setUp(self):
        expenses.ExpenseWorkflowTests.setUp(self)
        self.request = self.command()
        self.original = self.expenses.record_expense(self.request, expected_revision=0)

    def test_original_replay_noop_and_refund_share_one_expense_revision(self):
        key = str(uuid4())
        command = ExpensePatchCommand(frozenset({"notes"}), notes=None)
        noop = self.expenses.patch_expense(
            self.original["id"], command, expected_revision=1, idempotency_key=key
        )
        self.assertEqual(noop["expenseRevision"], 1)
        self.assertEqual(noop["updatedAt"], self.original["updatedAt"])
        refund_command = RefundCreateCommand(str(uuid4()), self.request.paid_on, "25.00", "USD")
        refund = self.expenses.record_refund(
            self.original["id"], refund_command, expected_revision=1
        )
        self.assertEqual(refund["expenseRevision"], 2)
        self.expenses.void_refund(
            refund["id"],
            VoidCommand(True, "Correction"),
            expected_revision=2,
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(
            self.expenses.record_refund(self.original["id"], refund_command, expected_revision=1),
            refund,
        )
        self.assertEqual(
            self.expenses.patch_expense(
                self.original["id"], command, expected_revision=1, idempotency_key=key
            ),
            noop,
        )
        self.assertEqual(
            self.expenses.record_expense(self.request, expected_revision=0), self.original
        )
        self.assertEqual(self.expenses.revision(self.original["id"]), 3)
        validate_latest_schema(self.workspace.paths.database)

    def test_stale_changed_reuse_and_invalid_revision_fail_without_writes(self):
        with self.assertRaises(FinanceConflictError):
            self.expenses.record_expense(
                replace(self.request, notes="Changed"), expected_revision=0
            )
        with self.assertRaises(FinanceConflictError) as error:
            self.expenses.void_expense(
                self.original["id"],
                VoidCommand(True, "Correction"),
                expected_revision=0,
                idempotency_key=str(uuid4()),
            )
        self.assertEqual(error.exception.details["currentRevision"], 1)
        with self.assertRaises(TypeError):
            self.expenses.record_expense(self.request)
        for revision in (True, -1, "1", None):
            with self.subTest(revision=revision), self.assertRaises(FinanceValidationError):
                self.expenses.record_expense(self.request, expected_revision=revision)
        self.assertEqual(self.expenses.revision(self.original["id"]), 1)

    def test_result_persistence_failure_rolls_back_refund_and_business_audit(self):
        with self.expenses.unit_of_work.engine.connect() as connection:
            before = connection.scalar(text("SELECT count(*) FROM audit_events"))
        with (
            patch(
                "app.modules.finance.infrastructure.command_operations.SQLiteFinanceCommandTransaction.store_command",
                side_effect=RuntimeError("receipt unavailable"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.expenses.record_refund(
                self.original["id"],
                RefundCreateCommand(str(uuid4()), self.request.paid_on, "25.00", "USD"),
                expected_revision=1,
            )
        self.assertEqual(self.expenses.expense(self.original["id"])["refunds"], [])
        self.assertEqual(self.expenses.revision(self.original["id"]), 1)
        with self.expenses.unit_of_work.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT count(*) FROM audit_events")), before)

    def test_http_recovery_is_original_typed_result_and_one_read(self):
        with TestClient(create_app(self.config)) as client:
            response = client.get(f"/api/finance/command-operations/{self.request.idempotency_key}")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["result"]["id"], self.original["id"])
            self.assertEqual(response.json()["result"]["expenseRevision"], 1)
        validate_latest_schema(self.workspace.paths.database)

    def test_selected_http_mutations_require_concurrency_and_operation_metadata(self):
        document = create_app(self.config).openapi()
        schemas = document["components"]["schemas"]
        operations = {
            operation["operationId"]: operation
            for methods in document["paths"].values()
            for method, operation in methods.items()
            if method in {"post", "patch", "delete"}
        }
        families = {
            "rentLedgerRevision": (
                "synchronizeRentExpectations",
                "recordRentReceipt",
                "voidRentReceipt",
                "voidRentExpectation",
                "reviewRentExpectationTimeliness",
                "createPrepaidCheck",
                "depositPrepaidCheck",
                "returnPrepaidCheck",
                "voidPrepaidCheck",
                "replacePrepaidCheck",
            ),
            "expenseRevision": (
                "recordExpense",
                "patchExpense",
                "voidExpense",
                "recordExpenseRefund",
                "voidExpenseRefund",
            ),
            "depositAccountRevision": (
                "createSecurityDepositAccount",
                "recordSecurityDepositReceipt",
                "voidSecurityDepositReceipt",
                "createSecurityDepositSettlement",
                "patchSecurityDepositSettlement",
                "addSecurityDepositDeduction",
                "patchSecurityDepositDeduction",
                "deleteSecurityDepositDeduction",
                "addSecurityDepositDeductionSource",
                "deleteSecurityDepositDeductionSource",
                "addSecurityDepositCredit",
                "patchSecurityDepositCredit",
                "deleteSecurityDepositCredit",
                "approveSecurityDepositSettlement",
                "completeSecurityDepositSettlement",
                "voidSecurityDepositSettlement",
                "recordSecurityDepositRefund",
                "voidSecurityDepositRefund",
            ),
            "reportRevision": (
                "createOwnerRentReport",
                "patchOwnerRentReport",
                "verifyOwnerRentReport",
                "rejectOwnerRentReport",
            ),
        }
        for revision_field, names in families.items():
            for name in names:
                with self.subTest(operation=name):
                    operation = operations[name]
                    request = operation["requestBody"]["content"]["application/json"]["schema"]
                    request = schemas[request["$ref"].split("/")[-1]]
                    self.assertTrue(
                        {"expectedRevision", "idempotencyKey"} <= set(request["required"])
                    )
                    response = next(
                        value
                        for code, value in operation["responses"].items()
                        if code.startswith("2")
                    )
                    response = response["content"]["application/json"]["schema"]
                    response_variants = (
                        [schemas[item["$ref"].split("/")[-1]] for item in response["anyOf"]]
                        if "anyOf" in response
                        else [schemas[response["$ref"].split("/")[-1]]]
                    )
                    for variant in response_variants:
                        self.assertTrue({revision_field, "operationId"} <= set(variant["required"]))
                        if name == "verifyOwnerRentReport":
                            self.assertIn("expectedRentLedgerRevision", request["required"])
                            self.assertIn("rentLedgerRevision", variant["required"])

    def test_missing_correlated_expense_audit_is_rejected(self):
        engine = self.expenses.unit_of_work.engine
        with engine.begin() as connection:
            connection.execute(text("DROP TRIGGER audit_events_no_delete"))
            connection.execute(text("DELETE FROM audit_events WHERE entity_type='expense'"))
        from app.modules.finance.infrastructure.command_validation import validate_finance_commands

        with engine.connect() as connection, self.assertRaises(MigrationSchemaError):
            validate_finance_commands(connection)


class DepositCommandTests(unittest.TestCase):
    def setUp(self):
        finance.FinanceWorkflowTests.setUp(self)
        self.account_key = str(uuid4())
        self.account_command = DepositAccountCreateCommand(self.lease["terms"][0]["id"])
        self.account = self.deposits.create_account(
            self.lease["id"],
            self.account_command,
            expected_revision=0,
            idempotency_key=self.account_key,
        )
        self.settlement_key = str(uuid4())
        self.settlement_command = SettlementCreateCommand(
            (date.today() + timedelta(days=30)).isoformat(),
            eligibility_override_confirmed=True,
            eligibility_override_reason="Early review requested",
        )
        self.settlement = self.deposits.create_settlement(
            self.account["id"],
            self.settlement_command,
            expected_revision=1,
            idempotency_key=self.settlement_key,
        )

    def test_account_detail_route_exposes_the_owning_revision_and_missing_identity(self):
        with TestClient(create_app(self.config)) as client:
            response = client.get(f"/api/security-deposits/{self.account['id']}")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(
                response.json(),
                DepositResponse.model_validate(
                    self.deposits.account(self.account["id"])
                ).model_dump(mode="json"),
            )
            self.assertEqual(response.json()["depositAccountRevision"], 2)
            self.assertEqual(client.get(f"/api/security-deposits/{uuid4()}").status_code, 404)
            operation = client.get("/openapi.json").json()["paths"][
                "/api/security-deposits/{account_id}"
            ]["get"]
            self.assertEqual(operation["operationId"], "getSecurityDepositAccount")

    def test_child_deletion_replay_noop_and_terminal_replay_preserve_original_results(self):
        key = str(uuid4())
        command = DeductionCommand("damage", "1.00", "Repair", "Recorded damage")
        line = self.deposits.add_deduction(
            self.settlement["id"], command, expected_revision=2, idempotency_key=key
        )
        noop_key = str(uuid4())
        noop = self.deposits.update_deduction(
            line["id"], command, expected_revision=3, idempotency_key=noop_key
        )
        self.assertEqual(noop["depositAccountRevision"], 3)
        delete_key = str(uuid4())
        deleted = self.deposits.delete_deduction(
            line["id"], expected_revision=3, idempotency_key=delete_key
        )
        self.assertEqual(deleted["depositAccountRevision"], 4)
        self.assertEqual(
            self.deposits.add_deduction(
                self.settlement["id"], command, expected_revision=2, idempotency_key=key
            ),
            line,
        )
        self.assertEqual(
            self.deposits.delete_deduction(
                line["id"], expected_revision=3, idempotency_key=delete_key
            ),
            deleted,
        )
        approved_key = str(uuid4())
        fingerprint = self.deposits.settlement(self.settlement["id"])["approvalFingerprint"]
        approved = self.deposits.approve_settlement(
            self.settlement["id"],
            True,
            zero_dollar_closure_confirmed=True,
            approval_fingerprint=fingerprint,
            expected_revision=4,
            idempotency_key=approved_key,
        )
        self.deposits.complete_settlement(
            self.settlement["id"], True, expected_revision=5, idempotency_key=str(uuid4())
        )
        self.assertEqual(
            self.deposits.approve_settlement(
                self.settlement["id"],
                True,
                zero_dollar_closure_confirmed=True,
                approval_fingerprint=fingerprint,
                expected_revision=4,
                idempotency_key=approved_key,
            ),
            approved,
        )
        self.assertEqual(
            self.deposits.create_account(
                self.lease["id"],
                self.account_command,
                expected_revision=0,
                idempotency_key=self.account_key,
            ),
            self.account,
        )
        self.assertEqual(
            self.deposits.create_settlement(
                self.account["id"],
                self.settlement_command,
                expected_revision=1,
                idempotency_key=self.settlement_key,
            ),
            self.settlement,
        )
        validate_latest_schema(self.workspace.paths.database)

    def test_credit_failure_rolls_back_child_revision_and_audits(self):
        with (
            patch(
                "app.modules.finance.infrastructure.command_operations.SQLiteFinanceCommandTransaction.store_command",
                side_effect=RuntimeError("receipt unavailable"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.deposits.add_credit(
                self.settlement["id"],
                CreditCommand("other", "5.00", "Credit"),
                expected_revision=2,
                idempotency_key=str(uuid4()),
            )
        self.assertEqual(self.deposits.settlement(self.settlement["id"])["credits"], [])
        self.assertEqual(self.deposits.revision(self.account["id"]), 2)
        validate_latest_schema(self.workspace.paths.database)


class DepositCarryOverValidationTests(unittest.TestCase):
    """Regression: a deposit carry-over must survive workspace validation."""

    def setUp(self):
        self.agreed_deposit_minor = 100_000
        finance.FinanceWorkflowTests.setUp(self)

    @fast_backup_encryption()
    def test_carry_over_deposit_history_survives_workspace_validation(self):
        self._check_carryover()

    def test_carryover_cannot_consume_funds_reserved_for_approved_refund(self):
        self._check_carryover(approve_first=True)

    def test_void_carryover_fences_both_accounts_and_releases_receipt_for_nsf(self):
        self._check_carryover(reverse=True)

    def _check_carryover(self, *, approve_first=False, reverse=False):
        # Regression from Dec 8, 2026: command_validation._history never
        # loaded security_deposit_transfer audit events, so
        # validate_finance_commands counted the carry-over's correlated
        # business audit as missing and any workspace containing a
        # carry-over failed validation at open. Server startup, backup
        # export, and restore all run that validation, so the workspace
        # became unusable after its first restart following a carry-over.
        account = self.deposits.create_account(
            self.lease["id"],
            DepositAccountCreateCommand(self.lease["terms"][0]["id"]),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        agreed_minor = self.lease["terms"][0]["agreedSecurityDepositMinor"]
        amount_minor = agreed_minor or 100_000
        amount = f"{amount_minor / 100:.2f}"
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.deposits.record_receipt(
            account["id"],
            DepositReceiptCommand(
                idempotency_key=str(uuid4()),
                received_on=yesterday,
                amount=amount,
                currency_code="USD",
                received_by_kind="local_operator",
                **(
                    {
                        "overage_confirmed": True,
                        "overage_reason": "Initial deposit recorded.",
                    }
                    if agreed_minor == 0
                    else {}
                ),
            ),
            expected_revision=self.deposits.revision(account["id"]),
        )

        database = self.workspace.paths.database
        recorder = AuditRecorder(SQLiteAuditRepository(database))
        portfolio = finance.PortfolioService(
            finance.SQLitePortfolioUnitOfWork(database, recorder),
            time_zone_resolver=finance.BundledAddressTimeZoneResolver(),
        )
        leases = finance.LeaseService(
            finance.SQLiteLeaseUnitOfWork(
                database,
                recorder,
                finance.SQLiteTenantProfileAvailability(),
                finance.SQLitePortfolioLeaseOperations(database),
                finance.SQLiteInspectionContextReader(),
            )
        )
        from app.modules.leases.application.service import RenewalCommand

        space_id = self.lease["spaceId"]
        start = date.fromisoformat(self.lease["contractEndsOn"])
        option = finance.lease_command(
            leases, "add_renewal_option", self.lease["id"], RenewalCommand(start)
        )["renewalOptions"][0]
        finance.lease_command(
            leases,
            "decide_renewal_option",
            self.lease["id"],
            option["id"],
            status="exercised",
            decided_on=date.today(),
        )
        successor = finance.lease_command(
            leases,
            "create",
            finance.LeaseCreateCommand(
                space_id,
                "residential",
                start,
                start + timedelta(days=90),
                start,
                finance.TermCommand(100_000, "USD", "monthly", 1, 100_000, {}),
                (
                    finance.ParticipantCommand(
                        self.lease["participants"][0]["tenantPartyId"], "primary_tenant"
                    ),
                ),
                predecessor_lease_id=self.lease["id"],
                renewal_option_id=option["id"],
            ),
        )
        successor = finance.lease_command(
            leases,
            "execute",
            successor["id"],
            executed_on=date.today(),
            confirmed=True,
            expected_revision=portfolio.get_space_status(space_id)["revision"],
            idempotency_key=str(uuid4()),
        )

        if approve_first:
            first_settlement = self.deposits.create_settlement(
                account["id"],
                SettlementCreateCommand(
                    settlement_due_on=(date.today() + timedelta(days=30)).isoformat(),
                    eligibility_override_confirmed=True,
                    eligibility_override_reason="Test protected refund funds",
                ),
                expected_revision=self.deposits.revision(account["id"]),
                idempotency_key=str(uuid4()),
            )
            self.deposits.approve_settlement(
                first_settlement["id"],
                confirmed=True,
                approval_fingerprint=first_settlement["approvalFingerprint"],
                expected_revision=first_settlement["depositAccountRevision"],
                idempotency_key=str(uuid4()),
            )
            with self.assertRaisesRegex(FinanceConflictError, "Correct the approved settlement"):
                self.deposits.carry_over_deposit(
                    successor["id"],
                    from_lease_id=self.lease["id"],
                    from_expected_revision=self.deposits.revision(account["id"]),
                    amount_minor=amount_minor,
                    transferred_on=start.isoformat(),
                    confirmed=True,
                    expected_revision=0,
                    idempotency_key=str(uuid4()),
                )
            validate_latest_schema(database)
            return

        from_revision = self.deposits.revision(account["id"])
        carryover = {
            "from_lease_id": self.lease["id"],
            "from_expected_revision": from_revision,
            "amount_minor": amount_minor,
            "transferred_on": (date.today() + timedelta(days=30)).isoformat(),
            "confirmed": True,
            "expected_revision": 0,
            "idempotency_key": str(uuid4()),
        }
        with self.assertRaises(FinanceConflictError):
            self.deposits.carry_over_deposit(
                successor["id"], **{**carryover, "from_expected_revision": from_revision - 1}
            )
        transfer = self.deposits.carry_over_deposit(successor["id"], **carryover)
        self.assertEqual(self.deposits.carry_over_deposit(successor["id"], **carryover), transfer)
        self.assertEqual(self.deposits.revision(account["id"]), from_revision + 1)
        if reverse:
            from app.modules.finance.infrastructure.lease_activity_reader import (
                SQLiteLeaseFinanceActivityReader,
            )
            from app.modules.leases.application.service import LeaseConflictError

            leases.unit_of_work.finance_activity_reader = SQLiteLeaseFinanceActivityReader()
            self.assertIn("deposit", leases.action_readiness(successor["id"])["voidBlockerSources"])
            revision = portfolio.get_space_status(space_id)["revision"]
            with self.assertRaises(LeaseConflictError):
                finance.lease_command(
                    leases,
                    "void",
                    successor["id"],
                    confirmed=True,
                    expected_revision=revision,
                    idempotency_key=str(uuid4()),
                )
            self.assertEqual(portfolio.get_space_status(space_id)["revision"], revision)
            receipt = self.deposits.receipt_history(account["id"])[0]
            nsf = {
                "returned_on": date.today().isoformat(),
                "reason": "Bank returned the deposit",
                "confirmed": True,
                "idempotency_key": str(uuid4()),
            }
            with self.assertRaisesRegex(FinanceConflictError, "Correct outgoing deposit transfers"):
                self.deposits.return_nsf_receipt(
                    receipt["id"], expected_revision=from_revision + 1, **nsf
                )
            reversal = {
                "command": VoidCommand(True, "Bank returned the original deposit"),
                "expected_revision": transfer["depositAccountRevision"],
                "from_expected_revision": from_revision + 1,
                "idempotency_key": str(uuid4()),
            }
            with self.assertRaises(FinanceConflictError):
                self.deposits.void_transfer(
                    transfer["toAccountId"],
                    transfer["id"],
                    **{**reversal, "from_expected_revision": from_revision},
                )
            with self.assertRaises(FinanceConflictError):
                self.deposits.void_transfer(
                    transfer["toAccountId"],
                    transfer["id"],
                    **{**reversal, "expected_revision": transfer["depositAccountRevision"] - 1},
                )
            result = self.deposits.void_transfer(
                transfer["toAccountId"], transfer["id"], **reversal
            )
            self.assertEqual(
                self.deposits.void_transfer(transfer["toAccountId"], transfer["id"], **reversal),
                result,
            )
            self.assertEqual(result["fromAccountRevision"], from_revision + 2)
            self.assertIsNone(leases.action_readiness(successor["id"])["voidBlocker"])
            finance.lease_command(
                leases,
                "void",
                successor["id"],
                confirmed=True,
                expected_revision=revision,
                idempotency_key=str(uuid4()),
            )
            returned = self.deposits.return_nsf_receipt(
                receipt["id"], expected_revision=from_revision + 2, **nsf
            )
            self.assertEqual(returned["returnedOn"], nsf["returned_on"])
            validate_latest_schema(database)
            return
        self.assertEqual(transfer["amount"], amount)
        self.assertEqual(transfer["fromLeaseId"], self.lease["id"])
        self.assertEqual(transfer["toLeaseId"], successor["id"])

        validate_latest_schema(database)

        with TestClient(create_app(self.config)) as client:
            period = {"fromOn": yesterday, "throughOn": date.today().isoformat()}
            page = client.get("/api/money/properties", params=period)
            sources = client.get(
                "/api/money/sources", params={**period, "metric": "recordedDepositObligation"}
            )
            held = client.get("/api/money/deposit-accounts", params={**period, "view": "held"})
            self.assertEqual(page.status_code, 200, page.text)
            self.assertEqual(sources.status_code, 200, sources.text)
            self.assertEqual(held.status_code, 200, held.text)
            summary = page.json()["summary"]
            self.assertEqual(summary["depositObligations"]["netRecordedObligation"], amount)
            self.assertEqual(summary["depositActivity"]["depositReceipts"], amount)
            self.assertEqual(summary["depositActivity"]["depositRefunds"], "0.00")

            self.assertEqual(sources.json()["total"], amount)
            self.assertEqual(
                {
                    (row["sourceKind"], row["leaseId"], row["contribution"])
                    for row in sources.json()["items"]
                    if row["sourceId"] == transfer["id"]
                },
                {
                    ("deposit_transfer_out", self.lease["id"], "-" + amount),
                    ("deposit_transfer_in", successor["id"], amount),
                },
            )
            self.assertEqual([row["leaseId"] for row in held.json()["items"]], [successor["id"]])
        with patch.object(
            self.deposits.unit_of_work.leases,
            "term_contexts",
            wraps=self.deposits.unit_of_work.leases.term_contexts,
        ) as hydrate:
            first_page = self.deposits.list_accounts(page_size=1)
            self.assertEqual(hydrate.call_count, 1)
            self.assertEqual(len(hydrate.call_args.args[1]), 1)
        next_page = self.deposits.list_accounts(page_size=1, cursor=first_page["nextCursor"])
        self.assertEqual(first_page["queueCounts"], next_page["queueCounts"])
        self.assertEqual(
            {first_page["items"][0]["id"], next_page["items"][0]["id"]},
            {account["id"], transfer["toAccountId"]},
        )

        # Predecessor queue view must NOT revert to to_collect after transfer-out,
        # and extra receipts against it must still require overage confirmation.
        predecessor_queue = self.deposits.list_accounts(lease_id=self.lease["id"])["items"][0]
        self.assertEqual(predecessor_queue["queueStage"], "holding")
        self.assertEqual(predecessor_queue["varianceAmount"], "0.00")
        self.assertEqual(predecessor_queue["transferredOutAmount"], amount)
        self.assertFalse(predecessor_queue["unresolvedBalance"])
        with self.assertRaises(FinanceConflictError):
            self.deposits.record_receipt(
                predecessor_queue["id"],
                DepositReceiptCommand(
                    idempotency_key=str(uuid4()),
                    amount="25.00",
                    received_by_kind="local_operator",
                    currency_code="USD",
                    received_on=date.today().isoformat(),
                ),
                expected_revision=predecessor_queue["depositAccountRevision"],
            )

        # Queue view must reflect transferred-in funds (holding, not to_collect).
        successor_queue = self.deposits.list_accounts(lease_id=successor["id"])["items"][0]
        self.assertEqual(successor_queue["queueStage"], "holding")
        self.assertEqual(successor_queue["varianceAmount"], "0.00")
        self.assertEqual(successor_queue["transferredInAmount"], amount)

        # Additional receipt against a fully transferred account requires overage confirmation.
        with self.assertRaises(FinanceConflictError):
            self.deposits.record_receipt(
                successor_queue["id"],
                DepositReceiptCommand(
                    idempotency_key=str(uuid4()),
                    amount="25.00",
                    received_by_kind="local_operator",
                    currency_code="USD",
                    received_on=date.today().isoformat(),
                ),
                expected_revision=successor_queue["depositAccountRevision"],
            )

        # Draft and approved settlement must count transferred-in funds as held deposit.
        draft = self.deposits.create_settlement(
            successor_queue["id"],
            SettlementCreateCommand(
                settlement_due_on=(date.today() + timedelta(days=30)).isoformat(),
                legal_rule_reference="Renewal deposit settlement check",
                eligibility_override_confirmed=True,
                eligibility_override_reason="Verify transferred-in settlement totals",
            ),
            expected_revision=successor_queue["depositAccountRevision"],
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(draft["proposedReceiptTotal"], amount)
        approved = self.deposits.approve_settlement(
            draft["id"],
            confirmed=True,
            approval_fingerprint=draft["approvalFingerprint"],
            expected_revision=draft["depositAccountRevision"],
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(approved["refundDue"], amount)
        self.assertEqual(approved["tenantOwes"], "0.00")

        with self.assertRaisesRegex(FinanceConflictError, "Correct approved settlements"):
            self.deposits.void_transfer(
                transfer["toAccountId"],
                transfer["id"],
                VoidCommand(True, "Correct carryover"),
                expected_revision=approved["depositAccountRevision"],
                from_expected_revision=transfer["fromAccountRevision"],
                idempotency_key=str(uuid4()),
            )
        validate_latest_schema(database)

        def recorder(path):
            return AuditRecorder(SQLiteAuditRepository(path))

        backups = BackupService(self.workspace, recorder(database), recorder)
        passphrase = "a disposable carryover backup passphrase"
        archive = backups.create_backup(
            passphrase, output_path=Path(self.temp.name) / "deposit-carryover.epm-backup"
        )
        restored = Path(self.temp.name) / "restored-deposit-carryover"
        backups.restore(archive.archive_path, passphrase, restored)
        validate_latest_schema(restored / "database" / "property-management.sqlite")


class PrepaidCommandTests(unittest.TestCase):
    def setUp(self):
        finance.FinanceWorkflowTests.setUp(self)
        expectations = rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                self.lease["terms"][0]["id"],
                (date.today() + timedelta(days=60)).isoformat(),
                date.today().replace(day=1).isoformat(),
            ),
        )
        self.expectation = next(item for item in expectations if not item["isProrated"])
        self.instant = datetime.combine(
            date.fromisoformat(self.expectation["periodStartsOn"]), datetime.min.time(), UTC
        ) + timedelta(hours=12)
        database = self.workspace.paths.database
        self.prepaid = PrepaidCheckService(
            SQLiteFinanceUnitOfWork(
                database,
                AuditRecorder(SQLiteAuditRepository(database)),
                SQLiteLeaseContextReader(),
                SQLitePortfolioContextReader(),
                SQLitePartyOperations(database),
                SQLiteTaskTransactionOperations(),
            ),
            now=lambda: self.instant,
        )
        self.command = PrepaidCheckCommand(
            self.expectation["id"],
            self.lease["participants"][0]["tenantPartyId"],
            date.today().isoformat(),
            (date.today() + timedelta(days=1)).isoformat(),
            "Check •••• 1234",
            str(uuid4()),
        )

    def test_create_deposit_return_are_original_replays_and_increment_once_each(self):
        first = self.prepaid.create(self.command, expected_revision=1)
        deposited_command = PrepaidCheckTransitionCommand(str(uuid4()), True)
        deposited = self.prepaid.deposit(first["id"], deposited_command, expected_revision=2)
        returned_command = PrepaidCheckTransitionCommand(str(uuid4()), True, "Returned by bank")
        returned = self.prepaid.return_check(first["id"], returned_command, expected_revision=3)
        self.assertEqual(
            [
                first["rentLedgerRevision"],
                deposited["rentLedgerRevision"],
                returned["rentLedgerRevision"],
            ],
            [2, 3, 4],
        )
        self.assertEqual(self.prepaid.create(self.command, expected_revision=1), first)
        self.assertEqual(
            self.prepaid.deposit(first["id"], deposited_command, expected_revision=2), deposited
        )
        self.assertEqual(
            self.prepaid.return_check(first["id"], returned_command, expected_revision=3), returned
        )
        self.assertEqual(
            self.finance.rent_ledger_revision(self.lease["id"])["rentLedgerRevision"], 4
        )
        validate_latest_schema(self.workspace.paths.database)

    def test_adjusted_balance_blocks_new_check_and_routes_scheduled_check_to_review(self):
        check = self.prepaid.create(self.command, expected_revision=1)
        rent_command(
            self.finance,
            "create_adjustment",
            self.expectation["id"],
            RentAdjustmentCommand(
                "credit", "concession", 100, date.today().isoformat(), "Agreed concession"
            ),
        )
        view = self.prepaid.get(check["id"])
        self.assertFalse(view["canDeposit"])
        self.assertEqual(view["nextDepositAction"], "rent_amount_changed")
        self.assertEqual(view["amountMinor"], check["amountMinor"])
        with self.assertRaisesRegex(FinanceConflictError, "must match the full rent amount"):
            self.prepaid.deposit(
                check["id"], PrepaidCheckTransitionCommand(str(uuid4()), True), expected_revision=3
            )
        self.prepaid.void(
            check["id"],
            PrepaidCheckTransitionCommand(str(uuid4()), True, "Replace paper check"),
            expected_revision=3,
        )
        with self.assertRaisesRegex(FinanceConflictError, "must match the full rent amount"):
            self.prepaid.replace(
                check["id"],
                replace(self.command, idempotency_key=str(uuid4())),
                reason="Balance changed",
                confirmed=True,
                expected_revision=4,
            )

    @fast_backup_encryption()
    def test_remediation_backup_audit_rollback_and_replay(self):
        check = self.prepaid.create(self.command, expected_revision=1)
        database = self.workspace.paths.database

        def recorder(path):
            return AuditRecorder(SQLiteAuditRepository(path))

        archive = (
            BackupService(self.workspace, recorder(database), recorder)
            .create_backup(
                "a sufficiently long backup passphrase",
                output_path=Path(self.temp.name) / "before-remediation.epm-backup",
            )
            .archive_path
        )
        runtime = WorkspaceRuntime(self.workspace)
        runtime.start()
        self.addCleanup(runtime.stop)
        finding = IntegrityFinding(
            "finance_prepaid_check", "test", "prepaid_check", check["id"], 2, {}
        )
        command = RemediationCommand(
            action_id="finance.void_superseded_prepaid_check",
            target_id=check["id"],
            expected_target_revision=2,
            expected_finding_digest=finding.digest(),
            approval_reason="Confirm superseded check",
            idempotency_key=str(uuid4()),
            pre_remediation_backup_ref=str(archive),
        )

        def execute(request):
            return execute_remediation(request, runtime=runtime, prepaid_checks=self.prepaid)

        with self.assertRaisesRegex(RemediationError, "verified backup"):
            execute(replace(command, pre_remediation_backup_ref="unknown.epm-backup"))

        original_bytes = archive.read_bytes()
        archive.write_bytes(original_bytes[:-1] + bytes([original_bytes[-1] ^ 1]))
        with self.assertRaisesRegex(RemediationError, "verified backup"):
            execute(command)
        archive.write_bytes(original_bytes)

        audit = self.prepaid.unit_of_work.recorder.record_change

        def record_change(connection, **event):
            if event["entity_type"] == "workspace_remediation":
                raise RuntimeError("audit unavailable")
            return audit(connection, **event)

        with patch(
            "app.platform.remediation_registry.diagnose_finance_prepaid_checks",
            return_value=[finding],
        ):
            with patch.object(self.prepaid.unit_of_work.recorder, "record_change", record_change):
                with self.assertRaisesRegex(RuntimeError, "audit unavailable"):
                    execute(command)
            self.assertEqual(self.prepaid.get(check["id"])["status"], "scheduled")
            self.assertEqual(
                self.finance.rent_ledger_revision(self.lease["id"])["rentLedgerRevision"], 2
            )
            outcome = execute(command)

        archive.unlink()
        replay = execute(command)
        self.assertEqual(replay, {**outcome, "replayed": True})
        self.assertTrue(replay["recheckCleared"])
        with self.prepaid.unit_of_work.engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT entity_type, correlation_id FROM audit_events WHERE "
                    "(entity_type='workspace_remediation' AND entity_id=:key) "
                    "OR (entity_type='prepaid_check' AND entity_id=:check AND action='voided')"
                ),
                {"key": command.idempotency_key, "check": check["id"]},
            ).all()
        self.assertEqual(
            {row.entity_type for row in rows}, {"workspace_remediation", "prepaid_check"}
        )
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({row.correlation_id for row in rows}), 1)

    def test_scheduled_check_queue_prioritizes_due_checks_and_scopes_continuations(self):
        first_start = date.fromisoformat(self.expectation["periodStartsOn"])
        rent_command(
            self.finance,
            "synchronize",
            self.lease["id"],
            SynchronizeExpectationsCommand(
                self.lease["terms"][0]["id"],
                (first_start + timedelta(days=80)).isoformat(),
                self.expectation["scheduleAnchorOn"],
            ),
        )
        next_period = next(
            row
            for row in self.finance.list_expectations(lease_id=self.lease["id"])["items"]
            if row["id"] != self.expectation["id"] and not row["isProrated"]
        )
        today = self.instant.astimezone(ZoneInfo("America/Los_Angeles")).date()
        revision = self.finance.rent_ledger_revision(self.lease["id"])["rentLedgerRevision"]
        future = self.prepaid.create(
            replace(
                self.command,
                expectation_id=next_period["id"],
                check_dated_on=(today + timedelta(days=1)).isoformat(),
                idempotency_key=str(uuid4()),
            ),
            expected_revision=revision,
        )
        ready = self.prepaid.create(self.command, expected_revision=revision + 1)
        queue = dict(work_queue=True, include_action_context=True, page_size=1)
        page = self.prepaid.list(**queue, property_id=ready["propertyId"])
        self.assertEqual(page["items"][0]["id"], ready["id"])
        self.assertEqual(page["items"][0]["nextDepositAction"], "deposit")
        self.assertIsNotNone(page["nextCursor"])
        next_page = self.prepaid.list(
            **queue, property_id=ready["propertyId"], cursor=page["nextCursor"]
        )
        self.assertEqual(next_page["items"][0]["id"], future["id"])
        self.assertIsNone(next_page["nextCursor"])
        with self.assertRaises(FinanceError):
            self.prepaid.list(**queue, space_id=ready["spaceId"], cursor=page["nextCursor"])
        self.assertEqual(
            self.prepaid.list(**queue, space_id=ready["spaceId"], eligibility="not_yet_eligible")[
                "items"
            ][0]["id"],
            future["id"],
        )
        self.assertEqual(self.prepaid.list(**queue, property_id=str(uuid4()))["items"], [])

    def test_check_eligibility_changes_at_property_midnight_without_writes(self):
        zone = ZoneInfo("America/Los_Angeles")
        received = self.instant.astimezone(zone).date()
        dated = received + timedelta(days=1)
        command = replace(
            self.command, received_on=received.isoformat(), check_dated_on=dated.isoformat()
        )
        self.instant = datetime.combine(received, datetime.min.time(), zone).replace(hour=12)
        check = self.prepaid.create(command, expected_revision=1)
        self.assertEqual(check["depositEligibility"], "not_yet_eligible")
        statements = []

        def record_statement(_connection, _cursor, statement, _parameters, _context, _many):
            statements.append(statement.lstrip().split()[0].upper())

        engine = self.prepaid.unit_of_work.engine
        event.listen(engine, "before_cursor_execute", record_statement)
        try:
            midnight = datetime.combine(dated, datetime.min.time(), zone).astimezone(UTC)
            self.instant = midnight - timedelta(microseconds=1)
            self.assertEqual(
                self.prepaid.get(check["id"])["depositEligibility"], "not_yet_eligible"
            )
            self.instant = midnight
            current = self.prepaid.get(check["id"])
            self.assertEqual(current["depositEligibility"], "eligible")
            self.assertEqual(current["status"], "scheduled")
            self.assertEqual(current["reminderStatus"], "pending")
            self.assertIsNone(current["receiptId"])
        finally:
            event.remove(engine, "before_cursor_execute", record_statement)
        self.assertFalse(set(statements) & {"INSERT", "UPDATE", "DELETE"})
        self.assertEqual(
            self.finance.rent_ledger_revision(self.lease["id"])["rentLedgerRevision"], 2
        )

    def test_task_failure_rolls_back_check_and_ledger_reservation(self):
        with (
            patch(
                "app.modules.tasks.infrastructure.transaction_operations.SQLiteTaskTransactionOperations.insert_reminder",
                side_effect=RuntimeError("reminder unavailable"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.prepaid.create(self.command, expected_revision=1)
        self.assertEqual(self.prepaid.list()["items"], [])
        self.assertEqual(
            self.finance.rent_ledger_revision(self.lease["id"])["rentLedgerRevision"], 1
        )
        validate_latest_schema(self.workspace.paths.database)

    def test_stale_and_changed_reuse_do_not_mutate_checks_or_ledger(self):
        with self.assertRaises(FinanceConflictError) as stale:
            self.prepaid.create(self.command, expected_revision=0)
        self.assertEqual(stale.exception.details["currentRevision"], 1)
        first = self.prepaid.create(self.command, expected_revision=1)
        with self.assertRaises(FinanceConflictError):
            self.prepaid.create(
                replace(self.command, masked_reference="Check •••• 9999"), expected_revision=1
            )
        with self.assertRaises(FinanceValidationError):
            self.prepaid.create(self.command, expected_revision=True)
        with self.assertRaises(TypeError):
            self.prepaid.create(self.command)
        self.assertEqual(self.prepaid.create(self.command, expected_revision=1), first)
        self.assertEqual(
            self.finance.rent_ledger_revision(self.lease["id"])["rentLedgerRevision"], 2
        )
        validate_latest_schema(self.workspace.paths.database)

    @fast_backup_encryption()
    def test_replacement_receipts_and_tasks_survive_encrypted_restore(self):
        first = self.prepaid.create(self.command, expected_revision=1)
        void_command = PrepaidCheckTransitionCommand(str(uuid4()), True, "Spoiled check")
        voided = self.prepaid.void(first["id"], void_command, expected_revision=2)
        replacement_command = replace(
            self.command, idempotency_key=str(uuid4()), masked_reference="Check •••• 5678"
        )
        replacement = self.prepaid.replace(
            first["id"],
            replacement_command,
            expected_revision=3,
            confirmed=True,
            reason="Corrected check received",
        )
        self.assertEqual(self.prepaid.void(first["id"], void_command, expected_revision=2), voided)
        self.assertEqual(
            self.prepaid.replace(
                first["id"],
                replacement_command,
                expected_revision=3,
                confirmed=True,
                reason="Corrected check received",
            ),
            replacement,
        )

        def recorder(database):
            return AuditRecorder(SQLiteAuditRepository(database))

        backups = BackupService(self.workspace, recorder(self.workspace.paths.database), recorder)
        archive = backups.create_backup(
            "a sufficiently long backup passphrase",
            output_path=Path(self.temp.name) / "prepaid.epm-backup",
        )
        target = Path(self.temp.name) / "restored-prepaid"
        backups.restore(archive.archive_path, "a sufficiently long backup passphrase", target)
        database = target / "database" / "property-management.sqlite"
        validate_latest_schema(database)
        restored = create_sqlite_engine(database)
        try:
            with (
                self.prepaid.unit_of_work.engine.connect() as source,
                restored.connect() as destination,
            ):
                for table, order in (
                    ("finance_command_operations", "sequence"),
                    ("finance_command_revisions", "scope_id"),
                    ("prepaid_check_operations", "id"),
                    ("prepaid_checks", "id"),
                    ("tasks", "id"),
                    ("task_reminders", "id"),
                ):
                    query = f"SELECT * FROM {table} ORDER BY {order}"
                    self.assertEqual(
                        source.exec_driver_sql(query).all(),
                        destination.exec_driver_sql(query).all(),
                    )
                query = (
                    "SELECT response_json FROM finance_command_operations WHERE idempotency_key=?"
                )
                self.assertEqual(
                    json.loads(
                        destination.exec_driver_sql(
                            query, (replacement_command.idempotency_key,)
                        ).scalar_one()
                    ),
                    replacement,
                )
        finally:
            restored.dispose()
