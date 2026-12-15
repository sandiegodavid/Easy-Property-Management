from __future__ import annotations

from app.modules.portfolio.tests.commands import create_party, inventory_command

import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

from app.bootstrap.operator_home import compose_home_sources
from app.bootstrap.owner_concern_context import SQLiteOwnerConcernContext
from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.owner_management.application.service import OwnerConcernService
from app.modules.owner_management.domain.models import (
    ConcernCreateCommand,
    FollowUpInput,
    OwnerConcernConflictError,
)
from app.modules.owner_management.infrastructure.unit_of_work import (
    SQLiteOwnerConcernPropertyArchiveGuard,
    SQLiteOwnerConcernUnitOfWork,
)
from app.modules.parties.infrastructure.unit_of_work import SQLitePartyOperations
from app.modules.portfolio.application.service import (
    OwnershipInput,
    PartyCreateCommand,
    PortfolioService,
    PropertyCreateCommand,
)
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import SQLitePortfolioUnitOfWork
from app.modules.tasks.infrastructure.transaction_operations import SQLiteTaskTransactionOperations
from app.modules.workspace.application.service import WorkspaceService
from app.platform.config import LocalConfig


def reviewed_create(service, command, *, expected_revision):
    try:
        return service.create(command, expected_revision=expected_revision)
    except OwnerConcernConflictError as error:
        if not command.duplicate_confirmed or error.code != "duplicate_review_required":
            raise
        return service.create(
            replace(command, duplicate_review_token=error.details["reviewToken"]),
            expected_revision=expected_revision,
        )


class OwnerConcernTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.workspace = WorkspaceService(LocalConfig(root / "config.json", root / "workspace"))
        self.workspace.initialize()
        audit = AuditRecorder(SQLiteAuditRepository(self.workspace.paths.database))
        self.now = datetime(2026, 9, 21, 23, tzinfo=UTC)
        self.portfolio = PortfolioService(
            SQLitePortfolioUnitOfWork(
                self.workspace.paths.database,
                audit,
                (),
                (SQLiteOwnerConcernPropertyArchiveGuard(),),
                party_operations=SQLitePartyOperations(self.workspace.paths.database),
            ),
            time_zone_resolver=BundledAddressTimeZoneResolver(),
            now=lambda: self.now,
        )
        self.owner = create_party(self.portfolio, PartyCreateCommand("individual", "Morgan Owner"))
        self.property = inventory_command(
            self.portfolio,
            "create_property",
            PropertyCreateCommand(
                "Maple",
                "10 Maple Street",
                "Portland",
                "US",
                "single_family_home",
                (OwnershipInput("client_owner", self.owner.id),),
                region="OR",
                postal_code="97201",
            ),
        )
        self.service = OwnerConcernService(
            SQLiteOwnerConcernUnitOfWork(
                self.workspace.paths.database,
                audit,
                SQLiteOwnerConcernContext(
                    SQLiteTaskTransactionOperations(), compose_home_sources().concerns
                ),
            ),
            now=lambda: self.now,
        )

    def _command(self, **overrides):
        values = dict(
            owner_party_id=self.owner.id,
            property_id=self.property.id,
            concern_type="general_rental",
            summary="Concern",
            description="Details",
            raised_at_utc=self.now.replace(hour=20).isoformat(),
            idempotency_key=str(uuid4()),
        )
        values.update(overrides)
        return ConcernCreateCommand(**values)

    def test_server_raised_time_is_assigned_once_and_replayed(self):
        command = self._command(raised_at_utc=None)
        created = reviewed_create(self.service, command, expected_revision=0)
        self.assertEqual(self.now.isoformat(), created["raisedAtUtc"])
        self.now = self.now.replace(day=22)
        self.assertEqual(created, reviewed_create(self.service, command, expected_revision=0))

    def _current_concern_revision(self, concern_id):
        return self.service.get(concern_id)["revision"]

    def _delete_audit(self, where, values):
        with self.service.unit_of_work.engine.begin() as connection:
            connection.execute(text("DROP TRIGGER audit_events_no_delete"))
            connection.execute(text(f"DELETE FROM audit_events WHERE {where}"), values)
            connection.execute(
                text(
                    "CREATE TRIGGER audit_events_no_delete BEFORE DELETE ON audit_events BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"
                )
            )

    def test_create_follow_up_lifecycle_and_archive_guard(self):
        item = reviewed_create(
            self.service, self._command(follow_up=FollowUpInput("Call owner")), expected_revision=0
        )
        self.assertEqual(item["status"], "open")
        self.assertEqual(len(item["followUpTasks"]), 1)
        self.workspace.open()
        with self.assertRaises(Exception):
            inventory_command(self.portfolio, "archive_property", self.property.id, confirmed=True)
        resolved = self.service.transition(
            item["id"],
            "resolved",
            confirmed=True,
            narrative="Handled",
            task_review_token=self.service.get(item["id"])["taskReviewToken"],
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(resolved["status"], "resolved")
        self.workspace.open()
        inventory_command(self.portfolio, "archive_property", self.property.id, confirmed=True)

    def test_duplicate_requires_confirmation_and_idempotency_is_stable(self):
        command = self._command(idempotency_key=str(uuid4()))
        first = reviewed_create(self.service, command, expected_revision=0)
        repeated = reviewed_create(self.service, command, expected_revision=0)
        self.assertEqual(first["id"], repeated["id"])
        with self.assertRaises(OwnerConcernConflictError):
            reviewed_create(
                self.service,
                self._command(idempotency_key=str(uuid4())),
                expected_revision=0,
            )
        second = reviewed_create(
            self.service,
            self._command(
                idempotency_key=str(uuid4()),
                duplicate_confirmed=True,
                duplicate_reason="Separate call",
            ),
            expected_revision=0,
        )
        self.assertNotEqual(first["id"], second["id"])

    def test_duplicate_review_binds_candidates_and_preserves_receipt_on_retry(self):
        service = self.service
        first = service.create(self._command(), expected_revision=0)
        separate = self._command(duplicate_confirmed=True, duplicate_reason="Independent")
        with self.assertRaises(OwnerConcernConflictError) as initial:
            service.create(separate, expected_revision=0)
        stale = replace(separate, duplicate_review_token=initial.exception.details["reviewToken"])
        extra = reviewed_create(
            service,
            self._command(duplicate_confirmed=True, duplicate_reason="Separate request"),
            expected_revision=0,
        )
        with self.assertRaises(OwnerConcernConflictError) as changed:
            service.create(stale, expected_revision=0)
        self.assertEqual(
            set(changed.exception.details["candidateConcernIds"]), {first["id"], extra["id"]}
        )
        current = replace(stale, duplicate_review_token=changed.exception.details["reviewToken"])
        saved = service.create(current, expected_revision=0)
        self.assertEqual(service.create(current, expected_revision=0), saved)

    def test_priority_change_invalidates_concern_continuation(self):
        first = self.service.create(self._command(priority="urgent"), expected_revision=0)
        reviewed_create(
            self.service,
            self._command(duplicate_confirmed=True, duplicate_reason="Separate request"),
            expected_revision=0,
        )
        items, cursor = self.service.list(page_size=1)
        self.assertEqual(items[0]["id"], first["id"])
        self.assertIsNotNone(cursor)
        self.service.patch(
            first["id"],
            {"priority": "low"},
            expected_revision=first["revision"],
            idempotency_key=str(uuid4()),
        )
        with self.assertRaisesRegex(OwnerConcernConflictError, "queue changed"):
            self.service.list(page_size=1, cursor=cursor)

    def test_cursor_uses_priority_time_and_id_ordering(self):
        created = []
        for number, priority in enumerate(("low", "urgent", "normal", "high"), start=10):
            created.append(
                reviewed_create(
                    self.service,
                    self._command(
                        idempotency_key=str(uuid4()),
                        priority=priority,
                        duplicate_confirmed=bool(number > 10),
                        duplicate_reason="Independent" if number > 10 else None,
                    ),
                    expected_revision=0,
                )
            )
        first, cursor = self.service.list(page_size=2)
        second, final = self.service.list(page_size=2, cursor=cursor)
        self.assertIsNone(final)
        self.assertEqual({item["id"] for item in first + second}, {item["id"] for item in created})

    def test_concern_cursors_reject_a_changed_scope_or_queue_minute(self):
        for summary in ("First", "Second"):
            reviewed_create(
                self.service,
                self._command(
                    summary=summary, duplicate_confirmed=True, duplicate_reason="Distinct"
                ),
                expected_revision=0,
            )
        _, cursor = self.service.list(page_size=1, queue="needs_action")
        self.assertIsNotNone(cursor)
        with self.assertRaisesRegex(OwnerConcernConflictError, "queue changed"):
            self.service.list(page_size=1, queue="all", cursor=cursor)
        self.now = self.now.replace(minute=1)
        with self.assertRaisesRegex(OwnerConcernConflictError, "queue changed"):
            self.service.list(page_size=1, queue="needs_action", cursor=cursor)

    def test_reopen_and_replacement_cannot_both_succeed(self):
        for replace_first in (False, True):
            original = reviewed_create(
                self.service,
                self._command(duplicate_confirmed=True, duplicate_reason="Distinct"),
                expected_revision=0,
            )
            closed = self.service.transition(
                original["id"],
                "dismissed",
                confirmed=True,
                narrative="Wrong context",
                expected_revision=original["revision"],
                idempotency_key=str(uuid4()),
            )
            correction = self._command(
                replaces_concern_id=original["id"],
                correction_reason="Correct rental",
                space_id=self.portfolio.get_property(self.property.id)["spaces"][0]["id"],
                duplicate_confirmed=True,
                duplicate_reason="Corrected context",
            )
            reopen = dict(
                expected_revision=closed["revision"],
                idempotency_key=str(uuid4()),
                confirmed=True,
                narrative="New information",
            )
            if replace_first:
                reviewed_create(self.service, correction, expected_revision=0)
                with self.assertRaisesRegex(OwnerConcernConflictError, "has a replacement"):
                    self.service.transition(original["id"], "open", **reopen)
            else:
                self.service.transition(original["id"], "open", **reopen)
                with self.assertRaisesRegex(
                    OwnerConcernConflictError, "requires one dismissed concern"
                ):
                    reviewed_create(self.service, correction, expected_revision=0)
        self.workspace.open(integrity_check=True)

    def test_space_context_only_snapshots_vacancy_state(self):
        space_id = self.portfolio.get_property(self.property.id)["spaces"][0]["id"]
        general = reviewed_create(
            self.service, self._command(space_id=space_id), expected_revision=0
        )
        self.assertIsNone(general["observedOccupancyStatus"])
        vacancy = reviewed_create(
            self.service,
            self._command(
                idempotency_key=str(uuid4()),
                concern_type="vacancy",
                space_id=space_id,
                duplicate_confirmed=True,
                duplicate_reason="Different concern",
            ),
            expected_revision=0,
        )
        self.assertIsNotNone(vacancy["observedOccupancyStatus"])

    def test_reopen_does_not_revalidate_archived_historical_sources(self):
        space_id = self.portfolio.get_property(self.property.id)["spaces"][0]["id"]
        item = reviewed_create(self.service, self._command(space_id=space_id), expected_revision=0)
        self.service.transition(
            item["id"],
            "resolved",
            confirmed=True,
            narrative="Closed",
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        with self.service.unit_of_work.engine.begin() as connection:
            connection.execute(
                text("UPDATE parties SET archived_at='2026-09-21T00:00:00+00:00' WHERE id=:id"),
                {"id": self.owner.id},
            )
            connection.execute(
                text("UPDATE spaces SET status='archived' WHERE id=:id"), {"id": space_id}
            )
        reopened = self.service.transition(
            item["id"],
            "open",
            confirmed=True,
            narrative="New information",
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self.assertEqual(reopened["status"], "open")

    def test_restore_rejects_missing_lifecycle_and_patch_audits(self):
        item = reviewed_create(self.service, self._command(), expected_revision=0)
        self.service.patch(
            item["id"],
            {"summary": "Updated concern"},
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self._delete_audit(
            "entity_type='owner_concern' AND entity_id=:id AND action='updated'", {"id": item["id"]}
        )
        with self.assertRaises(Exception):
            self.workspace.open()

    def test_restore_rejects_missing_terminal_and_replacement_audits(self):
        source = reviewed_create(self.service, self._command(), expected_revision=0)
        self.service.transition(
            source["id"],
            "dismissed",
            confirmed=True,
            narrative="Wrong property",
            expected_revision=self._current_concern_revision(source["id"]),
            idempotency_key=str(uuid4()),
        )
        replacement = reviewed_create(
            self.service,
            self._command(
                idempotency_key=str(uuid4()),
                replaces_concern_id=source["id"],
                correction_reason="Correct rental",
                space_id=self.portfolio.get_property(self.property.id)["spaces"][0]["id"],
                duplicate_confirmed=True,
                duplicate_reason="Replacement",
            ),
            expected_revision=0,
        )
        self._delete_audit(
            "entity_type='owner_concern' AND entity_id=:id AND action='status_changed'",
            {"id": source["id"]},
        )
        with self.assertRaises(Exception):
            self.workspace.open()
        self.assertIsNotNone(replacement["id"])

    def test_restore_rejects_active_status_rewrite_without_audit(self):
        item = reviewed_create(self.service, self._command(), expected_revision=0)
        with self.service.unit_of_work.engine.begin() as connection:
            connection.execute(
                text("UPDATE owner_concerns SET status='in_progress' WHERE id=:id"),
                {"id": item["id"]},
            )
        with self.assertRaises(Exception):
            self.workspace.open()

    def test_restore_rejects_reverting_audited_active_status_without_event(self):
        item = reviewed_create(self.service, self._command(), expected_revision=0)
        self.service.transition(
            item["id"],
            "in_progress",
            confirmed=True,
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        with self.service.unit_of_work.engine.begin() as connection:
            connection.execute(
                text("UPDATE owner_concerns SET status='open' WHERE id=:id"), {"id": item["id"]}
            )
        with self.assertRaises(Exception):
            self.workspace.open()

    def test_restore_rejects_deleted_intermediate_lifecycle_event(self):
        item = reviewed_create(self.service, self._command(), expected_revision=0)
        self.service.transition(
            item["id"],
            "in_progress",
            confirmed=True,
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self.service.transition(
            item["id"],
            "open",
            confirmed=True,
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self._delete_audit(
            "entity_type='owner_concern' AND entity_id=:id AND action='status_changed' "
            "AND json_extract(after_snapshot, '$.status')='in_progress'",
            {"id": item["id"]},
        )
        with self.assertRaises(Exception):
            self.workspace.open()

    def test_restore_rejects_deleted_intermediate_patch_event(self):
        item = reviewed_create(self.service, self._command(), expected_revision=0)
        self.service.patch(
            item["id"],
            {"summary": "First revision"},
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self.service.patch(
            item["id"],
            {"description": "Second revision"},
            expected_revision=self._current_concern_revision(item["id"]),
            idempotency_key=str(uuid4()),
        )
        self._delete_audit(
            "entity_type='owner_concern' AND entity_id=:id AND action='updated' "
            "AND json_extract(after_snapshot, '$.summary')='First revision'",
            {"id": item["id"]},
        )
        with self.assertRaises(Exception):
            self.workspace.open()

    def test_detail_follow_ups_are_bounded_and_projected(self):
        item = reviewed_create(self.service, self._command(), expected_revision=0)
        for number in range(25):
            self.service.follow_up(
                item["id"],
                FollowUpInput(f"Follow-up {number}"),
                str(uuid4()),
                expected_revision=self._current_concern_revision(item["id"]),
            )
        detail = self.service.get(item["id"])
        self.assertEqual(len(detail["followUpTasks"]), 20)
        self.assertEqual(
            set(detail["followUpTasks"][0]),
            {
                "id",
                "status",
                "title",
                "dueAtUtc",
                "dueTimezone",
                "priority",
                "followUpAtUtc",
                "followUpTimezone",
                "waitingForLabel",
                "concernFollowUp",
            },
        )
