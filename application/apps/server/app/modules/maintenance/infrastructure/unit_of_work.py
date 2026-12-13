"""SQLite persistence for MAINT-001.

Cross-module facts are provided by owner-owned, transaction-aware readers.  This
adapter deliberately knows only maintenance tables.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import and_, asc, case, desc, exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.maintenance.application.ports import IssueFilter, IssuePage
from app.modules.maintenance.domain.models import MaintenanceConflictError
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

from .sqlalchemy_models import (
    MaintenanceAppointmentModel,
    MaintenanceAssignmentModel,
    MaintenanceCostContextModel,
    MaintenanceCommandReceiptModel,
    MaintenanceFollowUpOperationModel,
    MaintenanceIssueExpenseLinkModel,
    MaintenanceIssueModel,
    MaintenanceQuoteModel,
    MaintenanceWorkJournalEntryModel,
)

MODELS = {
    "issue": MaintenanceIssueModel,
    "appointment": MaintenanceAppointmentModel,
    "cost": MaintenanceCostContextModel,
    "expense_link": MaintenanceIssueExpenseLinkModel,
    "follow_up_operation": MaintenanceFollowUpOperationModel,
    "quote": MaintenanceQuoteModel,
    "assignment": MaintenanceAssignmentModel,
    "work_journal": MaintenanceWorkJournalEntryModel,
}


@dataclass(frozen=True)
class MaintenanceReaders:
    portfolio: object = None
    finance: object = None
    tasks: object = None
    task_operations: object = None
    files: object = None
    parties: object = None
    leases: object = None
    communications: object = None
    providers: object = None


class SQLiteMaintenanceTransaction:
    def __init__(self, connection, recorder, readers: MaintenanceReaders):
        self.connection, self.recorder = connection, recorder
        self._operation_id = None
        self._command_changed = False
        self.portfolio = readers.portfolio
        self.finance = readers.finance
        self.tasks = readers.tasks
        self.task_operations = readers.task_operations
        self.files = readers.files
        self.parties = readers.parties
        self.leases = readers.leases
        self.communications = readers.communications
        self.providers = readers.providers

    def _get(self, kind, item_id):
        model = MODELS[kind]
        row = self.connection.execute(select(model).where(model.id == item_id)).mappings().first()
        return dict(row) if row else None

    def command_receipt_by_key(self, key):
        row = (
            self.connection.execute(
                select(MaintenanceCommandReceiptModel).where(
                    MaintenanceCommandReceiptModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    def command_receipt(self, operation_id):
        row = (
            self.connection.execute(
                select(MaintenanceCommandReceiptModel).where(
                    MaintenanceCommandReceiptModel.id == operation_id
                )
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    def insert_command_receipt(self, values):
        self.connection.execute(MaintenanceCommandReceiptModel.__table__.insert().values(**values))

    @contextmanager
    def command_scope(self, operation_id):
        previous = self._operation_id, self._command_changed
        self._operation_id, self._command_changed = operation_id, False
        try:
            yield
        finally:
            self._operation_id, self._command_changed = previous

    def command_has_changes(self):
        return self._command_changed

    def advance_issue_revision(self, issue_id, expected_revision):
        result = self.connection.execute(
            MaintenanceIssueModel.__table__.update()
            .where(
                MaintenanceIssueModel.id == issue_id,
                MaintenanceIssueModel.revision == expected_revision,
            )
            .values(revision=expected_revision + 1)
        )
        if result.rowcount != 1:
            current = self.issue(issue_id)
            raise MaintenanceConflictError(
                "Issue revision changed.",
                "stale_revision",
                current_revision=current["revision"] if current else None,
            )

    def _by_idempotency_key(self, kind, key):
        model = MODELS[kind]
        row = (
            self.connection.execute(select(model).where(model.idempotency_key == key))
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def _insert(self, kind, values):
        self.connection.execute(MODELS[kind].__table__.insert().values(**values))

    def _replace(self, kind, item_id, values):
        self.connection.execute(
            MODELS[kind].__table__.update().where(MODELS[kind].id == item_id).values(**values)
        )

    def issue(self, item_id):
        return self._get("issue", item_id)

    def appointment(self, item_id):
        return self._get("appointment", item_id)

    def cost_context(self, item_id):
        return self._get("cost", item_id)

    def expense_link(self, item_id):
        return self._get("expense_link", item_id)

    def quote(self, item_id):
        return self._get("quote", item_id)

    def assignment(self, item_id):
        return self._get("assignment", item_id)

    def work_journal(self, item_id):
        return self._get("work_journal", item_id)

    def issue_by_key(self, key):
        return self._by_idempotency_key("issue", key)

    def appointment_by_key(self, key):
        return self._by_idempotency_key("appointment", key)

    def cost_context_by_key(self, key):
        return self._by_idempotency_key("cost", key)

    def expense_link_by_key(self, key):
        return self._by_idempotency_key("expense_link", key)

    def quote_by_key(self, key):
        return self._by_idempotency_key("quote", key)

    def quote_replacement(self, quote_id):
        row = (
            self.connection.execute(
                select(MaintenanceQuoteModel).where(
                    MaintenanceQuoteModel.replaces_quote_id == quote_id
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def assignment_by_key(self, key):
        return self._by_idempotency_key("assignment", key)

    def work_journal_by_key(self, key):
        return self._by_idempotency_key("work_journal", key)

    def work_journal_correction(self, entry_id):
        row = (
            self.connection.execute(
                select(MaintenanceWorkJournalEntryModel).where(
                    MaintenanceWorkJournalEntryModel.corrects_entry_id == entry_id
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def follow_up_by_key(self, key):
        return self._by_idempotency_key("follow_up_operation", key)

    def insert_issue(self, values):
        self._insert("issue", values)

    def replace_issue(self, item_id, values):
        self._replace("issue", item_id, values)

    def insert_appointment(self, values):
        self._insert("appointment", values)

    def replace_appointment(self, item_id, values):
        self._replace("appointment", item_id, values)

    def insert_cost_context(self, values):
        try:
            self._insert("cost", values)
        except IntegrityError as error:
            if "maintenance_cost_contexts.replaces_cost_context_id" in str(error.orig):
                raise MaintenanceConflictError(
                    "Cost context already has a replacement.", "cost_replaced"
                ) from error
            raise

    def replace_cost_context(self, item_id, values):
        self._replace("cost", item_id, values)

    def insert_expense_link(self, values):
        self._insert("expense_link", values)

    def replace_expense_link(self, item_id, values):
        self._replace("expense_link", item_id, values)

    def insert_quote(self, values):
        try:
            self._insert("quote", values)
        except IntegrityError as error:
            if "maintenance_quotes.replaces_quote_id" in str(error.orig):
                raise MaintenanceConflictError(
                    "Quote already has a replacement.", "quote_replaced"
                ) from error
            raise

    def replace_quote(self, item_id, values):
        self._replace("quote", item_id, values)

    def insert_assignment(self, values):
        self._insert("assignment", values)

    def replace_assignment(self, item_id, values):
        self._replace("assignment", item_id, values)

    def insert_work_journal(self, values):
        try:
            self._insert("work_journal", values)
        except IntegrityError as error:
            if "corrects_entry_id" in str(error.orig):
                raise MaintenanceConflictError(
                    "Journal entry already has a correction.", "correction_exists"
                ) from error
            raise

    def insert_follow_up_operation(self, values):
        if self._operation_id:
            values = {**values, "correlation_id": self._operation_id}
        self._insert("follow_up_operation", values)

    def appointments_for_issue(self, issue_id):
        return [
            dict(row)
            for row in self.connection.execute(
                select(MaintenanceAppointmentModel).where(
                    MaintenanceAppointmentModel.issue_id == issue_id
                )
            ).mappings()
        ]

    def current_assignment(self, issue_id):
        row = (
            self.connection.execute(
                select(MaintenanceAssignmentModel).where(
                    MaintenanceAssignmentModel.issue_id == issue_id,
                    MaintenanceAssignmentModel.ended_at.is_(None),
                )
            )
            .mappings()
            .first()
        )
        return None if row is None else dict(row)

    def inspection_observation(self, observation_id):
        from app.modules.inspections.infrastructure.context_reader import (
            SQLiteInspectionContextReader,
        )

        return SQLiteInspectionContextReader().observation_context(self.connection, observation_id)

    def issue_context(self, property_id, space_id):
        context = self.portfolio.context_for_property_space(self.connection, property_id, space_id)
        if context is None:
            return None
        return {
            "property": {
                "id": context["property_id"],
                "display_name": context["property_display_name"],
                "status": context["property_status"],
                "time_zone": context["time_zone"],
            },
            "space": None
            if space_id is None
            else {
                "id": context["space_id"],
                "display_name": context["space_display_name"],
                "status": context["space_status"],
            },
        }

    def reporter_party(self, party_id):
        return self.parties.party(self.connection, party_id) if self.parties else None

    def reporter_party_states(self, party_ids):
        if not party_ids or not self.parties:
            return {}
        return {
            party_id: ("archived" if party.archived_at else "active")
            for party_id, party in self.parties.party_map(self.connection, party_ids).items()
        }

    def provider_context(self, party_id):
        if not self.parties or not self.providers:
            return None
        party = self.parties.party(self.connection, party_id)
        profile = self.providers.profile_context(self.connection, party_id)
        if party is None or profile is None:
            return None
        return {
            "display_name": party.display_name,
            "party_archived_at": party.archived_at,
            **dict(profile),
        }

    def provider_states(self, party_ids):
        party_ids = list(dict.fromkeys(party_ids))
        if not party_ids or not self.parties or not self.providers:
            return {}
        parties = self.parties.party_map(self.connection, party_ids)
        profiles = self.providers.profile_contexts(self.connection, party_ids)
        return {
            party_id: {
                "currentPartyState": "archived" if party.archived_at else "active",
                "currentProviderProfileState": None
                if party_id not in profiles
                else ("archived" if profiles[party_id]["archived_at"] else "active"),
            }
            for party_id, party in parties.items()
        }

    def reporter_is_owner(self, property_id, party_id, on):
        subjects = self.portfolio.ownership_subject_kinds_on(self.connection, property_id, on)
        return (
            (("local_operator", None) in subjects)
            if party_id is None
            else (("client_owner", party_id) in subjects)
        )

    def reporter_is_tenant(self, property_id, space_id, party_id, on):
        return bool(
            self.leases
            and self.leases.participant_active_for_property(
                self.connection, party_id, property_id, space_id, on
            )
        )

    def expense(self, expense_id):
        return self.finance.expense_context(self.connection, expense_id)

    def active_expense_link(self, expense_id):
        return (
            self.connection.execute(
                select(MaintenanceIssueExpenseLinkModel.id).where(
                    MaintenanceIssueExpenseLinkModel.expense_id == expense_id,
                    MaintenanceIssueExpenseLinkModel.archived_at.is_(None),
                )
            ).first()
            is not None
        )

    def work_journal_page(self, *, issue_id, provider_party_id, cursor, limit, descending):
        # Both issue and provider journals expose the same immutable context.
        # Keep the joins outer: operator observations legitimately have no
        # assignment or quote.
        query = (
            select(MaintenanceWorkJournalEntryModel)
            .join(
                MaintenanceIssueModel,
                MaintenanceIssueModel.id == MaintenanceWorkJournalEntryModel.issue_id,
            )
            .outerjoin(
                MaintenanceAssignmentModel,
                MaintenanceAssignmentModel.id == MaintenanceWorkJournalEntryModel.assignment_id,
            )
            .outerjoin(
                MaintenanceQuoteModel,
                MaintenanceQuoteModel.id == MaintenanceAssignmentModel.quote_id,
            )
            .add_columns(
                MaintenanceIssueModel.summary.label("issue_summary"),
                MaintenanceIssueModel.property_id.label("property_id"),
                MaintenanceIssueModel.space_id.label("space_id"),
                MaintenanceAssignmentModel.provider_party_id.label("provider_party_id"),
                MaintenanceAssignmentModel.provider_display_name_snapshot.label(
                    "provider_display_name_snapshot"
                ),
                MaintenanceAssignmentModel.assigned_at.label("assigned_at"),
                MaintenanceAssignmentModel.quote_id.label("quote_id"),
                MaintenanceQuoteModel.earliest_work_start_on.label("quoted_earliest_work_start_on"),
                MaintenanceQuoteModel.estimated_work_finish_on.label(
                    "quoted_estimated_work_finish_on"
                ),
            )
        )
        if provider_party_id is not None:
            query = query.where(MaintenanceAssignmentModel.provider_party_id == provider_party_id)
        if issue_id is not None:
            query = query.where(MaintenanceWorkJournalEntryModel.issue_id == issue_id)
        if cursor:
            occurred, recorded, item_id = cursor
            if descending:
                query = query.where(
                    (MaintenanceWorkJournalEntryModel.occurred_at_utc < occurred)
                    | and_(
                        MaintenanceWorkJournalEntryModel.occurred_at_utc == occurred,
                        MaintenanceWorkJournalEntryModel.recorded_at_utc < recorded,
                    )
                    | and_(
                        MaintenanceWorkJournalEntryModel.occurred_at_utc == occurred,
                        MaintenanceWorkJournalEntryModel.recorded_at_utc == recorded,
                        MaintenanceWorkJournalEntryModel.id < item_id,
                    )
                )
            else:
                query = query.where(
                    (MaintenanceWorkJournalEntryModel.occurred_at_utc > occurred)
                    | and_(
                        MaintenanceWorkJournalEntryModel.occurred_at_utc == occurred,
                        MaintenanceWorkJournalEntryModel.recorded_at_utc > recorded,
                    )
                    | and_(
                        MaintenanceWorkJournalEntryModel.occurred_at_utc == occurred,
                        MaintenanceWorkJournalEntryModel.recorded_at_utc == recorded,
                        MaintenanceWorkJournalEntryModel.id > item_id,
                    )
                )
        ordering = (
            (
                desc(MaintenanceWorkJournalEntryModel.occurred_at_utc),
                desc(MaintenanceWorkJournalEntryModel.recorded_at_utc),
                desc(MaintenanceWorkJournalEntryModel.id),
            )
            if descending
            else (
                MaintenanceWorkJournalEntryModel.occurred_at_utc,
                MaintenanceWorkJournalEntryModel.recorded_at_utc,
                MaintenanceWorkJournalEntryModel.id,
            )
        )
        return [
            dict(row)
            for row in self.connection.execute(query.order_by(*ordering).limit(limit)).mappings()
        ]

    def work_journal_corrected_ids(self, entry_ids):
        if not entry_ids:
            return set()
        return set(
            self.connection.execute(
                select(MaintenanceWorkJournalEntryModel.corrects_entry_id).where(
                    MaintenanceWorkJournalEntryModel.corrects_entry_id.in_(entry_ids)
                )
            ).scalars()
        )

    def work_journal_files(self, entry_ids):
        if not entry_ids or not self.files:
            return {}
        # Work-journal rows are a normal evidence projection.  Archived
        # attachments remain available only through contextual history.
        return self.files.active_links_for_entities(
            self.connection, "maintenance_work_journal_entry", entry_ids
        )

    def work_journal_assignment_start_seconds(self, assignment_ids):
        """Return the earliest effective work-start duration for each assignment."""
        assignment_ids = list(dict.fromkeys(item for item in assignment_ids if item is not None))
        if not assignment_ids:
            return {}
        correction = MaintenanceWorkJournalEntryModel.__table__.alias("journal_correction")
        effective = ~exists(
            select(correction.c.id).where(
                correction.c.corrects_entry_id == MaintenanceWorkJournalEntryModel.id
            )
        )
        effective_kind = case(
            (
                MaintenanceWorkJournalEntryModel.entry_kind == "correction",
                MaintenanceWorkJournalEntryModel.corrected_entry_kind,
            ),
            else_=MaintenanceWorkJournalEntryModel.entry_kind,
        )
        rows = self.connection.execute(
            select(
                MaintenanceWorkJournalEntryModel.assignment_id,
                MaintenanceAssignmentModel.assigned_at,
                func.min(MaintenanceWorkJournalEntryModel.occurred_at_utc).label("started_at"),
            )
            .join(
                MaintenanceAssignmentModel,
                MaintenanceAssignmentModel.id == MaintenanceWorkJournalEntryModel.assignment_id,
            )
            .where(
                MaintenanceWorkJournalEntryModel.assignment_id.in_(assignment_ids),
                effective,
                effective_kind == "work_started",
            )
            .group_by(
                MaintenanceWorkJournalEntryModel.assignment_id,
                MaintenanceAssignmentModel.assigned_at,
            )
        ).mappings()
        result = {}
        for row in rows:
            started = datetime.fromisoformat(row["started_at"])
            assigned = datetime.fromisoformat(row["assigned_at"])
            result[row["assignment_id"]] = (
                None if started < assigned else int((started - assigned).total_seconds())
            )
        return result

    def issues_page(
        self,
        filters: IssueFilter | None = None,
        page: IssuePage | None = None,
    ):
        filters = filters or IssueFilter()
        page = page or IssuePage()
        conditions = _issue_base_conditions(filters) + _issue_relation_conditions(filters)
        rank_expr = case(
            {"urgent": 4, "high": 3, "normal": 2, "low": 1}, value=MaintenanceIssueModel.priority
        )
        # Cross-module predicates are evaluated in bounded database chunks.
        # A selective filter never materializes every file/task identifier in
        # the workspace, and an exhausted scan returns a resumable cursor.
        dynamic_filter = filters.has_evidence is not None or filters.has_active_task is not None
        chunk_size = min(max(page.limit * 2, 100), 500)
        max_scanned = 2_000
        scanned = 0
        scan_cursor = page.cursor
        accepted = []
        exhausted = False
        batch_limit = chunk_size if dynamic_filter else page.limit

        while True:
            rows = self._issue_candidates(
                conditions,
                rank_expr,
                page.sort_by,
                (scan_cursor, batch_limit),
            )
            if not rows:
                exhausted = True
                break
            candidate_count = len(rows)
            scanned += candidate_count
            scan_cursor = _issue_scan_cursor(page.sort_by, rows[-1])
            rows = self._apply_dynamic_issue_filters(rows, filters)
            accepted.extend(rows)
            if (
                not dynamic_filter
                or len(accepted) >= page.limit
                or candidate_count < chunk_size
                or scanned >= max_scanned
            ):
                exhausted = not dynamic_filter or candidate_count < chunk_size
                break

        # If the bounded dynamic scan stopped before source exhaustion, callers
        # resume from the last scanned issue even when the page is empty.
        resume = None if exhausted or len(accepted) >= page.limit else scan_cursor
        return accepted[: page.limit], resume

    def _issue_candidates(self, conditions, rank_expr, sort_by, window):
        after, batch_limit = window
        candidate_conditions = list(conditions)
        if after:
            candidate_conditions.append(_issue_cursor_condition(sort_by, after, rank_expr))
        order = _issue_order_by(sort_by, rank_expr)
        return [
            dict(row)
            for row in self.connection.execute(
                select(MaintenanceIssueModel)
                .where(*candidate_conditions)
                .order_by(*order)
                .limit(batch_limit)
            ).mappings()
        ]

    def _apply_dynamic_issue_filters(self, rows, filters: IssueFilter):
        if filters.has_evidence is not None and self.files:
            evidence_ids = self._issue_ids_with_evidence([row["id"] for row in rows])
            rows = [row for row in rows if (row["id"] in evidence_ids) == filters.has_evidence]
        if filters.has_active_task is not None:
            active_ids = self.tasks.active_related_entity_ids(
                self.connection, "maintenance_issue", [row["id"] for row in rows]
            )
            rows = [row for row in rows if (row["id"] in active_ids) == filters.has_active_task]
        return rows

    def _issue_ids_with_evidence(self, identifiers: list[str]) -> set[str]:
        evidence_ids = self.files.active_linked_entity_ids(
            self.connection, "maintenance_issue", identifiers
        )
        child_sources = (
            ("maintenance_appointment", MaintenanceAppointmentModel),
            ("maintenance_cost_context", MaintenanceCostContextModel),
            ("maintenance_quote", MaintenanceQuoteModel),
            ("maintenance_assignment", MaintenanceAssignmentModel),
            ("maintenance_work_journal_entry", MaintenanceWorkJournalEntryModel),
        )
        for entity_type, model in child_sources:
            owner_map = {
                row["id"]: row["issue_id"]
                for row in self.connection.execute(
                    select(model.id, model.issue_id).where(model.issue_id.in_(identifiers))
                ).mappings()
            }
            evidence_ids.update(
                owner_map[item]
                for item in self.files.active_linked_entity_ids(
                    self.connection, entity_type, list(owner_map)
                )
                if item in owner_map
            )
        return evidence_ids

    def task(self, task_id):
        return self.tasks.task(self.connection, task_id)

    def tasks_for_issues(self, issue_ids):
        return self.tasks.tasks_for_related_entities(
            self.connection, "maintenance_issue", list(issue_ids)
        )

    def create_task(self, command, *, correlation_id):
        return self.task_operations.create_task(
            self.connection,
            command,
            correlation_id=correlation_id,
            record_change=self.record_change,
        )

    def projection(self, issue_ids, *, include_detail=True):
        """Return a fixed-query MAINT-001 read projection for one page/detail."""
        issue_ids = list(dict.fromkeys(issue_ids))
        if not issue_ids:
            return {}
        issues = {
            row["id"]: dict(row)
            for row in self.connection.execute(
                select(MaintenanceIssueModel).where(MaintenanceIssueModel.id.in_(issue_ids))
            ).mappings()
        }
        children = self._load_projection_children(issues, issue_ids, include_detail)
        journal_data = self._load_projection_journals(issues, issue_ids, include_detail)
        contexts = self.portfolio.contexts_for_property_spaces(
            self.connection, [(row["property_id"], row["space_id"]) for row in issues.values()]
        )
        if include_detail:
            _sort_detail_quotes_and_assignments(issues, contexts, children)
        tasks = self.tasks.tasks_for_related_entities(
            self.connection, "maintenance_issue", issue_ids
        )
        attachments = self._load_projection_attachments(
            issues, issue_ids, children, (journal_data, include_detail)
        )
        return _assemble_projection(
            issues,
            contexts,
            tasks,
            (children, journal_data, attachments, include_detail),
        )

    def _load_projection_children(self, issues, issue_ids, include_detail: bool):
        appointments = {issue_id: [] for issue_id in issues}
        costs = {issue_id: [] for issue_id in issues}
        links = {issue_id: [] for issue_id in issues}
        quotes = {issue_id: [] for issue_id in issues}
        assignments = {issue_id: [] for issue_id in issues}
        appointment_columns = (
            (MaintenanceAppointmentModel,)
            if include_detail
            else (
                MaintenanceAppointmentModel.id,
                MaintenanceAppointmentModel.issue_id,
                MaintenanceAppointmentModel.starts_at_utc,
                MaintenanceAppointmentModel.ends_at_utc,
                MaintenanceAppointmentModel.status,
            )
        )
        cost_columns = (
            (MaintenanceCostContextModel,)
            if include_detail
            else (MaintenanceCostContextModel.id, MaintenanceCostContextModel.issue_id)
        )
        link_columns = (
            (MaintenanceIssueExpenseLinkModel,)
            if include_detail
            else (
                MaintenanceIssueExpenseLinkModel.issue_id,
                MaintenanceIssueExpenseLinkModel.archived_at,
            )
        )
        quote_columns = (
            (MaintenanceQuoteModel,)
            if include_detail
            else (
                MaintenanceQuoteModel.id,
                MaintenanceQuoteModel.issue_id,
                MaintenanceQuoteModel.withdrawn_at,
                MaintenanceQuoteModel.declined_at,
            )
        )
        assignment_columns = (
            (MaintenanceAssignmentModel,)
            if include_detail
            else (
                MaintenanceAssignmentModel.id,
                MaintenanceAssignmentModel.issue_id,
                MaintenanceAssignmentModel.provider_display_name_snapshot,
                MaintenanceAssignmentModel.ended_at,
            )
        )
        for row in self.connection.execute(
            select(*appointment_columns)
            .where(MaintenanceAppointmentModel.issue_id.in_(issue_ids))
            .order_by(
                MaintenanceAppointmentModel.starts_at_utc.desc(),
                MaintenanceAppointmentModel.id.desc(),
            )
        ).mappings():
            appointments[row["issue_id"]].append(dict(row))
        for row in self.connection.execute(
            select(*cost_columns)
            .where(MaintenanceCostContextModel.issue_id.in_(issue_ids))
            .order_by(
                MaintenanceCostContextModel.created_at.desc(), MaintenanceCostContextModel.id.desc()
            )
        ).mappings():
            costs[row["issue_id"]].append(dict(row))
        for row in self.connection.execute(
            select(*link_columns)
            .where(MaintenanceIssueExpenseLinkModel.issue_id.in_(issue_ids))
            .order_by(
                MaintenanceIssueExpenseLinkModel.created_at.desc(),
                MaintenanceIssueExpenseLinkModel.id.desc(),
            )
        ).mappings():
            links[row["issue_id"]].append(dict(row))
        for row in self.connection.execute(
            select(*quote_columns).where(MaintenanceQuoteModel.issue_id.in_(issue_ids))
        ).mappings():
            quotes[row["issue_id"]].append(dict(row))
        for row in self.connection.execute(
            select(*assignment_columns).where(MaintenanceAssignmentModel.issue_id.in_(issue_ids))
        ).mappings():
            assignments[row["issue_id"]].append(dict(row))
        return {
            "appointments": appointments,
            "costs": costs,
            "links": links,
            "quotes": quotes,
            "assignments": assignments,
        }

    def _load_projection_journals(self, issues, issue_ids, include_detail: bool):
        journals = {issue_id: [] for issue_id in issues}
        journal_counts = {issue_id: 0 for issue_id in issues}
        journal_summaries = {
            issue_id: {"actual_work_started": None, "actual_work_completed": None}
            for issue_id in issues
        }
        journal_evidence_counts = {issue_id: 0 for issue_id in issues}
        if not include_detail:
            return {
                "journals": journals,
                "journal_counts": journal_counts,
                "journal_summaries": journal_summaries,
                "journal_evidence_counts": journal_evidence_counts,
            }
        # A windowed query retains only the ten newest entries per issue;
        # detail therefore never pulls an unbounded history collection.
        ranked = (
            select(
                MaintenanceWorkJournalEntryModel,
                func.row_number()
                .over(
                    partition_by=MaintenanceWorkJournalEntryModel.issue_id,
                    order_by=(
                        MaintenanceWorkJournalEntryModel.occurred_at_utc.desc(),
                        MaintenanceWorkJournalEntryModel.recorded_at_utc.desc(),
                        MaintenanceWorkJournalEntryModel.id.desc(),
                    ),
                )
                .label("rank"),
            )
            .where(MaintenanceWorkJournalEntryModel.issue_id.in_(issue_ids))
            .subquery()
        )
        for row in self.connection.execute(select(ranked).where(ranked.c.rank <= 10)).mappings():
            item = {key: value for key, value in row.items() if key != "rank"}
            journals[item["issue_id"]].append(item)
        for entries in journals.values():
            entries.sort(
                key=lambda item: (item["occurred_at_utc"], item["recorded_at_utc"], item["id"]),
                reverse=True,
            )
        for row in self.connection.execute(
            select(MaintenanceWorkJournalEntryModel.issue_id, func.count().label("count"))
            .where(MaintenanceWorkJournalEntryModel.issue_id.in_(issue_ids))
            .group_by(MaintenanceWorkJournalEntryModel.issue_id)
        ).mappings():
            journal_counts[row["issue_id"]] = row["count"]
        self._populate_journal_summaries(issue_ids, journal_summaries, journal_evidence_counts)
        return {
            "journals": journals,
            "journal_counts": journal_counts,
            "journal_summaries": journal_summaries,
            "journal_evidence_counts": journal_evidence_counts,
        }

    def _populate_journal_summaries(self, issue_ids, journal_summaries, journal_evidence_counts):
        child = MaintenanceWorkJournalEntryModel.__table__.alias("journal_correction")
        effective = ~exists(
            select(child.c.id).where(
                child.c.corrects_entry_id == MaintenanceWorkJournalEntryModel.id
            )
        )
        kind = case(
            (
                MaintenanceWorkJournalEntryModel.entry_kind == "correction",
                MaintenanceWorkJournalEntryModel.corrected_entry_kind,
            ),
            else_=MaintenanceWorkJournalEntryModel.entry_kind,
        )
        effective_rows = self.connection.execute(
            select(MaintenanceWorkJournalEntryModel, kind.label("effective_kind"))
            .where(MaintenanceWorkJournalEntryModel.issue_id.in_(issue_ids), effective)
            .order_by(
                MaintenanceWorkJournalEntryModel.issue_id,
                MaintenanceWorkJournalEntryModel.occurred_at_utc,
                MaintenanceWorkJournalEntryModel.recorded_at_utc,
                MaintenanceWorkJournalEntryModel.id,
            )
        ).mappings()
        for row in effective_rows:
            item = dict(row)
            summary = journal_summaries[item["issue_id"]]
            if item["effective_kind"] == "work_started" and summary["actual_work_started"] is None:
                summary["actual_work_started"] = item
            if (
                item["effective_kind"] == "work_completed"
                and item["operator_verified"]
                and item["outcome_status"] == "completed"
            ):
                summary["actual_work_completed"] = item
        if self.files:
            journal_owner = {
                row["id"]: row["issue_id"]
                for row in self.connection.execute(
                    select(
                        MaintenanceWorkJournalEntryModel.id,
                        MaintenanceWorkJournalEntryModel.issue_id,
                    ).where(MaintenanceWorkJournalEntryModel.issue_id.in_(issue_ids))
                ).mappings()
            }
            active = self.files.active_link_counts_for_entities(
                self.connection,
                "maintenance_work_journal_entry",
                list(journal_owner),
            )
            for entry_id, count in active.items():
                journal_evidence_counts[journal_owner[entry_id]] += count

    def _load_projection_attachments(self, issues, issue_ids, children, options):
        journal_data, include_detail = options
        journals = journal_data["journals"]
        if include_detail:
            return self._load_detail_attachments(issues, issue_ids, children, journals)
        summary_journal_ids = {issue_id: [] for issue_id in issues}
        if self.files:
            for row in self.connection.execute(
                select(
                    MaintenanceWorkJournalEntryModel.id,
                    MaintenanceWorkJournalEntryModel.issue_id,
                ).where(MaintenanceWorkJournalEntryModel.issue_id.in_(issue_ids))
            ).mappings():
                summary_journal_ids[row["issue_id"]].append(row["id"])
        evidence_counts = (
            self.files.active_link_counts_for_entity_groups(
                self.connection,
                {
                    "maintenance_issue": issue_ids,
                    "maintenance_appointment": _child_ids(children["appointments"]),
                    "maintenance_cost_context": _child_ids(children["costs"]),
                    "maintenance_quote": _child_ids(children["quotes"]),
                    "maintenance_assignment": _child_ids(children["assignments"]),
                    "maintenance_work_journal_entry": [
                        entry_id for values in summary_journal_ids.values() for entry_id in values
                    ],
                },
            )
            if self.files
            else {}
        )
        return {
            "expenses": {},
            "issue_files": {},
            "appointment_files": {},
            "cost_files": {},
            "quote_files": {},
            "assignment_files": {},
            "journal_files": {},
            "party_states": {},
            "provider_states": {},
            "summary_journal_ids": summary_journal_ids,
            "evidence_counts": evidence_counts,
            "communications": {},
            "corrected_ids": set(),
        }

    def _load_detail_attachments(self, issues, issue_ids, children, journals):
        links = children["links"]
        quotes = children["quotes"]
        assignments = children["assignments"]
        files_reader = self.files
        return {
            "expenses": self.finance.expense_contexts(
                self.connection,
                [row["expense_id"] for values in links.values() for row in values],
            ),
            "issue_files": (
                files_reader.active_links_for_entities(
                    self.connection, "maintenance_issue", issue_ids
                )
                if files_reader
                else {}
            ),
            "appointment_files": (
                files_reader.active_links_for_entities(
                    self.connection,
                    "maintenance_appointment",
                    _child_ids(children["appointments"]),
                )
                if files_reader
                else {}
            ),
            "cost_files": (
                files_reader.active_links_for_entities(
                    self.connection, "maintenance_cost_context", _child_ids(children["costs"])
                )
                if files_reader
                else {}
            ),
            "quote_files": (
                files_reader.active_links_for_entities(
                    self.connection, "maintenance_quote", _child_ids(quotes)
                )
                if files_reader
                else {}
            ),
            "assignment_files": (
                files_reader.active_links_for_entities(
                    self.connection, "maintenance_assignment", _child_ids(assignments)
                )
                if files_reader
                else {}
            ),
            "journal_files": (
                files_reader.active_links_for_entities(
                    self.connection, "maintenance_work_journal_entry", _child_ids(journals)
                )
                if files_reader
                else {}
            ),
            "party_states": self.reporter_party_states(
                [row["reporter_party_id"] for row in issues.values() if row["reporter_party_id"]]
            ),
            "provider_states": self.provider_states(
                [row["provider_party_id"] for values in quotes.values() for row in values]
                + [row["provider_party_id"] for values in assignments.values() for row in values]
            ),
            "summary_journal_ids": {issue_id: [] for issue_id in issues},
            "evidence_counts": {},
            "communications": (
                self.communications.summaries_for_entities(
                    self.connection, "maintenance_issue", issue_ids
                )
                if self.communications
                else {}
            ),
            "corrected_ids": self.work_journal_corrected_ids(_child_ids(journals)),
        }

    def comparison_projection(self, issue_id, limit, offset):
        issue = (
            self.connection.execute(
                select(
                    MaintenanceIssueModel.id,
                    MaintenanceIssueModel.property_id,
                    MaintenanceIssueModel.space_id,
                ).where(MaintenanceIssueModel.id == issue_id)
            )
            .mappings()
            .first()
        )
        if issue is None:
            return {}
        issue = dict(issue)
        context = self.issue_context(issue["property_id"], issue["space_id"])
        today = datetime.now(ZoneInfo(context["property"]["time_zone"])).date().isoformat()
        q = MaintenanceQuoteModel
        statement = (
            select(q)
            .where(q.issue_id == issue_id)
            .order_by(
                or_(q.withdrawn_at.is_not(None), q.declined_at.is_not(None)),
                and_(q.valid_through.is_not(None), q.valid_through < today),
                q.amount_minor,
                q.received_on.desc(),
                q.id,
            )
            .limit(limit + 1)
            .offset(offset)
        )
        rows = self.connection.execute(statement).mappings().all()
        more = len(rows) > limit
        quotes = [dict(row) for row in rows[:limit]]
        quote_ids = [item["id"] for item in quotes]
        a = MaintenanceAssignmentModel
        flags = {
            key: (current, historical)
            for key, current, historical in self.connection.execute(
                select(
                    a.quote_id, func.max(a.ended_at.is_(None)), func.max(a.ended_at.is_not(None))
                )
                .where(a.issue_id == issue_id, a.quote_id.in_(quote_ids))
                .group_by(a.quote_id)
            )
        }
        return {
            issue_id: {
                "issue": issue,
                "quotes": quotes,
                "assignment_flags": flags,
                "more": more,
                "quote_document_counts": self.files.active_link_counts_for_entities(
                    self.connection, "maintenance_quote", quote_ids
                )
                if self.files
                else {},
                "provider_states": self.provider_states(
                    [item["provider_party_id"] for item in quotes]
                ),
            }
        }

    def record_change(self, **kwargs):
        if self._operation_id:
            kwargs["correlation_id"] = self._operation_id
            self._command_changed = True
        self.recorder.record_change(self.connection.connection.driver_connection, **kwargs)


class SQLiteMaintenanceUnitOfWork:
    def __init__(
        self,
        database,
        recorder: AuditRecorder,
        readers: MaintenanceReaders | None = None,
        *legacy_readers,
        **reader_kwargs,
    ):
        self.database, self.recorder = database, recorder
        self.engine = create_sqlite_engine(database)
        if isinstance(readers, MaintenanceReaders):
            self.readers = readers
        else:
            positional = (
                () if readers is None and not legacy_readers else (readers,)
            ) + legacy_readers
            names = (
                "portfolio",
                "finance",
                "tasks",
                "task_operations",
                "files",
                "parties",
                "leases",
                "communications",
                "providers",
            )
            values = dict(zip(names, positional, strict=False))
            values.update(reader_kwargs)
            self.readers = MaintenanceReaders(**values)
        self.portfolio = self.readers.portfolio
        self.finance = self.readers.finance
        self.tasks = self.readers.tasks
        self.task_operations = self.readers.task_operations
        self.files = self.readers.files
        self.parties = self.readers.parties
        self.leases = self.readers.leases
        self.communications = self.readers.communications
        self.providers = self.readers.providers

    def _current_readers(self) -> MaintenanceReaders:
        return MaintenanceReaders(
            portfolio=self.portfolio,
            finance=self.finance,
            tasks=self.tasks,
            task_operations=self.task_operations,
            files=self.files,
            parties=self.parties,
            leases=self.leases,
            communications=self.communications,
            providers=self.providers,
        )

    def write(self, operation):
        with immediate_transaction(self.engine) as connection:
            return operation(
                SQLiteMaintenanceTransaction(connection, self.recorder, self._current_readers())
            )

    def read(self, operation):
        with self.engine.connect() as connection:
            return operation(
                SQLiteMaintenanceTransaction(connection, self.recorder, self._current_readers())
            )


def _issue_base_conditions(filters: IssueFilter) -> list:
    conditions = []
    for column, value in (
        (MaintenanceIssueModel.property_id, filters.property_id),
        (MaintenanceIssueModel.space_id, filters.space_id),
        (MaintenanceIssueModel.category, filters.category),
        (MaintenanceIssueModel.priority, filters.priority),
        (MaintenanceIssueModel.status, filters.status),
        (MaintenanceIssueModel.reporter_role, filters.reporter_role),
        (MaintenanceIssueModel.reporter_party_id, filters.reporter_party_id),
        (MaintenanceIssueModel.reporter_subject_kind, filters.reporter_subject_kind),
    ):
        if value is not None:
            conditions.append(column == value)
    if filters.statuses is not None:
        conditions.append(MaintenanceIssueModel.status.in_(filters.statuses))
    if filters.search:
        term = filters.search.strip().lower()
        if term:
            conditions.append(
                or_(
                    func.lower(MaintenanceIssueModel.summary).contains(term),
                    func.lower(MaintenanceIssueModel.description).contains(term),
                    func.lower(func.coalesce(MaintenanceIssueModel.category_detail, "")).contains(
                        term
                    ),
                    func.lower(MaintenanceIssueModel.reporter_display_name_snapshot).contains(term),
                )
            )
    if filters.reported_from:
        conditions.append(MaintenanceIssueModel.reported_at_utc >= filters.reported_from)
    if filters.reported_to:
        conditions.append(MaintenanceIssueModel.reported_at_utc <= filters.reported_to)
    return conditions


def _issue_relation_conditions(filters: IssueFilter) -> list:
    conditions = []
    if filters.appointment_from or filters.appointment_to:
        appointment_conditions = [MaintenanceAppointmentModel.issue_id == MaintenanceIssueModel.id]
        if filters.appointment_from:
            appointment_conditions.append(
                MaintenanceAppointmentModel.starts_at_utc >= filters.appointment_from
            )
        if filters.appointment_to:
            appointment_conditions.append(
                MaintenanceAppointmentModel.starts_at_utc <= filters.appointment_to
            )
        conditions.append(
            exists(select(MaintenanceAppointmentModel.id).where(*appointment_conditions))
        )
    if filters.has_linked_expense is not None:
        linked = exists(
            select(MaintenanceIssueExpenseLinkModel.id).where(
                MaintenanceIssueExpenseLinkModel.issue_id == MaintenanceIssueModel.id,
                MaintenanceIssueExpenseLinkModel.archived_at.is_(None),
            )
        )
        conditions.append(linked if filters.has_linked_expense else ~linked)
    if filters.expense_id is not None:
        conditions.append(
            exists(
                select(MaintenanceIssueExpenseLinkModel.id).where(
                    MaintenanceIssueExpenseLinkModel.issue_id == MaintenanceIssueModel.id,
                    MaintenanceIssueExpenseLinkModel.expense_id == filters.expense_id,
                    MaintenanceIssueExpenseLinkModel.archived_at.is_(None),
                )
            )
        )
    conditions.extend(_issue_provider_and_quote_conditions(filters))
    return conditions


def _issue_provider_and_quote_conditions(filters: IssueFilter) -> list:
    conditions = []
    if filters.provider_party_id is not None:
        provider_assignment = select(MaintenanceAssignmentModel.id).where(
            MaintenanceAssignmentModel.issue_id == MaintenanceIssueModel.id,
            MaintenanceAssignmentModel.provider_party_id == filters.provider_party_id,
        )
        if filters.has_current_assignment is True:
            provider_assignment = provider_assignment.where(
                MaintenanceAssignmentModel.ended_at.is_(None)
            )
        conditions.append(exists(provider_assignment))
    if filters.has_active_quote is not None:
        quote = exists(
            select(MaintenanceQuoteModel.id).where(
                MaintenanceQuoteModel.issue_id == MaintenanceIssueModel.id,
                MaintenanceQuoteModel.withdrawn_at.is_(None),
                MaintenanceQuoteModel.declined_at.is_(None),
            )
        )
        conditions.append(quote if filters.has_active_quote else ~quote)
    if filters.has_current_assignment is not None and (
        filters.provider_party_id is None or not filters.has_current_assignment
    ):
        assignment = exists(
            select(MaintenanceAssignmentModel.id).where(
                MaintenanceAssignmentModel.issue_id == MaintenanceIssueModel.id,
                MaintenanceAssignmentModel.ended_at.is_(None),
            )
        )
        conditions.append(assignment if filters.has_current_assignment else ~assignment)
    return conditions


def _issue_cursor_condition(sort_by: str, after, rank_expr):
    if sort_by == "reported_newest":
        reported, item_id = after
        return (MaintenanceIssueModel.reported_at_utc < reported) | and_(
            MaintenanceIssueModel.reported_at_utc == reported,
            MaintenanceIssueModel.id < item_id,
        )
    if sort_by == "reported_oldest":
        reported, item_id = after
        return (MaintenanceIssueModel.reported_at_utc > reported) | and_(
            MaintenanceIssueModel.reported_at_utc == reported,
            MaintenanceIssueModel.id > item_id,
        )
    if sort_by == "updated_newest":
        updated, item_id = after
        return (MaintenanceIssueModel.updated_at < updated) | and_(
            MaintenanceIssueModel.updated_at == updated,
            MaintenanceIssueModel.id < item_id,
        )
    priority_value, reported, item_id = after
    rank = {"urgent": 4, "high": 3, "normal": 2, "low": 1}[priority_value]
    return (
        (rank_expr < rank)
        | and_(rank_expr == rank, MaintenanceIssueModel.reported_at_utc < reported)
        | and_(
            rank_expr == rank,
            MaintenanceIssueModel.reported_at_utc == reported,
            MaintenanceIssueModel.id < item_id,
        )
    )


def _issue_order_by(sort_by: str, rank_expr):
    return {
        "reported_newest": (
            desc(MaintenanceIssueModel.reported_at_utc),
            desc(MaintenanceIssueModel.id),
        ),
        "reported_oldest": (
            asc(MaintenanceIssueModel.reported_at_utc),
            asc(MaintenanceIssueModel.id),
        ),
        "updated_newest": (
            desc(MaintenanceIssueModel.updated_at),
            desc(MaintenanceIssueModel.id),
        ),
        "priority": (
            desc(rank_expr),
            desc(MaintenanceIssueModel.reported_at_utc),
            desc(MaintenanceIssueModel.id),
        ),
    }[sort_by]


def _issue_scan_cursor(sort_by: str, row):
    if sort_by in {"reported_newest", "reported_oldest"}:
        return (row["reported_at_utc"], row["id"])
    if sort_by == "updated_newest":
        return (row["updated_at"], row["id"])
    return (row["priority"], row["reported_at_utc"], row["id"])


def _child_ids(grouped) -> list[str]:
    return [row["id"] for values in grouped.values() for row in values]


def _sort_detail_quotes_and_assignments(issues, contexts, children) -> None:
    for issue_id, values in children["quotes"].items():
        today = (
            datetime.now(
                ZoneInfo(
                    contexts[(issues[issue_id]["property_id"], issues[issue_id]["space_id"])][
                        "time_zone"
                    ]
                )
            )
            .date()
            .isoformat()
        )
        values.sort(
            key=lambda item: (
                item["withdrawn_at"] is not None or item["declined_at"] is not None,
                item["valid_through"] is not None and item["valid_through"] < today,
                item["amount_minor"],
                -date.fromisoformat(item["received_on"]).toordinal(),
                item["id"],
            )
        )
    for values in children["assignments"].values():
        values.sort(key=lambda item: (item["assigned_at"], item["id"]), reverse=True)


def _assemble_projection(issues, contexts, tasks, bundle):
    children, journal_data, attachments, include_detail = bundle
    appointments = children["appointments"]
    costs = children["costs"]
    links = children["links"]
    quotes = children["quotes"]
    assignments = children["assignments"]
    evidence_counts = attachments["evidence_counts"]
    summary_journal_ids = attachments["summary_journal_ids"]
    return {
        issue_id: {
            "issue": issue,
            "appointments": appointments[issue_id],
            "costs": costs[issue_id],
            "links": links[issue_id],
            "quotes": quotes[issue_id],
            "assignments": assignments[issue_id],
            "journals": journal_data["journals"][issue_id],
            "journal_count": journal_data["journal_counts"][issue_id],
            "journal_corrected_ids": attachments["corrected_ids"],
            "journal_summary": journal_data["journal_summaries"][issue_id],
            "journal_evidence_count": journal_data["journal_evidence_counts"][issue_id],
            "context": contexts.get((issue["property_id"], issue["space_id"])),
            "tasks": tasks.get(issue_id, []),
            "expenses": attachments["expenses"],
            "files": attachments["issue_files"].get(issue_id, []),
            "appointment_files": attachments["appointment_files"],
            "cost_files": attachments["cost_files"],
            "quote_files": attachments["quote_files"],
            "assignment_files": attachments["assignment_files"],
            "journal_files": attachments["journal_files"],
            "party_states": attachments["party_states"],
            "provider_states": attachments["provider_states"],
            "evidence_count": None
            if include_detail
            else sum(
                evidence_counts.get((entity_type, item_id), 0)
                for entity_type, item_id in [("maintenance_issue", issue_id)]
                + [("maintenance_appointment", item["id"]) for item in appointments[issue_id]]
                + [("maintenance_cost_context", item["id"]) for item in costs[issue_id]]
                + [("maintenance_quote", item["id"]) for item in quotes[issue_id]]
                + [("maintenance_assignment", item["id"]) for item in assignments[issue_id]]
                + [
                    ("maintenance_work_journal_entry", entry_id)
                    for entry_id in summary_journal_ids[issue_id]
                ]
            ),
            "communications": attachments["communications"].get(issue_id, []),
        }
        for issue_id, issue in issues.items()
    }
