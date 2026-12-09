"""Round-trip hardening: Files command history vs workspace validation.

The files validator reconstructs every retained upload/archive_link
command receipt exactly — canonical JSON, fingerprints, audit snapshots,
and one correlated audit per entity/action — but the module tests never
ran it over a command-written history. This test drives the command
entry points and validates after each step.
"""

from __future__ import annotations

from datetime import UTC, datetime
import unittest
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.bootstrap.file_link_policies import build_file_link_policy_registry
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.files.application.service import FileService
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.files.tests import test_files as fixtures
from app.modules.finance.application.expense_service import ExpenseService
from app.modules.finance.domain.expense_models import ExpenseCreateCommand
from app.modules.finance.infrastructure.expense_unit_of_work import SQLiteExpenseUnitOfWork
from app.modules.finance.tests.commands import expense_command
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.portfolio.application.service import (
    OwnershipInput,
    PortfolioService,
    PropertyCreateCommand,
)
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import SQLitePortfolioUnitOfWork
from app.modules.portfolio.tests.commands import inventory_command
from app.modules.vendors.infrastructure.context_reader import SQLiteProviderContextReader
from app.platform.product_migrations import validate_latest_schema


class FileValidationRoundtripTests(unittest.TestCase):
    def setUp(self) -> None:
        self._base = fixtures.FileStoreTests()
        self._base.setUp()
        self.addCleanup(self._base.doCleanups)

    def __getattr__(self, name: str):
        if "_base" not in self.__dict__:
            raise AttributeError(name)
        return getattr(self._base, name)

    def real_files(self) -> FileService:
        # The module fixture wires a stub expense validator that only
        # accepts a fake expense ID, while full workspace validation uses
        # the real policy registry. Build a production-wired service for
        # this test only, leaving the inherited fixture untouched.
        return FileService(
            self.service,
            FilesystemContentStore(self.service.paths.files),
            SQLiteFileUnitOfWork(self.service.paths.database, AuditRecorder(self.audit)),
            link_validators=tuple(
                {id(v): v for v in build_file_link_policy_registry().as_mapping().values()}.values()
            ),
        )

    def validate(self) -> None:
        validate_latest_schema(self.service.paths.database)

    def expense_id(self) -> str:
        database = self.service.paths.database
        recorder = AuditRecorder(self.audit)
        party_operations = SQLitePartyOperations(database)
        portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(database, recorder, party_operations=party_operations),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        property_record = inventory_command(
            portfolio,
            "create_property",
            PropertyCreateCommand(
                "Files round-trip home",
                "1 Main Street",
                "Portland",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="OR",
            ),
        )
        expenses = ExpenseService(
            SQLiteExpenseUnitOfWork(
                database,
                recorder,
                SQLitePortfolioContextReader(),
                SQLiteProviderContextReader(),
                party_operations,
                SQLiteFileLinkReader(),
            ),
            now=lambda: datetime.now(UTC),
        )
        expense = expense_command(
            expenses,
            "record_expense",
            ExpenseCreateCommand(
                idempotency_key=str(uuid4()),
                property_id=property_record.id,
                space_id=None,
                category_id=expenses.list_categories()[0]["id"],
                paid_by_kind="local_operator",
                paid_on=datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat(),
                amount="42.00",
                currency_code="USD",
                description="Repair supply",
                payee_name="Local hardware",
            ),
        )
        return expense["id"]

    def test_upload_and_archive_link_commands_survive_workspace_validation(self) -> None:
        expense_id = self.expense_id()
        files = self.real_files()
        uploaded = files.upload(
            self.source,
            "receipt.pdf",
            "application/pdf",
            entity_type="expense",
            entity_id=expense_id,
            purpose="receipt",
            idempotency_key=str(uuid4()),
        )
        self.validate()
        link_id = uploaded["links"][0]["id"]

        # A second upload of the same content under a new key creates its
        # own record and link; both histories must validate together.
        second = files.upload(
            self.source,
            "receipt.pdf",
            "application/pdf",
            entity_type="expense",
            entity_id=expense_id,
            purpose="receipt",
            idempotency_key=str(uuid4()),
        )
        self.validate()
        second_link_id = second["links"][0]["id"]

        archived = files.archive_command(
            link_id,
            confirmed=True,
            reason="Attached to the wrong expense.",
            expected_revision=1,
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(archived["id"], link_id)
        self.validate()

        files.archive_command(
            second_link_id,
            confirmed=True,
            reason="Round-trip cleanup.",
            expected_revision=1,
            idempotency_key=str(uuid4()),
        )
        self.validate()
