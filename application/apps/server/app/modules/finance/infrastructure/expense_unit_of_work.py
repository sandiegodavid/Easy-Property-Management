"""SQLite implementation of FIN-002's transaction boundary."""

from __future__ import annotations

import sqlite3

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.files.application.ports import FileLinkReader, FileLinkWithFile
from app.modules.finance.application.expense_ports import PartyExpenseOperations
from app.modules.finance.application.commands import FinanceScope
from app.modules.finance.domain.expense_models import (
    Expense,
    ExpenseCategory,
    ExpenseRefund,
    normalized_label,
)
from app.modules.finance.domain.models import FinanceConflictError, FinanceError
from app.modules.finance.infrastructure.command_operations import SQLiteFinanceCommandTransaction
from app.modules.finance.infrastructure.sqlalchemy_models import (
    ExpenseCategoryModel,
    ExpenseCategoryCommandOperationModel,
    ExpenseModel,
    ExpenseRefundModel,
)
from app.modules.maintenance.infrastructure.summary_reader import active_issue_links_for_expense
from app.modules.portfolio.application.ports import PortfolioContextReader
from app.modules.vendors.application.ports import ProviderContextReader
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


class SQLiteExpenseUnitOfWork:
    def __init__(
        self,
        database,
        recorder: AuditRecorder,
        portfolio: PortfolioContextReader,
        providers: ProviderContextReader,
        parties: PartyExpenseOperations,
        files: FileLinkReader,
    ) -> None:
        self.engine = create_sqlite_engine(database)
        self.recorder = recorder
        self.portfolio = portfolio
        self.providers = providers
        self.parties = parties
        self.files = files

    def write(self, operation):
        try:
            with immediate_transaction(self.engine) as connection:
                return operation(
                    _Transaction(
                        connection,
                        self.recorder,
                        self.portfolio,
                        self.providers,
                        self.parties,
                        self.files,
                    )
                )
        except (
            IntegrityError,
            OperationalError,
            sqlite3.IntegrityError,
            sqlite3.OperationalError,
        ) as error:
            raise FinanceConflictError(
                "The expense changed concurrently or conflicts with an existing record."
            ) from error

    def read(self, operation):
        with self.engine.connect() as connection:
            return operation(
                _Transaction(
                    connection,
                    self.recorder,
                    self.portfolio,
                    self.providers,
                    self.parties,
                    self.files,
                )
            )


class _Transaction:
    def __init__(self, connection, recorder, portfolio, providers, parties, files) -> None:
        self.connection = connection
        self.commands = SQLiteFinanceCommandTransaction(connection, recorder)
        self.recorder = recorder
        self.portfolio = portfolio
        self.providers = providers
        self.parties = parties
        self.files = files

    def category(self, record_id):
        return _one(self.connection, ExpenseCategoryModel, record_id, ExpenseCategory)

    def category_operation(self, operation_id):
        return self._category_operation(ExpenseCategoryCommandOperationModel.id == operation_id)

    def category_operation_by_key(self, key):
        return self._category_operation(ExpenseCategoryCommandOperationModel.idempotency_key == key)

    def _category_operation(self, predicate):
        row = (
            self.connection.execute(
                select(ExpenseCategoryCommandOperationModel.__table__).where(predicate)
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    def insert_category_operation(self, values):
        self.connection.execute(
            ExpenseCategoryCommandOperationModel.__table__.insert().values(**values)
        )

    def categories(self, include_archived):
        query = ExpenseCategoryModel.__table__.select()
        if not include_archived:
            query = query.where(ExpenseCategoryModel.archived_at.is_(None))
        rows = self.connection.execute(
            query.order_by(
                ExpenseCategoryModel.display_order,
                ExpenseCategoryModel.display_name,
            )
        ).mappings()
        return [ExpenseCategory(**dict(row)) for row in rows]

    def category_expense_counts(self) -> dict[str, int]:
        rows = self.connection.execute(
            select(ExpenseModel.category_id, func.count()).group_by(ExpenseModel.category_id)
        )
        return {category_id: count for category_id, count in rows}

    def category_by_name(self, normalized_name):
        row = (
            self.connection.execute(
                ExpenseCategoryModel.__table__.select().where(
                    ExpenseCategoryModel.normalized_name == normalized_name,
                    ExpenseCategoryModel.archived_at.is_(None),
                )
            )
            .mappings()
            .first()
        )
        return ExpenseCategory(**dict(row)) if row else None

    def insert_category(self, item):
        self.connection.execute(ExpenseCategoryModel.__table__.insert().values(**item.__dict__))

    def replace_category(self, item):
        self.connection.execute(
            ExpenseCategoryModel.__table__.update()
            .where(ExpenseCategoryModel.id == item.id)
            .values(**item.__dict__)
        )

    def expense(self, record_id):
        return _one(self.connection, ExpenseModel, record_id, Expense)

    def expense_by_key(self, key):
        row = (
            self.connection.execute(
                ExpenseModel.__table__.select().where(ExpenseModel.idempotency_key == key)
            )
            .mappings()
            .first()
        )
        return Expense(**dict(row)) if row else None

    def expenses(self, **filters):
        query = ExpenseModel.__table__.select()
        for key in (
            "property_id",
            "space_id",
            "category_id",
            "provider_party_id",
            "paid_by_kind",
            "paid_by_party_id",
            "amount_minor",
        ):
            if filters.get(key) is not None:
                match = getattr(ExpenseModel, key) == filters[key]
                if key == "space_id" and filters.get("include_property_wide"):
                    match = or_(match, ExpenseModel.space_id.is_(None))
                query = query.where(match)
        if filters.get("without_maintenance_link"):
            active_link = active_issue_links_for_expense(ExpenseModel.id)
            query = query.where(~active_link.exists())
        if filters.get("paid_from") is not None:
            query = query.where(ExpenseModel.paid_on >= filters["paid_from"])
        if filters.get("paid_to") is not None:
            query = query.where(ExpenseModel.paid_on <= filters["paid_to"])
        search = filters.get("search")
        if search:
            escaped = (
                search.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            pattern = f"%{escaped}%"
            query = query.where(
                or_(
                    func.unicode_casefold(ExpenseModel.payee_name).like(pattern, escape="\\"),
                    func.unicode_casefold(ExpenseModel.description).like(pattern, escape="\\"),
                    func.unicode_casefold(func.coalesce(ExpenseModel.reference, "")).like(
                        pattern, escape="\\"
                    ),
                    func.unicode_casefold(func.coalesce(ExpenseModel.notes, "")).like(
                        pattern, escape="\\"
                    ),
                )
            )
        if filters.get("voided_only", False):
            query = query.where(ExpenseModel.voided_at.is_not(None))
        elif not filters.get("include_voided", False):
            query = query.where(ExpenseModel.voided_at.is_(None))
        has_evidence = filters.get("has_evidence")
        if has_evidence is not None:
            evidence_ids = self.files.entity_ids_with_active_links(self.connection, "expense")
            query = query.where(
                ExpenseModel.id.in_(evidence_ids)
                if has_evidence
                else ExpenseModel.id.not_in(evidence_ids)
            )
        paid_on = ExpenseModel.paid_on
        expense_id = ExpenseModel.id
        name = func.unicode_casefold(ExpenseModel.payee_name)
        newest_first = filters.get("newest_first", False)
        order = (
            (paid_on.desc(), name, expense_id)
            if newest_first
            else (paid_on.desc(), expense_id.desc())
        )
        cursor = filters.get("cursor")
        if cursor:
            if newest_first:
                cursor_name = self.connection.execute(
                    select(name).where(expense_id == cursor[1], paid_on == cursor[0])
                ).scalar_one_or_none()
                if cursor_name is None:
                    raise FinanceError(
                        "The cursor record no longer matches. Start at the first page."
                    )
                same_date_after = or_(
                    name > cursor_name, and_(name == cursor_name, expense_id > cursor[1])
                )
            else:
                same_date_after = expense_id < cursor[1]
            query = query.where(
                or_(paid_on < cursor[0], and_(paid_on == cursor[0], same_date_after))
            )
        query = query.order_by(*order).limit(filters.get("limit", 101))
        return [Expense(**dict(row)) for row in self.connection.execute(query).mappings()]

    def duplicate_expenses(self, item):
        query = (
            select(ExpenseModel.__table__)
            .where(
                ExpenseModel.property_id == item.property_id,
                ExpenseModel.paid_on == item.paid_on,
                ExpenseModel.amount_minor == item.amount_minor,
                ExpenseModel.currency_code == item.currency_code,
                ExpenseModel.voided_at.is_(None),
            )
            .order_by(ExpenseModel.created_at, ExpenseModel.id)
        )
        if item.provider_party_id is not None:
            query = query.where(ExpenseModel.provider_party_id == item.provider_party_id)
        else:
            query = query.where(
                ExpenseModel.provider_party_id.is_(None),
                func.trim(func.unicode_casefold(ExpenseModel.payee_name))
                == normalized_label(item.payee_name),
            )
        statement = query.add_columns(
            func.group_concat(ExpenseModel.id, ",")
            .over(order_by=(ExpenseModel.created_at, ExpenseModel.id), rows=(None, None))
            .label("matching_ids")
        ).limit(10)
        rows = self.connection.execute(statement).mappings().all()
        return (
            [
                Expense(**{key: val for key, val in row.items() if key != "matching_ids"})
                for row in rows
            ],
            rows[0]["matching_ids"] if rows else "",
        )

    def expense_projection(self, expenses, *, include_archived_evidence=False):
        if not expenses:
            return {
                "categories": {},
                "contexts": {},
                "providers": {},
                "refunds": {},
                "evidence": {},
                "correction_chains": {},
                "revisions": {},
            }
        expense_ids = [item.id for item in expenses]
        category_ids = {item.category_id for item in expenses}
        provider_ids = {
            item.provider_party_id for item in expenses if item.provider_party_id is not None
        }
        categories = {
            row["id"]: ExpenseCategory(**dict(row))
            for row in self.connection.execute(
                ExpenseCategoryModel.__table__.select().where(
                    ExpenseCategoryModel.id.in_(category_ids)
                )
            ).mappings()
        }
        refunds = {expense_id: [] for expense_id in expense_ids}
        for row in self.connection.execute(
            ExpenseRefundModel.__table__.select()
            .where(ExpenseRefundModel.expense_id.in_(expense_ids))
            .order_by(
                ExpenseRefundModel.expense_id,
                ExpenseRefundModel.received_on,
                ExpenseRefundModel.id,
            )
        ).mappings():
            item = ExpenseRefund(**dict(row))
            refunds[item.expense_id].append(item)
        correction_rows = self._correction_neighbors(expenses)
        portfolio_contexts = self.portfolio.contexts_for_property_spaces(
            self.connection, {(item.property_id, item.space_id) for item in expenses}
        )
        provider_profiles = self.providers.profile_contexts(self.connection, provider_ids)
        provider_parties = self.parties.party_map(self.connection, list(provider_profiles))
        replacements = {item.id: item.replaces_expense_id for item in expenses}
        return {
            "categories": categories,
            "revisions": {
                scope.id: revision
                for scope, revision in self.commands.command_revisions(
                    [FinanceScope("expense", item.id) for item in expenses]
                ).items()
            },
            "contexts": {
                item.id: _expense_context_view(context)
                for item in expenses
                if (context := portfolio_contexts.get((item.property_id, item.space_id)))
                is not None
            },
            "providers": _provider_views(provider_profiles, provider_parties),
            "refunds": refunds,
            "evidence": {
                expense_id: [_expense_evidence_view(link) for link in links]
                for expense_id, links in (
                    self.files.links_for_entities
                    if include_archived_evidence
                    else self.files.active_links_for_entities
                )(self.connection, "expense", expense_ids).items()
            },
            "correction_chains": {
                expense_id: _correction_chain(
                    [
                        row
                        for row in correction_rows
                        if row.id in {expense_id, replacements[expense_id]}
                        or row.replaces_expense_id == expense_id
                    ],
                    expense_id,
                    "replaces_expense_id",
                )
                for expense_id in expense_ids
            },
        }

    def _correction_neighbors(self, expenses):
        table = ExpenseModel.__table__
        ids = [item.id for item in expenses]
        predecessors = [item.replaces_expense_id for item in expenses if item.replaces_expense_id]
        rows = self.connection.execute(
            table.select()
            .where(or_(table.c.id.in_(predecessors), table.c.replaces_expense_id.in_(ids)))
            .order_by(table.c.paid_on, table.c.id)
        ).mappings()
        by_id = {item.id: item for item in expenses}
        by_id.update((row["id"], Expense(**dict(row))) for row in rows)
        return list(by_id.values())

    def expense_correction_page(self, expense_id, *, offset=0, limit=11):
        # Each expense has at most one predecessor and one successor. Bound
        # hydration after ordering by distance from the selected expense.
        rows = self.connection.execute(
            text("""
                WITH RECURSIVE
                ancestors(id, predecessor, depth, visited) AS (
                    SELECT id, replaces_expense_id, 0, ',' || id || ',' FROM expenses WHERE id = :id
                    UNION ALL
                    SELECT e.id, e.replaces_expense_id, a.depth - 1, a.visited || e.id || ','
                    FROM expenses e JOIN ancestors a ON e.id = a.predecessor
                    WHERE instr(a.visited, ',' || e.id || ',') = 0
                ),
                successors(id, depth, visited) AS (
                    SELECT id, 0, ',' || id || ',' FROM expenses WHERE id = :id
                    UNION ALL
                    SELECT e.id, s.depth + 1, s.visited || e.id || ','
                    FROM expenses e JOIN successors s ON e.replaces_expense_id = s.id
                    WHERE instr(s.visited, ',' || e.id || ',') = 0
                ),
                page AS (
                    SELECT id, depth FROM ancestors
                    UNION ALL SELECT id, depth FROM successors WHERE depth > 0
                    ORDER BY depth LIMIT :limit OFFSET :offset
                )
                SELECT e.* FROM page JOIN expenses e ON e.id = page.id ORDER BY page.depth
                """),
            {"id": expense_id, "limit": limit, "offset": offset},
        ).mappings()
        return [Expense(**dict(row)) for row in rows]

    def replacement_expense_exists(self, record_id):
        return (
            self.connection.execute(
                select(ExpenseModel.id)
                .where(ExpenseModel.replaces_expense_id == record_id)
                .limit(1)
            ).first()
            is not None
        )

    def insert_expense(self, item):
        self.connection.execute(ExpenseModel.__table__.insert().values(**item.__dict__))

    def replace_expense(self, item):
        self.connection.execute(
            ExpenseModel.__table__.update()
            .where(ExpenseModel.id == item.id)
            .values(**item.__dict__)
        )

    def refund(self, record_id):
        return _one(self.connection, ExpenseRefundModel, record_id, ExpenseRefund)

    def refund_by_key(self, key):
        row = (
            self.connection.execute(
                ExpenseRefundModel.__table__.select().where(
                    ExpenseRefundModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )
        return ExpenseRefund(**dict(row)) if row else None

    def refunds(self, expense_id):
        rows = self.connection.execute(
            ExpenseRefundModel.__table__.select()
            .where(ExpenseRefundModel.expense_id == expense_id)
            .order_by(ExpenseRefundModel.received_on, ExpenseRefundModel.id)
        ).mappings()
        return [ExpenseRefund(**dict(row)) for row in rows]

    def replacement_refund_exists(self, record_id):
        return (
            self.connection.execute(
                select(ExpenseRefundModel.id)
                .where(ExpenseRefundModel.replaces_refund_id == record_id)
                .limit(1)
            ).first()
            is not None
        )

    def insert_refund(self, item):
        self.connection.execute(ExpenseRefundModel.__table__.insert().values(**item.__dict__))

    def replace_refund(self, item):
        self.connection.execute(
            ExpenseRefundModel.__table__.update()
            .where(ExpenseRefundModel.id == item.id)
            .values(**item.__dict__)
        )

    def portfolio_context(self, property_id, space_id, paid_on):
        context = self.portfolio.context_for_property_space(self.connection, property_id, space_id)
        return None if context is None else _expense_context_view(context)

    def provider_context(self, party_id):
        profile = self.providers.profile_context(self.connection, party_id)
        party = self.parties.party(self.connection, party_id)
        return (
            None if profile is None or party is None else _provider_view(party_id, profile, party)
        )

    def party_exists(self, party_id):
        return self.parties.exists(self.connection, party_id)

    def party_owned_property_on(self, property_id, party_id, paid_on):
        return self.portfolio.party_owned_property_on(
            self.connection, property_id, party_id, paid_on
        )

    def record_change(self, **change):
        self.recorder.record_change(self.connection.connection.driver_connection, **change)


def _one(connection, model, record_id, domain):
    row = (
        connection.execute(model.__table__.select().where(model.id == record_id)).mappings().first()
    )
    return domain(**dict(row)) if row else None


def _expense_evidence_view(link: FileLinkWithFile) -> dict[str, object]:
    return {
        "linkId": link.id,
        "fileId": link.file_id,
        "originalName": link.original_name,
        "mediaType": link.media_type,
        "sizeBytes": link.size_bytes,
        "contentSha256": link.content_sha256,
        "purpose": link.purpose,
        "createdAt": link.created_at,
        "archivedAt": link.archived_at,
        "archiveReason": link.archive_reason,
        "storageState": link.storage_state,
        "available": link.storage_state == "available",
        "verifiedAt": link.verified_at,
    }


def _expense_context_view(context: dict[str, object]) -> dict[str, object]:
    return {
        "propertyId": context["property_id"],
        "propertyName": context["property_display_name"],
        "propertyArchived": context["property_status"] == "archived",
        "timeZone": context["time_zone"],
        "spaceId": context["space_id"],
        "spaceName": context["space_display_name"],
        "spaceArchived": False
        if context["space_status"] is None
        else context["space_status"] == "archived",
    }


def _provider_views(profiles, parties) -> dict[str, dict[str, object]]:
    return {
        party_id: _provider_view(party_id, profile, parties[party_id])
        for party_id, profile in profiles.items()
        if party_id in parties
    }


def _provider_view(party_id, profile, party) -> dict[str, object]:
    return {
        "partyId": party_id,
        "displayName": party.display_name,
        "archived": profile["archived_at"] is not None,
    }


def _correction_chain(rows, record_id, replacement_field):
    by_id = {row.id: row for row in rows}
    current = by_id.get(record_id)
    if current is None:
        return []
    seen = {current.id}
    before = []
    while (parent_id := getattr(current, replacement_field)) is not None:
        current = by_id.get(parent_id)
        if current is None or current.id in seen:
            break
        seen.add(current.id)
        before.append(current)
    chain = list(reversed(before))
    current = by_id[record_id]
    chain.append(current)
    while True:
        replacement = next(
            (row for row in rows if getattr(row, replacement_field) == current.id),
            None,
        )
        if replacement is None or replacement.id in seen:
            break
        seen.add(replacement.id)
        chain.append(replacement)
        current = replacement
    return chain
