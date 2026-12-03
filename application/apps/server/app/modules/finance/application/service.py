"""FIN-001 schedule, receipt, allocation, and review workflows."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from dataclasses import asdict
from json import loads

from app.platform.date_page_cursor import decode_date_cursor, encode_date_cursor
from app.modules.finance.application.commands import (
    FinanceCommandIdentity,
    FinanceCommandOutcome,
    FinanceScope,
    apply_finance_command,
    canonical_uuid,
    validate_command_concurrency,
)

from app.modules.finance.application.ports import FinanceUnitOfWork
from app.modules.finance.application.receipt_handoff import (
    record_receipt_in_transaction,
    void_receipt_in_transaction,
)
from app.modules.finance.domain.models import (
    FinanceConflictError,
    FinanceError,
    FinanceNotFoundError,
    RecordReceiptCommand,
    RentExpectation,
    SynchronizeExpectationsCommand,
    TimelinessReviewCommand,
    VoidCommand,
)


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
            boundary = _rent_boundary(term)
            first = date.fromisoformat(
                periods[0].period_starts_on if periods else term.effective_on
            )
            through = None
            next_day = first
            for item in active:
                start = date.fromisoformat(item.period_starts_on)
                if start > next_day:
                    break
                through = max(through or first, date.fromisoformat(item.period_ends_on))
                next_day = through + timedelta(days=1)
            if term.actual_move_out_on and through is not None and boundary is not None:
                through = min(through, boundary)
            voided = any(item.voided_at for item in periods)
            affected = [
                item.id
                for item in active
                if boundary is not None and date.fromisoformat(item.period_ends_on) > boundary
            ]
            checks = (
                tx.prepaid_checks(lease_id=lease_id, status="scheduled")
                if term.actual_move_out_on
                else []
            )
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
            snapshot, effective, rows, existing = _schedule_changes(tx, lease_id, command, instant)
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
            _, _, new, _ = _schedule_changes(tx, lease_id, command, instant)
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
            return FinanceCommandOutcome(
                {"items": [self._expectation_view(tx, item, instant=instant) for item in new]},
                bool(new),
            )

        request = asdict(command)
        if request["tracking_starts_on"] is None:
            del request["tracking_starts_on"]
        return self._command_write(
            operation,
            FinanceCommandIdentity(
                FinanceScope("rent_ledger", lease_id),
                "synchronize_expectations",
                lease_id,
                expected_revision,
                idempotency_key,
                request,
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

    def list_expectations(
        self,
        *,
        lease_id=None,
        property_id=None,
        space_id=None,
        status=None,
        due_band=None,
        due_from=None,
        due_to=None,
        timeliness=None,
        include_voided=False,
        newest_first: bool = False,
        cursor=None,
        page_size=100,
    ):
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
            result["periodOutcomes"] = tx.receipt_period_outcomes(receipt.id)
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
            return {
                **self._receipt_view(row, tx.receipt_projection([row.id])[row.id]),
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

    def list_receipts(
        self,
        *,
        lease_id=None,
        property_id=None,
        amount_minor=None,
        received_from=None,
        received_to=None,
        received_by_party_id=None,
        replaces_receipt_id=None,
        include_voided=False,
        voided_only=False,
        newest_first: bool = False,
        cursor=None,
        page_size=100,
    ):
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
                    "A deposited prepaid-check receipt must be returned through FIN-007."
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
            if tx.expectation_has_active_late_fees(old.id):
                raise FinanceConflictError(
                    "Cannot void a rent expectation while active late-fee assessments exist.",
                    code="expectation_has_active_late_fees",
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

    def _record_command_write(
        self,
        mutation,
        *,
        action,
        kind,
        record_id,
        command,
        expected_revision,
        idempotency_key,
        instant,
        correlation,
    ):
        # Resolve the scope using Finance-owned facts, without opening a second
        # transaction. The same-key replay still precedes lifecycle validation.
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
                "receivedAmountMinor": 0,
                "outstandingAmountMinor": 0,
            }
        timeline = projection["timeline"]
        received = sum(row["amount_minor"] for row in timeline)
        outstanding = item.expected_amount_minor - received
        settlement = "paid" if not outstanding else "partial" if received else "unpaid"
        today = (instant or self.now()).astimezone(ZoneInfo(context.time_zone)).date()
        due = date.fromisoformat(item.due_on)
        if settlement == "paid":
            paid = 0
            settled_on = due
            for allocation in timeline:
                paid += allocation["amount_minor"]
                if paid >= item.expected_amount_minor:
                    settled_on = date.fromisoformat(allocation["received_on"])
                    break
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
            "timelinessStatus": timeliness,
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
        return {**item.to_dict(), "allocations": allocations}

    def _local_date(self, tx, item, *, instant=None):
        zone = tx.lease_time_zone(item.lease_id)
        if zone is None:
            raise FinanceConflictError("Expectation property is unavailable.")
        return (instant or self.now()).astimezone(ZoneInfo(zone)).date()


def _schedule_changes(tx, lease_id, command, instant):
    """Shared read-only planning for preview and the atomic synchronization command."""
    snapshot = tx.lease_term_snapshot(lease_id, command.lease_term_id)
    if snapshot is None:
        raise FinanceNotFoundError("Eligible lease term was not found.")
    if snapshot.currency_code != "USD":
        raise FinanceError("FIN-001 supports USD terms only.")
    existing = tx.expectations_for_term(snapshot.id)
    if existing:
        stored_anchor = existing[0].schedule_anchor_on
        if command.schedule_anchor_on is not None and command.schedule_anchor_on != stored_anchor:
            raise FinanceConflictError(
                "A term's confirmed schedule anchor cannot change after expectations exist."
            )
        effective = replace(command, schedule_anchor_on=stored_anchor)
    elif command.schedule_anchor_on is None:
        raise FinanceError("A schedule anchor is required for the first synchronization.")
    else:
        effective = command
    rows = _schedule(snapshot, effective, instant)
    if effective.tracking_starts_on is not None:
        if not any(row.period_starts_on == effective.tracking_starts_on for row in rows):
            raise FinanceError(
                "Choose the first day of a complete period in the preview range to start tracking rent."
            )
        rows = [row for row in rows if row.period_starts_on >= effective.tracking_starts_on]
    elif existing:
        first_tracked_on = min(row.period_starts_on for row in existing)
        rows = [row for row in rows if row.period_starts_on >= first_tracked_on]
    existing_intervals = {
        (item.period_starts_on, item.period_ends_on, item.due_on) for item in existing
    }
    new = []
    for row in rows:
        prior = _initial_piece_for_interval(existing, row)
        if prior is None:
            new.append(row)
        elif _immutable_expectation(prior) != _immutable_expectation(row):
            if not _historical_boundary_snapshot(prior):
                raise FinanceConflictError(
                    "Stored expectation conflicts with the requested immutable schedule."
                )
            furthest = _furthest_contiguous_piece(existing, row)
            if furthest is not None and row.period_ends_on > furthest.period_ends_on:
                supplement = _boundary_extension_piece(furthest, row, snapshot.base_rent_minor)
                identity = (
                    supplement.period_starts_on,
                    supplement.period_ends_on,
                    supplement.due_on,
                )
                if identity not in existing_intervals:
                    new.append(supplement)
    _reconcile_proration(new, snapshot.base_rent_minor, existing)
    if len(new) > 240:
        raise FinanceError("Synchronization may create at most 240 expectations.")
    return snapshot, effective, new, existing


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
                    start,
                    stub_end,
                    start,
                    c,
                    True,
                    now,
                    boundary_text,
                    first - _previous(first, s.payment_frequency),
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
            _expectation(s, due, actual_end, due, c, prorated, now, boundary_text, next_due - due)
        )
    for row in rows:
        if (
            date.fromisoformat(row.period_ends_on) - date.fromisoformat(row.period_starts_on)
        ).days < 1:
            raise FinanceError("A rent period must cover at least two calendar dates.")
    _reconcile_proration(rows, s.base_rent_minor, ())
    return rows


def _expectation(s, start, end, due, c, prorated, now, boundary, notional):
    days = (end - start).days + 1
    denom = notional.days
    amount = (
        s.base_rent_minor
        if not prorated
        else int(
            (Decimal(s.base_rent_minor) * Decimal(days) / Decimal(denom)).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
    )
    return RentExpectation(
        str(uuid4()),
        s.lease_id,
        s.id,
        start.isoformat(),
        end.isoformat(),
        due.isoformat(),
        amount,
        "USD",
        s.payment_frequency,
        c.schedule_anchor_on,
        prorated,
        days if prorated else None,
        denom if prorated else None,
        boundary,
        c.override_reason,
        None,
        None,
        now,
    )


def _boundary_extension_piece(prior, scheduled, full_recurring_amount):
    start = date.fromisoformat(prior.period_ends_on) + timedelta(days=1)
    end = date.fromisoformat(scheduled.period_ends_on)
    denominator = (
        scheduled.proration_denominator_days
        or (
            date.fromisoformat(scheduled.period_ends_on)
            - date.fromisoformat(scheduled.period_starts_on)
        ).days
        + 1
    )
    days = (end - start).days + 1
    amount = int(
        (Decimal(full_recurring_amount) * Decimal(days) / Decimal(denominator)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
    return replace(
        scheduled,
        id=str(uuid4()),
        period_starts_on=start.isoformat(),
        period_ends_on=end.isoformat(),
        due_on=start.isoformat(),
        is_prorated=True,
        proration_numerator_days=days,
        proration_denominator_days=denominator,
        expected_amount_minor=amount,
    )


def _reconcile_proration(rows, full_amount, historical):
    # Only adjacent pieces that cover the same notional interval reconcile. The
    # denominator alone is not identity: unrelated months often share it.
    all_pieces = [*historical, *rows]
    for later in rows:
        if not later.is_prorated:
            continue
        preceding = []
        cursor = date.fromisoformat(later.period_starts_on)
        while True:
            candidates = [
                item
                for item in all_pieces
                if item is not later
                and item.is_prorated
                and item.proration_denominator_days == later.proration_denominator_days
                and date.fromisoformat(item.period_ends_on) + timedelta(days=1) == cursor
            ]
            if not candidates:
                break
            previous = max(candidates, key=lambda item: item.period_starts_on)
            preceding.append(previous)
            cursor = date.fromisoformat(previous.period_starts_on)
        if (
            preceding
            and sum(item.proration_numerator_days for item in preceding)
            + later.proration_numerator_days
            == later.proration_denominator_days
        ):
            corrected = full_amount - sum(item.expected_amount_minor for item in preceding)
            rows[rows.index(later)] = replace(later, expected_amount_minor=corrected)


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


def _previous(d, freq):
    if freq != "monthly":
        return d - timedelta(days=7)
    year, month = (d.year - 1, 12) if d.month == 1 else (d.year, d.month - 1)
    return date(year, month, min(d.day, _month_days(year, month)))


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


def _historical_boundary_snapshot(item):
    return item.responsibility_boundary_on is not None and item.is_prorated


def _initial_piece_for_interval(existing, scheduled):
    start = scheduled.period_starts_on
    candidates = [
        item
        for item in existing
        if item.period_starts_on == start
        and item.lease_term_id == scheduled.lease_term_id
        and item.payment_frequency == scheduled.payment_frequency
        and item.schedule_anchor_on == scheduled.schedule_anchor_on
    ]
    return max(candidates, key=lambda item: item.period_ends_on, default=None)


def _furthest_contiguous_piece(existing, scheduled):
    """Return the last persisted piece covering this recurring occurrence.

    Boundary extensions retain the original shortened expectation and append
    suffixes.  Walk those contiguous suffixes so a later extension starts only
    after the already covered date, never from the original row again.
    """
    start = date.fromisoformat(scheduled.period_starts_on)
    end = date.fromisoformat(scheduled.period_ends_on)
    pieces = sorted(
        (
            item
            for item in existing
            if item.lease_term_id == scheduled.lease_term_id
            and item.payment_frequency == scheduled.payment_frequency
            and item.schedule_anchor_on == scheduled.schedule_anchor_on
            and start <= date.fromisoformat(item.period_starts_on) <= end
        ),
        key=lambda item: (item.period_starts_on, item.period_ends_on),
    )
    furthest = None
    covered_through = start - timedelta(days=1)
    for item in pieces:
        item_start = date.fromisoformat(item.period_starts_on)
        item_end = date.fromisoformat(item.period_ends_on)
        if item_start > covered_through + timedelta(days=1):
            break
        if item_end > covered_through:
            covered_through = item_end
            furthest = item
    return furthest


def _cursor_key(cursor, kind, newest_first):
    try:
        return decode_date_cursor(cursor, kind, newest_first)
    except ValueError as error:
        raise FinanceError(str(error)) from error


def _validate_page_size(page_size):
    if type(page_size) is not int or not 1 <= page_size <= 500:
        raise FinanceError("Page size must be between 1 and 500.")
