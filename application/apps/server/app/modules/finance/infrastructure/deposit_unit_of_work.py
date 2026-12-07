"""SQLite FIN-008 transaction adapter."""

from collections import defaultdict
from dataclasses import asdict
from uuid import uuid4

from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.modules.files.application.errors import FileError
from app.modules.files.application.ports import FileLink
from app.modules.files.infrastructure.sqlite_repository import insert_available_file_link
from app.modules.finance.application.deposit_file_links import DepositFileLinkValidator
from app.modules.finance.domain.models import FinanceConflictError
from app.modules.finance.infrastructure.file_link_facts import SQLiteDepositFileLinkFacts
from app.modules.finance.infrastructure.command_operations import SQLiteFinanceCommandTransaction
from app.modules.finance.infrastructure.sqlalchemy_models import (
    ExpenseModel,
    ExpenseRefundModel,
    LateFeeAssessmentModel,
    LateFeeReceiptAllocationModel,
    LateFeeReceiptModel,
    LateFeeWaiverModel,
    RentExpectationAdjustmentModel,
    RentExpectationModel,
    RentReceiptAllocationModel,
    RentReceiptModel,
    SecurityDepositAccountModel,
    SecurityDepositCreditModel,
    SecurityDepositDeductionModel,
    SecurityDepositDeductionSourceModel,
    SecurityDepositReceiptModel,
    SecurityDepositRefundModel,
    SecurityDepositSettlementModel,
    SecurityDepositSettlementReceiptModel,
    SecurityDepositTransferModel,
)
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

_MODELS = {
    "account": SecurityDepositAccountModel,
    "receipt": SecurityDepositReceiptModel,
    "settlement": SecurityDepositSettlementModel,
    "deduction": SecurityDepositDeductionModel,
    "credit": SecurityDepositCreditModel,
    "refund": SecurityDepositRefundModel,
    "transfer": SecurityDepositTransferModel,
}


class SQLiteDepositUnitOfWork:
    def __init__(self, database, recorder, leases, portfolio, parties, inspections, files):
        self.engine = create_sqlite_engine(database)
        self.recorder = recorder
        self.leases = leases
        self.portfolio = portfolio
        self.parties = parties
        self.inspections = inspections
        self.files = files

    def write(self, operation):
        try:
            with immediate_transaction(self.engine) as connection:
                return operation(
                    _Transaction(
                        connection,
                        self.recorder,
                        self.leases,
                        self.portfolio,
                        self.parties,
                        self.inspections,
                        self.files,
                    )
                )
        except (IntegrityError, OperationalError) as error:
            raise FinanceConflictError(
                "The security-deposit record changed concurrently or conflicts with an existing record."
            ) from error

    def read(self, operation):
        with self.engine.connect() as connection:
            return operation(
                _Transaction(
                    connection,
                    self.recorder,
                    self.leases,
                    self.portfolio,
                    self.parties,
                    self.inspections,
                    self.files,
                )
            )


class _Transaction:
    def __init__(self, connection, recorder, leases, portfolio, parties, inspections, files):
        self.connection = connection
        self.commands = SQLiteFinanceCommandTransaction(connection, recorder)
        self.recorder = recorder
        self.leases = leases
        self.portfolio = portfolio
        self.parties = parties
        self.inspections = inspections
        self.files = files

    def lease_context(self, lease_id, lease_term_id):
        context = self.leases.term_context(self.connection, lease_id, lease_term_id)
        if context is None:
            return None
        lease = context["lease"]
        portfolio_context = self.portfolio.context_for_space(self.connection, lease["space_id"])
        if portfolio_context is None:
            return None
        return self._lease_context(context, portfolio_context)

    def latest_lease_context(self, lease_id):
        context = self.leases.latest_term_context(self.connection, lease_id)
        if context is None:
            return None
        lease = context["lease"]
        portfolio_context = self.portfolio.context_for_space(self.connection, lease["space_id"])
        if portfolio_context is None:
            return None
        return {
            **self._lease_context(context, portfolio_context),
            "leaseTermId": context["term"]["id"],
        }

    @staticmethod
    def _lease_context(context, portfolio_context):
        if context is None or portfolio_context is None:
            return None
        lease = context["lease"]
        term = context["term"]
        return {
            "leaseId": lease["id"],
            "status": lease["status"],
            "propertyId": portfolio_context["property_id"],
            "propertyName": portfolio_context["property_name"],
            "spaceId": portfolio_context["space_id"],
            "timeZone": portfolio_context["time_zone"],
            "actualMoveOutOn": lease["actual_move_out_on"],
            "rentalName": portfolio_context["rental_name"],
            "leaseStartsOn": lease["contract_starts_on"],
            "leaseEndsOn": lease["contract_ends_on"],
            "agreedSecurityDepositMinor": term["agreed_security_deposit_minor"],
            "depositReturnWindowDays": term["deposit_return_window_days"],
            "depositInterestRateBasisPoints": term["deposit_interest_rate_basis_points"],
            "depositRuleReference": term["deposit_rule_reference"],
        }

    def participants(self, lease_id):
        return self.leases.participant_ids(self.connection, lease_id)

    def party(self, party_id):
        item = self.parties.party(self.connection, party_id)
        return (
            None
            if item is None
            else {"id": item.id, "display_name": item.display_name, "archived_at": item.archived_at}
        )

    def account(self, record_id):
        return _one(self.connection, SecurityDepositAccountModel, record_id)

    def account_for_lease(self, lease_id):
        return (
            self.connection.execute(
                select(SecurityDepositAccountModel.__table__).where(
                    SecurityDepositAccountModel.lease_id == lease_id
                )
            )
            .mappings()
            .first()
        )

    def accounts(self, **filters):
        query = select(SecurityDepositAccountModel.__table__)
        for name, value in filters.items():
            if value is not None:
                query = query.where(getattr(SecurityDepositAccountModel, name) == value)
        return [
            dict(row)
            for row in self.connection.execute(
                query.order_by(
                    SecurityDepositAccountModel.created_at.desc(),
                    SecurityDepositAccountModel.id.desc(),
                )
            ).mappings()
        ]

    def queue_accounts(self, **filters):
        account = SecurityDepositAccountModel.__table__
        settlement = SecurityDepositSettlementModel.__table__
        active = settlement.alias("current_deposit_settlement")
        prior = settlement.alias("prior_deposit_settlement")
        successor = settlement.alias("next_deposit_settlement")
        receipt = SecurityDepositReceiptModel.__table__
        refund = SecurityDepositRefundModel.__table__
        capture = SecurityDepositSettlementReceiptModel.__table__
        predecessor = (
            select(prior.c.id)
            .where(
                prior.c.account_id == account.c.id,
                prior.c.status == "voided",
                ~select(successor.c.id)
                .where(successor.c.replaces_settlement_id == prior.c.id)
                .exists(),
            )
            .order_by(prior.c.voided_at.desc(), prior.c.id.desc())
            .limit(1)
            .correlate(account)
            .scalar_subquery()
        )
        receipts = select(func.coalesce(func.sum(receipt.c.amount_minor), 0)).where(
            receipt.c.account_id == account.c.id, receipt.c.voided_at.is_(None)
        )
        columns = (
            "id",
            "status",
            "settlement_due_on",
            "refund_due_minor",
            "eligibility_override_reason",
            "deadline_override_reason",
            "dispute_status",
        )
        query = select(
            account,
            *(active.c[field].label("settlement_" + field) for field in columns),
            prior.c.id.label("replacement_id"),
            prior.c.settlement_due_on.label("replacement_due"),
            receipts.scalar_subquery().label("received"),
            receipts.where(
                ~select(capture.c.receipt_id)
                .where(capture.c.settlement_id == active.c.id, capture.c.receipt_id == receipt.c.id)
                .correlate(active, receipt)
                .exists(),
            )
            .scalar_subquery()
            .label("unsettled"),
            select(func.coalesce(func.sum(refund.c.amount_minor), 0))
            .where(refund.c.account_id == account.c.id, refund.c.voided_at.is_(None))
            .scalar_subquery()
            .label("refunded"),
        ).select_from(
            account.outerjoin(
                active, and_(active.c.account_id == account.c.id, active.c.status != "voided")
            ).outerjoin(prior, and_(active.c.id.is_(None), prior.c.id == predecessor))
        )
        for field, value in filters.items():
            if value is not None:
                query = query.where(account.c[field] == value)
        accounts = self.connection.execute(query).mappings().all()
        contexts = {}
        locations = {}
        for offset in range(0, len(accounts), 200):
            batch = accounts[offset : offset + 200]
            contexts.update(
                self.leases.term_contexts(
                    self.connection, {(row["lease_id"], row["lease_term_id"]) for row in batch}
                )
            )
            locations.update(
                self.portfolio.contexts_for_spaces(
                    self.connection, {row["space_id"] for row in batch}
                )
            )
        return [
            (
                row,
                {
                    **{field: row["settlement_" + field] for field in columns},
                }
                if row["settlement_id"]
                else None,
                {"id": row["replacement_id"], "settlement_due_on": row["replacement_due"]}
                if row["replacement_id"]
                else None,
                self._lease_context(
                    contexts.get((row["lease_id"], row["lease_term_id"])),
                    locations.get(row["space_id"]),
                ),
            )
            for row in accounts
        ]

    def receipt(self, record_id):
        return _one(self.connection, SecurityDepositReceiptModel, record_id)

    def receipt_by_key(self, key):
        return (
            self.connection.execute(
                select(SecurityDepositReceiptModel.__table__).where(
                    SecurityDepositReceiptModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )

    def receipt_replacement_exists(self, receipt_id):
        return (
            self.connection.execute(
                select(SecurityDepositReceiptModel.id).where(
                    SecurityDepositReceiptModel.replaces_receipt_id == receipt_id
                )
            ).first()
            is not None
        )

    def receipt_replacement(self, receipt_id):
        return self.connection.execute(
            select(SecurityDepositReceiptModel.id).where(
                SecurityDepositReceiptModel.replaces_receipt_id == receipt_id
            )
        ).scalar_one_or_none()

    def receipts(self, account_id, *, active_only=False):
        query = select(SecurityDepositReceiptModel.__table__).where(
            SecurityDepositReceiptModel.account_id == account_id
        )
        if active_only:
            query = query.where(SecurityDepositReceiptModel.voided_at.is_(None))
        return [
            dict(row)
            for row in self.connection.execute(
                query.order_by(
                    SecurityDepositReceiptModel.received_on, SecurityDepositReceiptModel.id
                )
            ).mappings()
        ]

    def settlement(self, record_id):
        return _one(self.connection, SecurityDepositSettlementModel, record_id)

    def settlements(self, account_id):
        return [
            dict(row)
            for row in self.connection.execute(
                select(SecurityDepositSettlementModel.__table__).where(
                    SecurityDepositSettlementModel.account_id == account_id
                )
            ).mappings()
        ]

    def settlement_replacement_exists(self, settlement_id):
        return (
            self.connection.execute(
                select(SecurityDepositSettlementModel.id).where(
                    SecurityDepositSettlementModel.replaces_settlement_id == settlement_id
                )
            ).first()
            is not None
        )

    def settlement_replacement(self, settlement_id):
        return self.connection.execute(
            select(SecurityDepositSettlementModel.id).where(
                SecurityDepositSettlementModel.replaces_settlement_id == settlement_id
            )
        ).scalar_one_or_none()

    def settlement_receipt_ids(self, settlement_id):
        return set(
            self.connection.execute(
                select(SecurityDepositSettlementReceiptModel.receipt_id).where(
                    SecurityDepositSettlementReceiptModel.settlement_id == settlement_id
                )
            ).scalars()
        )

    def capture_settlement_receipt(self, settlement_id, receipt_id, stamp):
        self.connection.execute(
            SecurityDepositSettlementReceiptModel.__table__.insert().values(
                settlement_id=settlement_id, receipt_id=receipt_id, created_at=stamp
            )
        )

    def deductions(self, settlement_id):
        return [
            dict(row)
            for row in self.connection.execute(
                select(SecurityDepositDeductionModel.__table__).where(
                    SecurityDepositDeductionModel.settlement_id == settlement_id
                )
            ).mappings()
        ]

    def deduction(self, record_id):
        return _one(self.connection, SecurityDepositDeductionModel, record_id)

    def credit(self, record_id):
        return _one(self.connection, SecurityDepositCreditModel, record_id)

    def deduction_sources(self, deduction_id):
        return [
            dict(row)
            for row in self.connection.execute(
                select(SecurityDepositDeductionSourceModel.__table__).where(
                    SecurityDepositDeductionSourceModel.deduction_id == deduction_id
                )
            ).mappings()
        ]

    def deduction_source(self, record_id):
        return _one(self.connection, SecurityDepositDeductionSourceModel, record_id)

    def insert_source(self, item):
        self.connection.execute(
            SecurityDepositDeductionSourceModel.__table__.insert().values(**item)
        )

    def replace_source(self, item):
        self.connection.execute(
            SecurityDepositDeductionSourceModel.__table__.update()
            .where(SecurityDepositDeductionSourceModel.id == item["id"])
            .values(**item)
        )

    def queue_draft_evidence(self, settlement_ids):
        deductions = self._rows_by(SecurityDepositDeductionModel, "settlement_id", settlement_ids)
        credits = self._rows_by(SecurityDepositCreditModel, "settlement_id", settlement_ids)
        deduction_ids = [row["id"] for rows in deductions.values() for row in rows]
        source_model = SecurityDepositDeductionSourceModel
        sources = self._rows_by(source_model, "deduction_id", deduction_ids)
        ids_by_kind = defaultdict(set)
        for rows in sources.values():
            for row in rows:
                ids_by_kind[row["source_kind"]].add(row["source_id"])
        contexts = {}
        for kind, ids in ids_by_kind.items():
            ids = sorted(ids)
            for offset in range(0, len(ids), 500):
                contexts.update(
                    ((kind, key), value)
                    for key, value in self._source_contexts(
                        kind, ids[offset : offset + 500]
                    ).items()
                )
        expense_users = defaultdict(set)
        expense_ids = sorted(ids_by_kind["expense"])
        for offset in range(0, len(expense_ids), 500):
            statement = (
                select(
                    SecurityDepositDeductionSourceModel.source_id,
                    SecurityDepositDeductionSourceModel.deduction_id,
                )
                .join(
                    SecurityDepositDeductionModel,
                    SecurityDepositDeductionModel.id
                    == SecurityDepositDeductionSourceModel.deduction_id,
                )
                .join(
                    SecurityDepositSettlementModel,
                    SecurityDepositSettlementModel.id
                    == SecurityDepositDeductionModel.settlement_id,
                )
                .where(
                    SecurityDepositDeductionSourceModel.source_kind == "expense",
                    SecurityDepositDeductionSourceModel.source_id.in_(
                        expense_ids[offset : offset + 500]
                    ),
                    SecurityDepositSettlementModel.status != "voided",
                )
            )
            for row in self.connection.execute(statement).mappings():
                expense_users[row["source_id"]].add(row["deduction_id"])
        files = {}
        for offset in range(0, len(deduction_ids), 500):
            files.update(
                {
                    key: [asdict(link) for link in links]
                    for key, links in self.files.links_for_entities(
                        self.connection,
                        "security_deposit_deduction",
                        deduction_ids[offset : offset + 500],
                    ).items()
                }
            )
        return {
            "deductions": deductions,
            "credits": credits,
            "sources": sources,
            "contexts": contexts,
            "expense_users": expense_users,
            "files": files,
        }

    def _rows_by(self, model, field, ids):
        grouped = defaultdict(list)
        column = getattr(model, field)
        for offset in range(0, len(ids), 500):
            statement = select(model.__table__).where(column.in_(ids[offset : offset + 500]))
            for row in self.connection.execute(statement).mappings():
                grouped[row[field]].append(row)
        return grouped

    def source_context(self, source_kind, source_id):
        return self._source_contexts(source_kind, [source_id]).get(source_id)

    def _source_contexts(self, source_kind, source_ids):
        if source_kind == "rent_expectation":
            expectation = RentExpectationModel.__table__
            allocation = RentReceiptAllocationModel.__table__
            receipt = RentReceiptModel.__table__
            adjustment = RentExpectationAdjustmentModel.__table__
            received = (
                select(func.coalesce(func.sum(allocation.c.amount_minor), 0))
                .join(receipt, receipt.c.id == allocation.c.receipt_id)
                .where(
                    allocation.c.expectation_id == expectation.c.id, receipt.c.voided_at.is_(None)
                )
                .correlate(expectation)
                .scalar_subquery()
            )
            net_adjustments = (
                select(
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    adjustment.c.adjustment_kind == "charge",
                                    adjustment.c.amount_minor,
                                ),
                                else_=-adjustment.c.amount_minor,
                            )
                        ),
                        0,
                    )
                )
                .where(
                    adjustment.c.expectation_id == expectation.c.id,
                    adjustment.c.voided_at.is_(None),
                )
                .correlate(expectation)
                .scalar_subquery()
            )
            rows = self.connection.execute(
                select(
                    expectation,
                    received.label("received"),
                    net_adjustments.label("net_adjustments"),
                ).where(expectation.c.id.in_(source_ids))
            ).mappings()
            return {
                row["id"]: {
                    "leaseId": row["lease_id"],
                    "summary": f"Rent expectation due {row['due_on']}",
                    "outstandingAmountMinor": max(
                        0, row["expected_amount_minor"] + row["net_adjustments"] - row["received"]
                    ),
                    "active": row["voided_at"] is None,
                }
                for row in rows
            }
        if source_kind == "expense":
            refunded = (
                select(func.coalesce(func.sum(ExpenseRefundModel.amount_minor), 0))
                .where(
                    ExpenseRefundModel.expense_id == ExpenseModel.id,
                    ExpenseRefundModel.voided_at.is_(None),
                )
                .scalar_subquery()
            )
            rows = self.connection.execute(
                select(ExpenseModel.__table__, refunded.label("refunded")).where(
                    ExpenseModel.id.in_(source_ids)
                )
            ).mappings()
            return {
                row["id"]: {
                    "propertyId": row["property_id"],
                    "spaceId": row["space_id"],
                    "summary": f"Expense {row['paid_on']}",
                    "amountMinor": row["amount_minor"],
                    "refundedMinor": row["refunded"],
                    "updatedAt": row["updated_at"],
                    "active": row["voided_at"] is None,
                }
                for row in rows
            }
        if source_kind == "inspection_comparison":
            rows = self.inspections.comparison_contexts(self.connection, source_ids)
            return {
                key: {
                    "leaseId": row["lease_id"],
                    "summary": f"Inspection comparison {row['comparison_state']}",
                    "active": row["superseded_at"] is None
                    and row["pre_status"] == "finalized"
                    and row["post_status"] == "finalized",
                }
                for key, row in rows.items()
            }
        if source_kind == "inspection_observation":
            rows = self.inspections.observation_contexts(self.connection, source_ids)
            return {
                key: {
                    "leaseId": row["lease_id"],
                    "spaceId": row["space_id"],
                    "summary": f"Inspection observation {row['condition_state']}",
                    "reportId": row["report_id"],
                    "active": row["status"] == "finalized",
                }
                for key, row in rows.items()
            }
        if source_kind == "late_fee_assessment":
            assessment = LateFeeAssessmentModel.__table__
            waiver = LateFeeWaiverModel.__table__
            alloc = LateFeeReceiptAllocationModel.__table__
            lf_receipt = LateFeeReceiptModel.__table__
            waived = (
                select(func.coalesce(func.sum(waiver.c.waived_amount_minor), 0))
                .where(waiver.c.assessment_id == assessment.c.id)
                .correlate(assessment)
                .scalar_subquery()
            )
            paid = (
                select(func.coalesce(func.sum(alloc.c.amount_minor), 0))
                .join(lf_receipt, lf_receipt.c.id == alloc.c.receipt_id)
                .where(
                    alloc.c.assessment_id == assessment.c.id,
                    lf_receipt.c.voided_at.is_(None),
                )
                .correlate(assessment)
                .scalar_subquery()
            )
            rows = self.connection.execute(
                select(assessment, waived.label("waived"), paid.label("paid")).where(
                    assessment.c.id.in_(source_ids)
                )
            ).mappings()
            return {
                row["id"]: {
                    "leaseId": row["lease_id"],
                    "summary": f"Late fee assessed {row['as_of_date']}",
                    "outstandingAmountMinor": max(
                        0, row["assessed_amount_minor"] - row["waived"] - row["paid"]
                    ),
                    "active": row["voided_at"] is None,
                }
                for row in rows
            }
        return {}

    def apply_rent_deduction_credit(
        self, *, lease_id, expectation_id, amount_minor, effective_on, reason, stamp
    ):
        adjustment_id = str(uuid4())
        self.connection.execute(
            RentExpectationAdjustmentModel.__table__.insert().values(
                id=adjustment_id,
                lease_id=lease_id,
                expectation_id=expectation_id,
                adjustment_kind="credit",
                category="deposit_applied",
                amount_minor=amount_minor,
                effective_on=effective_on,
                reason=reason,
                notes=None,
                voided_at=None,
                void_reason=None,
                created_at=stamp,
            )
        )
        return adjustment_id

    def reverse_rent_deduction_credit(self, adjustment_id, *, stamp, reason):
        self.connection.execute(
            RentExpectationAdjustmentModel.__table__.update()
            .where(
                RentExpectationAdjustmentModel.id == adjustment_id,
                RentExpectationAdjustmentModel.voided_at.is_(None),
            )
            .values(voided_at=stamp, void_reason=reason)
        )

    def apply_late_fee_deduction_receipt(
        self, *, lease_id, assessment_id, amount_minor, received_on, idempotency_key, stamp
    ):
        receipt_id = str(uuid4())
        self.connection.execute(
            LateFeeReceiptModel.__table__.insert().values(
                id=receipt_id,
                lease_id=lease_id,
                idempotency_key=idempotency_key,
                payment_batch_id=None,
                received_on=received_on,
                amount_minor=amount_minor,
                currency_code="USD",
                payment_method_kind="other",
                payment_method_label="Security deposit deduction",
                masked_reference=None,
                other_payment_method_note="Applied from security deposit settlement",
                received_by_party_id=None,
                replaces_receipt_id=None,
                notes="Applied from security deposit settlement",
                voided_at=None,
                void_reason=None,
                created_at=stamp,
            )
        )
        self.connection.execute(
            LateFeeReceiptAllocationModel.__table__.insert().values(
                id=str(uuid4()),
                receipt_id=receipt_id,
                assessment_id=assessment_id,
                amount_minor=amount_minor,
                created_at=stamp,
            )
        )
        return receipt_id

    def reverse_late_fee_deduction_receipt(self, receipt_id, *, stamp, reason):
        self.connection.execute(
            LateFeeReceiptModel.__table__.update()
            .where(
                LateFeeReceiptModel.id == receipt_id,
                LateFeeReceiptModel.voided_at.is_(None),
            )
            .values(voided_at=stamp, void_reason=reason)
        )

    def transfers_for_account(self, account_id, *, active_only=True):
        t = SecurityDepositTransferModel.__table__
        filters = [(t.c.from_account_id == account_id) | (t.c.to_account_id == account_id)]
        if active_only:
            filters.append(t.c.voided_at.is_(None))
        rows = self.connection.execute(
            select(t).where(*filters).order_by(t.c.transferred_on.desc(), t.c.id.desc())
        ).mappings()
        return [dict(row) for row in rows]

    def transfer_totals(self, account_ids):
        if not account_ids:
            return {}, {}
        t = SecurityDepositTransferModel.__table__
        in_totals = defaultdict(int)
        out_totals = defaultdict(int)
        for offset in range(0, len(account_ids), 500):
            batch = account_ids[offset : offset + 500]
            for row in self.connection.execute(
                select(t.c.to_account_id, func.coalesce(func.sum(t.c.amount_minor), 0))
                .where(t.c.to_account_id.in_(batch), t.c.voided_at.is_(None))
                .group_by(t.c.to_account_id)
            ):
                in_totals[row[0]] += row[1]
            for row in self.connection.execute(
                select(t.c.from_account_id, func.coalesce(func.sum(t.c.amount_minor), 0))
                .where(t.c.from_account_id.in_(batch), t.c.voided_at.is_(None))
                .group_by(t.c.from_account_id)
            ):
                out_totals[row[0]] += row[1]
        return in_totals, out_totals

    def expense_source_used_elsewhere(self, expense_id, deduction_id):
        return (
            self.connection.execute(
                select(SecurityDepositDeductionSourceModel.id)
                .join(
                    SecurityDepositDeductionModel,
                    SecurityDepositDeductionModel.id
                    == SecurityDepositDeductionSourceModel.deduction_id,
                )
                .join(
                    SecurityDepositSettlementModel,
                    SecurityDepositSettlementModel.id
                    == SecurityDepositDeductionModel.settlement_id,
                )
                .where(
                    SecurityDepositDeductionSourceModel.source_kind == "expense",
                    SecurityDepositDeductionSourceModel.source_id == expense_id,
                    SecurityDepositDeductionSourceModel.deduction_id != deduction_id,
                    SecurityDepositSettlementModel.status != "voided",
                )
            ).first()
            is not None
        )

    def deduction_has_file_evidence(self, deduction_id):
        return self.files.has_active_available_link(
            self.connection, "security_deposit_deduction", deduction_id
        )

    def evidence(self, entity_type, entity_id):
        return [
            asdict(link)
            for link in self.files.links_for_entities(
                self.connection, entity_type, [entity_id]
            ).get(entity_id, [])
        ]

    def copy_deduction_file(self, original, *, link_id, deduction_id, stamp, correlation_id):
        link = FileLink(
            id=link_id,
            file_id=original["file_id"],
            entity_type="security_deposit_deduction",
            entity_id=deduction_id,
            purpose=original["purpose"],
            created_at=stamp,
        )
        try:
            DepositFileLinkValidator(SQLiteDepositFileLinkFacts(), self.files).validate_create(
                self.connection, link
            )
            insert_available_file_link(self.connection, link)
        except (FileError, ValueError) as error:
            raise FinanceConflictError(str(error)) from error
        self.record_change(
            entity_type="file_link",
            entity_id=link.id,
            action="created",
            before=None,
            after={
                "fileId": link.file_id,
                "entityType": link.entity_type,
                "entityId": link.entity_id,
                "purpose": link.purpose,
                "createdAt": link.created_at,
                "archivedAt": None,
                "archiveReason": None,
            },
            reason="file_linked",
            actor_kind="local_operator",
            correlation_id=correlation_id,
        )

    def inspection_warnings(self, lease_id):
        kinds = self.inspections.finalized_report_kinds(self.connection, lease_id)
        warnings = []
        if "pre_move_in" not in kinds:
            warnings.append("missing_pre_move_in_inspection")
        if "post_move_out" not in kinds:
            warnings.append("missing_post_move_out_inspection")
        return warnings

    def credits(self, settlement_id):
        return [
            dict(row)
            for row in self.connection.execute(
                select(SecurityDepositCreditModel.__table__).where(
                    SecurityDepositCreditModel.settlement_id == settlement_id
                )
            ).mappings()
        ]

    def refund(self, record_id):
        return _one(self.connection, SecurityDepositRefundModel, record_id)

    def refund_by_key(self, key):
        return (
            self.connection.execute(
                select(SecurityDepositRefundModel.__table__).where(
                    SecurityDepositRefundModel.idempotency_key == key
                )
            )
            .mappings()
            .first()
        )

    def refund_replacement_exists(self, refund_id):
        return (
            self.connection.execute(
                select(SecurityDepositRefundModel.id).where(
                    SecurityDepositRefundModel.replaces_refund_id == refund_id
                )
            ).first()
            is not None
        )

    def refund_replacement(self, refund_id):
        return self.connection.execute(
            select(SecurityDepositRefundModel.id).where(
                SecurityDepositRefundModel.replaces_refund_id == refund_id
            )
        ).scalar_one_or_none()

    def refunds(self, account_id, *, active_only=False):
        query = select(SecurityDepositRefundModel.__table__).where(
            SecurityDepositRefundModel.account_id == account_id
        )
        if active_only:
            query = query.where(SecurityDepositRefundModel.voided_at.is_(None))
        return [
            dict(row)
            for row in self.connection.execute(
                query.order_by(SecurityDepositRefundModel.paid_on, SecurityDepositRefundModel.id)
            ).mappings()
        ]

    def insert(self, kind, item):
        self.connection.execute(_MODELS[kind].__table__.insert().values(**item))

    def replace(self, kind, item):
        self.connection.execute(
            _MODELS[kind].__table__.update().where(_MODELS[kind].id == item["id"]).values(**item)
        )

    def delete(self, kind, record_id):
        model = _MODELS.get(kind, SecurityDepositDeductionSourceModel if kind == "source" else None)
        self.connection.execute(model.__table__.delete().where(model.id == record_id))

    def record_change(self, **kwargs):
        self.recorder.record_change(self.connection.connection.driver_connection, **kwargs)


def _one(connection, model, record_id):
    row = (
        connection.execute(select(model.__table__).where(model.id == record_id)).mappings().first()
    )
    return dict(row) if row else None
