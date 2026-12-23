"""Maintenance aggregate workflows."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NotRequired, TypedDict, Unpack
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.maintenance.application.commands import execute_command, receipt_view
from app.modules.maintenance.application.ports import (
    IssueFilter,
    IssuePage,
    MaintenanceTransaction,
    MaintenanceUnitOfWork,
)
from app.modules.maintenance.domain.models import (
    CATEGORIES,
    PRIORITIES,
    REPORTER_ROLES,
    REPORTER_SUBJECT_KINDS,
    AppointmentCreate,
    AssignmentCreate,
    CostCreate,
    IssueCreate,
    MaintenanceConflictError,
    MaintenanceError,
    MaintenanceNotFoundError,
    QuoteCreate,
    ReporterAttribution,
    ReporterCorrection,
    fingerprint,
    uuid,
)
from app.modules.maintenance.domain.models import text as maintenance_text


class CommandOptions(TypedDict):
    idempotency_key: str
    expected_revision: int
    transaction: NotRequired[MaintenanceTransaction | None]


class TransitionOptions(CommandOptions):
    end_open_assignment: NotRequired[bool]


class LinkExpenseOptions(TypedDict):
    expected_revision: int
    replaces_link_id: NotRequired[str | None]
    confirmed: NotRequired[bool]
    transaction: NotRequired[MaintenanceTransaction | None]


class FinishAppointmentOptions(CommandOptions):
    cancelled: bool
    reason: str | None
    confirmed: bool


class IssueListOptions(TypedDict, total=False):
    property_id: str | None
    space_id: str | None
    category: str | None
    priority: str | None
    status: str | None
    statuses: list[str] | None
    reporter_role: str | None
    reporter_party_id: str | None
    reporter_subject_kind: str | None
    provider_party_id: str | None
    has_active_quote: bool | None
    has_current_assignment: bool | None
    reported_from: str | None
    reported_to: str | None
    appointment_from: str | None
    appointment_to: str | None
    has_evidence: bool | None
    has_linked_expense: bool | None
    expense_id: str | None
    has_active_task: bool | None
    search: str | None
    sort_by: str
    cursor: tuple[str, ...] | None
    page_size: int


@dataclass(frozen=True)
class _ReporterContext:
    property_id: str
    space_id: str | None
    reported_at_utc: str
    time_zone: str


def _stamp():
    return datetime.now(UTC).isoformat()


def _dict(row):
    hidden = {"idempotency_key", "request_fingerprint"}
    return {
        "id": row["id"],
        **{_camel(k): v for k, v in row.items() if k != "id" and k not in hidden},
    }


def _camel(value):
    parts = value.split("_")
    return parts[0] + "".join(x.title() for x in parts[1:])


def _camel_mapping(value):
    return None if value is None else {_camel(key): item for key, item in value.items()}


def _task_summary(value):
    mapped = _camel_mapping(value)
    return {
        key: mapped[key]
        for key in (
            "id",
            "title",
            "status",
            "priority",
            "dueAtUtc",
            "dueTimezone",
            "isAllDay",
            "relatedEntityType",
            "relatedEntityId",
        )
    }


class MaintenanceService:
    def __init__(self, unit_of_work: MaintenanceUnitOfWork):
        self.unit_of_work = unit_of_work

    def create_issue(
        self,
        command: IssueCreate,
        idempotency_key: str,
        *,
        expected_revision: int,
        transaction: MaintenanceTransaction | None = None,
    ):
        def op(tx):
            uuid(idempotency_key, "idempotencyKey")
            fp = fingerprint("issue", command)
            now = _stamp()
            reported_at = command.reported_at_utc or now
            context = tx.issue_context(command.property_id, command.space_id)
            if not context:
                raise MaintenanceNotFoundError("Property or space was not found.")
            if context["property"]["status"] != "active" or (
                context["space"] and context["space"]["status"] != "active"
            ):
                raise MaintenanceConflictError(
                    "Issue requires active property and space.", "archived_context"
                )
            if command.inspection_observation_id:
                source = tx.inspection_observation(command.inspection_observation_id)
                if (
                    not source
                    or source["status"] != "finalized"
                    or source["space_id"] != command.space_id
                ):
                    raise MaintenanceError(
                        "Choose the finalized inspection observation for this rental."
                    )
            reporter = self._validated_reporter(
                tx,
                command.reporter,
                _ReporterContext(
                    command.property_id,
                    command.space_id,
                    reported_at,
                    context["property"]["time_zone"],
                ),
            )
            item = {
                "id": str(uuid4()),
                "revision": 1,
                "property_id": command.property_id,
                "space_id": command.space_id,
                "inspection_observation_id": command.inspection_observation_id,
                "summary": command.summary,
                "description": command.description,
                "category": command.category,
                "category_detail": command.category_detail,
                "priority": command.priority,
                "status": "open",
                "reported_at_utc": reported_at,
                "reported_timezone": context["property"]["time_zone"],
                **reporter,
                "resolution_summary": None,
                "resolved_at": None,
                "cancellation_reason": None,
                "cancelled_at": None,
                "idempotency_key": idempotency_key,
                "request_fingerprint": fp,
                "created_at": now,
                "updated_at": now,
            }
            tx.insert_issue(item)
            audit_after = _dict(item)
            if command.reporter.historical_selection_reason:
                audit_after["historicalSelectionReason"] = (
                    command.reporter.historical_selection_reason
                )
            self._audit(
                tx, "maintenance_issue", item["id"], "created", None, audit_after, "issue_created"
            )
            return self._detail(tx, item["id"])

        return execute_command(
            self.unit_of_work,
            op,
            action="create_issue",
            target_kind="issue",
            target_id=None,
            payload={"command": command},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def patch_issue(
        self,
        issue_id,
        values,
        *,
        idempotency_key: str,
        expected_revision: int,
        transaction: MaintenanceTransaction | None = None,
    ):
        def op(tx):
            old = self._require(tx.issue, issue_id, "Issue")
            if old["status"] not in {"open", "in_progress"}:
                raise MaintenanceConflictError("Only active issues can be edited.", "issue_closed")
            allowed = {
                k: v
                for k, v in values.items()
                if k in {"summary", "description", "category", "category_detail", "priority"}
            }
            updated = {**old, **allowed, "updated_at": _stamp()}
            reporter_changed = False
            reporter = None
            correction_reason = None
            if "reporter" in values:
                raw = values["reporter"]
                if not isinstance(raw, dict) or set(raw) - {
                    "role",
                    "subjectKind",
                    "partyId",
                    "historicalSelectionConfirmed",
                    "historicalSelectionReason",
                }:
                    raise MaintenanceError("Reporter details are invalid.")
                reporter = ReporterAttribution(
                    raw.get("role"),
                    raw.get("subjectKind"),
                    raw.get("partyId"),
                    raw.get("historicalSelectionConfirmed"),
                    raw.get("historicalSelectionReason"),
                )
                reporter_changed = (reporter.role, reporter.subject_kind, reporter.party_id) != (
                    old["reporter_role"],
                    old["reporter_subject_kind"],
                    old["reporter_party_id"],
                )
                if reporter_changed:
                    correction_reason = maintenance_text(
                        values.get("reporter_correction_reason"),
                        "reporterCorrectionReason",
                        1000,
                        required=True,
                    )
                    updated.update(
                        self._validated_reporter(
                            tx,
                            reporter,
                            _ReporterContext(
                                old["property_id"],
                                old["space_id"],
                                old["reported_at_utc"],
                                old["reported_timezone"],
                            ),
                        )
                    )
            if not reporter_changed and "reporter_correction_reason" in values:
                maintenance_text(
                    values["reporter_correction_reason"], "reporterCorrectionReason", 1000
                )
            validated = IssueCreate(
                old["property_id"],
                old["space_id"],
                updated["summary"],
                updated["description"],
                updated["category"],
                updated["category_detail"],
                updated["priority"],
                old["reported_at_utc"],
                ReporterAttribution(
                    old["reporter_role"], old["reporter_subject_kind"], old["reporter_party_id"]
                ),
            )
            updated.update(
                summary=validated.summary,
                description=validated.description,
                category=validated.category,
                category_detail=validated.category_detail,
                priority=validated.priority,
            )
            if not reporter_changed and all(old[k] == updated[k] for k in allowed):
                return self._detail(tx, issue_id)
            tx.replace_issue(issue_id, updated)
            after = _dict(updated)
            if reporter_changed and reporter.historical_selection_reason:
                after["historicalSelectionReason"] = reporter.historical_selection_reason
            self._audit(
                tx,
                "maintenance_issue",
                issue_id,
                "reporter_corrected" if reporter_changed else "updated",
                _dict(old),
                after,
                "reporter_corrected" if reporter_changed else "issue_updated",
                narrative=correction_reason,
            )
            return self._detail(tx, issue_id)

        return execute_command(
            self.unit_of_work,
            op,
            action="patch_issue",
            target_kind="issue",
            target_id=issue_id,
            payload={"issue_id": issue_id, "values": values},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def correct_reporter(
        self,
        issue_id,
        command: ReporterCorrection,
        *,
        idempotency_key: str,
        expected_revision: int,
        transaction: MaintenanceTransaction | None = None,
    ):
        def op(tx):
            old = self._require(tx.issue, issue_id, "Issue")
            replacement = self._validated_reporter(
                tx,
                command.reporter,
                _ReporterContext(
                    old["property_id"],
                    old["space_id"],
                    old["reported_at_utc"],
                    old["reported_timezone"],
                ),
            )
            if all(old[key] == value for key, value in replacement.items()):
                raise MaintenanceConflictError(
                    "Reporter correction makes no change.", "reporter_unchanged"
                )
            updated = {**old, **replacement, "updated_at": _stamp()}
            tx.replace_issue(issue_id, updated)
            audit_after = _dict(updated)
            if command.reporter.historical_selection_reason:
                audit_after["historicalSelectionReason"] = (
                    command.reporter.historical_selection_reason
                )
            self._audit(
                tx,
                "maintenance_issue",
                issue_id,
                "reporter_corrected",
                _dict(old),
                audit_after,
                "reporter_corrected",
                narrative=command.reason,
            )
            return self._detail(tx, issue_id)

        return execute_command(
            self.unit_of_work,
            op,
            action="correct_reporter",
            target_kind="issue",
            target_id=issue_id,
            payload={"issue_id": issue_id, "command": command},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def transition(
        self,
        issue_id,
        action,
        reason=None,
        confirmed=None,
        **options: Unpack[TransitionOptions],
    ):
        end_open_assignment = options.get("end_open_assignment", False)
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            return self._apply_transition(
                tx, issue_id, action, (reason, confirmed, end_open_assignment)
            )

        payload = {
            "issue_id": issue_id,
            "action": action,
            "reason": reason,
            "confirmed": confirmed,
        }
        if action in {"resolve", "cancel"} and end_open_assignment:
            payload["end_open_assignment"] = True
        return execute_command(
            self.unit_of_work,
            op,
            action="transition",
            target_kind="issue",
            target_id=issue_id,
            payload=payload,
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def _apply_transition(self, tx, issue_id, action, details):
        reason, confirmed, end_open_assignment = details
        reason = _validate_transition_request(action, reason, confirmed)
        old = self._require(tx.issue, issue_id, "Issue")
        _validate_transition_state(tx, issue_id, old, action)
        correlation = str(uuid4())
        if action in {"resolve", "cancel"} and end_open_assignment:
            self._end_current_assignment_for_transition(tx, issue_id, reason, correlation)
        new = _transitioned_issue(old, action, reason)
        action_name = {
            "start": "started",
            "return_to_open": "returned_to_open",
            "resolve": "resolved",
            "cancel": "cancelled",
            "reopen": "reopened",
        }[action]
        tx.replace_issue(issue_id, new)
        self._audit(
            tx,
            "maintenance_issue",
            issue_id,
            action_name,
            _dict(old),
            _dict(new),
            "issue_" + action,
            narrative=reason,
            correlation_id=correlation,
        )
        return self._detail(tx, issue_id)

    def _end_current_assignment_for_transition(self, tx, issue_id, reason, correlation):
        current_assignment = tx.current_assignment(issue_id)
        if current_assignment is None:
            return
        ended = {**current_assignment, "ended_at": _stamp(), "end_reason": reason}
        tx.replace_assignment(current_assignment["id"], ended)
        self._audit(
            tx,
            "maintenance_assignment",
            current_assignment["id"],
            "ended",
            _dict(current_assignment),
            _dict(ended),
            "assignment_ended",
            narrative=reason,
            correlation_id=correlation,
        )

    def create_appointment(
        self,
        issue_id,
        command: AppointmentCreate,
        idempotency_key,
        *,
        expected_revision: int,
        transaction: MaintenanceTransaction | None = None,
    ):
        def op(tx):
            uuid(idempotency_key, "idempotencyKey")
            fp = fingerprint("appointment", {"issueId": issue_id, "command": command.__dict__})
            context = self._appointment_context(tx, issue_id)
            assignment_id, provider_party_id = self._validated_appointment_links(
                tx, issue_id, command.assignment_id, command.provider_party_id
            )
            now = _stamp()
            item = {
                "id": str(uuid4()),
                "issue_id": issue_id,
                "assignment_id": assignment_id,
                "provider_party_id": provider_party_id,
                "starts_at_utc": command.starts_at_utc,
                "ends_at_utc": command.ends_at_utc,
                "scheduled_timezone": command.scheduled_timezone
                or context["property"]["time_zone"],
                "purpose": command.purpose,
                "instructions": command.instructions,
                "entry_notice_sent_at": command.entry_notice_sent_at,
                "entry_notice_method": command.entry_notice_method,
                "entry_notice_notes": command.entry_notice_notes,
                "status": "scheduled",
                "completed_at": None,
                "outcome_note": None,
                "cancelled_at": None,
                "cancellation_reason": None,
                "idempotency_key": idempotency_key,
                "request_fingerprint": fp,
                "created_at": now,
                "updated_at": now,
            }
            tx.insert_appointment(item)
            self._audit(
                tx,
                "maintenance_appointment",
                item["id"],
                "created",
                None,
                _dict(item),
                "appointment_created",
            )
            return _dict(item)

        return execute_command(
            self.unit_of_work,
            op,
            action="create_appointment",
            target_kind="issue",
            target_id=issue_id,
            payload={"issue_id": issue_id, "command": command},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def create_cost(
        self,
        issue_id,
        command: CostCreate,
        idempotency_key,
        *,
        expected_revision: int,
        transaction: MaintenanceTransaction | None = None,
    ):
        def op(tx):
            uuid(idempotency_key, "idempotencyKey")
            fp = fingerprint("cost", {"issueId": issue_id, "command": command.__dict__})
            self._require(tx.issue, issue_id, "Issue")
            if command.replaces_cost_context_id:
                replaced = self._require(
                    tx.cost_context, command.replaces_cost_context_id, "Cost context"
                )
                if (
                    replaced["issue_id"] != issue_id
                    or replaced["context_kind"] != command.context_kind
                    or not replaced["voided_at"]
                ):
                    raise MaintenanceConflictError(
                        "Replacement must target a voided same-kind context."
                    )
            now = _stamp()
            item = {
                "id": str(uuid4()),
                "issue_id": issue_id,
                "context_kind": command.context_kind,
                "label": command.label,
                "amount_minor": command.amount,
                "currency_code": "USD",
                "observed_on": command.observed_on,
                "source_note": command.source_note,
                "replaces_cost_context_id": command.replaces_cost_context_id,
                "voided_at": None,
                "void_reason": None,
                "idempotency_key": idempotency_key,
                "request_fingerprint": fp,
                "created_at": now,
            }
            tx.insert_cost_context(item)
            self._audit(
                tx,
                "maintenance_cost_context",
                item["id"],
                "created",
                None,
                _dict(item),
                "cost_context_created",
            )
            return _dict(item)

        return execute_command(
            self.unit_of_work,
            op,
            action="create_cost",
            target_kind="issue",
            target_id=issue_id,
            payload={"issue_id": issue_id, "command": command},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def link_expense(
        self,
        issue_id,
        expense_id,
        idempotency_key,
        **options: Unpack[LinkExpenseOptions],
    ):
        expected_revision = options["expected_revision"]
        replaces_link_id = options.get("replaces_link_id")
        confirmed = options.get("confirmed", False)
        transaction = options.get("transaction")
        payload = {"issue_id": issue_id, "expense_id": expense_id}
        if replaces_link_id is not None:
            uuid(replaces_link_id, "replacesLinkId")
            if confirmed is not True:
                raise MaintenanceError("Confirm that you want to transfer this expense link.")
            payload |= {"replaces_link_id": replaces_link_id, "confirmed": confirmed}

        def op(tx):
            uuid(expense_id, "expenseId")
            uuid(idempotency_key, "idempotencyKey")
            fp = fingerprint("expense_link", {"issue": issue_id, "expense": expense_id})
            issue = self._require(tx.issue, issue_id, "Issue")
            expense = tx.expense(expense_id)
            if not expense:
                raise MaintenanceNotFoundError("Expense was not found.")
            if (
                expense["voided_at"]
                or expense["property_id"] != issue["property_id"]
                or (issue["space_id"] and expense["space_id"] not in {None, issue["space_id"]})
            ):
                raise MaintenanceConflictError("Expense is not compatible with this issue.")
            if tx.active_expense_link(expense_id):
                raise MaintenanceConflictError(
                    "Expense already has an active maintenance link.", "duplicate_expense_link"
                )
            if replaces_link_id:
                old = self._require(tx.expense_link, replaces_link_id, "Expense link")
                if (
                    old["issue_id"] != issue_id
                    or old["archived_at"]
                    or expense["replaces_expense_id"] != old["expense_id"]
                ):
                    raise MaintenanceConflictError(
                        "The selected expense does not replace the active link on this issue."
                    )
                reason = "Replaced by the corrected expense."
                archived = {**old, "archived_at": _stamp(), "archive_reason": reason}
                tx.replace_expense_link(replaces_link_id, archived)
                self._audit(
                    tx,
                    "maintenance_expense_link",
                    replaces_link_id,
                    "archived",
                    _dict(old),
                    _dict(archived),
                    "expense_link_archived",
                    narrative=reason,
                )
            item = {
                "id": str(uuid4()),
                "issue_id": issue_id,
                "expense_id": expense_id,
                "idempotency_key": idempotency_key,
                "request_fingerprint": fp,
                "created_at": _stamp(),
                "archived_at": None,
                "archive_reason": None,
            }
            tx.insert_expense_link(item)
            self._audit(
                tx,
                "maintenance_expense_link",
                item["id"],
                "created",
                None,
                _dict(item),
                "expense_linked",
            )
            return _dict(item)

        return execute_command(
            self.unit_of_work,
            op,
            action="link_expense",
            target_kind="issue",
            target_id=issue_id,
            payload=payload,
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def update_appointment(
        self,
        appointment_id,
        command: AppointmentCreate,
        reschedule_reason: str | None = None,
        **options: Unpack[CommandOptions],
    ):
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            old = self._require(tx.appointment, appointment_id, "Appointment")
            if old["status"] != "scheduled":
                raise MaintenanceConflictError(
                    "Only scheduled appointments can be changed.", "appointment_closed"
                )
            changed_times = (old["starts_at_utc"], old["ends_at_utc"]) != (
                command.starts_at_utc,
                command.ends_at_utc,
            )
            if changed_times:
                self._appointment_context(tx, old["issue_id"])
            if (
                changed_times
                and maintenance_text(reschedule_reason, "rescheduleReason", 1000) is None
            ):
                raise MaintenanceError("Rescheduling requires a reason.")
            assignment_id, provider_party_id = self._validated_appointment_links(
                tx, old["issue_id"], command.assignment_id, command.provider_party_id
            )
            updated = {
                **old,
                "assignment_id": assignment_id,
                "provider_party_id": provider_party_id,
                "starts_at_utc": command.starts_at_utc,
                "ends_at_utc": command.ends_at_utc,
                "scheduled_timezone": command.scheduled_timezone or old["scheduled_timezone"],
                "purpose": command.purpose,
                "instructions": command.instructions,
                "entry_notice_sent_at": command.entry_notice_sent_at,
                "entry_notice_method": command.entry_notice_method,
                "entry_notice_notes": command.entry_notice_notes,
                "updated_at": _stamp(),
            }
            if all(
                updated[k] == old[k]
                for k in (
                    "assignment_id",
                    "provider_party_id",
                    "starts_at_utc",
                    "ends_at_utc",
                    "scheduled_timezone",
                    "purpose",
                    "instructions",
                    "entry_notice_sent_at",
                    "entry_notice_method",
                    "entry_notice_notes",
                )
            ):
                return _dict(old)
            tx.replace_appointment(appointment_id, updated)
            self._audit(
                tx,
                "maintenance_appointment",
                appointment_id,
                "updated",
                _dict(old),
                _dict(updated),
                "appointment_rescheduled" if changed_times else "appointment_updated",
                narrative=reschedule_reason,
            )
            return _dict(updated)

        return execute_command(
            self.unit_of_work,
            op,
            action="update_appointment",
            target_kind="appointment",
            target_id=appointment_id,
            payload={
                "appointment_id": appointment_id,
                "command": command,
                "reschedule_reason": reschedule_reason,
            },
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def finish_appointment(
        self,
        appointment_id,
        **options: Unpack[FinishAppointmentOptions],
    ):
        cancelled = options["cancelled"]
        reason = options["reason"]
        confirmed = options["confirmed"]
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            nonlocal reason
            if type(confirmed) is not bool or not confirmed:
                raise MaintenanceError("Explicit confirmation is required.")
            if cancelled:
                reason = maintenance_text(reason, "cancellationReason", 1000, required=True)
            old = self._require(tx.appointment, appointment_id, "Appointment")
            if old["status"] != "scheduled":
                raise MaintenanceConflictError(
                    "Appointment is no longer scheduled.", "appointment_closed"
                )
            updated = {
                **old,
                "status": "cancelled" if cancelled else "completed",
                "cancelled_at": _stamp() if cancelled else None,
                "cancellation_reason": reason if cancelled else None,
                "completed_at": None if cancelled else _stamp(),
                "outcome_note": None
                if cancelled
                else maintenance_text(reason, "outcomeNote", 4000),
                "updated_at": _stamp(),
            }
            tx.replace_appointment(appointment_id, updated)
            self._audit(
                tx,
                "maintenance_appointment",
                appointment_id,
                "cancelled" if cancelled else "completed",
                _dict(old),
                _dict(updated),
                "appointment_cancelled" if cancelled else "appointment_completed",
                narrative=reason,
            )
            return _dict(updated)

        return execute_command(
            self.unit_of_work,
            op,
            action="finish_appointment",
            target_kind="appointment",
            target_id=appointment_id,
            payload={
                "appointment_id": appointment_id,
                "cancelled": cancelled,
                "reason": reason,
                "confirmed": confirmed,
            },
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def void_cost(
        self,
        context_id,
        reason,
        confirmed,
        **options: Unpack[CommandOptions],
    ):
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            nonlocal reason
            if type(confirmed) is not bool or not confirmed:
                raise MaintenanceError("Explicit confirmation is required.")
            reason = maintenance_text(reason, "voidReason", 1000, required=True)
            old = self._require(tx.cost_context, context_id, "Cost context")
            if old["voided_at"]:
                raise MaintenanceConflictError(
                    "Cost context is already voided.", "cost_context_voided"
                )
            updated = {**old, "voided_at": _stamp(), "void_reason": reason}
            tx.replace_cost_context(context_id, updated)
            self._audit(
                tx,
                "maintenance_cost_context",
                context_id,
                "voided",
                _dict(old),
                _dict(updated),
                "cost_context_voided",
                narrative=reason,
            )
            return _dict(updated)

        return execute_command(
            self.unit_of_work,
            op,
            action="void_cost",
            target_kind="cost_context",
            target_id=context_id,
            payload={"context_id": context_id, "reason": reason, "confirmed": confirmed},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def archive_expense_link(
        self,
        link_id,
        reason,
        confirmed,
        **options: Unpack[CommandOptions],
    ):
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            nonlocal reason
            if type(confirmed) is not bool or not confirmed:
                raise MaintenanceError("Explicit confirmation is required.")
            reason = maintenance_text(reason, "archiveReason", 1000, required=True)
            old = self._require(tx.expense_link, link_id, "Expense link")
            if old["archived_at"]:
                raise MaintenanceConflictError(
                    "Expense link is already archived.", "expense_link_archived"
                )
            updated = {**old, "archived_at": _stamp(), "archive_reason": reason}
            tx.replace_expense_link(link_id, updated)
            self._audit(
                tx,
                "maintenance_expense_link",
                link_id,
                "archived",
                _dict(old),
                _dict(updated),
                "expense_link_archived",
                narrative=reason,
            )
            return _dict(updated)

        return execute_command(
            self.unit_of_work,
            op,
            action="archive_expense_link",
            target_kind="expense_link",
            target_id=link_id,
            payload={"link_id": link_id, "reason": reason, "confirmed": confirmed},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def create_quote(
        self,
        issue_id,
        command: QuoteCreate,
        idempotency_key: str,
        *,
        expected_revision: int,
        transaction: MaintenanceTransaction | None = None,
    ):
        def op(tx):
            uuid(idempotency_key, "idempotencyKey")
            fp = fingerprint("quote", {"issueId": issue_id, "command": command.__dict__})
            issue = self._require(tx.issue, issue_id, "Issue")
            if issue["status"] not in {"open", "in_progress"}:
                raise MaintenanceConflictError("Quotes require an active issue.", "issue_closed")
            provider = self._active_provider(tx, command.provider_party_id)
            today = self._quote_day(tx, issue)
            if command.received_on > today:
                raise MaintenanceError("receivedOn cannot be in the future for the property.")
            if command.replaces_quote_id:
                old = self._require(tx.quote, command.replaces_quote_id, "Quote")
                if (
                    old["issue_id"] != issue_id
                    or old["provider_party_id"] != command.provider_party_id
                    or not (old["withdrawn_at"] or old["declined_at"])
                ):
                    raise MaintenanceConflictError(
                        "Replacement must target a withdrawn or declined quote for the same issue and provider."
                    )
                if tx.quote_replacement(command.replaces_quote_id):
                    raise MaintenanceConflictError(
                        "Quote already has a replacement.", "quote_replaced"
                    )
            now = _stamp()
            item = {
                "id": str(uuid4()),
                "issue_id": issue_id,
                "provider_party_id": command.provider_party_id,
                "provider_display_name_snapshot": provider["display_name"],
                "label": command.label,
                "scope_summary": command.scope_summary,
                "amount_minor": command.amount,
                "currency_code": "USD",
                "received_on": command.received_on,
                "valid_through": command.valid_through,
                "earliest_work_start_on": command.earliest_work_start_on,
                "estimated_work_finish_on": command.estimated_work_finish_on,
                "terms_notes": command.terms_notes,
                "replaces_quote_id": command.replaces_quote_id,
                "withdrawn_at": None,
                "withdrawal_reason": None,
                "declined_at": None,
                "decline_reason": None,
                "idempotency_key": idempotency_key,
                "request_fingerprint": fp,
                "created_at": now,
            }
            tx.insert_quote(item)
            self._audit(
                tx, "maintenance_quote", item["id"], "created", None, _dict(item), "quote_created"
            )
            return _dict(item)

        return execute_command(
            self.unit_of_work,
            op,
            action="create_quote",
            target_kind="issue",
            target_id=issue_id,
            payload={"issue_id": issue_id, "command": command},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def withdraw_quote(
        self,
        quote_id,
        reason,
        confirmed,
        **options: Unpack[CommandOptions],
    ):
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            nonlocal reason
            if type(confirmed) is not bool or not confirmed:
                raise MaintenanceError("Explicit confirmation is required.")
            reason = maintenance_text(reason, "withdrawalReason", 1000, required=True)
            old = self._require(tx.quote, quote_id, "Quote")
            if old["withdrawn_at"]:
                raise MaintenanceConflictError("Quote is already withdrawn.", "quote_withdrawn")
            if old["declined_at"]:
                raise MaintenanceConflictError("Quote is already declined.", "quote_declined")
            current = tx.current_assignment(old["issue_id"])
            if current and current["quote_id"] == quote_id:
                raise MaintenanceConflictError(
                    "End or replace the current assignment before withdrawing its quote.",
                    "quote_assigned",
                )
            new = {**old, "withdrawn_at": _stamp(), "withdrawal_reason": reason}
            tx.replace_quote(quote_id, new)
            self._audit(
                tx,
                "maintenance_quote",
                quote_id,
                "withdrawn",
                _dict(old),
                _dict(new),
                "quote_withdrawn",
                narrative=reason,
            )
            return _dict(new)

        return execute_command(
            self.unit_of_work,
            op,
            action="withdraw_quote",
            target_kind="quote",
            target_id=quote_id,
            payload={"quote_id": quote_id, "reason": reason, "confirmed": confirmed},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def decline_quote(
        self,
        quote_id,
        reason,
        confirmed,
        **options: Unpack[CommandOptions],
    ):
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            nonlocal reason
            if type(confirmed) is not bool or not confirmed:
                raise MaintenanceError("Explicit confirmation is required.")
            reason = maintenance_text(reason, "declineReason", 1000, required=True)
            old = self._require(tx.quote, quote_id, "Quote")
            if old["withdrawn_at"]:
                raise MaintenanceConflictError("Quote is already withdrawn.", "quote_withdrawn")
            if old["declined_at"]:
                raise MaintenanceConflictError("Quote is already declined.", "quote_declined")
            current = tx.current_assignment(old["issue_id"])
            if current and current["quote_id"] == quote_id:
                raise MaintenanceConflictError(
                    "End or replace the current assignment before declining its quote.",
                    "quote_assigned",
                )
            new = {**old, "declined_at": _stamp(), "decline_reason": reason}
            tx.replace_quote(quote_id, new)
            self._audit(
                tx,
                "maintenance_quote",
                quote_id,
                "declined",
                _dict(old),
                _dict(new),
                "quote_declined",
                narrative=reason,
            )
            return _dict(new)

        return execute_command(
            self.unit_of_work,
            op,
            action="decline_quote",
            target_kind="quote",
            target_id=quote_id,
            payload={"quote_id": quote_id, "reason": reason, "confirmed": confirmed},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def create_assignment(
        self,
        issue_id,
        command: AssignmentCreate,
        idempotency_key: str,
        **options: Unpack[CommandOptions],
    ):
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            return self._create_assignment_record(tx, issue_id, command, idempotency_key)

        return execute_command(
            self.unit_of_work,
            op,
            action="create_assignment",
            target_kind="issue",
            target_id=issue_id,
            payload={"issue_id": issue_id, "command": command},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def _create_assignment_record(self, tx, issue_id, command: AssignmentCreate, idempotency_key):
        uuid(idempotency_key, "idempotencyKey")
        fp = fingerprint("assignment", {"issueId": issue_id, "command": command.__dict__})
        issue = self._require(tx.issue, issue_id, "Issue")
        if issue["status"] not in {"open", "in_progress"}:
            raise MaintenanceConflictError("Assignments require an active issue.", "issue_closed")
        provider = self._validate_assignment_provider(tx, command)
        self._validate_assignment_quote(tx, issue_id, issue, command)
        correlation = str(uuid4())
        current = self._replace_current_assignment(tx, issue_id, command, correlation)
        item = {
            "id": str(uuid4()),
            "issue_id": issue_id,
            "provider_party_id": command.provider_party_id,
            "provider_display_name_snapshot": provider["display_name"],
            "quote_id": command.quote_id,
            "provider_selection_status_snapshot": provider["selection_status"],
            "selection_reason": command.selection_reason,
            "avoid_override_reason": command.avoid_override_reason,
            "instructions": command.instructions,
            "replaces_assignment_id": current["id"] if current else None,
            "assigned_at": _stamp(),
            "ended_at": None,
            "end_reason": None,
            "idempotency_key": idempotency_key,
            "request_fingerprint": fp,
        }
        tx.insert_assignment(item)
        self._audit(
            tx,
            "maintenance_assignment",
            item["id"],
            "created",
            None,
            _dict(item),
            "assignment_created",
            correlation_id=correlation,
        )
        return _dict(item)

    def _validate_assignment_provider(self, tx, command: AssignmentCreate):
        provider = self._active_provider(tx, command.provider_party_id)
        if provider["selection_status"] == "avoid" and (
            command.avoid_override_confirmed is not True or command.avoid_override_reason is None
        ):
            raise MaintenanceConflictError(
                "Avoided provider assignment requires confirmation and a reason.",
                "avoid_override_required",
            )
        if not provider["has_official_id"]:
            raise MaintenanceConflictError(
                "Record at least one official ID for this provider before assigning maintenance work. Only masked details are needed.",
                "provider_official_id_required",
            )
        if provider["selection_status"] != "avoid" and command.avoid_override_reason is not None:
            raise MaintenanceError("avoidOverrideReason applies only to an avoided provider.")
        return provider

    def _validate_assignment_quote(self, tx, issue_id, issue, command: AssignmentCreate):
        if not command.quote_id:
            return
        quote = self._require(tx.quote, command.quote_id, "Quote")
        today = self._quote_day(tx, issue)
        if (
            quote["issue_id"] != issue_id
            or quote["provider_party_id"] != command.provider_party_id
            or quote["withdrawn_at"]
            or quote["declined_at"]
            or (quote["valid_through"] and quote["valid_through"] < today)
        ):
            raise MaintenanceConflictError(
                "Assignment quote is not an active compatible quote.", "quote_unavailable"
            )

    def _replace_current_assignment(self, tx, issue_id, command: AssignmentCreate, correlation):
        current = tx.current_assignment(issue_id)
        if current:
            if command.replaces_assignment_id != current["id"]:
                raise MaintenanceConflictError(
                    "Current assignment must be explicitly replaced.", "current_assignment"
                )
            ended = {**current, "ended_at": _stamp(), "end_reason": command.end_reason}
            tx.replace_assignment(current["id"], ended)
            self._audit(
                tx,
                "maintenance_assignment",
                current["id"],
                "ended",
                _dict(current),
                _dict(ended),
                "assignment_reassigned",
                narrative=command.end_reason,
                correlation_id=correlation,
            )
            return current
        if command.replaces_assignment_id is not None:
            raise MaintenanceConflictError(
                "Replacement assignment is not current.", "stale_replacement"
            )
        return None

    def end_assignment(
        self,
        assignment_id,
        reason,
        confirmed,
        **options: Unpack[CommandOptions],
    ):
        idempotency_key = options["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            nonlocal reason
            if type(confirmed) is not bool or not confirmed:
                raise MaintenanceError("Explicit confirmation is required.")
            reason = maintenance_text(reason, "endReason", 1000, required=True)
            old = self._require(tx.assignment, assignment_id, "Assignment")
            if old["ended_at"]:
                raise MaintenanceConflictError("Assignment is already ended.", "assignment_ended")
            new = {**old, "ended_at": _stamp(), "end_reason": reason}
            tx.replace_assignment(assignment_id, new)
            self._audit(
                tx,
                "maintenance_assignment",
                assignment_id,
                "ended",
                _dict(old),
                _dict(new),
                "assignment_ended",
                narrative=reason,
            )
            return _dict(new)

        return execute_command(
            self.unit_of_work,
            op,
            action="end_assignment",
            target_kind="assignment",
            target_id=assignment_id,
            payload={"assignment_id": assignment_id, "reason": reason, "confirmed": confirmed},
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def create_follow_up(
        self,
        issue_id,
        title,
        *details,
        **options,
    ):
        detail_names = ("notes", "priority", "due_at_utc", "due_timezone", "idempotency_key")
        resolved = dict(zip(detail_names, details, strict=False))
        for name in detail_names[len(details) :]:
            resolved[name] = options[name]
        notes = resolved["notes"]
        priority = resolved["priority"]
        due_at_utc = resolved["due_at_utc"]
        due_timezone = resolved["due_timezone"]
        idempotency_key = resolved["idempotency_key"]
        expected_revision = options["expected_revision"]
        transaction = options.get("transaction")

        def op(tx):
            uuid(idempotency_key, "idempotencyKey")
            payload = {
                "issueId": issue_id,
                "title": title,
                "notes": notes,
                "priority": priority,
                "dueAtUtc": due_at_utc,
                "dueTimezone": due_timezone,
            }
            fp = fingerprint("follow_up", payload)
            issue = self._require(tx.issue, issue_id, "Issue")
            if issue["status"] not in {"open", "in_progress"}:
                raise MaintenanceConflictError(
                    "Follow-ups require an active issue.", "issue_closed"
                )
            now = _stamp()
            correlation = str(uuid4())
            try:
                from app.modules.tasks.application.service import TaskCreateCommand, TaskError

                command = TaskCreateCommand(
                    title,
                    notes,
                    "open",
                    priority,
                    due_at_utc,
                    due_timezone,
                    False,
                    "maintenance_issue",
                    issue_id,
                    issue["summary"],
                )
                task = tx.create_task(command, correlation_id=correlation)
            except TaskError as error:
                raise MaintenanceError(str(error)) from error
            tx.insert_follow_up_operation(
                {
                    "idempotency_key": idempotency_key,
                    "request_fingerprint": fp,
                    "issue_id": issue_id,
                    "task_id": task.id,
                    "correlation_id": correlation,
                    "created_at": now,
                }
            )
            tx.record_change(
                entity_type="maintenance_issue",
                entity_id=issue_id,
                action="follow_up_created",
                before=None,
                after={"taskId": task.id},
                reason="maintenance_follow_up",
                correlation_id=correlation,
            )
            return _task_summary(
                {
                    "id": task.id,
                    "title": task.title,
                    "status": task.status,
                    "priority": task.priority,
                    "due_at_utc": task.due_at_utc,
                    "due_timezone": task.due_timezone,
                    "is_all_day": task.is_all_day,
                    "related_entity_type": task.related_entity_type,
                    "related_entity_id": task.related_entity_id,
                }
            )

        return execute_command(
            self.unit_of_work,
            op,
            action="create_follow_up",
            target_kind="issue",
            target_id=issue_id,
            payload={
                "issue_id": issue_id,
                "title": title,
                "notes": notes,
                "priority": priority,
                "due_at_utc": due_at_utc,
                "due_timezone": due_timezone,
            },
            idempotency_key=idempotency_key,
            expected_revision=expected_revision,
            transaction=transaction,
        )

    def list_issues(self, **options: Unpack[IssueListOptions]):
        filters, page_size, sort_by, cursor = _parse_issue_list_options(options)

        def op(tx):
            records, resume_cursor = tx.issues_page(
                filters,
                IssuePage(sort_by=sort_by, cursor=cursor, limit=page_size + 1),
            )
            page = records[:page_size]
            next_cursor = _format_issue_next_cursor(records, page_size, sort_by, resume_cursor)
            projection = tx.projection([row["id"] for row in page], include_detail=False)
            return {
                "items": [self._summary(projection[row["id"]]) for row in page],
                "nextCursor": next_cursor,
            }

        return self.unit_of_work.read(op)

    def command_receipt(self, operation_id: str):
        operation_id = uuid(operation_id, "operationId")

        def read(tx):
            receipt = tx.command_receipt(operation_id)
            if receipt is None:
                raise MaintenanceNotFoundError("Command receipt was not found.")
            return receipt_view(receipt)

        return self.unit_of_work.read(read)

    def detail(self, issue_id):
        return self.unit_of_work.read(lambda tx: self._detail(tx, issue_id))

    @staticmethod
    def _quote_day(tx, issue):
        context = tx.issue_context(issue["property_id"], issue["space_id"])
        return datetime.now(ZoneInfo(context["property"]["time_zone"])).date().isoformat()

    def _appointment_context(self, tx, issue_id):
        issue = self._require(tx.issue, issue_id, "Issue")
        context = tx.issue_context(issue["property_id"], issue["space_id"])
        if (
            issue["status"] not in {"open", "in_progress"}
            or not context
            or context["property"]["status"] != "active"
            or (context["space"] and context["space"]["status"] != "active")
        ):
            raise MaintenanceConflictError(
                "Appointment requires an active issue context.", "archived_context"
            )
        return context

    def quote_comparison(self, issue_id, limit=50, offset=0):
        if not 1 <= limit <= 100 or not 0 <= offset <= 2**63 - 1:
            raise MaintenanceError("Invalid quote page.")

        def op(tx):
            projection = tx.comparison_projection(issue_id, limit, offset)
            if issue_id not in projection:
                raise MaintenanceNotFoundError("Issue was not found.")
            flags = projection[issue_id]["assignment_flags"]
            return {
                "issueId": issue_id,
                "nextOffset": offset + limit if projection[issue_id]["more"] else None,
                "quotes": [
                    {
                        **self._provider_state(
                            _dict(item), projection[issue_id]["provider_states"]
                        ),
                        "documentCount": projection[issue_id]["quote_document_counts"].get(
                            item["id"], 0
                        ),
                        "isCurrentAssignment": bool(flags.get(item["id"], (0, 0))[0]),
                        "isHistoricalAssignment": bool(flags.get(item["id"], (0, 0))[1]),
                    }
                    for item in projection[issue_id]["quotes"]
                ],
            }

        return self.unit_of_work.read(op)

    def _require(self, getter, item_id, name):
        row = getter(item_id)
        if row is None:
            raise MaintenanceNotFoundError(f"{name} was not found.")
        return row

    def _active_provider(self, tx, party_id):
        provider = tx.provider_context(party_id)
        if provider is None:
            raise MaintenanceNotFoundError("Provider profile was not found.")
        if provider["party_archived_at"] or provider["archived_at"]:
            raise MaintenanceConflictError("Provider must be active.", "archived_provider")
        return provider

    def _validated_appointment_links(self, tx, issue_id, assignment_id, provider_party_id):
        if assignment_id is not None:
            assignment = self._require(tx.assignment, assignment_id, "Assignment")
            if assignment["issue_id"] != issue_id:
                raise MaintenanceConflictError(
                    "Appointment assignment does not belong to this issue.", "invalid_assignment"
                )
            if (
                provider_party_id is not None
                and provider_party_id != assignment["provider_party_id"]
            ):
                raise MaintenanceConflictError(
                    "Appointment provider must match the linked assignment provider.",
                    "provider_mismatch",
                )
            provider_party_id = assignment["provider_party_id"]
        elif provider_party_id is not None:
            if tx.provider_context(provider_party_id) is None:
                raise MaintenanceNotFoundError("Provider profile was not found.")
        return assignment_id, provider_party_id

    def _validated_reporter(self, tx, reporter, context: _ReporterContext):
        property_id = context.property_id
        space_id = context.space_id
        reported_at_utc = context.reported_at_utc
        time_zone = context.time_zone
        reported_on = (
            datetime.fromisoformat(reported_at_utc)
            .astimezone(ZoneInfo(time_zone))
            .date()
            .isoformat()
        )
        if reporter.subject_kind == "local_operator":
            if reporter.role == "owner" and not tx.reporter_is_owner(
                property_id, None, reported_on
            ):
                raise MaintenanceConflictError(
                    "The local operator does not own this property on the reported date.",
                    "reporter_relationship",
                )
            return {
                "reporter_role": reporter.role,
                "reporter_subject_kind": "local_operator",
                "reporter_party_id": None,
                "reporter_display_name_snapshot": "Local operator",
            }
        party = tx.reporter_party(reporter.party_id)
        if party is None:
            raise MaintenanceNotFoundError("Reporter party was not found.")
        if party.archived_at is not None:
            if (
                not reporter.historical_selection_confirmed
                or not reporter.historical_selection_reason
            ):
                raise MaintenanceConflictError(
                    "Archived reporter selection requires historical confirmation.",
                    "archived_reporter",
                )
            if reported_on >= datetime.now(ZoneInfo(time_zone)).date().isoformat():
                raise MaintenanceConflictError(
                    "Archived reporter selection is only available for a backdated issue.",
                    "archived_reporter",
                )
        elif reporter.historical_selection_confirmed is not None:
            raise MaintenanceConflictError(
                "Historical reporter selection applies only to archived parties.",
                "historical_reporter",
            )
        if reporter.role == "owner" and not tx.reporter_is_owner(
            property_id, reporter.party_id, reported_on
        ):
            raise MaintenanceConflictError(
                "Reporter was not an owner on the reported date.", "reporter_relationship"
            )
        if reporter.role == "tenant" and not tx.reporter_is_tenant(
            property_id, space_id, reporter.party_id, reported_on
        ):
            raise MaintenanceConflictError(
                "Reporter was not a tenant for this issue context on the reported date.",
                "reporter_relationship",
            )
        return {
            "reporter_role": reporter.role,
            "reporter_subject_kind": "party",
            "reporter_party_id": reporter.party_id,
            "reporter_display_name_snapshot": party.display_name,
        }

    def _detail(self, tx, issue_id):
        projection = tx.projection([issue_id])
        if issue_id not in projection:
            raise MaintenanceNotFoundError("Issue was not found.")
        return self._detail_projection(projection[issue_id])

    def _file(self, item):
        return {
            "id": item.id,
            "entityType": item.entity_type,
            "entityId": item.entity_id,
            "purpose": item.purpose,
            "fileId": item.file_id,
            "createdAt": item.created_at,
            "archivedAt": item.archived_at,
            "archiveReason": item.archive_reason,
            "originalName": item.original_name,
            "mediaType": item.media_type,
            "sizeBytes": item.size_bytes,
            "contentSha256": item.content_sha256,
            "storageState": item.storage_state,
            "integrityCheckState": item.integrity_check_state,
            "available": item.storage_state == "available",
            "verifiedAt": item.verified_at,
        }

    def _detail_projection(self, projection):
        issue = projection["issue"]
        result = _dict(issue)
        for key in (
            "reporterRole",
            "reporterSubjectKind",
            "reporterPartyId",
            "reporterDisplayNameSnapshot",
        ):
            result.pop(key, None)
        context = projection["context"] or {}
        result["property"] = {
            "id": issue["property_id"],
            "displayName": context.get("property_display_name"),
            "status": context.get("property_status"),
            "timeZone": context.get("time_zone"),
        }
        result["space"] = (
            None
            if issue["space_id"] is None
            else {
                "id": issue["space_id"],
                "displayName": context.get("space_display_name"),
                "status": context.get("space_status"),
            }
        )
        result["files"] = [self._file(item) for item in projection["files"]]
        result["appointments"] = [
            {
                **_dict(item),
                "files": [
                    self._file(link) for link in projection["appointment_files"].get(item["id"], [])
                ],
            }
            for item in projection["appointments"]
        ]
        result["costContexts"] = [
            {
                **_dict(item),
                "files": [
                    self._file(link) for link in projection["cost_files"].get(item["id"], [])
                ],
            }
            for item in projection["costs"]
        ]
        result["quotes"] = [
            {
                **self._provider_state(_dict(item), projection["provider_states"]),
                "files": [
                    self._file(link) for link in projection["quote_files"].get(item["id"], [])
                ],
            }
            for item in projection["quotes"]
        ]
        result["assignments"] = [
            {
                **self._provider_state(_dict(item), projection["provider_states"]),
                "files": [
                    self._file(link) for link in projection["assignment_files"].get(item["id"], [])
                ],
            }
            for item in projection["assignments"]
        ]
        result["workJournalPreview"] = [
            {
                **_dict(item),
                "effectiveKind": item["corrected_entry_kind"] or item["entry_kind"],
                "isEffective": item["id"] not in projection["journal_corrected_ids"],
                "files": [
                    self._file(link) for link in projection["journal_files"].get(item["id"], [])
                ],
            }
            for item in projection["journals"]
        ]
        result["workJournalEntryCount"] = projection["journal_count"]
        # Preview is intentionally capped at ten rows; the count is not.
        # Only active links are evidence for the current issue state.
        result["activeCompletionEvidenceCount"] = projection["journal_evidence_count"]
        journal_summary = projection["journal_summary"]

        def timing_view(item):
            if item is None:
                return None
            return {
                **_dict(item),
                "effectiveKind": item["effective_kind"],
                "isEffective": True,
                "files": [],
            }

        result["actualWorkStarted"] = timing_view(journal_summary["actual_work_started"])
        result["actualWorkCompleted"] = timing_view(journal_summary["actual_work_completed"])
        result["expenseLinks"] = [
            {
                **_dict(item),
                "expense": _camel_mapping(projection["expenses"].get(item["expense_id"])),
            }
            for item in projection["links"]
        ]
        result["costSummary"] = self._cost_summary(projection)
        result["tasks"] = [_camel_mapping(item) for item in projection["tasks"]]
        result["reporter"] = self._reporter_view(issue, projection["party_states"])
        result["communications"] = [
            self._communication_view(item) for item in projection["communications"]
        ]
        return result

    def _summary(self, projection):
        issue = projection["issue"]
        context = projection["context"] or {}
        scheduled = next(
            (
                item
                for item in reversed(projection["appointments"])
                if item["status"] == "scheduled"
            ),
            None,
        )
        evidence_count = (
            projection["evidence_count"]
            if projection["evidence_count"] is not None
            else len(projection["files"])
            + sum(
                len(projection["appointment_files"].get(item["id"], []))
                for item in projection["appointments"]
            )
            + sum(len(projection["cost_files"].get(item["id"], [])) for item in projection["costs"])
            + sum(
                len(projection["quote_files"].get(item["id"], [])) for item in projection["quotes"]
            )
            + sum(
                len(projection["assignment_files"].get(item["id"], []))
                for item in projection["assignments"]
            )
            + sum(
                len(projection["journal_files"].get(item["id"], []))
                for item in projection["journals"]
            )
        )
        current_assignment = next(
            (item for item in projection["assignments"] if item["ended_at"] is None), None
        )
        return {
            "id": issue["id"],
            "revision": issue["revision"],
            "propertyId": issue["property_id"],
            "spaceId": issue["space_id"],
            "summary": issue["summary"],
            "category": issue["category"],
            "priority": issue["priority"],
            "status": issue["status"],
            "reportedAtUtc": issue["reported_at_utc"],
            "reportedTimezone": issue["reported_timezone"],
            "reporter": self._reporter_view(issue),
            "property": {
                "id": issue["property_id"],
                "displayName": context.get("property_display_name"),
            },
            "space": None
            if issue["space_id"] is None
            else {"id": issue["space_id"], "displayName": context.get("space_display_name")},
            "currentAppointment": None
            if scheduled is None
            else {
                "id": scheduled["id"],
                "startsAtUtc": scheduled["starts_at_utc"],
                "endsAtUtc": scheduled["ends_at_utc"],
                "status": scheduled["status"],
            },
            "activeFollowUpCount": sum(
                1 for task in projection["tasks"] if task["status"] in {"open", "in_progress"}
            ),
            "evidenceCount": evidence_count,
            "linkedExpenseCount": sum(
                1 for link in projection["links"] if link["archived_at"] is None
            ),
            "activeQuoteCount": sum(
                1
                for quote in projection["quotes"]
                if quote["withdrawn_at"] is None and quote["declined_at"] is None
            ),
            "currentAssignmentProviderSnapshot": None
            if current_assignment is None
            else current_assignment["provider_display_name_snapshot"],
        }

    def _cost_summary(self, projection):
        active_costs = [item for item in projection["costs"] if item["voided_at"] is None]
        estimates = sorted(
            [item for item in active_costs if item["context_kind"] == "operator_estimate"],
            key=lambda item: (item["observed_on"], item["created_at"], item["id"]),
        )
        work_reported = sorted(
            [item for item in active_costs if item["context_kind"] == "work_reported"],
            key=lambda item: (item["observed_on"], item["created_at"], item["id"]),
        )
        latest_estimate = estimates[-1]["amount_minor"] if estimates else None
        latest_work_reported = work_reported[-1]["amount_minor"] if work_reported else None
        quotes_by_id = {item["id"]: item for item in projection["quotes"]}
        assignments = projection["assignments"]
        accepted_assignment = next(
            (item for item in assignments if item["ended_at"] is None and item["quote_id"]),
            next((item for item in assignments if item["quote_id"]), None),
        )
        accepted_quote = (
            quotes_by_id[accepted_assignment["quote_id"]]["amount_minor"]
            if accepted_assignment and accepted_assignment["quote_id"] in quotes_by_id
            else None
        )
        linked_expenses_minor = 0
        for link in projection["links"]:
            if link["archived_at"] is not None:
                continue
            expense = projection["expenses"].get(link["expense_id"])
            if expense and expense.get("lifecycle_status") != "voided":
                linked_expenses_minor += expense["net_amount_minor"]
        baseline = accepted_quote if accepted_quote is not None else latest_estimate
        variance = (
            linked_expenses_minor - baseline
            if linked_expenses_minor > 0 and baseline is not None
            else None
        )
        return {
            "latestEstimateMinor": latest_estimate,
            "latestWorkReportedMinor": latest_work_reported,
            "acceptedQuoteMinor": accepted_quote,
            "linkedExpensesMinor": linked_expenses_minor,
            "varianceMinor": variance,
            "currencyCode": "USD",
        }

    def _provider_state(self, item, states):
        return {
            **item,
            **states.get(
                item["providerPartyId"],
                {"currentPartyState": None, "currentProviderProfileState": None},
            ),
        }

    def _reporter_view(self, issue, party_states=None):
        result = {
            "role": issue["reporter_role"],
            "subjectKind": issue["reporter_subject_kind"],
            "partyId": issue["reporter_party_id"],
            "displayName": issue["reporter_display_name_snapshot"],
        }
        if issue["reporter_party_id"] is not None and party_states is not None:
            result["currentPartyState"] = party_states.get(issue["reporter_party_id"])
        return result

    def _communication_view(self, item):
        return {
            "id": item["id"],
            "subject": item["subject"],
            "channel": item["channel"],
            "direction": item["direction"],
            "status": item["status"],
            "occurredAtUtc": item["occurred_at_utc"],
            "occurredTimezone": item["occurred_timezone"],
        }

    def _audit(
        self,
        tx,
        entity_type,
        entity_id,
        *change,
        narrative=None,
        correlation_id=None,
    ):
        action, before, after, reason = change
        # General activity exposes only stable action labels.  Free-form
        # operator narratives remain in a snapshot field redacted by the
        # maintenance activity policy, while contextual history retains them.
        if narrative:
            after = {**after, "operatorNarrative": narrative}
        tx.record_change(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            before=before,
            after=after,
            reason=reason,
            correlation_id=correlation_id or str(uuid4()),
        )


def _validate_transition_request(action, reason, confirmed):
    if action in {"resolve", "cancel", "reopen"}:
        if type(confirmed) is not bool or not confirmed:
            raise MaintenanceError("Explicit confirmation is required.")
        return maintenance_text(reason, "reason", 1000, required=True)
    if action not in {"start", "return_to_open"}:
        raise MaintenanceError("Transition is invalid.")
    return reason


def _validate_transition_state(tx, issue_id, old, action) -> None:
    if action == "start" and old["status"] != "open":
        raise MaintenanceConflictError("Issue cannot be started.")
    if action == "return_to_open" and old["status"] != "in_progress":
        raise MaintenanceConflictError("Issue cannot return to open.")
    if action in {"resolve", "cancel"} and old["status"] not in {"open", "in_progress"}:
        raise MaintenanceConflictError("Issue cannot transition.")
    if action == "reopen" and old["status"] not in {"resolved", "cancelled"}:
        raise MaintenanceConflictError("Issue cannot be reopened.")
    if action in {"resolve", "cancel"} and any(
        x["status"] == "scheduled" and x["starts_at_utc"] > _stamp()
        for x in tx.appointments_for_issue(issue_id)
    ):
        verb = "resolving" if action == "resolve" else "cancelling"
        raise MaintenanceConflictError(
            f"This issue still has an upcoming scheduled appointment. Complete or cancel it before {verb} the issue.",
            "scheduled_appointment",
        )


def _transitioned_issue(old, action, reason):
    now = _stamp()
    new = {
        **old,
        "status": {
            "start": "in_progress",
            "return_to_open": "open",
            "resolve": "resolved",
            "cancel": "cancelled",
            "reopen": "open",
        }[action],
        "updated_at": now,
        "resolution_summary": reason if action == "resolve" else None,
        "resolved_at": now if action == "resolve" else None,
        "cancellation_reason": reason if action == "cancel" else None,
        "cancelled_at": now if action == "cancel" else None,
    }
    # Reopen keeps the former terminal narrative in historical audit
    # snapshots, but clears terminal fields on the current record.
    if action == "reopen":
        new.update(
            resolution_summary=None,
            resolved_at=None,
            cancellation_reason=None,
            cancelled_at=None,
        )
    return new


def _parse_issue_list_options(options: IssueListOptions):
    page_size = options.get("page_size", 100)
    sort_by = options.get("sort_by", "priority")
    cursor = options.get("cursor")
    if not isinstance(page_size, int) or not 1 <= page_size <= 500:
        raise MaintenanceError("pageSize must be between 1 and 500.")
    if sort_by not in {"priority", "reported_newest", "reported_oldest", "updated_newest"}:
        raise MaintenanceError("sortBy is invalid.")
    _validate_issue_filter_ids(options)
    _validate_issue_filter_enums(options)
    _validate_issue_filter_booleans(options)
    filters = IssueFilter(
        property_id=options.get("property_id"),
        space_id=options.get("space_id"),
        category=options.get("category"),
        priority=options.get("priority"),
        status=options.get("status"),
        statuses=options.get("statuses"),
        reporter_role=options.get("reporter_role"),
        reporter_party_id=options.get("reporter_party_id"),
        reporter_subject_kind=options.get("reporter_subject_kind"),
        provider_party_id=options.get("provider_party_id"),
        has_active_quote=options.get("has_active_quote"),
        has_current_assignment=options.get("has_current_assignment"),
        reported_from=options.get("reported_from"),
        reported_to=options.get("reported_to"),
        appointment_from=options.get("appointment_from"),
        appointment_to=options.get("appointment_to"),
        has_evidence=options.get("has_evidence"),
        has_linked_expense=options.get("has_linked_expense"),
        expense_id=options.get("expense_id"),
        has_active_task=options.get("has_active_task"),
        search=options.get("search"),
    )
    return filters, page_size, sort_by, cursor


def _validate_issue_filter_ids(options: IssueListOptions) -> None:
    for key, name in (
        ("property_id", "propertyId"),
        ("space_id", "spaceId"),
        ("reporter_party_id", "reporterPartyId"),
        ("provider_party_id", "providerPartyId"),
        ("expense_id", "expenseId"),
    ):
        value = options.get(key)
        if value is not None:
            uuid(value, name)


def _validate_issue_filter_enums(options: IssueListOptions) -> None:
    category = options.get("category")
    priority = options.get("priority")
    status = options.get("status")
    statuses = options.get("statuses")
    reporter_role = options.get("reporter_role")
    reporter_subject_kind = options.get("reporter_subject_kind")
    if category is not None and category not in CATEGORIES:
        raise MaintenanceError("Category is invalid.")
    if priority is not None and priority not in PRIORITIES:
        raise MaintenanceError("Priority is invalid.")
    allowed_statuses = {"open", "in_progress", "resolved", "cancelled"}
    if status is not None and status not in allowed_statuses:
        raise MaintenanceError("Status is invalid.")
    if statuses is not None and (not statuses or not allowed_statuses.issuperset(statuses)):
        raise MaintenanceError("Statuses are invalid.")
    if reporter_role is not None and reporter_role not in REPORTER_ROLES:
        raise MaintenanceError("Reporter role is invalid.")
    if reporter_subject_kind is not None and reporter_subject_kind not in REPORTER_SUBJECT_KINDS:
        raise MaintenanceError("Reporter subject kind is invalid.")


def _validate_issue_filter_booleans(options: IssueListOptions) -> None:
    for key, name in (
        ("has_evidence", "hasEvidence"),
        ("has_linked_expense", "hasLinkedExpense"),
        ("has_active_task", "hasActiveTask"),
        ("has_active_quote", "hasActiveQuote"),
        ("has_current_assignment", "hasCurrentAssignment"),
    ):
        value = options.get(key)
        if value is not None and type(value) is not bool:
            raise MaintenanceError(f"{name} must be a boolean.")


def _format_issue_next_cursor(records, page_size: int, sort_by: str, resume_cursor):
    if len(records) > page_size:
        tail = records[page_size - 1]
        if sort_by in {"reported_newest", "reported_oldest"}:
            return f"{sort_by}|{tail['reported_at_utc']}|{tail['id']}"
        if sort_by == "updated_newest":
            return f"{sort_by}|{tail['updated_at']}|{tail['id']}"
        return f"{tail['priority']}|{tail['reported_at_utc']}|{tail['id']}"
    if resume_cursor is not None:
        if sort_by == "priority":
            return "|".join(resume_cursor)
        return f"{sort_by}|{'|'.join(resume_cursor)}"
    return None
