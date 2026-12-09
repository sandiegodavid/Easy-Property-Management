"""Round-trip hardening: maintenance command branches vs workspace validation.

The maintenance validator derives expected evidence from the receipts
themselves rather than a per-action table, but an ineffective receipt for
any action other than patch_issue/update_appointment is rejected — so this
test drives the full branch family (issue lifecycle, appointments, costs,
expense links, quotes, assignments, follow-ups, journal) through the real
service and runs full workspace validation after each step.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import unittest
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.maintenance.application.service import (
    AppointmentCreate,
    AssignmentCreate,
    CostCreate,
    QuoteCreate,
)
from app.modules.maintenance.domain.models import ReporterAttribution, ReporterCorrection
from app.modules.maintenance.tests import test_workflow as fixtures
from app.platform.product_migrations import validate_latest_schema


class MaintenanceValidationRoundtripTests(unittest.TestCase):
    def setUp(self) -> None:
        self._base = fixtures.MaintenanceWorkflowTests()
        self._base.setUp()
        self.addCleanup(self._base.doCleanups)

    def __getattr__(self, name: str):
        if "_base" not in self.__dict__:
            raise AttributeError(name)
        return getattr(self._base, name)

    def validate(self) -> None:
        validate_latest_schema(self.workspace.paths.database)

    def revision(self, issue_id: str) -> int:
        return self.issue_revision(issue_id, kind="issue")

    def test_full_issue_lifecycle_survives_workspace_validation(self) -> None:
        issue = self.issue()
        issue_id = issue["id"]
        self.validate()

        # No-op patch (allowed no-op) and an effective patch.
        self.service.patch_issue(
            issue_id,
            {"summary": "Drain leak"},
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.patch_issue(
            issue_id,
            {"summary": "Drain leak below sink"},
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()

        # Reporter correction carries special validator evidence.
        self.service.correct_reporter(
            issue_id,
            ReporterCorrection(
                ReporterAttribution("staff", "local_operator"), True, "Correct reporter role"
            ),
            expected_revision=self.revision(issue_id),
            idempotency_key=str(uuid4()),
        )
        self.validate()

        # Appointment: create, no-op update (the other allowed no-op
        # family), then finish as completed.
        starts = datetime.now(UTC).isoformat()
        ends = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        appointment = self.service.create_appointment(
            issue_id,
            AppointmentCreate(starts, ends, "Plumber visit"),
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.update_appointment(
            appointment["id"],
            AppointmentCreate(starts, ends, "Plumber visit"),
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.finish_appointment(
            appointment["id"],
            cancelled=False,
            reason="Replaced the trap",
            confirmed=True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()

        # Cost: create, void, replace.
        cost = self.service.create_cost(
            issue_id,
            CostCreate("operator_estimate", "Initial", "100.00", "2026-10-12"),
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.void_cost(
            cost["id"],
            "Superseded",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.create_cost(
            issue_id,
            CostCreate("operator_estimate", "Updated", "125.00", "2026-10-12", None, cost["id"]),
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()

        # Expense link: link, then archive the link.
        expense = self.expense()
        link = self.service.link_expense(
            issue_id,
            expense["id"],
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.archive_expense_link(
            link["id"],
            "Linked in error",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()

        # Quotes and assignment: create two quotes, decline one, assign the
        # other, end the assignment, withdraw the assigned quote.
        provider = self.provider()
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        quote = self.service.create_quote(
            issue_id,
            QuoteCreate(provider, "Standard repair", "Replace the failed valve.", "125.00", today),
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        other_quote = self.service.create_quote(
            issue_id,
            QuoteCreate(provider, "Premium repair", "Replace everything.", "350.00", today),
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.decline_quote(
            other_quote["id"],
            "Too expensive",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        assignment = self.service.create_assignment(
            issue_id,
            AssignmentCreate(provider, quote["id"]),
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.end_assignment(
            assignment["id"],
            "Work complete",
            True,
            expected_revision=self.issue_revision(assignment["id"], kind="assignment"),
            idempotency_key=str(uuid4()),
        )
        self.validate()
        self.service.withdraw_quote(
            quote["id"],
            "Provider withdrew offer.",
            True,
            expected_revision=self.issue_revision(quote["id"], kind="quote"),
            idempotency_key=str(uuid4()),
        )
        self.validate()

        # Follow-up task and a work-journal entry.
        self.service.create_follow_up(
            issue_id,
            "Call electrician",
            None,
            "normal",
            None,
            None,
            str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()

        # Lifecycle transitions: start, resolve, reopen, cancel.
        self.service.transition(
            issue_id,
            "start",
            expected_revision=self.revision(issue_id),
            idempotency_key=str(uuid4()),
        )
        self.validate()
        self.service.transition(
            issue_id,
            "resolve",
            "Completed repair",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.transition(
            issue_id,
            "reopen",
            "Tenant reports leak again",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
        self.service.transition(
            issue_id,
            "cancel",
            "Duplicate report",
            True,
            idempotency_key=str(uuid4()),
            expected_revision=self.revision(issue_id),
        )
        self.validate()
