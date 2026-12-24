from __future__ import annotations

from app.modules.portfolio.tests.commands import inventory_command

import json
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from app.platform.testing_client import LocalApiClient as TestClient
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError

from app.bootstrap.api import create_app
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.application.service import FileError, FileService
from app.modules.files.infrastructure.content_store import FilesystemContentStore
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.files.infrastructure.sqlite_repository import SQLiteFileUnitOfWork
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.leases.application.file_links import LeaseFileLinkValidator
from app.modules.leases.application.ports import LeaseConflictError
from app.modules.leases.tests.commands import lease_command, termination_case
from app.modules.leases.application.service import (
    LeaseCreateCommand,
    LeaseError,
    LeasePatchCommand,
    LeaseService,
    ParticipantCommand,
    RenewalCommand,
    TermCommand,
    TerminationCaseCommand,
    TerminationProposalCommand,
)
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.infrastructure.schema_validation import (
    _normalise,
    validate_lease_data,
    validate_lease_structure,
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
from app.modules.portfolio.application.source_timeline import SourceTimelineChangeSet
from app.modules.portfolio.domain.models import SpaceOccupancyPeriod
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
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
from app.platform.migration_errors import MigrationSchemaError
from app.platform.product_migrations import validate_latest_schema


class LeaseTerminationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        config_path = root / "config.json"
        config_path.write_text(
            json.dumps({"localWorkspacePath": str(root / "workspace")}), encoding="utf-8"
        )
        self.workspace = WorkspaceService(LocalConfig(config_path, root / "workspace"))
        self.workspace.initialize()
        audit = SQLiteAuditRepository(self.workspace.paths.database)
        recorder = AuditRecorder(audit)
        self.portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(self.workspace.paths.database, recorder),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
        )
        property_record = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Relocation home",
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
        self.tenants = TenantService(
            SQLiteTenantUnitOfWork(
                self.workspace.paths.database,
                recorder,
                SQLiteLeaseParticipationGuard(),
                SQLitePartyOperations(self.workspace.paths.database),
                SQLitePartyReadOperations(SQLitePartyOperations(self.workspace.paths.database)),
            ),
            SharedPartyFactory(),
        )
        tenant = self.tenants.create(
            TenantCreateCommand(
                "individual",
                "Relocating Tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        self.tenant_id = tenant["id"]
        self.audit = audit
        self.service = LeaseService(
            SQLiteLeaseUnitOfWork(
                self.workspace.paths.database,
                recorder,
                SQLiteTenantProfileAvailability(),
                SQLitePortfolioLeaseOperations(self.workspace.paths.database),
                SQLiteInspectionContextReader(),
                file_link_reader=SQLiteFileLinkReader(),
            )
        )
        today = date.today()
        self.lease = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                self.space_id,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        self._execute_revision = self.portfolio.get_space_status(self.space_id)["revision"]
        self._execute_key = str(uuid4())
        self.lease = lease_command(
            self.service,
            "execute",
            self.lease["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self._execute_revision,
            idempotency_key=self._execute_key,
        )

    def test_signing_checks_batch_twenty_participants(self):
        from sqlalchemy import event

        engine = self.service.unit_of_work.engine
        statements = []

        def count(*args):
            statements.append(args[2])

        event.listen(engine, "before_cursor_execute", count)
        self.addCleanup(event.remove, engine, "before_cursor_execute", count)

        def run(tx):
            lease = tx.lease(self.lease["id"])
            person = tx.participants(lease.id)[0]

            def check(n):
                participants = [person] + [
                    replace(person, tenant_party_id=str(i)) for i in range(n - 1)
                ]
                with patch.object(tx, "participants", return_value=participants):
                    statements.clear()
                    checks = list(self.service._signing_checks(tx, lease))
                    if n > 1:
                        self.assertEqual(checks[0][0], "inactive_tenant")
                        self.assertEqual(len(checks[0][2]), n - 1)
                    return len(statements)

            self.assertEqual(check(1), check(20))

        self.service.unit_of_work.read(run)

    def _exercise_renewal(self):
        original_id = self.lease["id"]
        boundary = date.fromisoformat(self.lease["contractEndsOn"])
        option = lease_command(
            self.service, "add_renewal_option", original_id, RenewalCommand(boundary)
        )["renewalOptions"][0]
        lease_command(
            self.service,
            "decide_renewal_option",
            original_id,
            option["id"],
            status="exercised",
            decided_on=date.today(),
        )
        return option, LeaseCreateCommand(
            self.space_id,
            "residential",
            boundary,
            None,
            boundary,
            TermCommand(210_000, "USD", "monthly", 1, 200_000),
            (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            predecessor_lease_id=original_id,
            renewal_option_id=option["id"],
        )

    def test_renewal_decision_correction_preserves_the_offer_and_original_receipt(self):
        option, _ = self._exercise_renewal()
        original = self.service.get(self.lease["id"])
        corrected = lease_command(
            self.service,
            "decide_renewal_option",
            original["id"],
            option["id"],
            status="declined",
            decided_on=date.today(),
            correct_decision=True,
            notes="Corrected the recorded outcome",
        )
        self.assertEqual(corrected["renewalOptions"][0]["status"], "declined")
        self.assertEqual(original["renewalOptions"][0]["status"], "exercised")
        self.assertEqual(corrected["renewalOptions"][0]["notes"], option["notes"])
        readiness = self.service.action_readiness(original["id"])
        self.assertEqual(
            readiness["renewalDecisionNotes"][option["id"]], "Corrected the recorded outcome"
        )
        history = self.audit.history("lease_renewal_option", option["id"])
        self.assertTrue(
            any(event.reason == "lease_renewal_decision_corrected" for event in history)
        )

    @fast_backup_encryption()
    def test_late_continuous_renewal_and_actual_successor_move_out(self):
        _, command = self._exercise_renewal()
        original_id = self.lease["id"]
        successor = lease_command(self.service, "create", command)
        successor_id = successor["id"]
        boundary = date.fromisoformat(command.occupancy_starts_on)
        move_out = boundary + timedelta(days=1)
        request = self._timeline_kwargs()
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=move_out.isoformat(),
        ):
            readiness = self.service.action_readiness(successor_id)
            self.assertEqual(readiness["continuityStartsOn"], boundary.isoformat())
            result = lease_command(
                self.service,
                "execute",
                successor_id,
                executed_on=boundary,
                confirmed=True,
                **request,
            )
            self.assertEqual(
                result,
                lease_command(
                    self.service,
                    "execute",
                    successor_id,
                    executed_on=boundary,
                    confirmed=True,
                    **request,
                ),
            )
            lease_command(
                self.service,
                "end",
                successor_id,
                actual_move_out_on=move_out,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            prior_readiness = self.service.action_readiness(original_id)
        self.assertTrue(prior_readiness["successor"]["continuous"])
        self.assertEqual(prior_readiness["successor"]["status"], "ended")
        self.assertIsNone(self.service.get(original_id)["actualMoveOutOn"])
        periods = self.service.unit_of_work.read(lambda tx: tx.occupancy_periods(self.space_id))
        prior = next(
            p for p in periods if p.source_id == original_id and p.occupancy_status == "occupied"
        )
        following = next(
            p for p in periods if p.source_id == successor_id and p.occupancy_status == "occupied"
        )
        self.assertEqual(prior.ends_on, following.starts_on)
        self.assertEqual(following.ends_on, move_out.isoformat())
        archive = Path(self.temp.name) / "renewal.epm-backup"
        restored_root = Path(self.temp.name) / "restored-renewal"
        passphrase = "a sufficiently long test passphrase"
        backups = BackupService(
            self.workspace,
            AuditRecorder(self.audit),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        backups.create_backup(passphrase, output_path=archive)
        backups.restore(archive, passphrase, restored_root)
        restored_database = restored_root / "database" / "property-management.sqlite"
        validate_latest_schema(restored_database)
        with sqlite3.connect(restored_database) as connection:
            restored_intervals = connection.execute(
                """
                SELECT source_id, starts_on, ends_on FROM space_occupancy_periods
                WHERE space_id = ? AND source_id IN (?, ?) AND occupancy_status = 'occupied'
                AND record_state = 'valid' ORDER BY starts_on
                """,
                (self.space_id, original_id, successor_id),
            ).fetchall()
            self.assertEqual(
                restored_intervals,
                [
                    (original_id, prior.starts_on, prior.ends_on),
                    (successor_id, following.starts_on, following.ends_on),
                ],
            )
            receipt = connection.execute(
                "SELECT response_json FROM lease_command_operations WHERE id = ?",
                (result["operationId"],),
            ).fetchone()
            self.assertEqual(json.loads(receipt[0]), result)

    def test_renewal_after_recorded_vacancy_creates_a_new_occupancy_period(self):
        _, command = self._exercise_renewal()
        moved_out = date.fromisoformat(command.occupancy_starts_on)
        other = self.tenants.create(
            TenantCreateCommand(
                "individual",
                "New tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "NEW1"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        command = replace(
            command, participants=(ParticipantCommand(other["id"], "primary_tenant"),)
        )
        start = moved_out + timedelta(days=2)
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=(start + timedelta(days=1)).isoformat(),
        ):
            lease_command(
                self.service,
                "end",
                self.lease["id"],
                actual_move_out_on=moved_out,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            next_lease = lease_command(
                self.service,
                "create",
                replace(command, contract_starts_on=start, occupancy_starts_on=start),
            )
            readiness = self.service.action_readiness(next_lease["id"])
            self.assertIsNone(readiness["existingBlocker"])
            self.assertEqual(readiness["existingOccupancy"]["status"], "vacant")
            lease_command(
                self.service,
                "execute",
                next_lease["id"],
                executed_on=start,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        readiness = self.service.action_readiness(self.lease["id"])
        self.assertFalse(readiness["successor"]["continuous"])
        with self.service.unit_of_work.engine.connect() as conn:
            self.assertFalse(
                SQLiteLeaseContextReader().allows_deposit_carryover(
                    conn, self.lease["id"], next_lease["id"]
                )
            )
        self.assertEqual(
            self.service.get(self.lease["id"])["actualMoveOutOn"], moved_out.isoformat()
        )

    def test_backdated_non_renewal_lease_executes_after_ended_lease_vacancy(self):
        moved_out = date.fromisoformat(self.lease["contractEndsOn"]) + timedelta(days=2)
        other = self.tenants.create(
            TenantCreateCommand(
                "individual",
                "Subsequent Historical Tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "HIST"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )
        start = moved_out + timedelta(days=5)
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=(start + timedelta(days=10)).isoformat(),
        ):
            lease_command(
                self.service,
                "end",
                self.lease["id"],
                actual_move_out_on=moved_out,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            subsequent = lease_command(
                self.service,
                "create",
                LeaseCreateCommand(
                    self.lease["spaceId"],
                    "residential",
                    start,
                    start + timedelta(days=180),
                    start,
                    TermCommand(150_000, "USD", "monthly", 1, 150_000),
                    (ParticipantCommand(other["id"], "primary_tenant"),),
                ),
            )
            readiness = self.service.action_readiness(subsequent["id"])
            self.assertIsNone(readiness["existingBlocker"])
            self.assertEqual(readiness["existingOccupancy"]["status"], "vacant")
            self.assertEqual(readiness["existingOccupancy"]["startsOn"], moved_out.isoformat())
            executed = lease_command(
                self.service,
                "execute",
                subsequent["id"],
                executed_on=start,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        self.assertEqual(executed["status"], "executed")
        self.assertTrue(executed["recordedAfterMoveIn"])

    def test_voided_renewal_attempts_release_the_original_successor_slot(self):
        _, command = self._exercise_renewal()
        first = lease_command(self.service, "create", command)
        lease_command(
            self.service,
            "void",
            first["id"],
            confirmed=True,
            **self._timeline_kwargs(),
        )
        second = lease_command(self.service, "create", command)
        lease_command(
            self.service,
            "execute",
            second["id"],
            executed_on=date.today(),
            confirmed=True,
            **self._timeline_kwargs(),
        )
        lease_command(
            self.service,
            "void",
            second["id"],
            confirmed=True,
            **self._timeline_kwargs(),
        )
        third = lease_command(self.service, "create", command)
        readiness = self.service.action_readiness(self.lease["id"])
        self.assertEqual(readiness["successor"]["id"], third["id"])
        self.assertEqual(
            {attempt["id"] for attempt in readiness["voidedSuccessors"]},
            {first["id"], second["id"]},
        )
        with self.assertRaisesRegex(LeaseConflictError, "already has a successor"):
            lease_command(self.service, "create", command)

    def test_signed_successor_conflicts_with_termination_acceptance(self):
        _, command = self._exercise_renewal()
        original_id = self.lease["id"]
        today = date.today()
        exit_day = date.fromisoformat(command.occupancy_starts_on) - timedelta(days=1)
        case = lease_command(
            self.service,
            "create_termination_case",
            original_id,
            TerminationCaseCommand("mutual", today, exit_day, exit_day),
        )
        proposed = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(exit_day, exit_day),
        )
        next_lease = lease_command(self.service, "create", command)
        lease_command(
            self.service,
            "execute",
            next_lease["id"],
            executed_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        with self.assertRaisesRegex(LeaseConflictError, "A signed successor"):
            lease_command(
                self.service,
                "accept_termination_proposal",
                case["id"],
                proposed["proposals"][0]["id"],
                accepted_on=today,
                confirmed=True,
            )
        self.assertEqual(termination_case(self.service, case["id"])["status"], "proposed")

    def _new_draft(self, *, starts_on: date | None = None) -> dict[str, object]:
        start = starts_on or date.today()
        return lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                self.space_id,
                "residential",
                start,
                start + timedelta(days=365),
                start,
                TermCommand(210_000, "USD", "monthly", 1, 210_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )

    def _timeline_kwargs(self) -> dict[str, object]:
        return {
            "expected_revision": self.portfolio.get_space_status(self.space_id)["revision"],
            "idempotency_key": str(uuid4()),
        }

    def _source_change(
        self,
        *,
        replacements,
        inserts=(),
        action,
        expected_revision,
        idempotency_key,
        committed_at: str | None = None,
    ):
        return SourceTimelineChangeSet(
            space_id=self.space_id,
            replacements=tuple(replacements),
            inserts=tuple(inserts),
            source_kind="lease",
            source_id=self.lease["id"],
            action=action,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            correlation_id="correlation",
            committed_at=committed_at or f"{date.today().isoformat()}T12:00:00+00:00",
            request_context={"action": action},
        )

    def test_lease_source_timeline_is_replayable_and_advances_one_revision(self) -> None:
        """Lease-owned timeline writes share one revisioned portfolio operation."""
        before = self.portfolio.get_space_status(self.space_id)
        key = "lease-source-timeline-replay"

        def apply(tx):
            period = next(
                item
                for item in tx.occupancy_periods(self.space_id)
                if item.source_kind == "lease" and item.source_id == self.lease["id"]
            )
            changed = replace(period, note="Lease timeline source operation")
            return tx.apply_source_timeline(
                self._source_change(
                    replacements=(changed,),
                    action="test",
                    expected_revision=before["revision"],
                    idempotency_key=key,
                )
            )

        today = date.today().isoformat()
        first = self.service.unit_of_work.write(apply)
        self.assertEqual(first["revision"], before["revision"] + 1)
        self.assertEqual(first["updatedAt"], f"{today}T12:00:00+00:00")
        replay = self.service.unit_of_work.write(apply)
        self.assertEqual(replay, first)
        self.assertEqual(
            self.portfolio.get_space_status(self.space_id)["revision"], first["revision"]
        )

        def changed_reuse(tx):
            period = next(
                item
                for item in tx.occupancy_periods(self.space_id)
                if item.source_kind == "lease" and item.source_id == self.lease["id"]
            )
            return tx.apply_source_timeline(
                self._source_change(
                    replacements=(replace(period, note="Changed request"),),
                    action="test",
                    expected_revision=first["revision"],
                    idempotency_key=key,
                    committed_at=f"{today}T12:05:00+00:00",
                )
            )

        with self.assertRaises(LeaseConflictError):
            self.service.unit_of_work.write(changed_reuse)

    def test_execute_records_post_mutation_inspection_attention_and_replays_it(self) -> None:
        self.assertEqual(
            self.lease["inspectionAttention"],
            {
                "preMoveIn": "due",
                "postMoveOut": "not_due",
            },
        )
        replay = lease_command(
            self.service,
            "execute",
            self.lease["id"],
            executed_on=date.today(),
            confirmed=True,
            expected_revision=self._execute_revision,
            idempotency_key=self._execute_key,
        )
        self.assertEqual(replay, self.lease)

    def test_lease_source_timeline_rejects_stale_or_invalid_timeline_before_writing(self) -> None:
        before = self.portfolio.get_space_status(self.space_id)

        def stale(tx):
            period = next(
                item
                for item in tx.occupancy_periods(self.space_id)
                if item.source_kind == "lease" and item.source_id == self.lease["id"]
            )
            return tx.apply_source_timeline(
                self._source_change(
                    replacements=(period,),
                    action="stale",
                    expected_revision=before["revision"] - 1,
                    idempotency_key="lease-source-stale",
                    committed_at=datetime.now(UTC).isoformat(),
                )
            )

        with self.assertRaises(LeaseConflictError) as stale_error:
            self.service.unit_of_work.write(stale)
        self.assertEqual(stale_error.exception.current_status["revision"], before["revision"])

        def invalid(tx):
            period = next(
                item
                for item in tx.occupancy_periods(self.space_id)
                if item.source_kind == "lease" and item.source_id == self.lease["id"]
            )
            invalid_period = replace(period, ends_on=period.starts_on)
            return tx.apply_source_timeline(
                self._source_change(
                    replacements=(invalid_period,),
                    action="invalid",
                    expected_revision=before["revision"],
                    idempotency_key="lease-source-invalid",
                )
            )

        with self.assertRaises(LeaseConflictError):
            self.service.unit_of_work.write(invalid)
        self.assertEqual(
            self.portfolio.get_space_status(self.space_id)["revision"], before["revision"]
        )

    def test_source_change_set_validates_non_http_concurrency_inputs_and_linkage(self) -> None:
        before = self.portfolio.get_space_status(self.space_id)["revision"]

        def invalid_key(tx):
            period = next(
                item
                for item in tx.occupancy_periods(self.space_id)
                if item.source_kind == "lease" and item.source_id == self.lease["id"]
            )
            return tx.apply_source_timeline(
                self._source_change(
                    replacements=(period,),
                    action="invalid-key",
                    expected_revision=True,
                    idempotency_key=" ",
                )
            )

        with self.assertRaises(LeaseConflictError):
            self.service.unit_of_work.write(invalid_key)

        period = next(
            item
            for item in self.service.unit_of_work.write(
                lambda tx: tx.occupancy_periods(self.space_id)
            )
            if item.source_kind == "lease" and item.source_id == self.lease["id"]
        )
        successor = SpaceOccupancyPeriod(
            str(uuid4()),
            self.space_id,
            "occupied",
            period.starts_on,
            None,
            "valid",
            None,
            "lease",
            self.lease["id"],
            "successor",
            "2025-01-01T12:00:00+00:00",
            None,
            None,
        )
        linked = SourceTimelineChangeSet(
            space_id=self.space_id,
            replacements=(replace(period, superseded_by_id=successor.id),),
            inserts=(successor,),
            source_kind="lease",
            source_id=self.lease["id"],
            action="linkage",
            expected_revision=before,
            idempotency_key="linkage",
            correlation_id="correlation",
            committed_at="2025-01-01T12:00:00+00:00",
            request_context={},
        )
        unlinked = replace(linked, replacements=(replace(period, superseded_by_id=None),))
        self.assertNotEqual(linked.fingerprint(), unlinked.fingerprint())

    def test_execute_close_and_void_each_commit_one_source_revision(self) -> None:
        today = date.today()
        self._move_executed_lease_to_yesterday(contract_ends_on=today)
        before = self.portfolio.get_space_status(self.space_id)["revision"]
        lease_command(
            self.service,
            "end",
            self.lease["id"],
            actual_move_out_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        self.assertEqual(self.portfolio.get_space_status(self.space_id)["revision"], before + 1)

        successor = self._new_draft(starts_on=today + timedelta(days=1))
        executed = lease_command(
            self.service,
            "execute",
            successor["id"],
            executed_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        self.assertEqual(executed["status"], "executed")
        self.assertEqual(self.portfolio.get_space_status(self.space_id)["revision"], before + 2)

        voided = lease_command(
            self.service, "void", successor["id"], confirmed=True, **self._timeline_kwargs()
        )
        self.assertEqual(voided["status"], "void")
        self.assertEqual(self.portfolio.get_space_status(self.space_id)["revision"], before + 3)

    def test_close_replays_the_recorded_operation_before_lifecycle_validation(self) -> None:
        today = date.today()
        self._move_executed_lease_to_yesterday(contract_ends_on=today)
        revision = self.portfolio.get_space_status(self.space_id)["revision"]
        key = str(uuid4())
        first = lease_command(
            self.service,
            "end",
            self.lease["id"],
            actual_move_out_on=today,
            confirmed=True,
            expected_revision=revision,
            idempotency_key=key,
        )
        replay = lease_command(
            self.service,
            "end",
            self.lease["id"],
            actual_move_out_on=today,
            confirmed=True,
            expected_revision=revision,
            idempotency_key=key,
        )
        self.assertEqual(first["inspectionAttention"]["postMoveOut"], "due")
        self.assertEqual(replay, first)
        with self.assertRaises(LeaseConflictError):
            lease_command(
                self.service,
                "end",
                self.lease["id"],
                actual_move_out_on=today + timedelta(days=1),
                confirmed=True,
                expected_revision=revision,
                idempotency_key=key,
            )

    def test_terminate_records_post_mutation_inspection_attention_and_replays_it(self) -> None:
        today = date.today()
        self._move_executed_lease_to_yesterday(contract_ends_on=today + timedelta(days=90))
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today,
                today,
            ),
        )
        proposal = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(today, today),
        )
        lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            proposal["proposals"][0]["id"],
            accepted_on=today,
            confirmed=True,
        )
        revision = self.portfolio.get_space_status(self.space_id)["revision"]
        key = str(uuid4())
        first = lease_command(
            self.service,
            "terminate",
            self.lease["id"],
            actual_move_out_on=today,
            end_reason="early_termination",
            confirmed=True,
            expected_revision=revision,
            idempotency_key=key,
        )
        replay = lease_command(
            self.service,
            "terminate",
            self.lease["id"],
            actual_move_out_on=today,
            end_reason="early_termination",
            confirmed=True,
            expected_revision=revision,
            idempotency_key=key,
        )
        self.assertEqual(first["inspectionAttention"]["postMoveOut"], "due")
        self.assertEqual(replay, first)

    def test_source_timeline_rolls_back_with_the_lease_transaction(self) -> None:
        before = self.portfolio.get_space_status(self.space_id)["revision"]

        def abort_after_source_write(tx):
            period = next(
                item
                for item in tx.occupancy_periods(self.space_id)
                if item.source_kind == "lease" and item.source_id == self.lease["id"]
            )
            tx.apply_source_timeline(
                self._source_change(
                    replacements=(replace(period, note="must roll back"),),
                    action="rollback",
                    expected_revision=before,
                    idempotency_key="lease-source-rollback",
                )
            )
            raise RuntimeError("abort the enclosing lease transaction")

        with self.assertRaisesRegex(RuntimeError, "abort the enclosing"):
            self.service.unit_of_work.write(abort_after_source_write)
        self.assertEqual(self.portfolio.get_space_status(self.space_id)["revision"], before)

    def test_context_reader_returns_raw_lease_facts_with_bounded_batch_reads(self) -> None:
        reader = SQLiteLeaseContextReader()
        term = self.lease["terms"][0]
        draft = self._new_draft()
        draft_term = draft["terms"][0]
        statements = []
        engine = self.service.unit_of_work.engine

        def capture(*args):
            if args[2].lstrip().upper().startswith("SELECT"):
                statements.append(args[2])

        event.listen(engine, "before_cursor_execute", capture)
        try:
            with engine.connect() as connection:
                context = reader.term_context(connection, self.lease["id"], term["id"])
                self.assertEqual(context["lease"]["status"], "executed")
                self.assertEqual(context["term"]["agreed_security_deposit_minor"], 200_000)
                self.assertEqual(context["term"]["currency_code"], "USD")
                self.assertEqual(reader.lease_space_id(connection, self.lease["id"]), self.space_id)
                self.assertTrue(
                    reader.participant_active(
                        connection, self.lease["id"], self.tenant_id, date.today().isoformat()
                    )
                )
                self.assertEqual(
                    reader.participant_ids(connection, self.lease["id"]), {self.tenant_id}
                )
                self.assertIsNone(reader.term_context(connection, "missing", term["id"]))
                self.assertEqual(
                    reader.term_context(connection, draft["id"], draft_term["id"])["lease"][
                        "status"
                    ],
                    "draft",
                )

                start = len(statements)
                contexts = reader.term_contexts(
                    connection,
                    {
                        (self.lease["id"], term["id"]),
                        (draft["id"], draft_term["id"]),
                        ("missing", "missing"),
                    },
                )
                self.assertEqual(
                    set(contexts), {(self.lease["id"], term["id"]), (draft["id"], draft_term["id"])}
                )
                self.assertEqual(len(statements) - start, 3)
        finally:
            event.remove(engine, "before_cursor_execute", capture)

    def test_property_participant_context_requires_occupied_eligible_lease_and_uses_end_exclusive_dates(
        self,
    ) -> None:
        reader = SQLiteLeaseContextReader()
        today = date.today()
        tomorrow = today + timedelta(days=1)
        draft = self._new_draft(starts_on=tomorrow)
        engine = self.service.unit_of_work.engine
        with engine.begin() as connection:
            # A participant's end date is exclusive.
            connection.execute(
                text("UPDATE lease_participants SET ends_on=:end WHERE lease_id=:lease"),
                {"end": tomorrow.isoformat(), "lease": self.lease["id"]},
            )
            self.assertTrue(
                reader.participant_active_for_property(
                    connection, self.tenant_id, self.property_id, self.space_id, today.isoformat()
                )
            )
            # This also isolates the draft lease: its occupancy begins
            # tomorrow, after the executed lease's participant has ended.
            self.assertFalse(
                reader.participant_active_for_property(
                    connection,
                    self.tenant_id,
                    self.property_id,
                    self.space_id,
                    tomorrow.isoformat(),
                )
            )
            # A void lease must never establish reporter eligibility.
            connection.execute(
                text("UPDATE leases SET status='void', executed_on=:executed WHERE id=:lease"),
                {"executed": today.isoformat(), "lease": draft["id"]},
            )
            self.assertFalse(
                reader.participant_active_for_property(
                    connection,
                    self.tenant_id,
                    self.property_id,
                    self.space_id,
                    tomorrow.isoformat(),
                )
            )

            # Terminated leases remain eligible only before actual move-out.
            yesterday = today - timedelta(days=1)
            connection.execute(
                text(
                    "UPDATE leases SET status='terminated', contract_starts_on=:start, occupancy_starts_on=:start, "
                    "actual_move_out_on=:move_out, end_reason='other' WHERE id=:lease"
                ),
                {
                    "start": yesterday.isoformat(),
                    "move_out": today.isoformat(),
                    "lease": self.lease["id"],
                },
            )
            connection.execute(
                text(
                    "UPDATE lease_participants SET starts_on=:start, ends_on=NULL WHERE lease_id=:lease"
                ),
                {"start": yesterday.isoformat(), "lease": self.lease["id"]},
            )
            self.assertTrue(
                reader.participant_active_for_property(
                    connection,
                    self.tenant_id,
                    self.property_id,
                    self.space_id,
                    yesterday.isoformat(),
                )
            )
            self.assertFalse(
                reader.participant_active_for_property(
                    connection, self.tenant_id, self.property_id, self.space_id, today.isoformat()
                )
            )

    def _move_executed_lease_to_yesterday(self, *, contract_ends_on: date) -> None:
        yesterday = date.today() - timedelta(days=1)
        with self.service.unit_of_work.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE leases SET contract_starts_on=:start, contract_ends_on=:end, "
                    "occupancy_starts_on=:start WHERE id=:lease"
                ),
                {
                    "start": yesterday.isoformat(),
                    "end": contract_ends_on.isoformat(),
                    "lease": self.lease["id"],
                },
            )
            connection.execute(
                text(
                    "UPDATE lease_term_versions SET effective_on=:start, ends_on=:end WHERE lease_id=:lease"
                ),
                {
                    "start": yesterday.isoformat(),
                    "end": contract_ends_on.isoformat(),
                    "lease": self.lease["id"],
                },
            )
            connection.execute(
                text(
                    "UPDATE lease_participants SET starts_on=:start, ends_on=:end WHERE lease_id=:lease"
                ),
                {
                    "start": yesterday.isoformat(),
                    "end": contract_ends_on.isoformat(),
                    "lease": self.lease["id"],
                },
            )
            connection.execute(
                text(
                    "UPDATE space_occupancy_periods SET starts_on=:start WHERE source_kind='lease' AND source_id=:lease"
                ),
                {"start": yesterday.isoformat(), "lease": self.lease["id"]},
            )

    def test_accepting_job_relocation_case_does_not_create_vacancy(self) -> None:
        today = date.today()
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today + timedelta(days=45),
                today + timedelta(days=40),
                "Employer is relocating the tenant.",
                "Early termination section",
            ),
        )
        proposal = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(
                today + timedelta(days=45),
                today + timedelta(days=40),
                rent_responsibility_ends_on=today + timedelta(days=45),
                termination_fee_minor=100_000,
                currency_code="USD",
                access_arrangement="24-hour notice",
            ),
        )
        accepted = lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            proposal["proposals"][0]["id"],
            accepted_on=today,
            confirmed=True,
        )
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(self.service.get(self.lease["id"])["status"], "executed")
        self.assertEqual(self.service.get(self.lease["id"])["occupancyState"], "current")
        events = self.audit.history(
            correlation_id=self.audit.history("lease_termination_case", case["id"])[
                -1
            ].correlation_id
        )
        self.assertEqual(
            {event.entity_type for event in events},
            {
                "lease_termination_case",
                "lease_termination_proposal",
                "lease",
                "lease_command_operation",
            },
        )

    def test_normal_end_withdraws_unresolved_termination_and_blocks_later_writes(self):
        service = self.service
        lease_id = self.lease["id"]
        end_on = date.fromisoformat(self.lease["contractEndsOn"])
        today = date.today()
        case = lease_command(
            service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand("mutual", today, end_on, end_on),
        )
        terms = TerminationProposalCommand(end_on, end_on, rent_responsibility_ends_on=today)
        first = lease_command(service, "add_termination_proposal", case["id"], terms)
        proposed = lease_command(service, "add_termination_proposal", case["id"], terms)
        proposal_id = next(p["id"] for p in proposed["proposals"] if p["status"] == "open")
        unchanged = termination_case(service, case["id"])
        request = self._timeline_kwargs()
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=end_on.isoformat(),
        ):
            with self.assertRaises(LeaseConflictError):
                lease_command(
                    service,
                    "end",
                    lease_id,
                    actual_move_out_on=end_on,
                    confirmed=True,
                    expected_revision=request["expected_revision"] + 1,
                )
            self.assertEqual(termination_case(service, case["id"]), unchanged)
            ended = lease_command(
                service, "end", lease_id, actual_move_out_on=end_on, confirmed=True, **request
            )
            self.assertEqual(
                ended,
                lease_command(
                    service, "end", lease_id, actual_move_out_on=end_on, confirmed=True, **request
                ),
            )
        closed = termination_case(service, case["id"])
        self.assertEqual(closed["status"], "withdrawn")
        proposals = {p["id"]: p for p in closed["proposals"]}
        self.assertEqual(proposals[first["proposals"][0]["id"]]["status"], "countered")
        self.assertEqual(proposals[proposal_id]["status"], "withdrawn")
        self.assertEqual(proposals[proposal_id]["decidedOn"], end_on.isoformat())
        case_event = next(
            event
            for event in self.audit.history("lease_termination_case", case["id"])
            if event.reason == "lease_ended"
        )
        proposal_event = next(
            event
            for event in self.audit.history("lease_termination_proposal", proposal_id)
            if event.reason == "lease_ended"
        )
        self.assertEqual(proposal_event.correlation_id, case_event.correlation_id)
        requests = (
            ("add_termination_proposal", (terms,), {}),
            (
                "accept_termination_proposal",
                (proposal_id,),
                {"accepted_on": end_on, "confirmed": True},
            ),
            ("transition_termination_case", (), {"status": "declined"}),
        )
        for action, args, kwargs in requests:
            with (
                self.subTest(action=action),
                self.assertRaisesRegex(LeaseConflictError, "executed lease"),
            ):
                lease_command(service, action, case["id"], *args, **kwargs)
        self.assertEqual(termination_case(service, case["id"]), closed)
        with service.unit_of_work.engine.connect() as connection:
            validate_lease_structure(connection)
            validate_lease_data(connection, service.unit_of_work.portfolio_operations)

    def test_finance_ignores_stale_accepted_terms_on_a_normally_ended_lease(self):
        service = self.service
        lease_id = self.lease["id"]
        term_id = service.get(lease_id)["terms"][0]["id"]
        end_on = date.fromisoformat(self.lease["contractEndsOn"])
        today = date.today()
        case = lease_command(
            service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand("mutual", today, end_on, end_on),
        )
        proposal = lease_command(
            service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(end_on, end_on, rent_responsibility_ends_on=today),
        )
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=end_on.isoformat(),
        ):
            lease_command(
                service,
                "end",
                lease_id,
                actual_move_out_on=end_on,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        with service.unit_of_work.engine.begin() as connection:
            # Recreate the previously possible combination without bypassing the new command guard.
            connection.exec_driver_sql(
                "UPDATE lease_termination_cases SET status='accepted', agreed_termination_on=?, accepted_on=? WHERE id=?",
                (end_on.isoformat(), end_on.isoformat(), case["id"]),
            )
            connection.exec_driver_sql(
                "UPDATE lease_termination_proposals SET status='accepted' WHERE id=?",
                (proposal["proposals"][0]["id"],),
            )
            reader = SQLiteLeaseContextReader()
            self.assertIsNone(reader.rent_responsibility_ends_on(connection, lease_id))
            contexts = reader.term_contexts(connection, [(lease_id, term_id)])
            self.assertIsNone(contexts[(lease_id, term_id)]["rent_responsibility_ends_on"])

    def test_early_move_out_records_vacancy_and_later_termination_reuses_it(self):
        lease_id = self.lease["id"]
        start = date.fromisoformat(self.lease["occupancyStartsOn"])
        actual = start + timedelta(days=30)
        responsibility = start + timedelta(days=60)
        request = self._timeline_kwargs()
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=actual.isoformat(),
        ):
            with self.assertRaises(LeaseConflictError):
                lease_command(
                    self.service,
                    "record_early_move_out",
                    lease_id,
                    confirmed=True,
                    actual_move_out_on=actual,
                    expected_revision=request["expected_revision"] + 1,
                )
            self.assertIsNone(self.service.action_readiness(lease_id)["earlyMoveOutOn"])
            recorded = lease_command(
                self.service,
                "record_early_move_out",
                lease_id,
                actual_move_out_on=actual,
                confirmed=True,
                **request,
            )
            replay = lease_command(
                self.service,
                "record_early_move_out",
                lease_id,
                actual_move_out_on=actual,
                confirmed=True,
                **request,
            )
            self.assertEqual(recorded, replay)
            self.assertEqual(recorded["status"], "executed")
            self.assertIsNone(recorded["actualMoveOutOn"])
            self.assertEqual(recorded["earlyMoveOutOn"], actual.isoformat())
            self.assertEqual(recorded["occupancyState"], "ended")
            self.assertEqual(
                self.service.action_readiness(lease_id)["earlyMoveOutOn"], actual.isoformat()
            )
            periods = self.service.unit_of_work.read(lambda tx: tx.occupancy_periods(self.space_id))
            vacancy = next(
                period
                for period in periods
                if period.source_id == lease_id and period.occupancy_status == "vacant"
            )
            self.assertEqual(vacancy.starts_on, actual.isoformat())
            self.assertEqual(recorded["contractEndsOn"], self.lease["contractEndsOn"])
            self.assertEqual(recorded["terms"], self.lease["terms"])
            with self.assertRaisesRegex(LeaseConflictError, "already recorded"):
                lease_command(
                    self.service,
                    "record_early_move_out",
                    lease_id,
                    actual_move_out_on=actual,
                    confirmed=True,
                    **self._timeline_kwargs(),
                )
            with self.assertRaisesRegex(LeaseConflictError, "Resolve termination"):
                lease_command(
                    self.service,
                    "end",
                    lease_id,
                    actual_move_out_on=actual,
                    confirmed=True,
                    **self._timeline_kwargs(),
                )

            case = lease_command(
                self.service,
                "create_termination_case",
                lease_id,
                TerminationCaseCommand("mutual", start, responsibility, actual),
            )
            proposal = lease_command(
                self.service,
                "add_termination_proposal",
                case["id"],
                TerminationProposalCommand(
                    responsibility, actual, rent_responsibility_ends_on=responsibility
                ),
            )
            lease_command(
                self.service,
                "accept_termination_proposal",
                case["id"],
                proposal["proposals"][0]["id"],
                accepted_on=actual,
                confirmed=True,
            )
            with self.assertRaisesRegex(LeaseConflictError, "first vacant date already recorded"):
                lease_command(
                    self.service,
                    "complete_termination_case",
                    case["id"],
                    actual_move_out_on=actual - timedelta(days=1),
                    confirmed=True,
                    **self._timeline_kwargs(),
                )
            completed = lease_command(
                self.service,
                "complete_termination_case",
                case["id"],
                actual_move_out_on=actual,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            self.assertEqual(completed["status"], "terminated")
            self.assertEqual(completed["actualMoveOutOn"], actual.isoformat())
            self.assertEqual(
                self.service.unit_of_work.read(lambda tx: tx.occupancy_periods(self.space_id)),
                periods,
            )

        validate_latest_schema(self.workspace.paths.database)

    @fast_backup_encryption()
    def test_correct_or_remove_early_vacancy_while_signed(self):
        lease_id = self.lease["id"]
        start = date.fromisoformat(self.lease["occupancyStartsOn"])
        actual = start + timedelta(days=20)
        corrected = actual + timedelta(days=1)
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=corrected.isoformat(),
        ):
            original = lease_command(
                self.service,
                "record_early_move_out",
                lease_id,
                actual_move_out_on=actual,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            request = self._timeline_kwargs()
            result = lease_command(
                self.service,
                "correct_move_out",
                lease_id,
                actual_move_out_on=corrected,
                reason="Correct the vacancy date.",
                confirmed=True,
                **request,
            )
            self.assertEqual(result["earlyMoveOutOn"], corrected.isoformat())
            self.assertEqual(
                result,
                lease_command(
                    self.service,
                    "correct_move_out",
                    lease_id,
                    actual_move_out_on=corrected,
                    reason="Correct the vacancy date.",
                    confirmed=True,
                    **request,
                ),
            )
            self.assertEqual(
                self.service.action_readiness(lease_id)["earlyMoveOutOn"], corrected.isoformat()
            )
            undo = lease_command(
                self.service,
                "correct_move_out",
                lease_id,
                actual_move_out_on=None,
                reason="The tenant never left.",
                confirmed=True,
                **self._timeline_kwargs(),
            )
            self.assertIsNone(undo["earlyMoveOutOn"])
            self.assertIsNone(self.service.action_readiness(lease_id)["earlyMoveOutOn"])
            self.assertEqual(original["earlyMoveOutOn"], actual.isoformat())
            self.assertEqual(self.service.get(lease_id)["status"], "executed")
            lease_command(
                self.service,
                "record_early_move_out",
                lease_id,
                actual_move_out_on=corrected,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        validate_latest_schema(self.workspace.paths.database)
        backups = BackupService(
            self.workspace,
            AuditRecorder(self.audit),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        archive = Path(self.temp.name) / "early-vacancy.epm-backup"
        passphrase = "a sufficiently long test passphrase"
        backups.create_backup(passphrase, output_path=archive)
        restored = Path(self.temp.name) / "early-vacancy-restored"
        backups.restore(archive, passphrase, restored)
        db = restored / "database" / "property-management.sqlite"
        with sqlite3.connect(db) as connection:
            for receipt in (original, result, undo):
                payload = connection.execute(
                    "SELECT response_json FROM lease_command_operations WHERE id=?",
                    (receipt["operationId"],),
                ).fetchone()
                self.assertEqual(
                    json.loads(payload[0])["earlyMoveOutOn"], receipt["earlyMoveOutOn"]
                )

    def test_void_closes_pending_termination_and_refuses_accepted_agreement(self):
        lease_id = self.lease["id"]
        start = date.fromisoformat(self.lease["occupancyStartsOn"])
        end = start + timedelta(days=14)
        case = lease_command(
            self.service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand("mutual", start, end, end),
        )
        first = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(end, end),
        )["proposals"][0]
        lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            first["id"],
            accepted_on=start,
            confirmed=True,
        )
        with self.assertRaisesRegex(LeaseConflictError, "rescission"):
            lease_command(self.service, "void", lease_id, confirmed=True, **self._timeline_kwargs())
        lease_command(
            self.service,
            "transition_termination_case",
            case["id"],
            status="withdrawn",
            operator_notes="Agreement withdrawn before occupancy.",
        )
        pending = lease_command(
            self.service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand("mutual", start, end, end),
        )
        lease_command(
            self.service,
            "add_termination_proposal",
            pending["id"],
            TerminationProposalCommand(end, end),
        )
        lease_command(self.service, "void", lease_id, confirmed=True, **self._timeline_kwargs())
        closed = termination_case(self.service, pending["id"])
        self.assertEqual(closed["status"], "withdrawn")
        self.assertEqual(closed["proposals"][0]["status"], "withdrawn")
        validate_latest_schema(self.workspace.paths.database)

    def test_accepted_end_defaults_rent_and_pending_replacement_can_be_withdrawn(self):
        lease_id = self.lease["id"]
        start = date.fromisoformat(self.lease["occupancyStartsOn"])
        end = start + timedelta(days=30)
        actual = start + timedelta(days=15)
        with self.assertRaisesRegex(LeaseError, "precede the lease start"):
            lease_command(
                self.service,
                "create_termination_case",
                lease_id,
                TerminationCaseCommand("mutual", start, start - timedelta(days=1), actual),
            )
        case = lease_command(
            self.service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand("mutual", start, end, actual),
        )
        first = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(end, actual),
        )["proposals"][0]
        lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            first["id"],
            accepted_on=start,
            confirmed=True,
        )
        next_end = end + timedelta(days=3)
        lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(next_end, actual),
        )
        result = lease_command(
            self.service,
            "transition_termination_case",
            case["id"],
            status="withdraw_replacement",
            operator_notes="The parties kept the original agreement.",
        )
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(
            {proposal["status"] for proposal in result["proposals"]}, {"accepted", "withdrawn"}
        )
        reader = SQLiteLeaseContextReader()
        with self.service.unit_of_work.engine.connect() as connection:
            self.assertEqual(
                reader.rent_responsibility_ends_on(connection, lease_id), end.isoformat()
            )
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=actual.isoformat(),
        ):
            lease_command(
                self.service,
                "complete_termination_case",
                case["id"],
                actual_move_out_on=actual,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        with self.service.unit_of_work.engine.connect() as connection:
            self.assertEqual(
                reader.rent_responsibility_ends_on(connection, lease_id), end.isoformat()
            )
        validate_latest_schema(self.workspace.paths.database)

    def test_fixed_term_can_end_after_earlier_recorded_vacancy_at_expiry(self):
        lease_id = self.lease["id"]
        expiry = date.fromisoformat(self.lease["contractEndsOn"])
        move_out = expiry - timedelta(days=30)
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=move_out.isoformat(),
        ):
            lease_command(
                self.service,
                "record_early_move_out",
                lease_id,
                actual_move_out_on=move_out,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=expiry.isoformat(),
        ):
            successor = self._new_draft(starts_on=expiry)
            readiness = self.service.action_readiness(successor["id"])
            self.assertIn("prior lease is still active", readiness["signingIssues"][0]["message"])
            ended = lease_command(
                self.service,
                "end",
                lease_id,
                actual_move_out_on=move_out,
                confirmed=True,
                **self._timeline_kwargs(),
            )
        self.assertEqual(ended["status"], "ended")
        self.assertEqual(ended["actualMoveOutOn"], move_out.isoformat())
        self.assertEqual(ended["contractEndsOn"], expiry.isoformat())
        validate_latest_schema(self.workspace.paths.database)

    def test_pending_replacement_keeps_accepted_rent_until_acceptance_or_rescission(self):
        service = self.service
        lease_id = self.lease["id"]
        today = date.today()
        first_end = today + timedelta(days=30)
        second_end = today + timedelta(days=45)
        case = lease_command(
            service,
            "create_termination_case",
            lease_id,
            TerminationCaseCommand("mutual", today, first_end, first_end),
        )
        first = lease_command(
            service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(first_end, first_end, rent_responsibility_ends_on=first_end),
        )["proposals"][0]
        lease_command(
            service,
            "accept_termination_proposal",
            case["id"],
            first["id"],
            confirmed=True,
            accepted_on=today,
        )
        pending = lease_command(
            service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(
                second_end, second_end, rent_responsibility_ends_on=second_end
            ),
        )
        self.assertEqual(pending["status"], "accepted")
        replacement_id = next(
            proposal["id"] for proposal in pending["proposals"] if proposal["status"] == "open"
        )
        reader = SQLiteLeaseContextReader()

        def responsibility():
            with service.unit_of_work.engine.connect() as connection:
                return reader.rent_responsibility_ends_on(connection, lease_id)

        self.assertEqual(responsibility(), first_end.isoformat())
        with self.assertRaisesRegex(LeaseError, "cannot be in the future"):
            lease_command(
                service,
                "accept_termination_proposal",
                case["id"],
                replacement_id,
                confirmed=True,
                accepted_on=today + timedelta(days=1),
            )
        key = str(uuid4())

        def accept_replacement():
            return lease_command(
                service,
                "accept_termination_proposal",
                case["id"],
                replacement_id,
                confirmed=True,
                accepted_on=today,
                idempotency_key=key,
            )

        result = accept_replacement()
        self.assertEqual(accept_replacement(), result)
        self.assertEqual(responsibility(), second_end.isoformat())
        self.assertEqual(
            {proposal["id"]: proposal["status"] for proposal in result["proposals"]},
            {first["id"]: "countered", replacement_id: "accepted"},
        )
        with self.assertRaisesRegex(LeaseError, "why the accepted agreement was rescinded"):
            lease_command(service, "transition_termination_case", case["id"], status="withdrawn")
        rescinded = lease_command(
            service,
            "transition_termination_case",
            case["id"],
            status="withdrawn",
            operator_notes="The parties agreed to keep the original lease terms.",
        )
        self.assertEqual(rescinded["status"], "withdrawn")
        self.assertIsNone(responsibility())
        self.assertEqual(service.get(lease_id)["status"], "executed")
        validate_latest_schema(self.workspace.paths.database)

    @fast_backup_encryption()
    def test_correct_completed_move_out_preserves_contract_and_rejects_stale_space(self):
        service = self.service
        lease_id = self.lease["id"]
        expiry = date.fromisoformat(self.lease["contractEndsOn"])
        corrected = expiry + timedelta(days=1)
        with patch(
            "app.modules.leases.application.service._property_today",
            return_value=corrected.isoformat(),
        ):
            lease_command(
                service,
                "end",
                lease_id,
                actual_move_out_on=expiry,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            request = self._timeline_kwargs()
            with self.assertRaises(LeaseConflictError):
                lease_command(
                    service,
                    "correct_move_out",
                    lease_id,
                    actual_move_out_on=corrected,
                    reason="Verified vacancy date",
                    confirmed=True,
                    expected_revision=request["expected_revision"] + 1,
                )
            self.assertEqual(service.get(lease_id)["actualMoveOutOn"], expiry.isoformat())
            result = lease_command(
                service,
                "correct_move_out",
                lease_id,
                actual_move_out_on=corrected,
                reason="Verified vacancy date",
                confirmed=True,
                **request,
            )
            self.assertEqual(
                result,
                lease_command(
                    service,
                    "correct_move_out",
                    lease_id,
                    actual_move_out_on=corrected,
                    reason="Verified vacancy date",
                    confirmed=True,
                    **request,
                ),
            )
            periods = service.unit_of_work.read(lambda tx: tx.occupancy_periods(self.space_id))
            self.assertEqual(result["status"], "ended")
            self.assertEqual(result["contractEndsOn"], expiry.isoformat())
            self.assertEqual(result["actualMoveOutOn"], corrected.isoformat())
            self.assertTrue(
                any(
                    period.source_id == lease_id
                    and period.occupancy_status == "vacant"
                    and period.starts_on == corrected.isoformat()
                    for period in periods
                )
            )
            successor = self._new_draft(starts_on=corrected)
            lease_command(
                service,
                "execute",
                successor["id"],
                executed_on=corrected,
                confirmed=True,
                **self._timeline_kwargs(),
            )
            self.assertIn(
                "later occupancy", service.action_readiness(lease_id)["moveOutCorrectionBlocker"]
            )
            with self.assertRaisesRegex(LeaseConflictError, "later occupancy"):
                lease_command(
                    service,
                    "correct_move_out",
                    lease_id,
                    actual_move_out_on=expiry,
                    reason="Earlier date",
                    confirmed=True,
                    **self._timeline_kwargs(),
                )
        archive = Path(self.temp.name) / "corrected-move-out.epm-backup"
        passphrase = "a sufficiently long test passphrase"
        backups = BackupService(
            self.workspace,
            AuditRecorder(self.audit),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        backups.create_backup(passphrase, output_path=archive)
        restored_root = Path(self.temp.name) / "corrected-move-out-restored"
        backups.restore(archive, passphrase, restored_root)
        restored_db = restored_root / "database" / "property-management.sqlite"
        restored_audit = SQLiteAuditRepository(restored_db)
        self.assertEqual(
            restored_audit.history("lease", lease_id, action="move_out_corrected")[0].reason,
            "Verified vacancy date",
        )
        with service.unit_of_work.engine.connect() as connection:
            original_receipt = connection.exec_driver_sql(
                "SELECT response_json FROM lease_command_operations WHERE id=?",
                (result["operationId"],),
            ).scalar_one()
        with sqlite3.connect(restored_db) as connection:
            restored_receipt = connection.execute(
                "SELECT response_json FROM lease_command_operations WHERE id=?",
                (result["operationId"],),
            ).fetchone()[0]
        self.assertEqual(restored_receipt, original_receipt)

    def test_completed_lease_vacancy_can_be_superseded_by_the_next_lease(self) -> None:
        today = date.today()
        self._move_executed_lease_to_yesterday(contract_ends_on=today)
        ended = lease_command(
            self.service,
            "end",
            self.lease["id"],
            actual_move_out_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        self.assertEqual(ended["status"], "ended")
        successor = self._new_draft(starts_on=today)
        executed = lease_command(
            self.service,
            "execute",
            successor["id"],
            executed_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        self.assertEqual(executed["status"], "executed")
        self.assertEqual(executed["occupancyState"], "current")

    def test_completed_termination_vacancy_can_be_superseded_by_the_next_lease(self) -> None:
        today = date.today()
        self._move_executed_lease_to_yesterday(contract_ends_on=today + timedelta(days=90))
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today,
                today,
            ),
        )
        proposed = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(today, today),
        )
        lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            proposed["proposals"][0]["id"],
            accepted_on=today,
            confirmed=True,
        )
        completed = lease_command(
            self.service,
            "complete_termination_case",
            case["id"],
            actual_move_out_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        self.assertEqual(completed["status"], "terminated")
        successor = self._new_draft(starts_on=today)
        self.assertEqual(
            lease_command(
                self.service,
                "execute",
                successor["id"],
                executed_on=today,
                confirmed=True,
                **self._timeline_kwargs(),
            )["status"],
            "executed",
        )

    def test_execution_rechecks_active_tenant_profiles(self) -> None:
        draft = self._new_draft(starts_on=date.today() + timedelta(days=1))
        # Simulate a concurrent/external lifecycle change after draft validation.
        with self.service.unit_of_work.engine.begin() as connection:
            connection.execute(
                text("UPDATE tenant_profiles SET archived_at=:now WHERE party_id=:party"),
                {"now": "2026-01-01T00:00:00+00:00", "party": self.tenant_id},
            )
        with self.assertRaises(LeaseConflictError):
            lease_command(
                self.service,
                "execute",
                draft["id"],
                executed_on=date.today(),
                confirmed=True,
                **self._timeline_kwargs(),
            )

    def test_draft_date_patch_keeps_the_initial_term_aligned(self) -> None:
        tomorrow = date.today() + timedelta(days=1)
        draft = self._new_draft(starts_on=tomorrow)
        new_end = tomorrow + timedelta(days=400)
        updated = lease_command(
            self.service,
            "patch",
            draft["id"],
            LeasePatchCommand(
                contract_ends_on=new_end,
                supplied_fields=frozenset({"contract_ends_on"}),
            ),
        )
        self.assertEqual(updated["contractEndsOn"], new_end.isoformat())
        self.assertEqual(updated["terms"][0]["endsOn"], new_end.isoformat())

    def test_draft_dates_and_participants_commit_together_and_replay(self):
        draft = self._new_draft(starts_on=date.today() + timedelta(days=1))
        participant = draft["participants"][0]
        start = (date.fromisoformat(draft["contractStartsOn"]) + timedelta(days=7)).isoformat()
        end = (date.fromisoformat(start) + timedelta(days=365)).isoformat()
        dates = {
            "contract_starts_on": start,
            "contract_ends_on": end,
            "occupancy_starts_on": start,
        }
        revision = draft["leaseRevision"]
        key = str(uuid4())
        with self.assertRaises(LeaseError):
            self.service.patch(
                draft["id"],
                LeasePatchCommand(**dates, supplied_fields=frozenset(dates)),
                expected_revision=revision,
                idempotency_key=key,
            )
        self.assertEqual(self.service.get(draft["id"])["leaseRevision"], revision)
        command = LeasePatchCommand(
            **dates,
            supplied_fields=frozenset(dates),
            participant_dates=(
                {"participantId": participant["id"], "startsOn": start, "endsOn": end},
            ),
        )
        result = self.service.patch(
            draft["id"], command, expected_revision=revision, idempotency_key=key
        )
        self.assertEqual(result["leaseRevision"], revision + 1)
        self.assertEqual(result["terms"][0]["id"], draft["terms"][0]["id"])
        self.assertEqual(result["terms"][0]["effectiveOn"], start)
        self.assertEqual(result["participants"][0]["id"], participant["id"])
        self.assertEqual(result["participants"][0]["endsOn"], end)
        self.assertEqual(
            self.service.patch(
                draft["id"], command, expected_revision=revision, idempotency_key=key
            ),
            result,
        )

    def test_contract_and_renewal_due_filters_are_available(self) -> None:
        today = date.today()
        due = today + timedelta(days=10)
        lease_command(
            self.service,
            "add_renewal_option",
            self.lease["id"],
            RenewalCommand(
                today + timedelta(days=365),
                response_due_on=due,
            ),
        )
        self.assertEqual(
            self.service.list(contract_start_from=today), [self.service.get(self.lease["id"])]
        )
        self.assertEqual(self.service.list(renewal_due_on_or_before=due - timedelta(days=1)), [])
        self.assertEqual(
            [item["id"] for item in self.service.list(renewal_due_on_or_before=due)],
            [self.lease["id"]],
        )

    def test_term_command_requires_positive_integer_rent_and_ascii_uppercase_currency(self) -> None:
        invalid_rents = (True, 1.0, "100", 0, -1)
        for rent in invalid_rents:
            with self.subTest(rent=rent), self.assertRaises(ValueError):
                TermCommand(rent, "USD", "monthly", 1, 0)
        for currency in ("usd", "US1", "UŠD", "US$"):
            with self.subTest(currency=currency), self.assertRaises(ValueError):
                TermCommand(1, currency, "monthly", 1, 0)

    def test_term_schema_rejects_zero_rent_and_noncanonical_currency(self) -> None:
        for assignment in (
            ("base_rent_minor", 0),
            ("base_rent_minor", 1.5),
            ("currency_code", "usd"),
            ("currency_code", "US1"),
        ):
            column, value = assignment
            with self.subTest(column=column, value=value), self.assertRaises(IntegrityError):
                with self.service.unit_of_work.engine.begin() as connection:
                    connection.execute(
                        text(
                            f"UPDATE lease_term_versions SET {column}=:value WHERE lease_id=:lease"
                        ),
                        {"value": value, "lease": self.lease["id"]},
                    )

    def test_lease_api_rejects_noncanonical_term_values_at_request_boundary(self) -> None:
        config = Path(self.temp.name) / "lease-term-api.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}),
            encoding="utf-8",
        )
        payload = {
            "spaceId": self.space_id,
            "leaseKind": "residential",
            "contractStartsOn": date.today().isoformat(),
            "contractEndsOn": (date.today() + timedelta(days=365)).isoformat(),
            "occupancyStartsOn": date.today().isoformat(),
            "participants": [
                {"tenantPartyId": self.tenant_id, "participantRole": "primary_tenant"}
            ],
            "initialTerm": {
                "baseRentMinor": 0,
                "currencyCode": "USD",
                "paymentFrequency": "monthly",
                "paymentDueDay": 1,
                "agreedSecurityDepositMinor": 0,
            },
        }
        with TestClient(create_app(config)) as client:
            self.assertEqual(client.post("/api/leases", json=payload).status_code, 422)
            payload["initialTerm"]["baseRentMinor"] = 1
            payload["initialTerm"]["currencyCode"] = "usd"
            self.assertEqual(client.post("/api/leases", json=payload).status_code, 422)

    def test_termination_proposal_currency_is_strict_at_every_boundary(self) -> None:
        today = date.today()
        for currency in ("usd", "UŠD", "US1", "US$"):
            with self.subTest(currency=currency), self.assertRaises(ValueError):
                TerminationProposalCommand(
                    today, today, termination_fee_minor=1, currency_code=currency
                )
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today + timedelta(days=30),
                today + timedelta(days=30),
            ),
        )
        proposal = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(
                today + timedelta(days=30),
                today + timedelta(days=30),
                termination_fee_minor=1,
                currency_code="USD",
            ),
        )
        proposal_id = proposal["proposals"][0]["id"]
        for currency in ("usd", "UŠD", "US1", "US$"):
            with self.subTest(database_currency=currency), self.assertRaises(IntegrityError):
                with self.service.unit_of_work.engine.begin() as connection:
                    connection.execute(
                        text(
                            "UPDATE lease_termination_proposals SET currency_code=:currency WHERE id=:id"
                        ),
                        {"currency": currency, "id": proposal_id},
                    )
        config = Path(self.temp.name) / "termination-currency-api.json"
        config.write_text(
            json.dumps({"localWorkspacePath": str(self.workspace.paths.root)}), encoding="utf-8"
        )
        with TestClient(create_app(config)) as client:
            response = client.post(
                f"/api/termination-cases/{case['id']}/proposals",
                json={
                    "proposedTerminationOn": (today + timedelta(days=30)).isoformat(),
                    "expectedMoveOutOn": (today + timedelta(days=30)).isoformat(),
                    "terminationFeeMinor": 1,
                    "currencyCode": "usd",
                },
            )
            self.assertEqual(response.status_code, 422)

    def test_schema_normalization_preserves_case_sensitive_glob_literals(self) -> None:
        upper = _normalise("length(currency_code) = 3 AND currency_code GLOB '[A-Z][A-Z][A-Z]'")
        lower = _normalise("length(currency_code) = 3 AND currency_code GLOB '[a-z][a-z][a-z]'")
        self.assertNotEqual(upper, lower)

    def test_schema_validator_rejects_a_lowercase_currency_glob(self) -> None:
        with self.service.unit_of_work.engine.connect() as connection:
            base = inspect(connection)

            class LowercaseGlobInspector:
                def __getattr__(self, name):
                    return getattr(base, name)

                def get_check_constraints(self, table_name, **kwargs):
                    checks = base.get_check_constraints(table_name, **kwargs)
                    if table_name != "lease_term_versions":
                        return checks
                    return [
                        {
                            **check,
                            "sqltext": (check.get("sqltext") or "").replace(
                                "[A-Z][A-Z][A-Z]", "[a-z][a-z][a-z]"
                            ),
                        }
                        for check in checks
                    ]

            with (
                patch(
                    "app.modules.leases.infrastructure.schema_validation.inspect",
                    return_value=LowercaseGlobInspector(),
                ),
                self.assertRaises(MigrationSchemaError),
            ):
                validate_lease_structure(connection)
                validate_lease_data(connection, self.service.unit_of_work.portfolio_operations)

    def test_ordinary_end_rejects_early_move_out(self) -> None:
        tomorrow = date.today() + timedelta(days=1)
        self._move_executed_lease_to_yesterday(contract_ends_on=tomorrow)
        with self.assertRaises(LeaseConflictError):
            lease_command(
                self.service,
                "end",
                self.lease["id"],
                actual_move_out_on=date.today(),
                confirmed=True,
                **self._timeline_kwargs(),
            )

    def test_termination_case_review_and_decline_close_open_proposals(self) -> None:
        today = date.today()
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today + timedelta(days=30),
                today + timedelta(days=30),
            ),
        )
        reviewed = lease_command(
            self.service, "transition_termination_case", case["id"], status="under_review"
        )
        self.assertEqual(reviewed["status"], "under_review")
        lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(
                today + timedelta(days=30),
                today + timedelta(days=30),
            ),
        )
        declined = lease_command(
            self.service,
            "transition_termination_case",
            case["id"],
            status="declined",
            operator_notes="Request declined after review.",
        )
        self.assertEqual(declined["status"], "declined")
        self.assertEqual(declined["proposals"][0]["status"], "rejected")

    def test_termination_reason_must_match_the_accepted_case(self) -> None:
        today = date.today()
        self._move_executed_lease_to_yesterday(contract_ends_on=today + timedelta(days=90))
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today,
                today,
            ),
        )
        proposal = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(today, today),
        )
        lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            proposal["proposals"][0]["id"],
            accepted_on=today,
            confirmed=True,
        )
        with self.assertRaises(LeaseConflictError):
            lease_command(
                self.service,
                "terminate",
                self.lease["id"],
                actual_move_out_on=today,
                end_reason="mutual_termination",
                confirmed=True,
                **self._timeline_kwargs(),
            )

    def test_database_rejects_unknown_lease_end_reason(self) -> None:
        with self.assertRaises(IntegrityError):
            with self.service.unit_of_work.engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE leases SET status='ended', actual_move_out_on='2099-01-01', "
                        "end_reason='unrecognized' WHERE id=:id"
                    ),
                    {"id": self.lease["id"]},
                )

    def test_database_rejects_end_reason_that_conflicts_with_status(self) -> None:
        invalid_pairs = (
            ("ended", "mutual_termination"),
            ("terminated", "contract_completed"),
            ("ended", None),
            ("terminated", None),
        )
        for status, end_reason in invalid_pairs:
            with self.subTest(status=status, end_reason=end_reason):
                with self.assertRaises(IntegrityError):
                    with self.service.unit_of_work.engine.begin() as connection:
                        connection.execute(
                            text(
                                "UPDATE leases SET status=:status, "
                                "actual_move_out_on='2099-01-01', end_reason=:end_reason "
                                "WHERE id=:id"
                            ),
                            {
                                "id": self.lease["id"],
                                "status": status,
                                "end_reason": end_reason,
                            },
                        )

    @fast_backup_encryption()
    def test_lease_history_and_documents_round_trip_through_backup_restore(self) -> None:
        today = date.today()
        lease_command(
            self.service,
            "add_renewal_option",
            self.lease["id"],
            RenewalCommand(
                today + timedelta(days=365),
                notice_due_on=today + timedelta(days=30),
            ),
        )
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today + timedelta(days=45),
                today + timedelta(days=40),
            ),
        )
        proposal = lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(
                today + timedelta(days=45),
                today + timedelta(days=40),
            ),
        )
        lease_command(
            self.service,
            "accept_termination_proposal",
            case["id"],
            proposal["proposals"][0]["id"],
            accepted_on=today,
            confirmed=True,
        )
        lease_command(
            self.service,
            "add_termination_proposal",
            case["id"],
            TerminationProposalCommand(today + timedelta(days=50), today + timedelta(days=48)),
        )
        source = Path(self.temp.name) / "relocation-letter.pdf"
        source.write_bytes(b"relocation support")
        files = FileService(
            self.workspace,
            FilesystemContentStore(self.workspace.paths.files),
            SQLiteFileUnitOfWork(self.workspace.paths.database, AuditRecorder(self.audit)),
            link_validators=(LeaseFileLinkValidator(self.service.unit_of_work),),
        )
        files.add(
            source,
            source.name,
            "application/pdf",
            entity_type="lease_termination_case",
            entity_id=case["id"],
            purpose="relocation_support",
        )

        archive = Path(self.temp.name) / "lease.epm-backup"
        backups = BackupService(
            self.workspace,
            AuditRecorder(self.audit),
            lambda database: AuditRecorder(SQLiteAuditRepository(database)),
        )
        backups.create_backup("a sufficiently long test passphrase", output_path=archive)
        restored_root = Path(self.temp.name) / "restored"
        backups.restore(archive, "a sufficiently long test passphrase", restored_root)

        restored_audit = SQLiteAuditRepository(
            restored_root / "database" / "property-management.sqlite"
        )
        restored = LeaseService(
            SQLiteLeaseUnitOfWork(
                restored_root / "database" / "property-management.sqlite",
                AuditRecorder(restored_audit),
                SQLiteTenantProfileAvailability(),
                SQLitePortfolioLeaseOperations(
                    restored_root / "database" / "property-management.sqlite"
                ),
                SQLiteInspectionContextReader(),
                file_link_reader=SQLiteFileLinkReader(),
            )
        )
        lease = restored.get(self.lease["id"])
        restored_case = termination_case(restored, case["id"])
        with self.service.unit_of_work.engine.connect() as connection:
            original_receipts = [
                dict(row)
                for row in connection.exec_driver_sql(
                    "SELECT * FROM lease_command_operations ORDER BY id"
                ).mappings()
            ]
        with restored.unit_of_work.engine.connect() as connection:
            restored_receipts = [
                dict(row)
                for row in connection.exec_driver_sql(
                    "SELECT * FROM lease_command_operations ORDER BY id"
                ).mappings()
            ]
        self.assertEqual(restored_receipts, original_receipts)
        for receipt in original_receipts:
            self.assertEqual(
                restored.get_command_operation(operation_id=receipt["id"])["response"],
                json.loads(receipt["response_json"]),
            )
        self.assertEqual(
            restored.execute(
                self.lease["id"],
                executed_on=today,
                confirmed=True,
                expected_revision=self._execute_revision,
                expected_lease_revision=1,
                idempotency_key=self._execute_key,
            ),
            self.lease,
        )
        self.assertEqual(len(lease["terms"]), 1)
        self.assertEqual(len(lease["participants"]), 1)
        self.assertEqual(len(lease["renewalOptions"]), 1)
        self.assertEqual(restored_case["status"], "accepted")
        self.assertEqual(restored_case["files"][0]["purpose"], "relocation_support")
        self.assertTrue(restored_audit.history("space_occupancy"))
        self.assertTrue(
            restored_audit.history("lease_termination_proposal", proposal["proposals"][0]["id"])
        )

    def test_lease_file_links_require_an_existing_target_and_allowed_purpose(self) -> None:
        source = Path(self.temp.name) / "lease.pdf"
        source.write_bytes(b"lease")
        files = FileService(
            self.workspace,
            FilesystemContentStore(self.workspace.paths.files),
            SQLiteFileUnitOfWork(self.workspace.paths.database, AuditRecorder(self.audit)),
            link_validators=(LeaseFileLinkValidator(self.service.unit_of_work),),
        )
        for entity_id, purpose in (("missing", "executed_lease"), (self.lease["id"], "receipt")):
            with self.assertRaises(FileError):
                files.add(
                    source,
                    "lease.pdf",
                    "application/pdf",
                    entity_type="lease",
                    entity_id=entity_id,
                    purpose=purpose,
                )
        stored = files.add(
            source,
            "lease.pdf",
            "application/pdf",
            entity_type="lease",
            entity_id=self.lease["id"],
            purpose="executed_lease",
        )
        self.assertEqual(stored.original_name, "lease.pdf")

        today = date.today()
        case = lease_command(
            self.service,
            "create_termination_case",
            self.lease["id"],
            TerminationCaseCommand(
                "job_relocation",
                today,
                today + timedelta(days=30),
                today + timedelta(days=30),
            ),
        )
        files.add(
            source,
            "relocation-letter.pdf",
            "application/pdf",
            entity_type="lease_termination_case",
            entity_id=case["id"],
            purpose="relocation_support",
        )
        refreshed = termination_case(self.service, case["id"])
        self.assertEqual(refreshed["files"][0]["originalName"], "relocation-letter.pdf")

    def test_lease_api_maps_malformed_missing_conflict_and_rule_errors(self) -> None:
        from app.bootstrap.api import create_app

        with TestClient(create_app(self.workspace.config.config_path)) as client:
            malformed = client.post("/api/leases", json={"leaseKind": "residential"})
            missing = client.get("/api/leases/00000000-0000-4000-8000-000000000000")
            conflict = client.post(
                f"/api/leases/{self.lease['id']}/execute",
                json={
                    "executedOn": date.today().isoformat(),
                    "confirmed": True,
                    "expectedRevision": 1,
                    "expectedLeaseRevision": self.service.get(self.lease["id"])["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            rule = client.post(
                f"/api/leases/{self.lease['id']}/end",
                json={
                    "actualMoveOutOn": (date.today() + timedelta(days=1)).isoformat(),
                    "confirmed": True,
                    "expectedRevision": 1,
                    "expectedLeaseRevision": self.service.get(self.lease["id"])["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
        self.assertEqual(malformed.status_code, 422)
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(rule.status_code, 400)

    def test_correct_start_date_updates_executed_lease_and_blocks_after_rent_expectations(
        self,
    ) -> None:
        earlier_date = date.today() - timedelta(days=15)
        # Avoid landing on the last day of a month (1-day prorated cycle with due_day=1).
        if (earlier_date + timedelta(days=1)).day == 1:
            earlier_date -= timedelta(days=1)
        earlier = earlier_date.isoformat()
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            current = client.get(f"/api/leases/{self.lease['id']}").json()
            space_status = client.get(f"/api/spaces/{self.space_id}/status").json()
            corrected = client.post(
                f"/api/leases/{self.lease['id']}/correct-start-date",
                json={
                    "contractStartsOn": earlier,
                    "reason": "Signed lease actually started 15 days earlier",
                    "expectedRevision": space_status["revision"],
                    "expectedLeaseRevision": current["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(corrected.status_code, 200, corrected.text)
            body = corrected.json()
            self.assertEqual(body["contractStartsOn"], earlier)
            self.assertEqual(body["occupancyStartsOn"], earlier)
            self.assertEqual(body["terms"][0]["effectiveOn"], earlier)
            self.assertEqual(body["participants"][0]["startsOn"], earlier)

            # Once a rent expectation exists, start date correction is blocked.
            due_day = body["terms"][0].get("dueDayOfMonth") or 1
            anchor = f"{earlier[:8]}{due_day:02d}"
            sync = client.post(
                f"/api/leases/{self.lease['id']}/rent-expectations/synchronize",
                json={
                    "leaseTermId": body["terms"][0]["id"],
                    "throughOn": (date.today() + timedelta(days=30)).isoformat(),
                    "scheduleAnchorOn": anchor,
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(sync.status_code, 201, sync.text)
            after_sync = client.get(f"/api/leases/{self.lease['id']}").json()
            space_after = client.get(f"/api/spaces/{self.space_id}/status").json()
            blocked = client.post(
                f"/api/leases/{self.lease['id']}/correct-start-date",
                json={
                    "contractStartsOn": (date.today() - timedelta(days=20)).isoformat(),
                    "reason": "Too late after billing",
                    "expectedRevision": space_after["revision"],
                    "expectedLeaseRevision": after_sync["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(blocked.status_code, 409)
            self.assertIn("rent expectations", blocked.text)

    def test_execution_allows_multiple_primary_tenants_or_co_tenant_only_and_rejects_guarantor_only(
        self,
    ) -> None:
        today = date.today()
        second_tenant = self.tenants.create(
            TenantCreateCommand(
                "individual",
                "Co-Signer Tenant",
                official_ids=(
                    {"document_type": "passport", "issuing_country": "US", "last_four": "9999"},
                ),
            ),
            expected_revision=0,
            idempotency_key=str(uuid4()),
        )["id"]

        # Two spaces so we can execute two independent leases cleanly.
        prop_a = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Maple Duplex A",
                "100 Maple St",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        space_a = self.portfolio.get_property(prop_a.id)["spaces"][0]["id"]
        prop_b = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Maple Duplex B",
                "102 Maple St",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        space_b = self.portfolio.get_property(prop_b.id)["spaces"][0]["id"]

        # 1. Guarantor-only draft is still blocked at execution.
        guarantor_only = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_a,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(self.tenant_id, "guarantor"),),
            ),
        )
        readiness = self.service.action_readiness(guarantor_only["id"])
        self.assertEqual(
            [issue["message"] for issue in readiness["signingIssues"]],
            ["Execution requires at least one active tenant."],
        )
        with self.assertRaises(LeaseError):
            lease_command(
                self.service,
                "execute",
                guarantor_only["id"],
                executed_on=today,
                confirmed=True,
                expected_revision=self.portfolio.get_space_status(space_a)["revision"],
            )

        # 2. Multiple primary tenants on a residential lease can execute.
        multi_primary = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_a,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (
                    ParticipantCommand(self.tenant_id, "primary_tenant"),
                    ParticipantCommand(second_tenant, "primary_tenant"),
                ),
            ),
        )
        executed_multi = lease_command(
            self.service,
            "execute",
            multi_primary["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_a)["revision"],
        )
        self.assertEqual(executed_multi["status"], "executed")

        # 3. Co-tenant-only residential lease can execute and resolves primaryPartyId in directory.
        co_tenant_only = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_b,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(second_tenant, "co_tenant"),),
            ),
        )
        executed_co = lease_command(
            self.service,
            "execute",
            co_tenant_only["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_b)["revision"],
        )
        self.assertEqual(executed_co["status"], "executed")
        directory = self.service.directory_page(identity=("test",), space_id=space_b)["items"]
        self.assertEqual(directory[0]["primaryPartyId"], second_tenant)

    def test_batch1_correct_start_date_recovery_restart_and_audit_operating_note(self) -> None:
        from app.bootstrap.operator_lease_commands import lease_request

        earlier = (date.today() - timedelta(days=15)).isoformat()
        key = str(uuid4())
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            cur = client.get(f"/api/leases/{self.lease['id']}").json()
            sp = client.get(f"/api/spaces/{self.space_id}/status").json()
            expected_fp = lease_request(
                "correct_start_date",
                self.lease["id"],
                {
                    "expectedRevision": cur["leaseRevision"],
                    "expectedSpaceRevision": sp["revision"],
                    "contractStartsOn": earlier,
                    "occupancyStartsOn": None,
                    "reason": "Correct start date with restart check",
                },
                key,
            )
            corrected = client.post(
                f"/api/leases/{self.lease['id']}/correct-start-date",
                json={
                    "contractStartsOn": earlier,
                    "reason": "Correct start date with restart check",
                    "expectedRevision": sp["revision"],
                    "expectedLeaseRevision": cur["leaseRevision"],
                    "idempotencyKey": key,
                },
            )
            self.assertEqual(corrected.status_code, 200, corrected.text)
            op_id = corrected.json()["operationId"]
            op_resp = client.get(f"/api/leases/operations/{op_id}")
            self.assertEqual(op_resp.status_code, 200, op_resp.text)
            self.assertEqual(op_resp.json()["action"], "correct_start_date")
            self.assertEqual(op_resp.json()["requestFingerprint"], expected_fp)

            # No-op start date correction does not increment leaseRevision.
            after_corr = corrected.json()
            sp_after = client.get(f"/api/spaces/{self.space_id}/status").json()
            noop = client.post(
                f"/api/leases/{self.lease['id']}/correct-start-date",
                json={
                    "contractStartsOn": earlier,
                    "occupancyStartsOn": earlier,
                    "reason": "No-op correction",
                    "expectedRevision": sp_after["revision"],
                    "expectedLeaseRevision": after_corr["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(noop.status_code, 200, noop.text)
            self.assertEqual(noop.json()["leaseRevision"], after_corr["leaseRevision"])

            # Recording an operating note keeps Audit API healthy (L-05).
            note = client.post(
                f"/api/leases/{self.lease['id']}/operating-notes",
                json={
                    "category": "insurance",
                    "effectiveOn": date.today().isoformat(),
                    "note": "Verified renter insurance certificate.",
                    "expectedLeaseRevision": after_corr["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(note.status_code, 200, note.text)
            events = client.get("/api/audit/events")
            self.assertEqual(events.status_code, 200, events.text)
            payload = events.json()
            rows = payload["events"] if isinstance(payload, dict) else payload
            self.assertTrue(any(item["entityType"] == "lease_operating_note" for item in rows))

            # ensure_rent_schedule works on a fixed-term lease without TypeError (L-03).
            ensure = client.post(
                f"/api/leases/{self.lease['id']}/rent-expectations/ensure",
                json={"idempotencyKey": str(uuid4())},
            )
            self.assertEqual(ensure.status_code, 200, ensure.text)

        # Reopening the workspace after correct_start_date passes full startup validation.
        with TestClient(create_app(self.workspace.config.config_path)) as reopened:
            boot = reopened.get("/api/operator/bootstrap")
            self.assertEqual(boot.status_code, 200, boot.text)
            self.assertEqual(boot.json()["state"], "ready", boot.text)

    def test_void_same_day_superseded_occupancy_restores_vacancy_and_initial_period(self) -> None:
        today = datetime.now(ZoneInfo("America/Chicago")).date()
        # Scenario A: Back-to-back turnover on today. Lease A ends on today -> Lease B starts today -> void B.
        prop_turnover = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Turnover House",
                "201 Oak St",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        space_turnover = self.portfolio.get_property(prop_turnover.id)["spaces"][0]["id"]
        lease_a = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_turnover,
                "residential",
                today - timedelta(days=30),
                today,
                today - timedelta(days=30),
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        lease_command(
            self.service,
            "execute",
            lease_a["id"],
            executed_on=today - timedelta(days=30),
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        lease_command(
            self.service,
            "end",
            lease_a["id"],
            actual_move_out_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        lease_b = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_turnover,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(210_000, "USD", "monthly", 1, 210_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        lease_command(
            self.service,
            "execute",
            lease_b["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        lease_command(
            self.service,
            "void",
            lease_b["id"],
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        status_turnover = self.portfolio.get_space_status(space_turnover)
        self.assertEqual(status_turnover["currentOccupancy"]["occupancyStatus"], "vacant")

        # Replacement lease C can now be executed cleanly on the restored vacancy.
        lease_c = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_turnover,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(215_000, "USD", "monthly", 1, 215_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        executed_c = lease_command(
            self.service,
            "execute",
            lease_c["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=status_turnover["revision"],
        )
        self.assertEqual(executed_c["status"], "executed")

        # Scenario B: Initial space period created today -> Lease starts today -> void restores initial period.
        prop_initial = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Initial House",
                "202 Oak St",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        space_initial = self.portfolio.get_property(prop_initial.id)["spaces"][0]["id"]
        lease_d = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_initial,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(190_000, "USD", "monthly", 1, 190_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        lease_command(
            self.service,
            "execute",
            lease_d["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_initial)["revision"],
        )
        lease_command(
            self.service,
            "void",
            lease_d["id"],
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_initial)["revision"],
        )
        status_initial = self.portfolio.get_space_status(space_initial)
        self.assertIn(status_initial["currentOccupancy"]["occupancyStatus"], {"unknown", "vacant"})
        lease_e = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_initial,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(195_000, "USD", "monthly", 1, 195_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        executed_e = lease_command(
            self.service,
            "execute",
            lease_e["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=status_initial["revision"],
        )
        self.assertEqual(executed_e["status"], "executed")

        # Fixed-term lease starting today exercises _rent_boundary in ensure_rent_schedule (L-03).
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            ensure_today = client.post(
                f"/api/leases/{executed_e['id']}/rent-expectations/ensure",
                json={"idempotencyKey": str(uuid4())},
            )
            self.assertEqual(ensure_today.status_code, 200, ensure_today.text)
            self.assertGreater(ensure_today.json()["createdCount"], 0)

    def test_correct_start_date_forward_on_same_day_executed_lease_preserves_space_status(
        self,
    ) -> None:
        today = datetime.now(ZoneInfo("America/Chicago")).date()
        tomorrow = (today + timedelta(days=1)).isoformat()
        day_after = (today + timedelta(days=2)).isoformat()

        # Scenario 1: Newly created space -> same-day executed lease -> move start forward,
        # move forward again, move back to today, move forward again, then void.
        prop = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "B5 Office Suites",
                "300 Commerce Ave",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        space_id = self.portfolio.get_property(prop.id)["spaces"][0]["id"]
        lease = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_id,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(220_000, "USD", "monthly", 1, 220_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        executed = lease_command(
            self.service,
            "execute",
            lease["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_id)["revision"],
        )

        with TestClient(create_app(self.workspace.config.config_path)) as client:
            status_before = client.get(f"/api/spaces/{space_id}/status").json()
            moved_forward = client.post(
                f"/api/leases/{executed['id']}/correct-start-date",
                json={
                    "contractStartsOn": tomorrow,
                    "reason": "Move-in delayed by one day",
                    "expectedRevision": status_before["revision"],
                    "expectedLeaseRevision": executed["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(moved_forward.status_code, 200, moved_forward.text)

            # Space status, single property, and active property listing all return 200 OK.
            status_after = client.get(f"/api/spaces/{space_id}/status")
            self.assertEqual(status_after.status_code, 200, status_after.text)
            status_body = status_after.json()
            self.assertEqual(status_body["currentOccupancy"]["startsOn"], today.isoformat())
            self.assertEqual(status_body["currentOccupancy"]["endsOn"], tomorrow)
            self.assertEqual(status_body["scheduledOccupancy"]["occupancyStatus"], "occupied")
            self.assertEqual(status_body["scheduledOccupancy"]["startsOn"], tomorrow)

            prop_resp = client.get(f"/api/properties/{prop.id}")
            self.assertEqual(prop_resp.status_code, 200, prop_resp.text)
            list_resp = client.get("/api/properties", params={"pageSize": 100, "status": "active"})
            self.assertEqual(list_resp.status_code, 200, list_resp.text)

            # Moving forward a second time extends the restored predecessor cleanly.
            moved_again = client.post(
                f"/api/leases/{executed['id']}/correct-start-date",
                json={
                    "contractStartsOn": day_after,
                    "reason": "Move-in delayed another day",
                    "expectedRevision": status_body["revision"],
                    "expectedLeaseRevision": moved_forward.json()["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(moved_again.status_code, 200, moved_again.text)
            status_day_after = client.get(f"/api/spaces/{space_id}/status").json()
            self.assertEqual(status_day_after["currentOccupancy"]["endsOn"], day_after)
            self.assertEqual(status_day_after["scheduledOccupancy"]["startsOn"], day_after)

            # Moving back to today supersedes the predecessor again cleanly.
            moved_back = client.post(
                f"/api/leases/{executed['id']}/correct-start-date",
                json={
                    "contractStartsOn": today.isoformat(),
                    "reason": "Restored original move-in date",
                    "expectedRevision": status_day_after["revision"],
                    "expectedLeaseRevision": moved_again.json()["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(moved_back.status_code, 200, moved_back.text)
            status_back = client.get(f"/api/spaces/{space_id}/status").json()
            self.assertEqual(status_back["currentOccupancy"]["occupancyStatus"], "occupied")
            self.assertEqual(status_back["currentOccupancy"]["startsOn"], today.isoformat())
            self.assertIsNone(status_back["scheduledOccupancy"])

            # Moving forward again and voiding leaves the unit with a valid open status record.
            moved_forward_2 = client.post(
                f"/api/leases/{executed['id']}/correct-start-date",
                json={
                    "contractStartsOn": tomorrow,
                    "reason": "Delay before voiding",
                    "expectedRevision": status_back["revision"],
                    "expectedLeaseRevision": moved_back.json()["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(moved_forward_2.status_code, 200, moved_forward_2.text)
            status_before_void = client.get(f"/api/spaces/{space_id}/status").json()
            voided = client.post(
                f"/api/leases/{executed['id']}/void",
                json={
                    "confirmed": True,
                    "expectedRevision": status_before_void["revision"],
                    "expectedLeaseRevision": moved_forward_2.json()["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(voided.status_code, 200, voided.text)
            status_voided = client.get(f"/api/spaces/{space_id}/status")
            self.assertEqual(status_voided.status_code, 200, status_voided.text)
            self.assertIsNone(status_voided.json()["currentOccupancy"]["endsOn"])

        # Scenario 2: Same-day back-to-back turnover -> move successor forward restores vacancy.
        prop_turnover = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Turnover Correction House",
                "301 Commerce Ave",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        space_turnover = self.portfolio.get_property(prop_turnover.id)["spaces"][0]["id"]
        lease_a = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_turnover,
                "residential",
                today - timedelta(days=30),
                today,
                today - timedelta(days=30),
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        lease_command(
            self.service,
            "execute",
            lease_a["id"],
            executed_on=today - timedelta(days=30),
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        lease_command(
            self.service,
            "end",
            lease_a["id"],
            actual_move_out_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        lease_b = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                space_turnover,
                "residential",
                today,
                today + timedelta(days=365),
                today,
                TermCommand(210_000, "USD", "monthly", 1, 210_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        exec_b = lease_command(
            self.service,
            "execute",
            lease_b["id"],
            executed_on=today,
            confirmed=True,
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
        )
        moved_b = self.service.correct_start_date(
            exec_b["id"],
            contract_starts_on=tomorrow,
            reason="Turnover cleaning took one extra day",
            expected_revision=self.portfolio.get_space_status(space_turnover)["revision"],
            expected_lease_revision=exec_b["leaseRevision"],
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(moved_b["occupancyStartsOn"], tomorrow)
        turnover_status = self.portfolio.get_space_status(space_turnover)
        self.assertEqual(turnover_status["currentOccupancy"]["occupancyStatus"], "vacant")
        self.assertEqual(turnover_status["currentOccupancy"]["endsOn"], tomorrow)
        self.assertEqual(turnover_status["scheduledOccupancy"]["occupancyStatus"], "occupied")
        self.assertEqual(turnover_status["scheduledOccupancy"]["startsOn"], tomorrow)

        # Extending a second time across the lease-owned vacancy period also succeeds.
        moved_b2 = self.service.correct_start_date(
            exec_b["id"],
            contract_starts_on=day_after,
            reason="Turnover cleaning took two extra days",
            expected_revision=turnover_status["revision"],
            expected_lease_revision=moved_b["leaseRevision"],
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(moved_b2["occupancyStartsOn"], day_after)
        turnover_status_2 = self.portfolio.get_space_status(space_turnover)
        self.assertEqual(turnover_status_2["currentOccupancy"]["occupancyStatus"], "vacant")
        self.assertEqual(turnover_status_2["currentOccupancy"]["endsOn"], day_after)

    def test_batch2_continuous_renewal_future_void_deposit_and_api_errors(self):
        today = date.today()
        # 1. Continuous renewal: non-ambiguous coverage, termination blocked, archive unblocked after exit.
        _, renewal_cmd = self._exercise_renewal()
        original_id = self.lease["id"]
        successor = lease_command(self.service, "create", renewal_cmd)
        lease_command(
            self.service,
            "execute",
            successor["id"],
            executed_on=today,
            confirmed=True,
            **self._timeline_kwargs(),
        )
        with self.assertRaisesRegex(LeaseConflictError, "A signed successor"):
            lease_command(
                self.service,
                "create_termination_case",
                original_id,
                TerminationCaseCommand(
                    "mutual",
                    today,
                    date.fromisoformat(renewal_cmd.occupancy_starts_on) - timedelta(days=1),
                    date.fromisoformat(renewal_cmd.occupancy_starts_on) - timedelta(days=1),
                ),
            )
        from app.modules.leases.infrastructure.coverage_reader import SQLiteLeaseCoverageReader
        from app.modules.leases.infrastructure.unit_of_work import SQLiteLeaseRentalArchiveGuard

        reader = SQLiteLeaseCoverageReader()
        with self.service.unit_of_work.engine.connect() as conn:
            ctx = reader.relevant_contexts(conn, {self.space_id: today.isoformat()}).get(
                self.space_id
            )
            self.assertIsNotNone(ctx)
            self.assertEqual(ctx["lease_id"], original_id)
            self.assertFalse(ctx["ambiguous"])
            signed_map = SQLiteLeaseRentalArchiveGuard().signed_leases(conn, [self.space_id])
            self.assertEqual(signed_map.get(self.space_id), [successor["id"]])

        # 2. Future lease void blocked by rent expectations and API errors return 400/404 (not 500).
        prop_future = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Future Void House",
                "303 Pine St",
                "Austin",
                "US",
                "single_family_home",
                (OwnershipInput("local_operator"),),
                region="TX",
            ),
        )
        future_space = self.portfolio.get_property(prop_future.id)["spaces"][0]["id"]
        # Isolate void readiness from partial-period proration and month length.
        future_start = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
        future_draft = lease_command(
            self.service,
            "create",
            LeaseCreateCommand(
                future_space,
                "residential",
                future_start,
                future_start.replace(year=future_start.year + 1),
                future_start,
                TermCommand(200_000, "USD", "monthly", 1, 200_000),
                (ParticipantCommand(self.tenant_id, "primary_tenant"),),
            ),
        )
        with TestClient(create_app(self.workspace.config.config_path)) as client:
            # Deposit account on draft lease rejected (L-10).
            draft_dep = client.post(
                f"/api/leases/{future_draft['id']}/security-deposit",
                json={
                    "leaseTermId": future_draft["terms"][0]["id"],
                    "expectedRevision": 0,
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(draft_dep.status_code, 409, draft_dep.text)

            # Invalid participantDates=[] patch & invalid renewal dates return 400 (L-12).
            bad_patch = client.patch(
                f"/api/leases/{future_draft['id']}",
                json={
                    "participantDates": [],
                    "expectedLeaseRevision": future_draft["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(bad_patch.status_code, 400, bad_patch.text)

            # Missing operating note / missing lease operating notes return 404 (L-12).
            missing_notes = client.get(f"/api/leases/{uuid4()}/operating-notes")
            self.assertEqual(missing_notes.status_code, 404, missing_notes.text)
            missing_note = client.get(f"/api/leases/{future_draft['id']}/operating-notes/{uuid4()}")
            self.assertEqual(missing_note.status_code, 404, missing_note.text)

            # Execute future lease and ensure rent schedule -> void must be blocked (L-07).
            future_exec = lease_command(
                self.service,
                "execute",
                future_draft["id"],
                executed_on=today,
                confirmed=True,
                expected_revision=self.portfolio.get_space_status(future_space)["revision"],
            )
            bad_renewal = client.post(
                f"/api/leases/{future_exec['id']}/renewal-options",
                json={
                    "proposedStartsOn": future_start.isoformat(),
                    "proposedEndsOn": future_start.isoformat(),
                    "expectedLeaseRevision": future_exec["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(bad_renewal.status_code, 400, bad_renewal.text)
            ensure_future = client.post(
                f"/api/leases/{future_exec['id']}/rent-expectations/ensure",
                json={"idempotencyKey": str(uuid4())},
            )
            self.assertEqual(ensure_future.status_code, 200, ensure_future.text)
            self.assertGreater(ensure_future.json()["createdCount"], 0, ensure_future.text)
            readiness = client.get(f"/api/leases/{future_exec['id']}/action-readiness")
            self.assertEqual(readiness.status_code, 200)
            self.assertIsNotNone(readiness.json()["voidBlocker"])
            self.assertIn("rent", readiness.json()["voidBlockerSources"])
            void_res = client.post(
                f"/api/leases/{future_exec['id']}/void",
                json={
                    "confirmed": True,
                    "expectedRevision": self.portfolio.get_space_status(future_space)["revision"],
                    "expectedLeaseRevision": future_exec["leaseRevision"],
                    "idempotencyKey": str(uuid4()),
                },
            )
            self.assertEqual(void_res.status_code, 409, void_res.text)
            self.assertIn("payments or finalized inspections", void_res.text)

    def test_batch4_list_leases_bounded_queries_no_n_plus_one(self):
        from sqlalchemy import event

        today = date.today()

        # Measure query count with 1 lease vs 6 leases — must be identical (constant bounded queries).
        def count_list_selects() -> int:
            selects: list[str] = []

            def listener(_conn, _cursor, statement, _params, _ctx, _many):
                if statement.lstrip().upper().startswith("SELECT"):
                    selects.append(statement)

            event.listen(self.service.unit_of_work.engine, "before_cursor_execute", listener)
            try:
                self.service.list()
            finally:
                event.remove(self.service.unit_of_work.engine, "before_cursor_execute", listener)
            return len(selects)

        before_count = count_list_selects()
        for offset in range(5):
            lease_command(
                self.service,
                "create",
                LeaseCreateCommand(
                    self.space_id,
                    "residential",
                    today + timedelta(days=30 * (offset + 1)),
                    today + timedelta(days=30 * (offset + 1) + 365),
                    today + timedelta(days=30 * (offset + 1)),
                    TermCommand(200_000, "USD", "monthly", 1, 200_000),
                    (ParticipantCommand(self.tenant_id, "primary_tenant"),),
                ),
            )
        after_count = count_list_selects()
        self.assertEqual(before_count, after_count)
        self.assertLessEqual(after_count, 10)


if __name__ == "__main__":
    unittest.main()
