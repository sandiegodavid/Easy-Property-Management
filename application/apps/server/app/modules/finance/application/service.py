"""FIN-001 schedule, receipt, allocation, and review workflows."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from json import loads
from typing import TypedDict, Unpack
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app.modules.finance.application.commands import (
    FinanceCommandIdentity,
    FinanceCommandOutcome,
    FinanceScope,
    apply_finance_command,
    canonical_json,
    canonical_uuid,
    fingerprint,
    validate_command_concurrency,
)
from app.modules.finance.application.ports import FinanceUnitOfWork
from app.modules.finance.application.receipt_handoff import (
    record_receipt_in_transaction,
    void_receipt_in_transaction,
)
from app.modules.finance.domain.models import (
    ApplyCreditCommand,
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    FinanceValidationError,
    RecordReceiptCommand,
    RentAdjustmentCommand,
    RentExpectation,
    RentExpectationAdjustment,
    ReturnNsfCommand,
    SynchronizeExpectationsCommand,
    TimelinessReviewCommand,
    VoidCommand,
)
from app.platform.date_page_cursor import decode_date_cursor, encode_date_cursor
from app.platform.keyword_inputs import validate_keywords

SCHEDULE_BLOCKER_RECORD_LIMIT = 10


@dataclass(frozen=True, slots=True, repr=False)
class _BillingPeriod:
    start: date
    end: date
    due: date
    prorated: bool
    boundary: str | None
    occurrence_start: date
    occurrence_end: date


@dataclass(frozen=True, slots=True, repr=False)
class _ScheduleChanges:
    new_coverage: list
    new_rows: list


class _RequiredScheduleConflict(TypedDict):
    snapshot: object
    command: object


class ScheduleConflict(_RequiredScheduleConflict, total=False):
    affected: object
    proposed: object
    stored_anchor: str | None


class RentFilters(TypedDict, total=False):
    lease_id: str | None
    property_id: str | None
    space_id: str | None
    status: str | None
    due_band: str | None
    due_from: str | None
    due_to: str | None
    timeliness: str | None
    include_voided: bool
    newest_first: bool
    cursor: str | None
    page_size: int


class ReceiptFilters(TypedDict, total=False):
    lease_id: str | None
    property_id: str | None
    amount_minor: int | None
    received_from: str | None
    received_to: str | None
    received_by_party_id: str | None
    replaces_receipt_id: str | None
    include_voided: bool
    voided_only: bool
    newest_first: bool
    cursor: str | None
    page_size: int


class LedgerWrite(TypedDict):
    action: str
    kind: str
    record_id: str
    command: object
    expected_revision: int
    idempotency_key: str
    instant: datetime
    correlation: str


class _ScheduleBlocker(FinanceConflictError):
    def __init__(self, code, message, **options: Unpack[ScheduleConflict]):
        validate_keywords(ScheduleConflict, options)
        snapshot = options["snapshot"]
        command = options["command"]
        affected = options.get("affected", ())
        proposed = options.get("proposed", None)
        stored_anchor = options.get("stored_anchor", None)
        super().__init__(message, code=code)
        self.snapshot = snapshot
        self.command = command
        self.affected = affected
        self.proposed = proposed
        self.stored_anchor = stored_anchor

    def project(self, tx):
        affected = sorted(
            self.affected,
            key=lambda row: (row["periodStartsOn"], row["periodEndsOn"], row["expectationId"]),
        )
        visible = affected[:SCHEDULE_BLOCKER_RECORD_LIMIT]
        facts = tx.schedule_blocker_record_facts([row["expectationId"] for row in visible])
        approved = _rent_boundary(self.snapshot)
        proposed = _rent_boundary(self.snapshot, self.command.responsibility_ends_on_override)
        return {
            "approvedResponsibilityEndsOn": approved.isoformat() if approved else None,
            "proposedResponsibilityEndsOn": proposed.isoformat() if proposed else None,
            "confirmedScheduleAnchorOn": self.stored_anchor,
            "proposedPeriod": self.proposed,
            "affectedRecords": [{**row, **facts[row["expectationId"]]} for row in visible],
            "affectedRecordCount": len(affected),
        }


def _affected_charge(item):
    return {
        "kind": "charge",
        "expectationId": item.id,
        "periodStartsOn": item.period_starts_on,
        "periodEndsOn": item.period_ends_on,
        "lifecycleStatus": "voided" if item.voided_at else "active",
    }


def _affected_coverage(item):
    return {
        "kind": "coverage_extension",
        "expectationId": item["expectation_id"],
        "periodStartsOn": item["period_starts_on"],
        "periodEndsOn": item["period_ends_on"],
        "lifecycleStatus": "voided" if item["voided_at"] else "active",
    }


def _proposed_period(item, *, starts_on=None):
    return {
        "periodStartsOn": starts_on or item.period_starts_on,
        "periodEndsOn": item.period_ends_on,
    }


class FinanceService:
    def __init__(self, unit_of_work: FinanceUnitOfWork, *, now=lambda: datetime.now(UTC)):
        self.unit_of_work = unit_of_work
        self.now = now

    def money_property_contexts(self, property_ids: list[str], lease_ids: list[str]):
        if len(property_ids) + len(lease_ids) > 25:
            raise FinanceError("At most 25 property or lease references may be resolved.")
        try:
            properties = {str(UUID(value)) for value in property_ids}
            leases = {str(UUID(value)) for value in lease_ids}
        except (ValueError, TypeError, AttributeError) as error:
            raise FinanceError("Property and lease references must be UUIDs.") from error
        names, lease_properties = self.unit_of_work.read(
            lambda tx: tx.money_property_contexts(properties, leases)
        )
        return {"propertyNames": names, "leaseProperties": lease_properties}

    def rent_coverage(self, lease_id: str, term_id: str):
        def read(tx):
            term = tx.lease_term_snapshot(lease_id, term_id)
            if term is None:
                raise FinanceNotFoundError("Eligible lease term was not found.")
            periods = sorted(
                tx.expectations_for_term(term_id), key=lambda item: item.period_starts_on
            )
            active = [item for item in periods if item.voided_at is None]
            extensions = [
                row for row in tx.rent_coverage_extensions(term_id) if not row["voided_at"]
            ]
            spans = sorted(
                [(item.period_starts_on, item.period_ends_on) for item in active]
                + [(row["period_starts_on"], row["period_ends_on"]) for row in extensions]
            )
            boundary = _rent_boundary(term)
            first = date.fromisoformat(
                periods[0].period_starts_on if periods else term.effective_on
            )
            through = None
            next_day = first
            for starts_on, ends_on in spans:
                start = date.fromisoformat(starts_on)
                if start > next_day:
                    break
                through = max(through or first, date.fromisoformat(ends_on))
                next_day = through + timedelta(days=1)
            if term.actual_move_out_on and through is not None and boundary is not None:
                through = min(through, boundary)
            voided = any(item.voided_at for item in periods)
            affected = [
                item.id
                for item in active
                if boundary is not None and date.fromisoformat(item.period_ends_on) > boundary
            ]
            checks = tx.prepaid_checks(lease_id=lease_id, status="scheduled")
            return {
                "hasPeriods": bool(periods),
                "trackedFrom": first if periods else None,
                "coveredThrough": through,
                "firstUncoveredOn": next_day if boundary is None or next_day <= boundary else None,
                "hasGaps": any(
                    date.fromisoformat(item.period_starts_on) > next_day for item in active
                ),
                "hasVoidedPeriods": voided,
                "chargesBeyondEnd": len(affected),
                "affectedPeriodIds": affected[:20],
                "scheduledChecks": len(checks),
                "scheduledCheckIds": [check.id for check in checks[:20]],
            }

        return self.unit_of_work.read(read)

    def lease_exit_review(
        self, lease_id: str, term_ids: list[str], *, proposed_rent_through: date | None = None
    ):
        def read(tx):
            pairs = [(lease_id, term_id) for term_id in dict.fromkeys(term_ids)]
            snapshots = tx.historical_term_snapshots(pairs)
            if len(snapshots) != len(pairs) or any(
                term.lease_status not in {"executed", "ended", "terminated"}
                for term in snapshots.values()
            ):
                raise FinanceNotFoundError("Eligible lease terms were not found.")
            proposed = proposed_rent_through.isoformat() if proposed_rent_through else None
            boundaries = {term.id: _rent_boundary(term, proposed) for term in snapshots.values()}
            facts = tx.lease_exit_facts(
                lease_id,
                {
                    term_id: boundary.isoformat() if boundary else None
                    for term_id, boundary in boundaries.items()
                },
            )
            rows = facts.pop("term_facts")
            coverage = []
            for pair in pairs:
                term = snapshots[pair]
                row = rows.get(term.id)
                boundary = boundaries[term.id]
                covered = (
                    date.fromisoformat(row["covered_through"])
                    if row and row["covered_through"]
                    else None
                )
                first_uncovered = (
                    covered + timedelta(days=1)
                    if covered
                    else date.fromisoformat(row["tracked_from"] if row else term.effective_on)
                )
                coverage.append(
                    {
                        "termId": term.id,
                        "responsibilityThrough": boundary,
                        "hasPeriods": row is not None,
                        "coveredThrough": min(covered, boundary)
                        if covered and boundary
                        else covered,
                        "firstUncoveredOn": first_uncovered
                        if boundary is None or first_uncovered <= boundary
                        else None,
                    }
                )
            return {
                **facts,
                "terms": coverage,
                "chargesBeyondEnd": sum(row["charges_beyond_end"] for row in rows.values()),
            }

        return self.unit_of_work.read(read)

    def preview_schedule(self, lease_id, command: SynchronizeExpectationsCommand):
        instant = self.now()

        def read(tx):
            try:
                snapshot, effective, rows, existing, coverage = _schedule_changes(
                    tx, lease_id, command, instant
                )
            except _ScheduleBlocker as error:
                error.details["scheduleBlocker"] = error.project(tx)
                raise
            retained = [row for row in existing if row.period_ends_on <= command.through_on]
            if len(rows) + len(retained) > 240:
                raise FinanceError(
                    "Preview may display at most 240 periods. Select a shorter horizon."
                )
            return {
                "rentLedgerRevision": tx.commands.command_revision(
                    FinanceScope("rent_ledger", lease_id)
                ),
                "timeZone": snapshot.time_zone,
                "termStartsOn": snapshot.effective_on,
                "termEndsOn": snapshot.ends_on,
                "responsibilityEndsOn": effective.responsibility_ends_on_override
                or snapshot.responsibility_ends_on,
                "actualMoveOutOn": snapshot.actual_move_out_on,
                "baseRentMinor": snapshot.base_rent_minor,
                "paymentFrequency": snapshot.payment_frequency,
                "scheduleAnchorOn": effective.schedule_anchor_on,
                "prorationMethod": snapshot.proration_method,
                "scheduleReviewFingerprint": _schedule_review(
                    snapshot, effective, rows, existing, coverage
                ),
                "coverageExtensions": [_coverage_view(item) for item in coverage],
                "items": [_preview_period(row) for row in rows],
                "existingItems": [_preview_period(row) for row in retained],
            }

        return self.unit_of_work.read(read)

    def synchronize(
        self,
        lease_id,
        command: SynchronizeExpectationsCommand,
        *,
        expected_revision,
        idempotency_key,
    ):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            try:
                snapshot, effective, new, existing, coverage = _schedule_changes(
                    tx, lease_id, command, instant
                )
            except _ScheduleBlocker as error:
                if error.code == "rent_schedule_single_day":
                    raise FinanceError(str(error)) from error
                raise
            if (
                command.schedule_review_fingerprint
                and command.schedule_review_fingerprint
                != _schedule_review(snapshot, effective, new, existing, coverage)
            ):
                raise FinanceConflictError(
                    "Rent schedule changed. Preview it again before synchronizing."
                )
            for item in new:
                tx.insert_expectation(item)
                tx.record_change(
                    entity_type="rent_expectation",
                    entity_id=item.id,
                    action="created",
                    before=None,
                    after=item.to_dict(),
                    reason="Rent expectation synchronized.",
                    correlation_id=correlation,
                )
            for item in coverage:
                tx.insert_rent_coverage_extension(item)
                tx.record_change(
                    entity_type="rent_coverage_extension",
                    entity_id=item["id"],
                    action="created",
                    before=None,
                    after=_coverage_view(item),
                    reason="Rent coverage extended without a new charge.",
                    correlation_id=correlation,
                )
            return FinanceCommandOutcome(
                {
                    "items": [self._expectation_view(tx, item, instant=instant) for item in new],
                    **(
                        {"coverageExtensions": [_coverage_view(item) for item in coverage]}
                        if coverage
                        else {}
                    ),
                },
                bool(new or coverage),
            )

        return self._command_write(
            operation,
            FinanceCommandIdentity(
                FinanceScope("rent_ledger", lease_id),
                "synchronize_expectations",
                lease_id,
                expected_revision,
                idempotency_key,
                command.request_payload(),
            ),
            instant=instant,
            correlation=correlation,
        )

    def properties_with_rent(self, *, page_size: int, after_id: str | None):
        _validate_page_size(page_size)
        rows = self.unit_of_work.read(
            lambda tx: tx.properties_with_rent(after_id=after_id, limit=page_size + 1)
        )
        return {
            "items": [
                {
                    "id": row["id"],
                    "displayName": row["display_name"],
                    "archived": bool(row["archived_at"]),
                }
                for row in rows[:page_size]
            ],
            "nextCursor": rows[page_size - 1]["id"] if len(rows) > page_size else None,
        }

    def list_expectations(self, **options: Unpack[RentFilters]):
        validate_keywords(RentFilters, options)
        lease_id = options.get("lease_id", None)
        property_id = options.get("property_id", None)
        space_id = options.get("space_id", None)
        status = options.get("status", None)
        due_band = options.get("due_band", None)
        due_from = options.get("due_from", None)
        due_to = options.get("due_to", None)
        timeliness = options.get("timeliness", None)
        include_voided = options.get("include_voided", False)
        newest_first = options.get("newest_first", False)
        cursor = options.get("cursor", None)
        page_size = options.get("page_size", 100)
        cursor_key = (
            _cursor_key(cursor, "expectation", newest_first) if cursor is not None else None
        )
        _validate_page_size(page_size)
        voided_only = status == "voided"
        instant = self.now()

        def operation(tx):
            # Settlement, timeliness, and property ownership are derived from
            # related records. Fetch static-filter pages from SQLite and keep
            # scanning until a response page plus a look-ahead match exists.
            scan_cursor = cursor_key
            matched = []
            context_cache = {}
            while len(matched) <= page_size:
                rows = tx.expectation_page(
                    lease_id=lease_id,
                    property_id=property_id,
                    space_id=space_id,
                    due_from=due_from,
                    due_to=due_to,
                    include_voided=include_voided,
                    voided_only=voided_only,
                    open_as_of=instant.isoformat() if status == "open" else None,
                    cursor=scan_cursor,
                    newest_first=newest_first,
                    limit=page_size + 1,
                )
                if not rows:
                    break
                projection = tx.expectation_projection([item.id for item in rows])
                context_cache.update(
                    tx.historical_term_snapshots(
                        [(item.lease_id, item.lease_term_id) for item in rows]
                    )
                )
                for item in rows:
                    context = context_cache.get((item.lease_id, item.lease_term_id))
                    if context is None:
                        raise FinanceConflictError("Expectation lease context is unavailable.")
                    view = self._expectation_view(
                        tx,
                        item,
                        projection[item.id],
                        context_cache,
                        instant=instant,
                    )
                    matches_status = (
                        status is None
                        or voided_only
                        or status == view["settlementStatus"]
                        or (
                            status == "open"
                            and view["outstandingAmountMinor"] > 0
                            and view["timelinessStatus"] != "upcoming"
                        )
                    )
                    matches_band = (
                        due_band is None
                        or (due_band == "today" and view["timelinessStatus"] == "due")
                        or (
                            due_band == "overdue" and view["timelinessStatus"] in {"late", "missed"}
                        )
                    )
                    if (
                        matches_status
                        and matches_band
                        and (timeliness is None or view["timelinessStatus"] == timeliness)
                    ):
                        matched.append(view)
                        if len(matched) > page_size:
                            break
                if len(matched) > page_size or len(rows) <= page_size:
                    break
                tail = rows[-1]
                scan_cursor = (tail.due_on, tail.id)
            page = matched[:page_size]
            return {
                "items": page,
                "asOf": instant.isoformat(),
                "unappliedCreditMinor": tx.lease_unapplied_credit_minor(lease_id)
                if lease_id is not None
                else 0,
                "nextCursor": encode_date_cursor(
                    "expectation", newest_first, page[-1]["dueOn"], page[-1]["id"]
                )
                if len(matched) > len(page)
                else None,
            }

        return self.unit_of_work.read(operation)

    def expectation(self, expectation_id):
        def operation(tx):
            row = tx.expectation(expectation_id)
            if row is None:
                raise FinanceNotFoundError("Rent expectation was not found.")
            return self._expectation_view(tx, row)

        return self.unit_of_work.read(operation)

    def adjustment(self, adjustment_id):
        def operation(tx):
            row = tx.adjustment(adjustment_id)
            if row is None:
                raise FinanceNotFoundError("Rent adjustment was not found.")
            return row.to_dict()

        return self.unit_of_work.read(operation)

    def record_receipt(self, command: RecordReceiptCommand, *, expected_revision):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            old = tx.receipt_by_key(command.idempotency_key)
            if old:
                if _receipt_payload(old, tx.receipt_allocations(old.id)) != _command_payload(
                    command
                ):
                    raise FinanceConflictError(
                        "Idempotency key was already used for a different receipt."
                    )
                raise FinanceConflictError(
                    "This receipt key belongs to another financial workflow; use explicit adoption.",
                    code="finance_idempotency_conflict",
                )
            receipt = record_receipt_in_transaction(
                tx,
                command,
                now=lambda: instant,
                correlation_id=correlation,
                audit_reason="Rent receipt recorded.",
            )
            result = self._receipt_view(receipt, tx.receipt_projection([receipt.id])[receipt.id])
            zone = ZoneInfo(tx.lease_time_zone(receipt.lease_id))
            result["periodOutcomes"] = tx.receipt_period_outcomes(
                receipt.id, through_on=instant.astimezone(zone).date().isoformat()
            )
            return FinanceCommandOutcome(result, True)

        return self._command_write(
            operation,
            FinanceCommandIdentity(
                FinanceScope("rent_ledger", command.lease_id),
                "record_receipt",
                command.lease_id,
                expected_revision,
                command.idempotency_key,
                _receipt_command_request(command),
            ),
            instant=instant,
            correlation=correlation,
        )

    def receipt(self, receipt_id):
        def operation(tx):
            row = tx.receipt(receipt_id)
            if not row:
                raise FinanceNotFoundError("Rent receipt was not found.")
            allocations = tx.receipt_projection([row.id])[row.id]
            removed = defaultdict(int)
            for allocation in allocations:
                removed[allocation["expectationId"]] += allocation["amountMinor"]
            periods = tx.expectations_by_ids(removed)
            projections = tx.expectation_projection(list(periods))
            balances = {}
            if periods and not row.voided_at:
                zone = tx.lease_time_zone(row.lease_id)
                if zone is None:
                    raise FinanceConflictError("Receipt lease property is unavailable.")
                today = self.now().astimezone(ZoneInfo(zone)).date()
                for key, period in periods.items():
                    projection = projections[key]
                    _, _, _, net = _adjusted_rent(period, projection["adjustments"], today)
                    received = sum(entry["amount_minor"] for entry in projection["timeline"])
                    balances[key] = max(0, net - received + removed[key])
            return {
                **self._receipt_view(row, allocations),
                "impactRevision": tx.commands.command_revision(
                    FinanceScope("rent_ledger", row.lease_id)
                ),
                "outstandingAfterReversal": balances,
                **tx.receipt_relationships(row),
            }

        return self.unit_of_work.read(operation)

    def payment_method_suggestion(self, lease_id):
        def operation(tx):
            if tx.lease_time_zone(lease_id) is None:
                raise FinanceNotFoundError("Lease was not found.")
            receipt = tx.latest_non_voided_receipt(lease_id)
            if receipt is None:
                return None
            return {
                "paymentMethodKind": receipt.payment_method_kind,
                "paymentMethodLabel": receipt.payment_method_label,
                "maskedReference": receipt.masked_reference,
                "otherPaymentMethodNote": receipt.other_payment_method_note,
            }

        return self.unit_of_work.read(operation)

    def list_receipts(self, **options: Unpack[ReceiptFilters]):
        validate_keywords(ReceiptFilters, options)
        lease_id = options.get("lease_id", None)
        property_id = options.get("property_id", None)
        amount_minor = options.get("amount_minor", None)
        received_from = options.get("received_from", None)
        received_to = options.get("received_to", None)
        received_by_party_id = options.get("received_by_party_id", None)
        replaces_receipt_id = options.get("replaces_receipt_id", None)
        include_voided = options.get("include_voided", False)
        voided_only = options.get("voided_only", False)
        newest_first = options.get("newest_first", False)
        cursor = options.get("cursor", None)
        page_size = options.get("page_size", 100)
        cursor_key = _cursor_key(cursor, "receipt", newest_first) if cursor is not None else None
        _validate_page_size(page_size)
        voided = True if voided_only else (None if include_voided else False)

        def operation(tx):
            if replaces_receipt_id is not None:
                try:
                    rows = tx.receipt_chain_page(
                        receipt_id=replaces_receipt_id,
                        lease_id=lease_id,
                        property_id=property_id,
                        amount_minor=amount_minor,
                        received_from=received_from,
                        received_to=received_to,
                        received_by_party_id=received_by_party_id,
                        voided=voided,
                        cursor=cursor_key,
                        newest_first=newest_first,
                        limit=page_size + 1,
                    )
                except LookupError:
                    raise FinanceNotFoundError("Rent receipt was not found.") from None
                except ValueError as error:
                    raise FinanceConflictError(str(error)) from error
            else:
                rows = tx.receipt_page(
                    lease_id=lease_id,
                    property_id=property_id,
                    amount_minor=amount_minor,
                    received_from=received_from,
                    received_to=received_to,
                    received_by_party_id=received_by_party_id,
                    voided=voided,
                    cursor=cursor_key,
                    newest_first=newest_first,
                    limit=page_size + 1,
                )
            projection = tx.receipt_projection([item.id for item in rows])
            views = [self._receipt_view(item, projection[item.id]) for item in rows]
            page = views[:page_size]
            return {
                "items": page,
                "nextCursor": encode_date_cursor(
                    "receipt", newest_first, page[-1]["receivedOn"], page[-1]["id"]
                )
                if len(views) > len(page)
                else None,
            }

        return self.unit_of_work.read(operation)

    def void_receipt(self, receipt_id, command: VoidCommand, *, expected_revision, idempotency_key):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            old = tx.receipt(receipt_id)
            if not old:
                raise FinanceNotFoundError("Rent receipt was not found.")
            if old.voided_at:
                raise FinanceConflictError("Rent receipt is already voided.")
            check = tx.prepaid_check_by_receipt(old.id)
            if check is not None and check.status == "deposited":
                raise FinanceConflictError(
                    "Return the deposited check from its prepaid check record."
                )
            new = void_receipt_in_transaction(
                tx, old, now=lambda: instant, reason=command.reason, correlation_id=correlation
            )
            return FinanceCommandOutcome(
                self._receipt_view(new, tx.receipt_projection([new.id])[new.id]), True
            )

        return self._record_command_write(
            operation,
            action="void_receipt",
            kind="receipt",
            record_id=receipt_id,
            command=command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            correlation=correlation,
        )

    def void_expectation(
        self, expectation_id, command: VoidCommand, *, expected_revision, idempotency_key
    ):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            old = tx.expectation(expectation_id)
            if not old:
                raise FinanceNotFoundError("Rent expectation was not found.")
            if old.voided_at:
                raise FinanceConflictError("Rent expectation is already voided.")
            if tx.allocated_amount(old.id):
                raise FinanceConflictError("Allocated expectations cannot be voided.")
            if any(
                check.expectation_id == old.id
                for check in tx.prepaid_checks(lease_id=old.lease_id, status="scheduled")
            ):
                raise FinanceConflictError(
                    "Resolve the scheduled prepaid check before voiding this rent period."
                )
            if tx.expectation_has_active_late_fees(old.id):
                raise FinanceConflictError(
                    "Cannot void a rent expectation while active late-fee assessments exist.",
                    code="expectation_has_active_late_fees",
                )
            if tx.expectation_has_active_adjustments(old.id):
                raise FinanceConflictError(
                    "Cannot void a rent expectation while active credits or adjustments exist.",
                    code="expectation_has_active_adjustments",
                )
            new = replace(old, voided_at=_stamp(instant), void_reason=command.reason)
            tx.replace_expectation(new)
            tx.record_change(
                entity_type="rent_expectation",
                entity_id=new.id,
                action="voided",
                before=old.to_dict(),
                after=new.to_dict(),
                reason=None,
                correlation_id=correlation,
            )
            return FinanceCommandOutcome(self._expectation_view(tx, new, instant=instant), True)

        return self._record_command_write(
            operation,
            action="void_expectation",
            kind="expectation",
            record_id=expectation_id,
            command=command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            correlation=correlation,
        )

    def review_timeliness(
        self,
        expectation_id,
        command: TimelinessReviewCommand,
        *,
        expected_revision,
        idempotency_key,
    ):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            item = tx.expectation(expectation_id)
            if not item:
                raise FinanceNotFoundError("Rent expectation was not found.")
            if item.voided_at:
                raise FinanceConflictError("Voided expectations cannot receive timeliness reviews.")
            received = tx.allocated_amount(item.id)
            now_date = self._local_date(tx, item, instant=instant)
            reviews = tx.reviews(item.id)
            missed = (
                bool(reviews and reviews[-1]["decision"] == "mark_missed")
                and received == 0
                and not tx.receipt_activity_after(item.id, reviews[-1]["created_at"])
            )
            if command.decision == "mark_missed" and (
                now_date <= date.fromisoformat(item.period_ends_on) or received
            ):
                raise FinanceConflictError("Only ended unpaid expectations may be marked missed.")
            if command.decision == "clear_missed" and not missed:
                raise FinanceConflictError("Expectation is not currently marked missed.")
            row = {
                "id": str(uuid4()),
                "expectation_id": item.id,
                "decision": command.decision,
                "reason": command.reason,
                "created_at": _stamp(instant),
            }
            tx.insert_review(row)
            tx.record_change(
                entity_type="rent_expectation_timeliness_review",
                entity_id=row["id"],
                action="recorded",
                before=None,
                after=_camel(row),
                reason=None,
                correlation_id=correlation,
            )
            return FinanceCommandOutcome(self._expectation_view(tx, item, instant=instant), True)

        return self._record_command_write(
            operation,
            action="review_timeliness",
            kind="expectation",
            record_id=expectation_id,
            command=command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            correlation=correlation,
        )

    def create_adjustment(
        self,
        expectation_id,
        command: RentAdjustmentCommand,
        *,
        expected_revision,
        idempotency_key,
    ):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            old = tx.expectation(expectation_id)
            if not old:
                raise FinanceNotFoundError("Rent expectation was not found.")
            if old.voided_at:
                raise FinanceConflictError("Voided expectations cannot receive adjustments.")
            zone = tx.lease_time_zone(old.lease_id)
            if zone is None:
                raise FinanceConflictError("Rent period property is unavailable.")
            today = instant.astimezone(ZoneInfo(zone)).date().isoformat()
            if command.effective_on > today:
                raise FinanceValidationError("The adjustment date cannot be in the future.")
            credits_minor, charges_minor = tx.active_adjustment_totals(old.id, through_on=today)
            allocated = tx.allocated_amount(old.id)
            if command.adjustment_kind == "credit":
                max_credit = old.expected_amount_minor + charges_minor - credits_minor - allocated
                if command.amount_minor > max_credit:
                    raise FinanceConflictError(
                        "Credit cannot exceed the unallocated balance on this rent period.",
                        code="adjustment_exceeds_unallocated_balance",
                    )
            item = RentExpectationAdjustment(
                id=str(uuid4()),
                lease_id=old.lease_id,
                expectation_id=old.id,
                adjustment_kind=command.adjustment_kind,
                category=command.category,
                amount_minor=command.amount_minor,
                effective_on=command.effective_on,
                reason=command.reason,
                notes=command.notes,
                voided_at=None,
                void_reason=None,
                created_at=_stamp(instant),
            )
            tx.insert_adjustment(item)
            tx.record_change(
                entity_type="rent_expectation_adjustment",
                entity_id=item.id,
                action="created",
                before=None,
                after=item.to_dict(),
                reason=command.reason,
                correlation_id=correlation,
            )
            return FinanceCommandOutcome(self._expectation_view(tx, old, instant=instant), True)

        return self._record_command_write(
            operation,
            action="create_adjustment",
            kind="expectation",
            record_id=expectation_id,
            command=command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            correlation=correlation,
        )

    def void_adjustment(
        self, adjustment_id, command: VoidCommand, *, expected_revision, idempotency_key
    ):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            old = tx.adjustment(adjustment_id)
            if not old:
                raise FinanceNotFoundError("Rent adjustment was not found.")
            if old.voided_at:
                raise FinanceConflictError("Rent adjustment is already voided.")
            if tx.settlement_owns_ledger_entry("applied_rent_adjustment_id", old.id):
                raise FinanceConflictError(
                    "Correct the deposit settlement to reverse this rent adjustment."
                )
            expectation = tx.expectation(old.expectation_id)
            if not expectation:
                raise FinanceNotFoundError("Rent expectation was not found.")
            zone = tx.lease_time_zone(expectation.lease_id)
            if zone is None:
                raise FinanceConflictError("Rent period property is unavailable.")
            today = instant.astimezone(ZoneInfo(zone)).date().isoformat()
            if old.adjustment_kind == "charge" and old.effective_on <= today:
                credits_minor, charges_minor = tx.active_adjustment_totals(
                    expectation.id, through_on=today
                )
                allocated = tx.allocated_amount(expectation.id)
                new_net = (
                    expectation.expected_amount_minor
                    + (charges_minor - old.amount_minor)
                    - credits_minor
                )
                if new_net < allocated:
                    raise FinanceConflictError(
                        "Cannot void a charge that is already covered by allocated payments.",
                        code="adjustment_covered_by_payments",
                    )
            new = replace(old, voided_at=_stamp(instant), void_reason=command.reason)
            tx.replace_adjustment(new)
            tx.record_change(
                entity_type="rent_expectation_adjustment",
                entity_id=new.id,
                action="voided",
                before=old.to_dict(),
                after=new.to_dict(),
                reason=command.reason,
                correlation_id=correlation,
            )
            return FinanceCommandOutcome(
                self._expectation_view(tx, expectation, instant=instant), True
            )

        return self._record_command_write(
            operation,
            action="void_adjustment",
            kind="adjustment",
            record_id=adjustment_id,
            command=command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            correlation=correlation,
        )

    def return_receipt_nsf(
        self, receipt_id, command: ReturnNsfCommand, *, expected_revision, idempotency_key
    ):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            old = tx.receipt(receipt_id)
            if not old:
                raise FinanceNotFoundError("Rent receipt was not found.")
            if old.voided_at:
                raise FinanceConflictError("Rent receipt is already voided or returned.")
            check = tx.prepaid_check_by_receipt(old.id)
            if check is not None and check.status == "deposited":
                raise FinanceConflictError(
                    "Return the deposited check from its prepaid check record."
                )
            if old.payment_method_kind not in {"check", "bank_transfer", "automatic_bank_payment"}:
                raise FinanceConflictError(
                    "Only check and bank payments can be marked as returned by the bank."
                )
            if command.returned_on < old.received_on:
                raise FinanceValidationError(
                    "Returned date cannot be earlier than the payment received date."
                )
            zone = tx.lease_time_zone(old.lease_id)
            if zone is None:
                raise FinanceConflictError("Receipt lease property is unavailable.")
            if date.fromisoformat(command.returned_on) > instant.astimezone(ZoneInfo(zone)).date():
                raise FinanceValidationError("Returned date cannot be in the future.")
            new = void_receipt_in_transaction(
                tx,
                old,
                now=lambda: instant,
                reason=command.reason,
                correlation_id=correlation,
                reversal_kind="nsf_returned",
                returned_on=command.returned_on,
            )
            return FinanceCommandOutcome(
                self._receipt_view(new, tx.receipt_projection([new.id])[new.id]), True
            )

        return self._record_command_write(
            operation,
            action="return_nsf",
            kind="receipt",
            record_id=receipt_id,
            command=command,
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            instant=instant,
            correlation=correlation,
        )

    def apply_rent_credit(self, command: ApplyCreditCommand, *, expected_revision):
        instant = self.now()
        correlation = str(uuid4())

        def operation(tx):
            plan, _, total_needed = self._rent_credit_plan(tx, command, instant)
            created_at = _stamp(instant)
            created_allocations = []
            for receipt_id, expectation_id, take in plan:
                row = {
                    "id": str(uuid4()),
                    "receipt_id": receipt_id,
                    "expectation_id": expectation_id,
                    "amount_minor": take,
                    "applied_on": command.applied_on,
                    "created_at": created_at,
                }
                tx.insert_allocation(row)
                tx.record_change(
                    entity_type="rent_receipt_allocation",
                    entity_id=row["id"],
                    action="created",
                    before=None,
                    after={
                        "id": row["id"],
                        "receiptId": receipt_id,
                        "expectationId": expectation_id,
                        "amountMinor": take,
                        "appliedOn": command.applied_on,
                        "createdAt": created_at,
                    },
                    reason="Unapplied tenant credit applied to open rent.",
                    correlation_id=correlation,
                )
                created_allocations.append(
                    {
                        "id": row["id"],
                        "receiptId": receipt_id,
                        "expectationId": expectation_id,
                        "amountMinor": take,
                        "appliedOn": command.applied_on,
                        "createdAt": created_at,
                    }
                )

            remaining_total = sum(
                unapplied for _, unapplied in tx.unapplied_credit_receipts(command.lease_id)
            )
            return FinanceCommandOutcome(
                {
                    "leaseId": command.lease_id,
                    "appliedAmountMinor": total_needed,
                    "appliedOn": command.applied_on,
                    "allocations": created_allocations,
                    "remainingUnappliedCreditMinor": remaining_total,
                },
                True,
            )

        payload = asdict(command)
        payload["allocations"] = sorted(
            payload["allocations"], key=lambda item: (item["expectation_id"], item["amount_minor"])
        )
        return self._command_write(
            operation,
            FinanceCommandIdentity(
                FinanceScope("rent_ledger", command.lease_id),
                "apply_credit",
                command.lease_id,
                expected_revision,
                command.idempotency_key,
                payload,
            ),
            instant=instant,
            correlation=correlation,
        )

    def ensure_rent_schedule(self, lease_id, *, idempotency_key):
        canonical_uuid(idempotency_key)
        instant = self.now()
        correlation = str(uuid4())

        def write(tx):
            identity = _schedule_identity(idempotency_key, lease_id, tx)
            return apply_finance_command(
                tx.commands,
                identity,
                lambda _context: synchronize(tx),
                instant=instant,
                correlation_id=correlation,
            )

        def synchronize(tx):
            terms = tx.lease_schedule_terms(lease_id)
            if not terms or terms[0].lease_status != "executed":
                return _schedule_outcome(lease_id, "not_eligible")
            today, tracking_start, occupancy_start = _tracking_dates(instant, lease_id, terms, tx)
            if tracking_start is None and occupancy_start and occupancy_start < today.isoformat():
                return _schedule_outcome(lease_id, "needs_tracking_start")

            new_rows = []
            new_coverage = []
            try:
                for term in terms:
                    command = _ensure_term_command(tx, term, today, tracking_start)
                    if command is None:
                        continue
                    _, _, rows, _, coverage = _schedule_changes(tx, lease_id, command, instant)
                    new_rows.extend(rows)
                    new_coverage.extend(coverage)
                    if len(new_rows) + len(new_coverage) > 240:
                        return _schedule_outcome(lease_id, "blocked")
            except FinanceConflictError, FinanceError:
                return _schedule_outcome(lease_id, "blocked")
            if not new_rows and not new_coverage:
                return _schedule_outcome(lease_id, "up_to_date")
            created, created_coverage = self._save_schedule(
                correlation,
                instant,
                _ScheduleChanges(new_coverage=new_coverage, new_rows=new_rows),
                tx,
            )
            return _schedule_outcome(lease_id, "synchronized", created, created_coverage)

        return self.unit_of_work.write(write)

    def _save_schedule(self, correlation, instant, schedule_changes: _ScheduleChanges, tx):
        created = []
        for row in schedule_changes.new_rows:
            tx.insert_expectation(row)
            tx.record_change(
                entity_type="rent_expectation",
                entity_id=row.id,
                action="created",
                before=None,
                after=row.to_dict(),
                reason="Rent schedule automatically synchronized.",
                correlation_id=correlation,
            )
            created.append(self._expectation_view(tx, row, instant=instant))
        created_coverage = []
        for item in schedule_changes.new_coverage:
            tx.insert_rent_coverage_extension(item)
            tx.record_change(
                entity_type="rent_coverage_extension",
                entity_id=item["id"],
                action="created",
                before=None,
                after=_coverage_view(item),
                reason="Rent coverage extended.",
                correlation_id=correlation,
            )
            created_coverage.append(_coverage_view(item))
        return created, created_coverage

    def preview_rent_credit(self, command: ApplyCreditCommand):
        instant = self.now()

        def read(tx):
            plan, sources, total = self._rent_credit_plan(tx, command, instant)
            received_dates = {receipt.id: receipt.received_on for receipt, _ in sources}
            return {
                "appliedAmountMinor": total,
                "allocations": [
                    {
                        "receiptId": receipt_id,
                        "expectationId": expectation_id,
                        "amountMinor": amount,
                        "receivedOn": received_dates[receipt_id],
                    }
                    for receipt_id, expectation_id, amount in plan
                ],
            }

        return self.unit_of_work.read(read)

    @staticmethod
    def _rent_credit_plan(tx, command, instant):
        zone = tx.lease_time_zone(command.lease_id)
        if zone is None:
            raise FinanceNotFoundError("Lease was not found.")
        today = instant.astimezone(ZoneInfo(zone)).date().isoformat()
        if command.applied_on > today:
            raise FinanceValidationError("Applied date cannot be in the future.")
        sources = [
            [receipt, unapplied]
            for receipt, unapplied in tx.unapplied_credit_receipts(command.lease_id)
            if receipt.received_on <= command.applied_on
        ]
        total_available = sum(unapplied for _, unapplied in sources)
        total_needed = sum(item.amount_minor for item in command.allocations)
        if total_needed > total_available:
            raise FinanceConflictError(
                "There is not enough unapplied credit received on or before the application date.",
                code="insufficient_unapplied_credit",
            )
        scheduled_expectation_ids = (
            {
                check.expectation_id
                for check in tx.prepaid_checks(lease_id=command.lease_id, status="scheduled")
            }
            if command.allocations
            else set()
        )
        for allocation in command.allocations:
            expectation = tx.expectation(allocation.expectation_id)
            if expectation is None:
                raise FinanceNotFoundError("Allocated expectation was not found.")
            if (
                expectation.lease_id != command.lease_id
                or expectation.currency_code != "USD"
                or expectation.voided_at
            ):
                raise FinanceConflictError("Allocation target is not eligible.")
            if expectation.id in scheduled_expectation_ids:
                raise FinanceConflictError(
                    "This rent period has a scheduled prepaid check. "
                    "Deposit, return, or void the prepaid check before applying credit."
                )
            credits_minor, charges_minor = tx.active_adjustment_totals(
                expectation.id, through_on=today
            )
            net_expected = max(0, expectation.expected_amount_minor + charges_minor - credits_minor)
            if tx.allocated_amount(expectation.id) + allocation.amount_minor > net_expected:
                raise FinanceConflictError("Allocation exceeds expected rent.")

        allocations_by_receipt = tx.receipt_projection([receipt.id for receipt, _ in sources])
        existing_pairs = {
            (receipt_id, allocation["expectationId"])
            for receipt_id, allocations in allocations_by_receipt.items()
            for allocation in allocations
        }

        plan = _plan_credit_allocations(sources, command.allocations, existing_pairs)
        return plan, sources, total_needed

    def rent_credit_summary(self, lease_id, *, source_offset=0):
        def read(tx):
            if tx.lease_time_zone(lease_id) is None:
                raise FinanceNotFoundError("Lease was not found.")
            sources = tx.unapplied_credit_receipts(lease_id)
            preview = sources[source_offset : source_offset + 100]
            next_offset = source_offset + len(preview)
            allocations = tx.receipt_projection([receipt.id for receipt, _ in preview])
            return {
                "availableMinor": sum(amount for _, amount in sources),
                "nextSourceOffset": next_offset if next_offset < len(sources) else None,
                "sources": [
                    {
                        "receiptId": receipt.id,
                        "receivedOn": receipt.received_on,
                        "availableMinor": amount,
                        "expectationIds": [row["expectationId"] for row in allocations[receipt.id]],
                    }
                    for receipt, amount in preview
                ],
            }

        return self.unit_of_work.read(read)

    def rent_ledger_revision(self, lease_id):
        scope = FinanceScope("rent_ledger", lease_id)

        def read(tx):
            if tx.lease_time_zone(lease_id) is None:
                raise FinanceNotFoundError("Lease was not found.")
            return {"leaseId": lease_id, "rentLedgerRevision": tx.commands.command_revision(scope)}

        return self.unit_of_work.read(read)

    def command_operation(self, idempotency_key):
        canonical_uuid(idempotency_key)

        def read(tx):
            receipt = tx.commands.command_operation(idempotency_key)
            if receipt is None:
                raise FinanceNotFoundError("Financial operation was not found.")
            return {
                "operationId": receipt["id"],
                "scopeKind": receipt["scope_kind"],
                "scopeId": receipt["scope_id"],
                "action": receipt["action"],
                "expectedRevision": receipt["expected_revision"],
                "resultRevision": receipt["result_revision"],
                "result": loads(receipt["response_json"]),
            }

        return self.unit_of_work.read(read)

    def _command_write(self, mutation, identity, *, instant, correlation):
        return self.unit_of_work.write(
            lambda tx: apply_finance_command(
                tx.commands,
                identity,
                lambda context: mutation(tx),
                instant=instant,
                correlation_id=correlation,
            )
        )

    def _record_command_write(self, mutation, **options: Unpack[LedgerWrite]):
        validate_keywords(LedgerWrite, options)
        action = options["action"]
        kind = options["kind"]
        record_id = options["record_id"]
        command = options["command"]
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        instant = options["instant"]
        correlation = options["correlation"]
        validate_command_concurrency(expected_revision, idempotency_key)

        def write(tx):
            prior = tx.commands.command_operation(idempotency_key)
            item = getattr(tx, kind)(record_id) if prior is None else None
            if item is None and prior is None:
                raise FinanceNotFoundError("Financial record was not found.")
            lease_id = item.lease_id if prior is None else prior["scope_id"]
            identity = FinanceCommandIdentity(
                FinanceScope("rent_ledger", lease_id),
                action,
                record_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            )
            return apply_finance_command(
                tx.commands,
                identity,
                lambda context: mutation(tx),
                instant=instant,
                correlation_id=correlation,
            )

        return self.unit_of_work.write(write)

    def _expectation_view(self, tx, item, projection=None, context_cache=None, *, instant=None):
        projection = projection or tx.expectation_projection([item.id])[item.id]
        summaries = projection["summaries"]
        context, identity = _expectation_identity(item, tx, context_cache)
        adjustments = projection.get("adjustments", [])
        today = (instant or self.now()).astimezone(ZoneInfo(context.time_zone)).date()
        active_adjustments, credits_minor, charges_minor, net_expected = _adjusted_rent(
            item, adjustments, today
        )
        charge_breakdown = loads(item.charge_breakdown_json) if item.charge_breakdown_json else []
        if item.voided_at:
            return {
                **item.to_dict(),
                **identity,
                "lifecycleStatus": "voided",
                "settlementStatus": None,
                "timelinessStatus": None,
                "effectiveMissedReview": False,
                "timelinessReviews": [_camel(row) for row in projection["reviews"]],
                "allocationCount": len(summaries),
                "allocationSummaries": summaries,
                "creditsMinor": credits_minor,
                "chargesMinor": charges_minor,
                "netExpectedAmountMinor": net_expected,
                "adjustments": [adj.to_dict() for adj in adjustments],
                "chargeBreakdown": charge_breakdown,
                "receivedAmountMinor": 0,
                "outstandingAmountMinor": 0,
            }
        timeline = projection["timeline"]
        received = sum(row["amount_minor"] for row in timeline)
        outstanding = max(0, net_expected - received)
        settlement = "paid" if not outstanding else "partial" if received else "unpaid"
        due = date.fromisoformat(item.due_on)
        if settlement == "paid":
            changes = defaultdict(int)
            for adjustment in active_adjustments:
                sign = 1 if adjustment.adjustment_kind == "charge" else -1
                changes[adjustment.effective_on] += sign * adjustment.amount_minor
            for allocation in timeline:
                changes[allocation["effective_on"]] -= allocation["amount_minor"]
            balance = item.expected_amount_minor
            settled_on = due
            for effective_on, change in sorted(changes.items()):
                if balance > 0 >= balance + change:
                    settled_on = date.fromisoformat(effective_on)
                balance += change
            timeliness = "paid_on_time" if settled_on <= due else "paid_late"
        elif today < due:
            timeliness = "upcoming"
        elif today == due:
            timeliness = "due"
        else:
            reviews = projection["reviews"]
            missed = (
                bool(reviews and reviews[-1]["decision"] == "mark_missed")
                and received == 0
                and today > date.fromisoformat(item.period_ends_on)
                and not any(value > reviews[-1]["created_at"] for value in projection["activity"])
            )
            timeliness = "missed" if missed else "late"
        return {
            **item.to_dict(),
            **identity,
            "lifecycleStatus": "active",
            "settlementStatus": settlement,
            "settledByCredit": settlement == "paid" and net_expected == 0 and credits_minor > 0,
            "timelinessStatus": timeliness,
            "creditsMinor": credits_minor,
            "chargesMinor": charges_minor,
            "netExpectedAmountMinor": net_expected,
            "adjustments": [adj.to_dict() for adj in adjustments],
            "chargeBreakdown": charge_breakdown,
            "receivedAmountMinor": received,
            "outstandingAmountMinor": outstanding,
            "daysOverdue": max(0, (today - due).days) if outstanding > 0 else 0,
            "effectiveMissedReview": timeliness == "missed",
            "timelinessReviews": [_camel(row) for row in projection["reviews"]],
            "allocationCount": len(summaries),
            "allocationSummaries": summaries,
            "prepaidCheck": _camel(projection["prepaid_check"])
            if "prepaid_check" in projection
            else None,
        }

    def _receipt_view(self, item, allocations):
        allocated_total = sum(row["amountMinor"] for row in allocations)
        unapplied_minor = 0 if item.voided_at else max(0, item.amount_minor - allocated_total)
        return {
            **item.to_dict(),
            "allocations": allocations,
            "unappliedAmountMinor": unapplied_minor,
        }

    def _local_date(self, tx, item, *, instant=None):
        zone = tx.lease_time_zone(item.lease_id)
        if zone is None:
            raise FinanceConflictError("Expectation property is unavailable.")
        return (instant or self.now()).astimezone(ZoneInfo(zone)).date()


def _adjusted_rent(item, adjustments, today):
    active_adjustments = [
        adj
        for adj in adjustments
        if adj.voided_at is None and adj.effective_on <= today.isoformat()
    ]
    credits_minor = sum(
        adj.amount_minor for adj in active_adjustments if adj.adjustment_kind == "credit"
    )
    charges_minor = sum(
        adj.amount_minor for adj in active_adjustments if adj.adjustment_kind == "charge"
    )
    net_expected = max(0, item.expected_amount_minor + charges_minor - credits_minor)
    return active_adjustments, credits_minor, charges_minor, net_expected


def _ensure_term_command(tx, snapshot, today, tracking_start):
    start = date.fromisoformat(snapshot.effective_on)
    base = max(today, start)
    month = date(base.year, base.month, 1)
    for _ in range(24 if snapshot.ends_on else 3):
        month = _add_month(month)
    through = month - timedelta(days=1)
    stop, reason = tx.retained_rent_stop(snapshot.lease_id, snapshot.id)
    authoritative = _rent_boundary(snapshot)
    override = (
        stop
        if stop is not None and (authoritative is None or stop < authoritative.isoformat())
        else None
    )
    boundary = _rent_boundary(snapshot, override)
    if boundary is not None:
        through = min(through, boundary)
    if through < start:
        return None
    anchor = None
    if not tx.expectations_for_term(snapshot.id):
        if tracking_start and snapshot.effective_on < tracking_start:
            return None
        anchor = start
        if snapshot.payment_frequency == "monthly" and snapshot.payment_due_day:
            due_day = snapshot.payment_due_day
            anchor = date(
                start.year, start.month, min(due_day, _month_days(start.year, start.month))
            )
            if anchor < start:
                anchor = _next(anchor, "monthly", due_day)
    return SynchronizeExpectationsCommand(
        lease_term_id=snapshot.id,
        through_on=through.isoformat(),
        schedule_anchor_on=anchor.isoformat() if anchor else None,
        responsibility_ends_on_override=override,
        override_confirmed=override is not None,
        override_reason=reason if override is not None else None,
    )


def _schedule_changes(tx, lease_id, command, instant):
    """Shared read-only planning for preview and the atomic synchronization command."""
    snapshot = tx.lease_term_snapshot(lease_id, command.lease_term_id)
    if snapshot is None:
        raise FinanceNotFoundError("Eligible lease term was not found.")
    if snapshot.currency_code != "USD":
        raise FinanceError("FIN-001 supports USD terms only.")
    existing = tx.expectations_for_term(snapshot.id)

    def blocker(code, message, *, affected=(), proposed=None, stored_anchor=None):
        return _ScheduleBlocker(
            code,
            message,
            snapshot=snapshot,
            command=command,
            affected=affected,
            proposed=proposed,
            stored_anchor=stored_anchor,
        )

    effective = _effective_schedule_command(existing, command, blocker)
    extensions = tx.rent_coverage_extensions(snapshot.id)

    def overlapping(start, end):
        return [
            row
            for row in (
                [_affected_charge(item) for item in existing]
                + [_affected_coverage(item) for item in extensions]
            )
            if row["periodStartsOn"] <= end and row["periodEndsOn"] >= start
        ]

    _check_schedule_boundary(snapshot, effective, overlapping, blocker)
    try:
        rows = _schedule(snapshot, effective, instant)
    except _ScheduleBlocker as error:
        start, end = error.proposed["periodStartsOn"], error.proposed["periodEndsOn"]
        error.affected = overlapping(start, end)
        raise
    rows = _tracked_periods(rows, effective, existing)
    new = []
    coverage = []
    plan = _SchedulePlan(existing, extensions, new, coverage)
    for row in rows:
        _append_scheduled_period(plan, row, overlapping, blocker, instant)
    if len(new) + len(coverage) > 240:
        raise FinanceError(
            "Synchronization may create at most 240 rent periods and coverage extensions."
        )
    return snapshot, effective, new, existing, coverage


def _coverage_view(item):
    return {
        key: item[field]
        for key, field in (
            ("id", "id"),
            ("expectationId", "expectation_id"),
            ("periodStartsOn", "period_starts_on"),
            ("periodEndsOn", "period_ends_on"),
            ("createdAt", "created_at"),
        )
    }


def _schedule_review(snapshot, command, rows, existing, coverage):
    return fingerprint(
        canonical_json(
            {
                "term": asdict(snapshot),
                "throughOn": command.through_on,
                "items": [_preview_period(row) for row in rows],
                "retained": [_preview_period(row) for row in existing],
                "coverage": [
                    (row["expectation_id"], row["period_starts_on"], row["period_ends_on"])
                    for row in coverage
                ],
            }
        )
    )


def _preview_period(row):
    result = {
        key: value
        for key, value in row.to_dict().items()
        if key
        in {
            "periodStartsOn",
            "periodEndsOn",
            "dueOn",
            "expectedAmountMinor",
            "isProrated",
            "isPartialPeriod",
            "prorationMethod",
            "occurrenceStartsOn",
            "occurrenceEndsOn",
            "prorationNumeratorDays",
            "prorationDenominatorDays",
            "responsibilityBoundaryOn",
        }
    }
    result["isProrated"] = bool(row.is_prorated)
    result["lifecycleStatus"] = "voided" if row.voided_at else "active"
    return result


def _rent_boundary(s, override=None):
    # An agreement takes precedence. A normally ended fixed term retains its
    # contractual boundary even if the rental was vacated earlier.
    responsibility = override or s.responsibility_ends_on
    boundary = (
        date.fromisoformat(responsibility)
        if responsibility
        else (
            date.fromisoformat(s.actual_move_out_on) - timedelta(days=1)
            if s.actual_move_out_on and (s.lease_status != "ended" or not s.ends_on)
            else None
        )
    )
    if s.ends_on:
        term_boundary = date.fromisoformat(s.ends_on) - timedelta(days=1)
        boundary = min(boundary, term_boundary) if boundary else term_boundary
    return boundary


def _schedule(s, c, now):
    start = date.fromisoformat(s.effective_on)
    horizon = date.fromisoformat(c.through_on)
    if horizon > start + timedelta(days=366 * 25):
        raise FinanceError("Synchronization horizon is too far in the future.")
    boundary = _rent_boundary(s, c.responsibility_ends_on_override)
    generation_end = boundary or horizon
    if generation_end < start:
        return []
    regular = _regular_due_dates(c, generation_end, horizon, s, start)
    rows = []
    now = _stamp(now)
    boundary_text = boundary.isoformat() if boundary else None
    first = regular[0]
    if start < first:
        stub_end = first - timedelta(days=1)
        # A responsibility boundary can shorten the first notional period.  The
        # synchronization horizon cannot: it only decides whether a complete
        # period is eligible for creation.
        if boundary is not None:
            stub_end = min(stub_end, boundary)
        if stub_end <= horizon:
            rows.append(
                _expectation(
                    s,
                    _BillingPeriod(
                        start=start,
                        end=stub_end,
                        due=start,
                        prorated=True,
                        boundary=boundary_text,
                        occurrence_start=_previous(first, s.payment_frequency, s.payment_due_day),
                        occurrence_end=first - timedelta(days=1),
                    ),
                    c,
                    now,
                )
            )
    for index, due in enumerate(regular):
        next_due = (
            regular[index + 1]
            if index + 1 < len(regular)
            else _next(due, s.payment_frequency, s.payment_due_day)
        )
        full_end = next_due - timedelta(days=1)
        if boundary is not None and due > boundary:
            continue
        actual_end = min(full_end, boundary) if boundary else full_end
        # throughOn selects only complete periods; it must never shorten one.
        if actual_end > horizon or due > horizon:
            continue
        prorated = actual_end < full_end
        rows.append(
            _expectation(
                s,
                _BillingPeriod(
                    start=due,
                    end=actual_end,
                    due=due,
                    prorated=prorated,
                    boundary=boundary_text,
                    occurrence_start=due,
                    occurrence_end=full_end,
                ),
                c,
                now,
            )
        )
    _validate_scheduled_amounts(c, rows, s)
    return rows


def _expectation(s, billing_period: _BillingPeriod, c, now):
    days = (billing_period.end - billing_period.start).days + 1
    denom = (billing_period.occurrence_end - billing_period.occurrence_start).days + 1
    if s.proration_method == "thirty_day_month":
        denom = 30
        days = min(days, 30)
    prorated = billing_period.prorated and s.proration_method != "none"
    base_billed = (
        s.base_rent_minor
        if not prorated
        else int(
            (Decimal(s.base_rent_minor) * Decimal(days) / Decimal(denom)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
    )
    recurring_total = 0
    charge_breakdown_json = None
    if getattr(s, "recurring_charges", ()):
        breakdown = [
            {
                "chargeKind": "base_rent",
                "label": "Base rent",
                "fullAmountMinor": s.base_rent_minor,
                "billedAmountMinor": base_billed,
                "prorated": prorated,
            }
        ]
        for rc in s.recurring_charges:
            rc_prorated = prorated and rc.prorate
            rc_billed = (
                rc.amount_minor
                if not rc_prorated
                else int(
                    (Decimal(rc.amount_minor) * Decimal(days) / Decimal(denom)).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    )
                )
            )
            recurring_total += rc_billed
            breakdown.append(
                {
                    "chargeKind": rc.charge_kind,
                    "label": rc.label,
                    "fullAmountMinor": rc.amount_minor,
                    "billedAmountMinor": rc_billed,
                    "prorated": rc_prorated,
                }
            )
        charge_breakdown_json = canonical_json(breakdown)
    amount = base_billed + recurring_total
    return RentExpectation(
        str(uuid4()),
        s.lease_id,
        s.id,
        billing_period.start.isoformat(),
        billing_period.end.isoformat(),
        billing_period.due.isoformat(),
        amount,
        "USD",
        s.payment_frequency,
        c.schedule_anchor_on,
        prorated,
        days if prorated else None,
        denom if prorated else None,
        billing_period.boundary,
        c.override_reason,
        None,
        None,
        now,
        s.proration_method,
        billing_period.occurrence_start.isoformat(),
        billing_period.occurrence_end.isoformat(),
        recurring_total,
        charge_breakdown_json,
    )


def _boundary_extension_piece(
    prior, scheduled, *, starts_on=None, already_posted=None, posted_pieces=None
):
    start = starts_on or date.fromisoformat(prior.period_ends_on) + timedelta(days=1)
    end = date.fromisoformat(scheduled.period_ends_on)
    denominator = (
        date.fromisoformat(scheduled.occurrence_ends_on)
        - date.fromisoformat(scheduled.occurrence_starts_on)
    ).days + 1
    if scheduled.proration_method == "thirty_day_month":
        denominator = 30
    days = (end - start).days + 1
    amount = scheduled.expected_amount_minor - (
        prior.expected_amount_minor if already_posted is None else already_posted
    )
    breakdown = None
    recurring = 0
    if scheduled.charge_breakdown_json:
        lines = loads(scheduled.charge_breakdown_json)
        all_posted = [
            loads(row.charge_breakdown_json)
            if row.charge_breakdown_json
            else [{"billedAmountMinor": row.expected_amount_minor}]
            for row in (posted_pieces or [prior])
        ]
        for index, line in enumerate(lines):
            line["billedAmountMinor"] -= sum(
                piece[index]["billedAmountMinor"] for piece in all_posted if index < len(piece)
            )
        if (
            any(line["billedAmountMinor"] < 0 for line in lines)
            or sum(line["billedAmountMinor"] for line in lines) != amount
        ):
            raise FinanceConflictError(
                "Recorded rent components differ from the proposed extension."
            )
        recurring = sum(line["billedAmountMinor"] for line in lines[1:])
        breakdown = canonical_json(lines)
    return replace(
        scheduled,
        charge_breakdown_json=breakdown,
        recurring_charges_minor=recurring,
        id=str(uuid4()),
        period_starts_on=start.isoformat(),
        due_on=start.isoformat(),
        expected_amount_minor=amount,
        is_prorated=True,
        proration_numerator_days=min(days, denominator),
        proration_denominator_days=denominator,
    )


def _month_days(y, m):
    return (_add_month(date(y, m, 1)) - timedelta(days=1)).day


def _add_month(d):
    return date(d.year + (d.month == 12), 1 if d.month == 12 else d.month + 1, 1)


def _next(d, freq, due_day=None):
    return (
        _add_month(date(d.year, d.month, 1)).replace(
            day=min(
                due_day,
                _month_days(
                    _add_month(date(d.year, d.month, 1)).year,
                    _add_month(date(d.year, d.month, 1)).month,
                ),
            )
        )
        if freq == "monthly"
        else d + timedelta(days=7)
    )


def _previous(d, freq, due_day=None):
    if freq != "monthly":
        return d - timedelta(days=7)
    year, month = (d.year - 1, 12) if d.month == 1 else (d.year, d.month - 1)
    return date(year, month, min(due_day or d.day, _month_days(year, month)))


def _stamp(value):
    return value.astimezone(UTC).isoformat()


def _camel(row):
    return {
        key.split("_")[0] + "".join(x.title() for x in key.split("_")[1:]): value
        for key, value in row.items()
    }


def _command_payload(c):
    return (
        c.lease_id,
        c.received_on,
        c.amount_minor,
        c.currency_code,
        c.payment_method_kind,
        c.payment_method_label,
        c.masked_reference,
        c.other_payment_method_note,
        c.received_by_party_id,
        c.replaces_receipt_id,
        c.notes,
        tuple(sorted((a.expectation_id, a.amount_minor) for a in c.allocations)),
    )


def _receipt_command_request(command):
    """Allocation ordering is not part of a receipt's semantic identity."""
    payload = asdict(command)
    payload["allocations"] = sorted(
        payload["allocations"], key=lambda item: (item["expectation_id"], item["amount_minor"])
    )
    return payload


def _receipt_payload(r, allocations):
    return (
        r.lease_id,
        r.received_on,
        r.amount_minor,
        r.currency_code,
        r.payment_method_kind,
        r.payment_method_label,
        r.masked_reference,
        r.other_payment_method_note,
        r.received_by_party_id,
        r.replaces_receipt_id,
        r.notes,
        tuple(sorted((x["expectation_id"], x["amount_minor"]) for x in allocations)),
    )


def _immutable_expectation(item):
    # Boundary evidence is historical context, not schedule identity. Later
    # responsibility amendments may generate new occurrences without rewriting it.
    return (
        item.lease_id,
        item.lease_term_id,
        item.period_starts_on,
        item.period_ends_on,
        item.due_on,
        item.expected_amount_minor,
        item.currency_code,
        item.payment_frequency,
        item.schedule_anchor_on,
        item.is_prorated,
        item.proration_numerator_days,
        item.proration_denominator_days,
    )


def _cursor_key(cursor, kind, newest_first):
    try:
        return decode_date_cursor(cursor, kind, newest_first)
    except ValueError as error:
        raise FinanceError(str(error)) from error


def _validate_page_size(page_size):
    if type(page_size) is not int or not 1 <= page_size <= 500:
        raise FinanceError("Page size must be between 1 and 500.")


def _plan_credit_allocations(sources, targets, existing_pairs):
    """Find a complete flow before writing, including reassignment of earlier choices."""
    source_node, sink_node = object(), object()
    residual = defaultdict(dict)
    pairs = []

    def connect(start, end, capacity):
        residual[start][end] = capacity
        residual[end][start] = 0

    for receipt, available in sources:
        connect(source_node, ("receipt", receipt.id), available)
    for target in sorted(targets, key=lambda item: item.expectation_id):
        target_node = ("expectation", target.expectation_id)
        connect(target_node, sink_node, target.amount_minor)
        for receipt, available in sources:
            if (receipt.id, target.expectation_id) not in existing_pairs:
                receipt_node = ("receipt", receipt.id)
                connect(receipt_node, target_node, min(available, target.amount_minor))
                pairs.append((receipt_node, target_node))

    _route_credit(residual, sink_node, source_node, targets)
    return [
        (receipt[1], target[1], residual[target][receipt])
        for receipt, target in pairs
        if residual[target][receipt]
    ]


@dataclass
class _SchedulePlan:
    existing: list
    extensions: list
    new: list
    coverage: list


def _append_scheduled_period(plan, row, overlapping, blocker, instant):
    existing, extensions = plan.existing, plan.extensions
    new, coverage = plan.new, plan.coverage
    same = [
        item
        for item in existing
        if (item.occurrence_starts_on, item.occurrence_ends_on)
        == (row.occurrence_starts_on, row.occurrence_ends_on)
        or item.occurrence_starts_on is None
        and item.period_starts_on == row.period_starts_on
    ]
    if not same:
        affected = overlapping(row.period_starts_on, row.period_ends_on)
        if any(item["kind"] == "charge" for item in affected):
            raise blocker(
                "rent_schedule_overlap",
                "Review the recorded rent that overlaps the proposed billing period.",
                affected=affected,
                proposed=_proposed_period(row),
            )
        new.append(row)
        return
    retained = [
        item
        for item in extensions
        if (item["occurrence_starts_on"], item["occurrence_ends_on"])
        == (row.occurrence_starts_on, row.occurrence_ends_on)
    ]
    prior = min(same, key=lambda item: item.period_starts_on)
    if (
        _immutable_expectation(prior) == _immutable_expectation(row)
        and len(same) == 1
        and not retained
    ):
        return
    next_day, period_blocker = _next_uncovered_day(blocker, retained, row, same)
    amount = row.expected_amount_minor - sum(item.expected_amount_minor for item in same)
    if next_day.isoformat() > row.period_ends_on:
        if amount:
            raise period_blocker(
                "rent_schedule_amount_conflict",
                "Recorded charges differ from the proposed billing period. Review the affected rent before synchronizing.",
            )
        return
    if amount < 0:
        raise period_blocker(
            "rent_schedule_amount_conflict",
            "Recorded charges exceed the proposed rent. Review the affected rent before synchronizing.",
        )
    if amount == 0:
        coverage.append(
            {
                "id": str(uuid4()),
                "expectation_id": max(same, key=lambda item: item.period_ends_on).id,
                "period_starts_on": next_day.isoformat(),
                "period_ends_on": row.period_ends_on,
                "created_at": _stamp(instant),
            }
        )
        return
    if next_day.isoformat() == row.period_ends_on:
        raise period_blocker(
            "rent_schedule_single_day",
            "This extension would create a one-day charge. Review the recorded rent and the end date before synchronizing.",
            starts_on=next_day.isoformat(),
        )
    new.append(
        _boundary_extension_piece(
            prior,
            row,
            starts_on=next_day,
            already_posted=row.expected_amount_minor - amount,
            posted_pieces=same,
        )
    )


def _effective_schedule_command(existing, command, blocker):
    if existing:
        stored_anchor = existing[0].schedule_anchor_on
        if command.schedule_anchor_on is not None and command.schedule_anchor_on != stored_anchor:
            raise blocker(
                "rent_schedule_anchor_changed",
                "Use the confirmed billing cycle start or clear the new date to use the existing one.",
                affected=[_affected_charge(item) for item in existing],
                stored_anchor=stored_anchor,
            )
        effective = replace(command, schedule_anchor_on=stored_anchor)
    elif command.schedule_anchor_on is None:
        raise FinanceError("A schedule anchor is required for the first synchronization.")
    else:
        effective = command
    return effective


def _check_schedule_boundary(snapshot, effective, overlapping, blocker):
    boundary = _rent_boundary(snapshot, effective.responsibility_ends_on_override)
    if boundary is not None:
        affected = [
            row
            for row in overlapping(boundary.isoformat(), effective.through_on)
            if row["lifecycleStatus"] == "active" and row["periodEndsOn"] > boundary.isoformat()
        ]
        if affected:
            raise blocker(
                "rent_schedule_boundary_conflict",
                "Recorded rent extends beyond the proposed rent end date. Review the affected charges, payments and checks before synchronizing.",
                affected=affected,
            )


def _tracked_periods(rows, effective, existing):
    if effective.tracking_starts_on is not None:
        if not any(row.period_starts_on == effective.tracking_starts_on for row in rows):
            raise FinanceError(
                "Choose the first day of a complete period in the preview range to start tracking rent."
            )
        rows = [row for row in rows if row.period_starts_on >= effective.tracking_starts_on]
    elif existing:
        first_tracked_on = min(row.period_starts_on for row in existing)
        rows = [row for row in rows if row.period_starts_on >= first_tracked_on]
    return rows


def _schedule_identity(idempotency_key, lease_id, tx):
    scope = FinanceScope("rent_ledger", lease_id)
    prior = tx.commands.command_operation(idempotency_key)
    if prior is None and tx.lease_status(lease_id) is None:
        raise FinanceNotFoundError("Lease was not found.")
    expected_revision = prior["expected_revision"] if prior else tx.commands.command_revision(scope)
    identity = FinanceCommandIdentity(
        scope, "ensure_rent_schedule", lease_id, expected_revision, idempotency_key, {}
    )
    return identity


def _tracking_dates(instant, lease_id, terms, tx):
    today = instant.astimezone(ZoneInfo(terms[0].time_zone)).date()
    tracking_start = tx.rent_tracking_start(lease_id)
    occupancy_start = terms[0].occupancy_starts_on
    return today, tracking_start, occupancy_start


def _expectation_identity(item, tx, context_cache):
    context_cache = context_cache if context_cache is not None else {}
    context_key = (item.lease_id, item.lease_term_id)
    if context_key not in context_cache:
        context_cache[context_key] = tx.historical_term_snapshot(*context_key)
    context = context_cache[context_key]
    if context is None:
        raise FinanceConflictError("Expectation lease context is unavailable.")
    identity = {
        "propertyId": context.property_id,
        "spaceId": context.space_id,
        "propertyName": context.property_name,
        "rentalName": context.rental_name,
        "rentalKind": context.rental_kind,
    }
    return context, identity


def _regular_due_dates(c, generation_end, horizon, s, start):
    anchor = date.fromisoformat(c.schedule_anchor_on)
    if s.payment_frequency == "monthly":
        if s.payment_due_day is None or anchor.day != min(
            s.payment_due_day, _month_days(anchor.year, anchor.month)
        ):
            raise FinanceError("Monthly anchor must match the configured due day.")
        cursor = date(
            start.year, start.month, min(s.payment_due_day, _month_days(start.year, start.month))
        )
        if cursor < start:
            cursor = _next(cursor, "monthly", s.payment_due_day)
        regular = []
        while cursor <= max(generation_end, horizon) or not regular:
            regular.append(cursor)
            cursor = _next(cursor, "monthly", s.payment_due_day)
    else:
        if anchor < start:
            raise FinanceError("Weekly anchor must be on or after the term start.")
        cursor = anchor
        while cursor - timedelta(days=7) >= start:
            cursor -= timedelta(days=7)
        regular = []
        while cursor <= max(generation_end, horizon) or not regular:
            regular.append(cursor)
            cursor += timedelta(days=7)
    return regular


def _validate_scheduled_amounts(c, rows, s):
    for row in rows:
        if (
            date.fromisoformat(row.period_ends_on) - date.fromisoformat(row.period_starts_on)
        ).days < 1:
            raise _ScheduleBlocker(
                "rent_schedule_single_day",
                "Rent charges must cover at least two calendar dates. Check the billing cycle start and the rent end date.",
                snapshot=s,
                command=c,
                proposed=_proposed_period(row),
            )
        if row.expected_amount_minor <= 0:
            raise FinanceError(
                "This partial rent amount rounds to zero. Review the rent before synchronizing."
            )


def _route_credit(residual, sink_node, source_node, targets):
    remaining = sum(target.amount_minor for target in targets)
    while remaining:
        parents = {source_node: None}
        pending = deque([source_node])
        while pending and sink_node not in parents:
            node = pending.popleft()
            for neighbor, capacity in residual[node].items():
                if capacity and neighbor not in parents:
                    parents[neighbor] = node
                    pending.append(neighbor)
        if sink_node not in parents:
            raise FinanceConflictError(
                "Available unapplied credit belongs to a receipt already allocated to this rent period.",
                code="credit_receipt_already_allocated",
            )
        path = []
        node = sink_node
        while node is not source_node:
            parent = parents[node]
            path.append((parent, node))
            node = parent
        amount = min(residual[parent][node] for parent, node in path)
        for parent, node in path:
            residual[parent][node] -= amount
            residual[node][parent] += amount
        remaining -= amount


def _next_uncovered_day(blocker, retained, row, same):
    pieces = sorted(
        [(item.period_starts_on, item.period_ends_on) for item in same]
        + [(item["period_starts_on"], item["period_ends_on"]) for item in retained]
    )
    next_day = date.fromisoformat(row.period_starts_on)

    def period_blocker(code, message, *, starts_on=None):
        return blocker(
            code,
            message,
            affected=[_affected_charge(item) for item in same]
            + [_affected_coverage(item) for item in retained],
            proposed=_proposed_period(row, starts_on=starts_on),
        )

    if any(item.voided_at for item in same) or any(item["voided_at"] for item in retained):
        raise period_blocker(
            "rent_schedule_voided_charge",
            "Review voided charges before extending this billing period.",
        )
    for start, end in pieces:
        if date.fromisoformat(start) != next_day or end > row.period_ends_on:
            raise period_blocker(
                "rent_schedule_coverage_conflict",
                "Review the recorded charges and coverage before changing this billing period.",
            )
        next_day = date.fromisoformat(end) + timedelta(days=1)
    return next_day, period_blocker


def _schedule_outcome(lease_id, status, items=(), coverage=()):
    return FinanceCommandOutcome(
        {
            "leaseId": lease_id,
            "status": status,
            "needsTrackingStart": status == "needs_tracking_start",
            "createdCount": len(items),
            "items": list(items),
            "coverageExtensions": list(coverage),
        },
        bool(items or coverage),
    )
