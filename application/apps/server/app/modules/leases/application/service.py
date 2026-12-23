"""LEASE-001 use cases and business rules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from dataclasses import field as dataclass_field
from datetime import UTC, date, datetime
from json import loads
from typing import TypedDict, Unpack
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.audit.application.recorder import invocation_actor
from app.modules.inspections.application.attention import inspection_attention
from app.modules.leases.application.command_specs import (
    LEASE_COMMAND_SPECS,
    LEASE_RECEIPT_ADAPTER,
)
from app.modules.leases.application.commands import (
    LeaseCommandIdentity,
    LeaseCommandReceipt,
    canonical_json,
    fingerprint,
)
from app.modules.leases.application.directory_cursor import (
    cursor_scope,
    decode_cursor,
    encode_cursor,
)
from app.modules.leases.application.ports import (
    LeaseViewFilters,
    LeaseConflictError,
    LeaseTransaction,
    LeaseUnitOfWork,
)
from app.modules.leases.domain.clauses import POLICY_ENUMS, POLICY_NAMES, TERM_NAMES, utility_json
from app.modules.leases.domain.models import (
    RECURRING_CHARGE_KINDS,
    Lease,
    LeaseOperatingNote,
    LeaseParticipant,
    LeaseRenewalOption,
    LeaseTerm,
    LeaseTerminationCase,
    LeaseTerminationProposal,
    LeaseTermRecurringCharge,
    termination_end_reason,
)
from app.modules.portfolio.application.source_timeline import SourceTimelineChangeSet
from app.modules.portfolio.domain.models import SpaceOccupancyPeriod
from app.platform.command_history import EmittedAudit, SpecAuditScope, VariantContext
from app.platform.keyword_inputs import validate_keywords

LEASE_KINDS = {"residential", "commercial"}
LEASE_STATUSES = {"draft", "executed", "ended", "terminated", "void"}
MAX_DIRECTORY_PAGE_SIZE = 100
PARTICIPANT_ROLES = {"primary_tenant", "co_tenant", "guarantor", "business_signatory"}
RENEWAL_STATUSES = {"open", "exercised", "declined", "expired", "withdrawn"}
END_REASONS = {"contract_completed", "early_termination", "mutual_termination", "other"}
TERMINATION_REASONS = {"job_relocation", "military", "habitability", "mutual", "other"}


class LeaseError(ValueError):
    """Invalid lease input or lifecycle operation."""


class LeaseNotFoundError(LeaseError):
    """Requested lease record does not exist."""


def normalize_renewal_decision_notes(notes: str | None) -> str | None:
    """Normalize decision notes identically for command execution and recovery."""
    return _optional(notes, "Renewal notes", 2000)


@dataclass(frozen=True)
class _UnchangedLease:
    lease_id: str


@dataclass(frozen=True)
class RecurringChargeCommand:
    charge_kind: str
    label: str
    amount_minor: int
    prorate: bool = True

    def __post_init__(self) -> None:
        if self.charge_kind not in RECURRING_CHARGE_KINDS:
            raise LeaseError("Unsupported recurring charge kind.")
        object.__setattr__(self, "label", _text(self.label, "Recurring charge label", 100))
        if type(self.amount_minor) is not int or self.amount_minor <= 0:
            raise LeaseError("Recurring charge amount must be a positive integer.")
        if type(self.prorate) is not bool:
            raise LeaseError("Recurring charge prorate must be boolean.")


@dataclass(frozen=True)
class TermCommand:
    base_rent_minor: int
    currency_code: str
    payment_frequency: str
    payment_due_day: int | None
    agreed_security_deposit_minor: int
    clause_changes: dict = dataclass_field(default_factory=dict)
    recurring_charges: tuple[RecurringChargeCommand, ...] = ()

    def __post_init__(self) -> None:
        if type(self.base_rent_minor) is not int or self.base_rent_minor <= 0:
            raise LeaseError("Base rent must be a positive integer minor-unit amount.")
        if (
            type(self.agreed_security_deposit_minor) is not int
            or self.agreed_security_deposit_minor < 0
        ):
            raise LeaseError("Security deposit must be a non-negative integer minor-unit amount.")
        currency = _currency_code(self.currency_code)
        if self.payment_frequency not in {"monthly", "weekly"}:
            raise LeaseError("Payment frequency must be monthly or weekly.")
        if self.payment_frequency == "monthly":
            if type(self.payment_due_day) is not int or not 1 <= self.payment_due_day <= 31:
                raise LeaseError("Monthly rent requires a due day from 1 to 31.")
        elif self.payment_due_day is not None:
            raise LeaseError("Weekly rent does not use a monthly due day.")
        if not isinstance(self.recurring_charges, tuple) or len(self.recurring_charges) > 20:
            raise LeaseError("A lease term may have at most 20 recurring charges.")
        if any(not isinstance(item, RecurringChargeCommand) for item in self.recurring_charges):
            raise LeaseError("Recurring charges must be valid charge definitions.")
        object.__setattr__(self, "currency_code", currency)


@dataclass(frozen=True)
class ParticipantCommand:
    tenant_party_id: str
    participant_role: str
    starts_on: str | None = None
    ends_on: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "tenant_party_id", _text(self.tenant_party_id, "Tenant party ID", 80)
        )
        if self.participant_role not in PARTICIPANT_ROLES:
            raise LeaseError("Unsupported lease participant role.")
        if self.starts_on is not None:
            object.__setattr__(self, "starts_on", _date(self.starts_on, "Participant start date"))
        if self.ends_on is not None:
            object.__setattr__(self, "ends_on", _date(self.ends_on, "Participant end date"))
        object.__setattr__(self, "notes", _optional(self.notes, "Participant notes", 2000))


@dataclass(frozen=True)
class LeaseCreateCommand:
    space_id: str
    lease_kind: str
    contract_starts_on: str
    contract_ends_on: str | None
    occupancy_starts_on: str
    initial_term: TermCommand
    participants: tuple[ParticipantCommand, ...]
    notes: str | None = None

    predecessor_lease_id: str | None = None
    renewal_option_id: str | None = None
    policy_changes: dict = dataclass_field(default_factory=dict)

    def request_payload(self):
        return {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key not in {"predecessor_lease_id", "renewal_option_id"}
        }

    def __post_init__(self) -> None:
        object.__setattr__(self, "space_id", _text(self.space_id, "Space ID", 80))
        if self.lease_kind not in LEASE_KINDS:
            raise LeaseError("Lease kind must be residential or commercial.")
        start = _date(self.contract_starts_on, "Contract start date")
        end = (
            None
            if self.contract_ends_on is None
            else _date(self.contract_ends_on, "Contract end date")
        )
        occupancy = _date(self.occupancy_starts_on, "Occupancy start date")
        if end is not None and end <= start:
            raise LeaseError("Contract end date must follow its start date.")
        if occupancy < start or (end is not None and occupancy >= end):
            raise LeaseError("Occupancy start must fall within the contract range.")
        if not isinstance(self.initial_term, TermCommand):
            raise LeaseError("A valid initial term is required.")
        if not isinstance(self.participants, tuple) or not self.participants:
            raise LeaseError("At least one lease participant is required.")
        if any(not isinstance(item, ParticipantCommand) for item in self.participants):
            raise LeaseError("Every participant must be a valid participant command.")
        object.__setattr__(self, "contract_starts_on", start)
        object.__setattr__(self, "contract_ends_on", end)
        object.__setattr__(self, "occupancy_starts_on", occupancy)
        if self.renewal_option_id is not None and self.predecessor_lease_id is None:
            raise LeaseError("Choose the lease associated with the renewal option.")
        object.__setattr__(self, "notes", _optional(self.notes, "Lease notes", 4000))


@dataclass(frozen=True)
class LeasePatchCommand:
    contract_starts_on: str | None = None
    contract_ends_on: str | None = None
    occupancy_starts_on: str | None = None
    notes: str | None = None
    supplied_fields: frozenset[str] = frozenset()
    policy_changes: dict = dataclass_field(default_factory=dict)
    participant_dates: tuple[dict, ...] = ()

    def __post_init__(self) -> None:
        allowed = {"contract_starts_on", "contract_ends_on", "occupancy_starts_on", "notes"}
        if (
            not self.supplied_fields and not self.policy_changes and not self.participant_dates
        ) or not self.supplied_fields <= allowed:
            raise LeaseError("A lease patch requires supported fields.")


@dataclass(frozen=True)
class OperatingNoteCommand:
    category: str
    effective_on: str
    note: str
    source_reference: str | None = None
    supersedes_id: str | None = None
    correction_reason: str | None = None

    def __post_init__(self):
        if self.category not in {"permission", "insurance", "utilities", "other"}:
            raise LeaseError("Choose an operating note category.")
        object.__setattr__(self, "effective_on", _date(self.effective_on, "Effective date"))
        object.__setattr__(self, "note", _text(self.note, "Operating note", 2000))
        object.__setattr__(
            self, "source_reference", _optional(self.source_reference, "Source reference", 500)
        )
        reason = _optional(self.correction_reason, "Correction reason", 1000)
        if bool(self.supersedes_id) != bool(reason):
            raise LeaseError("Select the note to correct and give a reason.")
        object.__setattr__(self, "correction_reason", reason)


@dataclass(frozen=True)
class RenewalCommand:
    proposed_starts_on: str
    proposed_ends_on: str | None = None
    notice_due_on: str | None = None
    response_due_on: str | None = None
    notes: str | None = None

    def __post_init__(self) -> None:
        start = _date(self.proposed_starts_on, "Proposed start date")
        end = (
            None
            if self.proposed_ends_on is None
            else _date(self.proposed_ends_on, "Proposed end date")
        )
        if end is not None and end <= start:
            raise LeaseError("Proposed end date must follow its start date.")
        object.__setattr__(self, "proposed_starts_on", start)
        object.__setattr__(self, "proposed_ends_on", end)
        for field in ("notice_due_on", "response_due_on"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, _date(value, field.replace("_", " ").title()))
        object.__setattr__(self, "notes", _optional(self.notes, "Renewal notes", 2000))


@dataclass(frozen=True)
class RenewalPatchCommand:
    proposed_starts_on: str | None = None
    proposed_ends_on: str | None = None
    notice_due_on: str | None = None
    response_due_on: str | None = None
    notes: str | None = None
    supplied_fields: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        allowed = {
            "proposed_starts_on",
            "proposed_ends_on",
            "notice_due_on",
            "response_due_on",
            "notes",
        }
        if not self.supplied_fields or not self.supplied_fields <= allowed:
            raise LeaseError("A renewal patch requires supported fields.")


@dataclass(frozen=True)
class TerminationCaseCommand:
    reason: str
    notice_received_on: str
    requested_termination_on: str
    expected_move_out_on: str
    tenant_explanation: str | None = None
    contract_clause_reference: str | None = None
    operator_notes: str | None = None

    def __post_init__(self) -> None:
        if self.reason not in TERMINATION_REASONS:
            raise LeaseError("Unsupported early-termination reason.")
        for field in ("notice_received_on", "requested_termination_on", "expected_move_out_on"):
            object.__setattr__(
                self, field, _date(getattr(self, field), field.replace("_", " ").title())
            )
        if self.expected_move_out_on < self.notice_received_on:
            raise LeaseError("Expected move-out cannot precede notice receipt.")
        object.__setattr__(
            self,
            "tenant_explanation",
            _optional(self.tenant_explanation, "Tenant explanation", 4000),
        )
        object.__setattr__(
            self,
            "contract_clause_reference",
            _optional(self.contract_clause_reference, "Contract clause reference", 500),
        )
        object.__setattr__(
            self, "operator_notes", _optional(self.operator_notes, "Operator notes", 4000)
        )


@dataclass(frozen=True)
class TerminationProposalCommand:
    proposed_termination_on: str
    expected_move_out_on: str
    rent_responsibility_ends_on: str | None = None
    termination_fee_minor: int | None = None
    currency_code: str | None = None
    fee_waived: bool = False
    replacement_tenant_condition: str | None = None
    access_arrangement: str | None = None
    other_terms: str | None = None
    response_due_on: str | None = None

    def __post_init__(self) -> None:
        for field in ("proposed_termination_on", "expected_move_out_on"):
            object.__setattr__(
                self, field, _date(getattr(self, field), field.replace("_", " ").title())
            )
        for field in ("rent_responsibility_ends_on", "response_due_on"):
            if getattr(self, field) is not None:
                object.__setattr__(
                    self, field, _date(getattr(self, field), field.replace("_", " ").title())
                )
        if self.expected_move_out_on > self.proposed_termination_on:
            raise LeaseError("Expected move-out cannot follow the proposed termination date.")
        if self.termination_fee_minor is not None and (
            type(self.termination_fee_minor) is not int or self.termination_fee_minor < 0
        ):
            raise LeaseError("Termination fee must be a non-negative integer minor-unit amount.")
        if self.termination_fee_minor is None:
            if self.currency_code is not None:
                raise LeaseError("Currency requires a termination fee.")
        else:
            object.__setattr__(self, "currency_code", _currency_code(self.currency_code))
        if type(self.fee_waived) is not bool:
            raise LeaseError("Fee-waived must be a boolean.")
        for field, label in (
            ("replacement_tenant_condition", "Replacement tenant condition"),
            ("access_arrangement", "Access arrangement"),
            ("other_terms", "Other terms"),
        ):
            object.__setattr__(self, field, _optional(getattr(self, field), label, 2000))


class LeaseService:
    def __init__(self, unit_of_work: LeaseUnitOfWork, inspection_attention_reader=None) -> None:
        self.unit_of_work = unit_of_work
        self.inspection_attention_reader = inspection_attention_reader

    def create(
        self, command: LeaseCreateCommand, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        if not isinstance(command, LeaseCreateCommand):
            raise LeaseError("A valid lease command is required.")
        now, correlation = _now(), str(uuid4())

        def write(tx: LeaseTransaction) -> str:
            space = tx.space(command.space_id)
            if space is None:
                raise LeaseNotFoundError("Rental space was not found.")
            property = tx.property(space.property_id)
            if space.status != "active" or property is None or property.status != "active":
                raise LeaseConflictError("A lease requires an active property and rentable space.")
            _validate_predecessor(tx, command)
            lease = Lease(
                id=str(uuid4()),
                space_id=space.id,
                lease_kind=command.lease_kind,
                status="draft",
                contract_starts_on=command.contract_starts_on,
                contract_ends_on=command.contract_ends_on,
                occupancy_starts_on=command.occupancy_starts_on,
                executed_on=None,
                actual_move_out_on=None,
                end_reason=None,
                notes=command.notes,
                created_at=now,
                updated_at=now,
                lease_revision=1,
                **_lease_policies(command.lease_kind, command.policy_changes),
            )
            tx.insert_lease(lease)
            term = _term(lease, command.initial_term, now)
            tx.insert_term(term)
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action="created",
                before=None,
                after=lease.to_dict(),
                reason="lease_draft_created",
                correlation_id=correlation,
            )
            tx.record_change(
                entity_type="lease_term",
                entity_id=term.id,
                action="created",
                before=None,
                after=term.to_dict(),
                reason="lease_initial_term_created",
                correlation_id=correlation,
            )
            seen: set[str] = set()
            for participant_command in command.participants:
                if participant_command.tenant_party_id in seen:
                    raise LeaseConflictError(
                        "A tenant party may participate only once in a lease draft."
                    )
                seen.add(participant_command.tenant_party_id)
                participant = self._participant(tx, lease, participant_command, now)
                tx.insert_participant(participant)
                tx.record_change(
                    entity_type="lease_participant",
                    entity_id=participant.id,
                    action="created",
                    before=None,
                    after=participant.to_dict(),
                    reason="lease_participant_added",
                    correlation_id=correlation,
                )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "create",
                "space",
                command.space_id,
                expected_revision,
                idempotency_key,
                command.request_payload(),
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def get(self, lease_id: str) -> dict[str, object]:
        record = self.unit_of_work.lease_view(lease_id)
        if record is None:
            raise LeaseNotFoundError("Lease was not found.")
        zones = self.unit_of_work.space_time_zones({record[0].space_id})
        occ_ends = self.unit_of_work.lease_occupancy_ends({record[0].id})
        return _view(
            record,
            inspection_attention=self.inspection_attention_reader(lease_id)
            if self.inspection_attention_reader
            else None,
            today=_zone_today(zones.get(record[0].space_id)),
            occupancy_ends_on=occ_ends.get(record[0].id),
        )

    def directory_page(self, **inputs: Unpack[DirectoryPageInputs]):
        validate_keywords(DirectoryPageInputs, inputs)
        identity = inputs["identity"]
        status = inputs.get("status", None)
        property_id = inputs.get("property_id", None)
        tenant_party_id = inputs.get("tenant_party_id", None)
        space_id = inputs.get("space_id", None)
        cursor = inputs.get("cursor", None)
        limit = inputs.get("limit", 25)
        review_due = inputs.get("review_due", False)
        if type(limit) is not int or not 1 <= limit <= MAX_DIRECTORY_PAGE_SIZE:
            raise LeaseError("Lease page size must be between 1 and 100.")
        if status is not None and status not in LEASE_STATUSES:
            raise LeaseError("Unsupported lease status filter.")
        scope = {}
        instant = datetime.fromisoformat(_now())

        def resolve(marker):
            scope.update(
                cursor_scope(
                    identity=identity,
                    filters={
                        "status": status,
                        "propertyId": property_id,
                        "tenantPartyId": tenant_party_id,
                        "spaceId": space_id,
                        "limit": limit,
                        "reviewDue": review_due,
                    },
                    marker=marker,
                    instant=instant,
                )
            )
            if cursor is None:
                return None
            try:
                last, captured = decode_cursor(cursor, scope)
            except ValueError as error:
                raise LeaseError(str(error)) from error
            scope["asOf"] = captured
            return last

        rows, total = self.unit_of_work.lease_directory_page(
            status=status,
            property_id=property_id,
            tenant_party_id=tenant_party_id,
            space_id=space_id,
            resolve_cursor=resolve,
            limit=limit,
            review_due_as_of=instant if review_due else None,
        )
        items = [
            {
                "id": row["id"],
                "spaceId": row["space_id"],
                "propertyId": row.get("property_id"),
                "propertyName": row.get("property_name"),
                "rentalName": row.get("rental_name"),
                "leaseKind": row["lease_kind"],
                "status": row["status"],
                "contractStartsOn": row["contract_starts_on"],
                "contractEndsOn": row["contract_ends_on"],
                "leaseRevision": row["lease_revision"],
                "occupancyStartsOn": row["occupancy_starts_on"],
                "occupancyState": _occupancy_state(
                    row["status"],
                    row["occupancy_starts_on"],
                    instant.astimezone(ZoneInfo(row["time_zone"] or "UTC")).date().isoformat()
                    if row.get("time_zone")
                    else instant.date().isoformat(),
                    occupancy_ends_on=row.get("occupancy_ends_on"),
                ),
                "primaryPartyId": row["primary_party_id"],
                "reviewOn": row["review_on"] if row["status"] == "executed" else None,
                "reviewLabel": row["review_label"]
                if row["status"] == "executed" and row["review_on"]
                else None,
            }
            for row in rows[:limit]
        ]
        return {
            "items": items,
            "matchingTotal": total,
            "asOf": scope["asOf"],
            "nextCursor": encode_cursor(
                scope, (rows[limit - 1]["contract_starts_on"], rows[limit - 1]["id"])
            )
            if len(rows) > limit
            else None,
        }

    def list(self, **inputs: Unpack[LeaseViewFilters]) -> list[dict[str, object]]:
        validate_keywords(LeaseViewFilters, inputs)
        status = inputs.get("status", None)
        property_id = inputs.get("property_id", None)
        space_id = inputs.get("space_id", None)
        tenant_party_id = inputs.get("tenant_party_id", None)
        contract_start_from = inputs.get("contract_start_from", None)
        contract_start_to = inputs.get("contract_start_to", None)
        renewal_due_on_or_before = inputs.get("renewal_due_on_or_before", None)
        if status is not None and status not in LEASE_STATUSES:
            raise LeaseError("Unsupported lease status filter.")
        contract_start_from = (
            None
            if contract_start_from is None
            else _date(contract_start_from, "Contract start from")
        )
        contract_start_to = (
            None if contract_start_to is None else _date(contract_start_to, "Contract start to")
        )
        renewal_due_on_or_before = (
            None
            if renewal_due_on_or_before is None
            else _date(renewal_due_on_or_before, "Renewal due date")
        )
        records = self.unit_of_work.lease_views(
            status=status,
            property_id=property_id,
            space_id=space_id,
            tenant_party_id=tenant_party_id,
            contract_start_from=contract_start_from,
            contract_start_to=contract_start_to,
            renewal_due_on_or_before=renewal_due_on_or_before,
        )
        zones = self.unit_of_work.space_time_zones({record[0].space_id for record in records})
        lease_ids = {record[0].id for record in records}
        occ_ends = self.unit_of_work.lease_occupancy_ends(lease_ids)
        finalized_by_lease = (
            self.unit_of_work.finalized_inspection_report_kinds_by_lease(lease_ids)
            if self.inspection_attention_reader
            and hasattr(self.unit_of_work, "finalized_inspection_report_kinds_by_lease")
            else None
        )
        return [
            _view(
                record,
                inspection_attention=(
                    inspection_attention(
                        lease_status=record[0].status,
                        occupancy_starts_on=record[0].occupancy_starts_on,
                        actual_move_out_on=record[0].actual_move_out_on,
                        finalized_report_kinds=finalized_by_lease.get(record[0].id, set()),
                        effective_on=_zone_today(zones.get(record[0].space_id)),
                    )
                    if finalized_by_lease is not None
                    else (
                        self.inspection_attention_reader(record[0].id)
                        if self.inspection_attention_reader
                        else None
                    )
                ),
                today=_zone_today(zones.get(record[0].space_id)),
                occupancy_ends_on=occ_ends.get(record[0].id),
            )
            for record in records
        ]

    def patch(
        self,
        lease_id: str,
        command: LeasePatchCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, LeasePatchCommand):
            raise LeaseError("A valid lease patch is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            _require_draft(lease)
            start, end, occupancy, notes = _draft_dates_and_notes(lease, command)
            updated = replace(
                lease,
                contract_starts_on=start,
                contract_ends_on=end,
                occupancy_starts_on=occupancy,
                notes=notes,
                updated_at=now,
                **_lease_policies(lease.lease_kind, command.policy_changes, lease),
            )
            changes = _draft_participant_date_changes(
                tx.participants(lease_id), updated, command.participant_dates, now
            )
            if replace(updated, updated_at=lease.updated_at) == lease and not changes:
                return _UnchangedLease(lease.id)
            tx.replace_lease(updated)
            terms = tx.terms(lease_id)
            if len(terms) != 1:
                raise LeaseConflictError("A draft lease must have exactly one initial term.")
            prior_term = terms[0]
            updated_term = replace(
                prior_term,
                effective_on=start,
                ends_on=end,
                end_of_term_behavior=prior_term.end_of_term_behavior if end else None,
            )
            tx.delete_terms(lease_id)
            tx.insert_term(updated_term)
            for before, after in changes:
                tx.replace_participant(after)
                tx.record_change(
                    entity_type="lease_participant",
                    entity_id=after.id,
                    action="updated",
                    before=before.to_dict(),
                    after=after.to_dict(),
                    reason="lease_draft_dates_updated",
                    correlation_id=correlation,
                )
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action="updated",
                before=lease.to_dict(),
                after=updated.to_dict(),
                reason="lease_draft_updated",
                correlation_id=correlation,
            )
            if updated_term != prior_term:
                tx.record_change(
                    entity_type="lease_term",
                    entity_id=prior_term.id,
                    action="updated",
                    before=prior_term.to_dict(),
                    after=updated_term.to_dict(),
                    reason="lease_contract_dates_updated",
                    correlation_id=correlation,
                )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "patch",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                lease_patch_payload(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def replace_initial_term(
        self, lease_id: str, command: TermCommand, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        if not isinstance(command, TermCommand):
            raise LeaseError("A valid lease term is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            _require_draft(lease)
            prior = tx.terms(lease_id)
            old_term = prior[0] if len(prior) == 1 else None
            term = _term(lease, command, now, old_term)
            if old_term is not None:
                norm_new = tuple(
                    (c.charge_kind, c.label, c.amount_minor, c.prorate, c.sort_order)
                    for c in term.recurring_charges
                )
                norm_old = tuple(
                    (c.charge_kind, c.label, c.amount_minor, c.prorate, c.sort_order)
                    for c in old_term.recurring_charges
                )
                if (
                    norm_new == norm_old
                    and replace(
                        term,
                        id=old_term.id,
                        created_at=old_term.created_at,
                        recurring_charges=old_term.recurring_charges,
                    )
                    == old_term
                ):
                    return _UnchangedLease(lease.id)
            tx.delete_terms(lease_id)
            tx.insert_term(term)
            tx.record_change(
                entity_type="lease_term",
                entity_id=term.id,
                action="replaced",
                before=None if not prior else prior[0].to_dict(),
                after=term.to_dict(),
                reason="lease_initial_term_replaced",
                correlation_id=correlation,
            )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "replace_initial_term",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def operating_notes(self, lease_id, *, before=None, limit=20):
        def read(tx):
            _required_lease(tx, lease_id)
            cursor = None
            if before is not None:
                prior = tx.operating_note(before)
                if prior is None or prior.lease_id != lease_id:
                    raise LeaseError("The operating note history page no longer exists.")
                cursor = (prior.recorded_at, prior.id)
            notes = tx.operating_notes(lease_id, before=cursor, limit=limit + 1)
            return {
                "items": notes[:limit],
                "nextBefore": notes[limit - 1]["id"] if len(notes) > limit else None,
            }

        try:
            return self.unit_of_work.read(read)
        except KeyError as error:
            raise LeaseNotFoundError("Lease was not found.") from error

    def operating_note(self, lease_id, note_id):
        def read(tx):
            note = tx.operating_note(note_id)
            if note is None or note.lease_id != lease_id:
                raise KeyError
            return {**note.to_dict(), "superseded": tx.operating_note_superseded(note_id)}

        try:
            return self.unit_of_work.read(read)
        except KeyError as error:
            raise LeaseNotFoundError("Operating note was not found.") from error

    def record_operating_note(self, lease_id, command, *, expected_revision, idempotency_key):
        correlation, now = str(uuid4()), _now()

        def write(tx):
            lease = _required_lease(tx, lease_id)
            if lease.status != "executed":
                raise LeaseConflictError(
                    "Record operating notes while the lease is signed and open."
                )
            if command.supersedes_id is not None:
                prior = tx.operating_note(command.supersedes_id)
                if (
                    prior is None
                    or prior.lease_id != lease.id
                    or tx.operating_note_superseded(prior.id)
                ):
                    raise LeaseConflictError("Select a current operating note on this lease.")
            actor_kind, actor_reference = invocation_actor("local_operator", None)
            note = LeaseOperatingNote(
                id=str(uuid4()),
                lease_id=lease.id,
                actor_kind=actor_kind,
                actor_reference=actor_reference,
                recorded_at=now,
                **asdict(command),
            )
            tx.insert_operating_note(note)
            tx.record_change(
                entity_type="lease_operating_note",
                entity_id=note.id,
                action="created",
                before=None,
                after=note.to_dict(),
                reason="lease_operating_note_recorded",
                correlation_id=correlation,
            )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "record_operating_note",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def add_participant(
        self,
        lease_id: str,
        command: ParticipantCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, ParticipantCommand):
            raise LeaseError("A valid participant is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            _require_draft(lease)
            if any(
                item.tenant_party_id == command.tenant_party_id
                for item in tx.participants(lease_id)
            ):
                raise LeaseConflictError(
                    "A tenant party may participate only once in a lease draft."
                )
            participant = self._participant(tx, lease, command, now)
            tx.insert_participant(participant)
            tx.record_change(
                entity_type="lease_participant",
                entity_id=participant.id,
                action="created",
                before=None,
                after=participant.to_dict(),
                reason="lease_participant_added",
                correlation_id=correlation,
            )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "add_participant",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def update_participant(
        self,
        lease_id: str,
        participant_id: str,
        command: ParticipantCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, ParticipantCommand):
            raise LeaseError("A valid participant is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            _require_draft(lease)
            participants = tx.participants(lease_id)
            current = next((item for item in participants if item.id == participant_id), None)
            if current is None:
                raise KeyError
            if any(
                item.id != participant_id and item.tenant_party_id == command.tenant_party_id
                for item in participants
            ):
                raise LeaseConflictError(
                    "A tenant party may participate only once in a lease draft."
                )
            replacement = self._participant(tx, lease, command, now, participant_id)
            replacement = replace(replacement, created_at=current.created_at)
            if replace(replacement, updated_at=current.updated_at) == current:
                return _UnchangedLease(lease.id)
            tx.replace_participant(replacement)
            tx.record_change(
                entity_type="lease_participant",
                entity_id=participant_id,
                action="updated",
                before=current.to_dict(),
                after=replacement.to_dict(),
                reason="lease_participant_updated",
                correlation_id=correlation,
            )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "update_participant",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                {"participantId": participant_id, "command": asdict(command)},
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def remove_participant(
        self, lease_id: str, participant_id: str, *, expected_revision: int, idempotency_key: str
    ) -> dict[str, object]:
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            _require_draft(lease)
            current = next(
                (item for item in tx.participants(lease_id) if item.id == participant_id), None
            )
            if current is None:
                raise KeyError
            tx.delete_participant(participant_id)
            tx.record_change(
                entity_type="lease_participant",
                entity_id=participant_id,
                action="deleted",
                before=current.to_dict(),
                after=None,
                reason="lease_participant_removed",
                correlation_id=correlation,
            )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "remove_participant",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                {"participantId": participant_id},
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    @staticmethod
    def _signing_checks(tx: LeaseTransaction, lease: Lease):
        participants = tx.participants(lease.id)
        ids = {item.tenant_party_id for item in participants}
        inactive = sorted(ids - tx.active_tenant_ids(ids))
        if inactive:
            yield (
                "inactive_tenant",
                "Every participant must have an active tenant profile at execution.",
                inactive,
            )
        missing = sorted(tx.tenants_without_official_id(ids))
        if missing:
            yield (
                "missing_official_id",
                "Record at least one official ID for every tenant before executing the lease. Only masked ID details are needed.",
                missing,
            )
        required_roles = (
            {"primary_tenant", "co_tenant"}
            if lease.lease_kind == "residential"
            else {"business_signatory"}
        )
        if not any(
            item.participant_role in required_roles
            and _active_on(item.starts_on, item.ends_on, lease.occupancy_starts_on)
            for item in participants
        ):
            required_label = "tenant" if lease.lease_kind == "residential" else "business signatory"
            yield (
                "participant_role",
                f"Execution requires at least one active {required_label}.",
                [],
            )
        terms = tx.terms(lease.id)
        if (
            len(terms) != 1
            or terms[0].effective_on != lease.contract_starts_on
            or terms[0].ends_on != lease.contract_ends_on
        ):
            yield ("terms", "Initial terms must cover the lease contract range.", [])
        space = tx.space(lease.space_id)
        property = tx.property(space.property_id) if space is not None else None
        if (
            space is None
            or space.status != "active"
            or property is None
            or property.status != "active"
        ):
            yield ("archived_rental", "The lease space or property is archived.", [])

    def action_readiness(self, lease_id: str) -> dict[str, object]:
        def read(tx: LeaseTransaction):
            lease = tx.lease(lease_id)
            if lease is None:
                raise LeaseNotFoundError("Lease was not found.")
            space = tx.space(lease.space_id)
            today = _property_today(tx, lease.space_id)
            predecessor_id, renewal_option_id = tx.lease_origin(lease.id)
            successors = tx.lease_successors(lease)
            successor = next((item for item in successors if item.status != "void"), None)
            early_move_out = tx.early_move_out_on(lease.id) if lease.status == "executed" else None
            successor_option_id = tx.lease_origin(successor.id)[1] if successor else None
            periods = (
                tx.occupancy_periods(lease.space_id)
                if successor or lease.status in {"executed", "ended", "terminated"}
                else ()
            )
            continuous = _continuous_occupancy(lease, successor, successor_option_id, periods)
            continuity_starts_on = None
            signing = []
            correction = None
            void = None
            correction_sources = []
            void_sources = []
            existing_blocker = None
            existing_occupancy = None
            move_out_blocker = None
            move_out_correction_blocker = None
            move_out_dependencies = (
                tx.move_out_financial_dependencies(lease.id)
                if lease.status in {"ended", "terminated"} or early_move_out is not None
                else []
            )
            if lease.status == "draft":
                signing, continuity_starts_on, existing_blocker, existing_occupancy = (
                    self._draft_signing_readiness(
                        tx, lease, today, (predecessor_id, renewal_option_id)
                    )
                )
            elif lease.status == "executed":
                owned, move_out_blocker = _move_out_readiness(
                    lease, periods, continuous, early_move_out
                )
                if owned is None:
                    correction = void = "The lease-owned occupancy period is missing."
                    correction_sources = void_sources = ["occupancy"]
                else:
                    correction, correction_sources = _start_correction_blocker(
                        tx, lease, early_move_out
                    )
                    void, void_sources = self._void_readiness(
                        tx, lease, owned, successor, (today, move_out_dependencies)
                    )
                if early_move_out is not None:
                    move_out_correction_blocker = self._move_out_correction_blocker(
                        tx, lease, periods, move_out_dependencies
                    )
                if any(case.status == "accepted" for case in tx.termination_cases(lease.id)):
                    void = "Record rescission of the accepted termination agreement before voiding."
                    void_sources = ["termination"]
            elif lease.status in {"ended", "terminated"}:
                move_out_correction_blocker = self._move_out_correction_blocker(
                    tx, lease, periods, move_out_dependencies
                )
            return {
                "leaseRevision": lease.lease_revision,
                "spaceRevision": space.status_revision if space is not None else None,
                "effectiveLocalDate": today,
                "earlyMoveOutOn": early_move_out,
                "moveOutBlocker": move_out_blocker,
                "moveOutCorrectionBlocker": move_out_correction_blocker,
                "moveOutFinancialDependencies": move_out_dependencies,
                "canRecordEarlyMoveOut": lease.status == "executed"
                and early_move_out is None
                and move_out_blocker is None
                and not any(case.status == "accepted" for case in tx.termination_cases(lease.id)),
                "signingIssues": signing,
                "correctionBlocker": correction,
                "voidBlocker": void,
                "correctionBlockerSources": correction_sources,
                "voidBlockerSources": void_sources,
                "existingBlocker": existing_blocker,
                "existingOccupancy": existing_occupancy,
                "existingRecordedAt": tx.existing_recorded_at(lease.id)
                if lease.status != "draft"
                else None,
                "predecessorId": predecessor_id,
                "renewalOptionId": renewal_option_id,
                "continuityStartsOn": continuity_starts_on,
                "renewalDecisionNotes": tx.renewal_decision_notes(lease.id)
                if lease.status in {"executed", "ended"}
                else {},
                "voidedSuccessors": [
                    {"id": item.id, "status": item.status, "startsOn": item.occupancy_starts_on}
                    for item in successors
                    if item.status == "void"
                ],
                "successor": {
                    "id": successor.id,
                    "status": successor.status,
                    "startsOn": successor.occupancy_starts_on,
                    "continuous": continuous,
                    "renewalOptionId": successor_option_id,
                }
                if successor is not None
                else None,
            }

        return self.unit_of_work.read(read)

    def execute(
        self,
        lease_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[ExecuteInputs],
    ) -> dict[str, object]:
        validate_keywords(ExecuteInputs, inputs)
        executed_on = inputs["executed_on"]
        confirmed = inputs["confirmed"]
        _timeline_concurrency(expected_revision, idempotency_key)
        if confirmed is not True:
            raise LeaseError("Executing a lease requires explicit confirmation.")
        execution_date = _date(executed_on, "Execution date")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> tuple[str, dict[str, object]]:
            lease = _required_lease(tx, lease_id)
            _require_draft(lease)
            today = _property_today(tx, lease.space_id)
            record_existing = lease.occupancy_starts_on < today
            if execution_date > today:
                raise LeaseError("The signing date cannot be in the future.")
            reason = "existing_lease_recorded" if record_existing else "lease_executed"
            for code, message, _ in self._signing_checks(tx, lease):
                if code == "participant_role":
                    raise LeaseError(message)
                raise LeaseConflictError(message)
            period, operation = self._begin_lease_occupancy(
                tx,
                lease,
                now=now,
                correlation=correlation,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                request_context={
                    "executedOn": execution_date,
                    "recordedAfterMoveIn": record_existing,
                },
                record_existing=record_existing,
            )
            updated = replace(lease, status="executed", executed_on=execution_date, updated_at=now)
            tx.replace_lease(updated)
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action="executed",
                before=lease.to_dict(),
                after=updated.to_dict(),
                reason=reason,
                correlation_id=correlation,
            )
            tx.record_change(
                entity_type="space_occupancy",
                entity_id=period.id,
                action="created",
                before=None,
                after=period.to_dict(),
                reason=reason,
                correlation_id=correlation,
            )
            return lease.id, operation

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "execute",
                "lease",
                lease_id,
                expected_lease_revision,
                idempotency_key,
                {
                    "executedOn": execution_date,
                    "confirmed": confirmed,
                    "expectedSpaceRevision": expected_revision,
                },
            ),
            now=now,
            correlation=correlation,
            response_kind="timeline",
        )

    def record_early_move_out(
        self,
        lease_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[MoveOutInputs],
    ) -> dict[str, object]:
        validate_keywords(MoveOutInputs, inputs)
        actual_move_out_on = inputs["actual_move_out_on"]
        confirmed = inputs["confirmed"]
        return self._close(
            lease_id,
            status="early_move_out",
            reason=None,
            move_out_on=actual_move_out_on,
            confirmed=confirmed,
            expected_revision=expected_revision,
            expected_lease_revision=expected_lease_revision,
            idempotency_key=idempotency_key,
        )

    def end(
        self,
        lease_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[MoveOutInputs],
    ) -> dict[str, object]:
        validate_keywords(MoveOutInputs, inputs)
        actual_move_out_on = inputs["actual_move_out_on"]
        confirmed = inputs["confirmed"]
        return self._close(
            lease_id,
            status="ended",
            reason="contract_completed",
            move_out_on=actual_move_out_on,
            confirmed=confirmed,
            expected_revision=expected_revision,
            expected_lease_revision=expected_lease_revision,
            idempotency_key=idempotency_key,
        )

    def terminate(
        self,
        lease_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[TerminateInputs],
    ) -> dict[str, object]:
        validate_keywords(TerminateInputs, inputs)
        actual_move_out_on = inputs["actual_move_out_on"]
        end_reason = inputs["end_reason"]
        confirmed = inputs["confirmed"]
        if end_reason not in END_REASONS - {"contract_completed"}:
            raise LeaseError("A supported early termination reason is required.")
        return self._close(
            lease_id,
            status="terminated",
            reason=end_reason,
            move_out_on=actual_move_out_on,
            confirmed=confirmed,
            expected_revision=expected_revision,
            expected_lease_revision=expected_lease_revision,
            idempotency_key=idempotency_key,
        )

    def create_termination_case(
        self,
        lease_id: str,
        command: TerminationCaseCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, TerminationCaseCommand):
            raise LeaseError("A valid termination request is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            if lease.status != "executed":
                raise LeaseConflictError(
                    "Only an executed lease can receive an early-termination request."
                )
            successor = tx.lease_successor(lease)
            if successor is not None and successor.status in {"executed", "ended", "terminated"}:
                raise LeaseConflictError(
                    "A signed successor already follows this lease. If it has not started and "
                    "was recorded in error, review its void action before requesting termination. "
                    "If it has started, use the lease that owns occupancy on the move-out date."
                )
            if any(
                item.status not in {"withdrawn", "declined", "completed"}
                for item in tx.termination_cases(lease_id)
            ):
                raise LeaseConflictError("The lease already has an open termination case.")
            _check_termination_end(lease, command.requested_termination_on)
            if command.notice_received_on > _property_today(tx, lease.space_id):
                raise LeaseError("Notice received cannot be in the future.")
            item = LeaseTerminationCase(
                id=str(uuid4()),
                lease_id=lease_id,
                status="requested",
                reason=command.reason,
                notice_received_on=command.notice_received_on,
                requested_termination_on=command.requested_termination_on,
                expected_move_out_on=command.expected_move_out_on,
                agreed_termination_on=None,
                accepted_on=None,
                completed_on=None,
                tenant_explanation=command.tenant_explanation,
                contract_clause_reference=command.contract_clause_reference,
                operator_notes=command.operator_notes,
                created_at=now,
                updated_at=now,
            )
            tx.insert_termination_case(item)
            tx.record_change(
                entity_type="lease_termination_case",
                entity_id=item.id,
                action="created",
                before=None,
                after=item.to_dict(),
                reason="early_termination_requested",
                correlation_id=correlation,
            )
            return item.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "create_termination_case",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="termination_case",
        )

    def list_termination_cases(self, lease_id: str) -> list[dict[str, object]]:
        if self.unit_of_work.lease_view(lease_id) is None:
            raise LeaseNotFoundError("Lease was not found.")
        return [
            _termination_view(*record)
            for record in self.unit_of_work.termination_case_views(lease_id)
        ]

    def add_termination_proposal(
        self,
        case_id: str,
        command: TerminationProposalCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, TerminationProposalCommand):
            raise LeaseError("A valid termination proposal is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            case = tx.termination_case(case_id)
            if case is None:
                raise KeyError
            lease = _required_lease(tx, case.lease_id)
            if lease.status != "executed":
                raise LeaseConflictError(
                    "Only an executed lease can receive termination proposals."
                )
            successor = tx.lease_successor(lease)
            if successor is not None and successor.status in {"executed", "ended", "terminated"}:
                raise LeaseConflictError(
                    "A signed successor already follows this lease. If it has not started and "
                    "was recorded in error, review its void action before recording proposals. "
                    "If it has started, use the lease that owns occupancy on the move-out date."
                )
            if case.status in {"withdrawn", "declined", "completed"}:
                raise LeaseConflictError("This termination case no longer accepts proposals.")
            _check_termination_end(
                lease, command.proposed_termination_on, command.rent_responsibility_ends_on
            )
            today = _property_today(tx, lease.space_id)
            proposals = tx.termination_proposals(case_id)
            for current in proposals:
                if current.status == "open":
                    countered = replace(current, status="countered", decided_on=today)
                    tx.replace_termination_proposal(countered)
                    tx.record_change(
                        entity_type="lease_termination_proposal",
                        entity_id=current.id,
                        action="countered",
                        before=current.to_dict(),
                        after=countered.to_dict(),
                        reason="termination_counterproposal_recorded",
                        correlation_id=correlation,
                    )
            proposal = LeaseTerminationProposal(
                id=str(uuid4()),
                termination_case_id=case_id,
                proposal_version=len(proposals) + 1,
                proposed_termination_on=command.proposed_termination_on,
                expected_move_out_on=command.expected_move_out_on,
                rent_responsibility_ends_on=command.rent_responsibility_ends_on,
                termination_fee_minor=command.termination_fee_minor,
                currency_code=command.currency_code,
                fee_waived=command.fee_waived,
                replacement_tenant_condition=command.replacement_tenant_condition,
                access_arrangement=command.access_arrangement,
                other_terms=command.other_terms,
                response_due_on=command.response_due_on,
                status="open",
                decided_on=None,
                created_at=now,
            )
            tx.insert_termination_proposal(proposal)
            updated_case = replace(
                case, status="accepted" if case.status == "accepted" else "proposed", updated_at=now
            )
            tx.replace_termination_case(updated_case)
            tx.record_change(
                entity_type="lease_termination_proposal",
                entity_id=proposal.id,
                action="created",
                before=None,
                after=proposal.to_dict(),
                reason="termination_proposal_recorded",
                correlation_id=correlation,
            )
            tx.record_change(
                entity_type="lease_termination_case",
                entity_id=case.id,
                action="status_changed",
                before=case.to_dict(),
                after=updated_case.to_dict(),
                reason="termination_proposal_recorded",
                correlation_id=correlation,
            )
            return case.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "add_termination_proposal",
                "termination_case",
                case_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="termination_case",
        )

    def accept_termination_proposal(
        self,
        case_id: str,
        proposal_id: str,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[AcceptTerminationProposalInputs],
    ) -> dict[str, object]:
        validate_keywords(AcceptTerminationProposalInputs, inputs)
        accepted_on = inputs["accepted_on"]
        confirmed = inputs["confirmed"]
        if confirmed is not True:
            raise LeaseError("Accepting a termination agreement requires explicit confirmation.")
        accepted = _date(accepted_on, "Acceptance date")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            case, lease = _case_for_acceptance(tx, case_id, accepted)
            proposals = tx.termination_proposals(case_id)
            proposal = next((item for item in proposals if item.id == proposal_id), None)
            if proposal is None:
                raise KeyError
            if proposal.status != "open":
                raise LeaseConflictError("Only an open proposal can be accepted.")
            _check_termination_end(
                lease, proposal.proposed_termination_on, proposal.rent_responsibility_ends_on
            )
            successor = tx.lease_successor(lease)
            if successor is not None and successor.status in {"executed", "ended", "terminated"}:
                raise LeaseConflictError(
                    "A signed successor already follows this lease. If it has not started and "
                    "was recorded in error, review its void action before accepting termination. "
                    "If it has started, use the lease that owns occupancy on the move-out date."
                )
            if case.status == "accepted":
                previous = next((item for item in proposals if item.status == "accepted"), None)
                if previous is None:
                    raise LeaseConflictError("The previous accepted agreement needs review.")
                self._retire_termination_proposal(
                    tx,
                    previous,
                    status="countered",
                    decided_on=previous.decided_on,
                    reason="termination_agreement_replaced",
                    correlation=correlation,
                )
            accepted_proposal = replace(proposal, status="accepted", decided_on=accepted)
            updated_case = replace(
                case,
                status="accepted",
                agreed_termination_on=proposal.proposed_termination_on,
                accepted_on=accepted,
                expected_move_out_on=proposal.expected_move_out_on,
                updated_at=now,
            )
            tx.replace_termination_proposal(accepted_proposal)
            tx.replace_termination_case(updated_case)
            tx.record_change(
                entity_type="lease_termination_proposal",
                entity_id=proposal.id,
                action="accepted",
                before=proposal.to_dict(),
                after=accepted_proposal.to_dict(),
                reason="termination_agreement_replaced"
                if case.status == "accepted"
                else "termination_agreement_accepted",
                correlation_id=correlation,
            )
            tx.record_change(
                entity_type="lease_termination_case",
                entity_id=case.id,
                action="accepted",
                before=case.to_dict(),
                after=updated_case.to_dict(),
                reason="termination_agreement_replaced"
                if case.status == "accepted"
                else "termination_agreement_accepted",
                correlation_id=correlation,
            )
            return case.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "accept_termination_proposal",
                "termination_case",
                case_id,
                expected_revision,
                idempotency_key,
                {"proposalId": proposal_id, "acceptedOn": accepted, "confirmed": confirmed},
            ),
            now=now,
            correlation=correlation,
            response_kind="termination_case",
        )

    def transition_termination_case(
        self,
        case_id: str,
        *,
        status: str,
        operator_notes: str | None = None,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if status not in {"under_review", "withdrawn", "declined", "withdraw_replacement"}:
            raise LeaseError("Unsupported termination-case transition.")
        notes = _optional(operator_notes, "Operator notes", 4000)
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            current = tx.termination_case(case_id)
            if current is None:
                raise KeyError
            lease = _required_lease(tx, current.lease_id)
            if lease.status != "executed":
                raise LeaseConflictError("Only an executed lease can change a termination case.")
            allowed = {
                "requested": {"under_review", "withdrawn", "declined"},
                "under_review": {"withdrawn", "declined"},
                "proposed": {"withdrawn", "declined"},
                "accepted": {"withdrawn", "withdraw_replacement"},
            }
            if status not in allowed.get(current.status, set()):
                raise LeaseConflictError("The termination case cannot make that transition.")
            if status == "withdraw_replacement":
                _validate_withdrawal(tx, case_id, notes)
                self._close_open_termination_proposals(
                    tx,
                    case_id,
                    status="withdrawn",
                    decided_on=_property_today(tx, lease.space_id),
                    reason=notes,
                    correlation=correlation,
                )
                updated = replace(current, updated_at=now)
                tx.replace_termination_case(updated)
                tx.record_change(
                    entity_type="lease_termination_case",
                    entity_id=case_id,
                    action="status_changed",
                    before=current.to_dict(),
                    after=updated.to_dict(),
                    reason=notes,
                    correlation_id=correlation,
                )
                return case_id
            rescinding = current.status == "accepted"
            reason = (
                "termination_agreement_rescinded" if rescinding else f"termination_case_{status}"
            )
            if rescinding:
                previous = _proposal_to_rescind(tx, case_id, notes)
                self._retire_termination_proposal(
                    tx,
                    previous,
                    status="withdrawn",
                    decided_on=previous.decided_on,
                    reason=reason,
                    correlation=correlation,
                )
            updated = replace(
                current,
                status=status,
                updated_at=now,
            )
            tx.replace_termination_case(updated)
            if status in {"withdrawn", "declined"}:
                self._close_open_termination_proposals(
                    tx,
                    current.id,
                    status="withdrawn" if status == "withdrawn" else "rejected",
                    decided_on=_property_today(tx, lease.space_id),
                    reason=reason,
                    correlation=correlation,
                )
            tx.record_change(
                entity_type="lease_termination_case",
                entity_id=case_id,
                action="status_changed",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason=notes or reason,
                correlation_id=correlation,
            )
            return case_id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "transition_termination_case",
                "termination_case",
                case_id,
                expected_revision,
                idempotency_key,
                {
                    "status": status,
                    "operatorNotes": notes,
                    "notesSupplied": operator_notes is not None,
                },
            ),
            now=now,
            correlation=correlation,
            response_kind="termination_case",
        )

    def complete_termination_case(
        self,
        case_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[MoveOutInputs],
    ) -> dict[str, object]:
        validate_keywords(MoveOutInputs, inputs)
        actual_move_out_on = inputs["actual_move_out_on"]
        confirmed = inputs["confirmed"]
        _timeline_concurrency(expected_revision, idempotency_key)
        _timeline_concurrency(expected_lease_revision, idempotency_key)
        record = self.unit_of_work.termination_case_view(case_id)
        if record is None:
            raise LeaseNotFoundError("Termination case was not found.")
        case = record[0]
        # `_close` checks the recorded source operation before inspecting the
        # lease/case lifecycle, so an interrupted completion can replay even
        # though this case is now completed.
        return self._close(
            case.lease_id,
            status="terminated",
            reason=termination_end_reason(case.reason),
            move_out_on=actual_move_out_on,
            confirmed=confirmed,
            termination_case_id=case_id,
            expected_revision=expected_revision,
            expected_lease_revision=expected_lease_revision,
            idempotency_key=idempotency_key,
        )

    def void(
        self,
        lease_id: str,
        *,
        confirmed: bool,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        _timeline_concurrency(expected_revision, idempotency_key)
        if confirmed is not True:
            raise LeaseError("Voiding a lease requires explicit confirmation.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> tuple[str, dict[str, object] | None]:
            lease = _required_lease(tx, lease_id)
            if lease.status == "draft":
                updated = replace(lease, status="void", updated_at=now)
                tx.replace_lease(updated)
                tx.record_change(
                    entity_type="lease",
                    entity_id=lease.id,
                    action="voided",
                    before=lease.to_dict(),
                    after=updated.to_dict(),
                    reason="lease_voided",
                    correlation_id=correlation,
                )
                return lease.id, None
            today, cases = self._validate_signed_void(tx, lease)
            periods, owned = _void_occupancy(tx, lease)
            cancelled = replace(owned, record_state="cancelled", cancelled_at=now)
            superseded = [
                item
                for item in periods
                if item.record_state == "superseded" and item.superseded_by_id == owned.id
            ]
            restored_pairs: list[tuple[SpaceOccupancyPeriod, SpaceOccupancyPeriod]] = []
            if superseded:
                for item in superseded:
                    restored_pairs.append(
                        (item, replace(item, record_state="valid", superseded_by_id=None))
                    )
            else:
                predecessor = next(
                    (
                        item
                        for item in periods
                        if item.record_state == "valid" and item.ends_on == owned.starts_on
                    ),
                    None,
                )
                if predecessor is not None:
                    if (
                        predecessor.source_kind == "lease"
                        and predecessor.occupancy_status == "occupied"
                        and predecessor.source_id is not None
                    ):
                        prior_lease = tx.lease(predecessor.source_id)
                        if prior_lease is not None and prior_lease.status in {
                            "ended",
                            "terminated",
                        }:
                            raise LeaseConflictError(
                                "Cannot reopen occupancy for an already closed lease."
                            )
                    restored_pairs.append(
                        (predecessor, replace(predecessor, ends_on=None, ended_at=None))
                    )
            operation = self._apply_lease_timeline(
                tx,
                lease,
                "void",
                now,
                correlation,
                replacements=(cancelled, *(after for _, after in restored_pairs)),
                inserts=(),
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                request_context={"confirmed": confirmed},
                authorized_replacement_ids=frozenset(before.id for before, _ in restored_pairs),
            )
            for before_period, after_period in restored_pairs:
                tx.record_change(
                    entity_type="space_occupancy",
                    entity_id=before_period.id,
                    action="reopened",
                    before=before_period.to_dict(),
                    after=after_period.to_dict(),
                    reason="lease_voided",
                    correlation_id=correlation,
                )
            self._withdraw_pending_terminations(
                tx, cases, today=today, now=now, reason="lease_voided", correlation=correlation
            )
            updated = replace(lease, status="void", updated_at=now)
            tx.replace_lease(updated)
            tx.record_change(
                entity_type="space_occupancy",
                entity_id=owned.id,
                action="cancelled",
                before=owned.to_dict(),
                after=cancelled.to_dict(),
                reason="lease_voided",
                correlation_id=correlation,
            )
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action="voided",
                before=lease.to_dict(),
                after=updated.to_dict(),
                reason="lease_voided",
                correlation_id=correlation,
            )
            return lease.id, operation

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "void",
                "lease",
                lease_id,
                expected_lease_revision,
                idempotency_key,
                {"confirmed": confirmed, "expectedSpaceRevision": expected_revision},
            ),
            now=now,
            correlation=correlation,
            response_kind="timeline",
        )

    def correct_start_date(
        self,
        lease_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[CorrectStartDateInputs],
    ) -> dict[str, object]:
        validate_keywords(CorrectStartDateInputs, inputs)
        contract_starts_on = inputs["contract_starts_on"]
        occupancy_starts_on = inputs.get("occupancy_starts_on", None)
        reason = inputs["reason"]
        _timeline_concurrency(expected_revision, idempotency_key)
        new_start = _date(contract_starts_on, "Contract start date")
        explicit_occ = (
            _date(occupancy_starts_on, "Occupancy start date")
            if occupancy_starts_on is not None
            else None
        )
        reason_text = _text(reason, "Correction reason", 1000)
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> tuple[str, dict[str, object] | None]:
            lease = _required_lease(tx, lease_id)
            _require_correctable_start(tx, lease)
            new_occ = (
                explicit_occ
                if explicit_occ is not None
                else (
                    new_start
                    if lease.occupancy_starts_on == lease.contract_starts_on
                    else lease.occupancy_starts_on
                )
            )
            terms = _corrected_start_terms(tx, lease, new_start, new_occ)
            old_start = lease.contract_starts_on
            old_occ = lease.occupancy_starts_on
            space = tx.space(lease.space_id)
            if space is None:
                raise LeaseConflictError("Lease space was not found.")
            if new_occ == old_occ and space.status_revision != expected_revision:
                raise LeaseConflictError(
                    "Space occupancy timeline revision is stale.",
                )
            if new_start == old_start and new_occ == old_occ:
                return _UnchangedLease(lease.id)

            periods = tx.occupancy_periods(lease.space_id)
            _require_independent_start(tx, lease, periods, old_occ)

            _validate_corrected_termination_dates(tx, lease, new_start, new_occ)
            operation: dict[str, object] | None = None
            occ_audits: list[tuple[SpaceOccupancyPeriod, SpaceOccupancyPeriod]] = []
            if new_occ != old_occ:
                replacements, authorized = _occupancy_replacements(
                    periods, lease, new_occ, occ_audits, now=now
                )
                operation = self._apply_lease_timeline(
                    tx,
                    lease,
                    "correct_start_date",
                    now,
                    correlation,
                    replacements=tuple(replacements),
                    inserts=(),
                    expected_revision=expected_revision,
                    idempotency_key=idempotency_key,
                    request_context={
                        "contractStartsOn": new_start,
                        "occupancyStartsOn": new_occ,
                        "reason": reason_text,
                    },
                    authorized_replacement_ids=frozenset(authorized),
                )

            updated_lease = replace(
                lease,
                contract_starts_on=new_start,
                occupancy_starts_on=new_occ,
                updated_at=now,
            )
            updated_participants = _corrected_participants(tx, lease, updated_lease)
            tx.replace_lease(updated_lease)
            if terms[0].effective_on != new_start:
                updated_term = replace(terms[0], effective_on=new_start)
                tx.replace_term(updated_term)
                tx.record_change(
                    entity_type="lease_term",
                    entity_id=updated_term.id,
                    action="updated",
                    before=terms[0].to_dict(),
                    after=updated_term.to_dict(),
                    reason=reason_text,
                    correlation_id=correlation,
                )
            for old_participant, updated_participant in updated_participants:
                tx.replace_participant(updated_participant)
                tx.record_change(
                    entity_type="lease_participant",
                    entity_id=updated_participant.id,
                    action="updated",
                    before=old_participant.to_dict(),
                    after=updated_participant.to_dict(),
                    reason=reason_text,
                    correlation_id=correlation,
                )
            for old_period, updated_period in occ_audits:
                tx.record_change(
                    entity_type="space_occupancy",
                    entity_id=updated_period.id,
                    action="corrected",
                    before=old_period.to_dict(),
                    after=updated_period.to_dict(),
                    reason=reason_text,
                    correlation_id=correlation,
                )
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action="start_date_corrected",
                before=lease.to_dict(),
                after=updated_lease.to_dict(),
                reason=reason_text,
                correlation_id=correlation,
            )
            return lease.id, operation

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "correct_start_date",
                "lease",
                lease_id,
                expected_lease_revision,
                idempotency_key,
                {
                    "contractStartsOn": new_start,
                    "occupancyStartsOn": explicit_occ,
                    "reason": reason_text,
                    "expectedSpaceRevision": expected_revision,
                },
            ),
            now=now,
            correlation=correlation,
            response_kind="timeline",
        )

    def add_renewal_option(
        self,
        lease_id: str,
        command: RenewalCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        if not isinstance(command, RenewalCommand):
            raise LeaseError("A valid renewal option is required.")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            if lease.status not in {"executed", "ended"}:
                raise LeaseError("Renewal options require an executed or ended lease.")
            item = LeaseRenewalOption(
                str(uuid4()),
                lease.id,
                "open",
                command.proposed_starts_on,
                command.proposed_ends_on,
                command.notice_due_on,
                command.response_due_on,
                None,
                command.notes,
                now,
                now,
            )
            tx.insert_renewal_option(item)
            tx.record_change(
                entity_type="lease_renewal_option",
                entity_id=item.id,
                action="created",
                before=None,
                after=item.to_dict(),
                reason="lease_renewal_recorded",
                correlation_id=correlation,
            )
            return lease.id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "add_renewal_option",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                asdict(command),
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def decide_renewal_option(
        self,
        lease_id: str,
        option_id: str,
        *,
        expected_revision: int,
        idempotency_key: str,
        **inputs: Unpack[DecideRenewalOptionInputs],
    ) -> dict[str, object]:
        validate_keywords(DecideRenewalOptionInputs, inputs)
        status = inputs["status"]
        decided_on = inputs["decided_on"]
        notes = inputs.get("notes", None)
        correct_decision = inputs.get("correct_decision", False)
        if status not in RENEWAL_STATUSES - {"open"}:
            raise LeaseError("A supported renewal decision is required.")
        decision_date = _date(decided_on, "Renewal decision date")
        normalized_notes = normalize_renewal_decision_notes(notes)
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            if lease.status not in {"executed", "ended"}:
                raise LeaseConflictError("Renewal options require an executed or ended lease.")
            if decision_date > _property_today(tx, lease.space_id):
                raise LeaseError("The renewal decision date cannot be in the future.")
            current = next(
                (item for item in tx.renewal_options(lease_id) if item.id == option_id), None
            )
            if current is None:
                raise KeyError
            if correct_decision:
                if current.status == "open":
                    raise LeaseConflictError("Record a decision before correcting it.")
                successor = tx.lease_successor(lease)
                if successor and tx.lease_origin(successor.id)[1] == option_id:
                    raise LeaseConflictError(
                        "Resolve the linked successor before correcting this decision."
                    )
            elif current.status != "open":
                raise LeaseConflictError("The renewal option has already been decided.")
            updated = replace(
                current,
                status=status,
                decided_on=decision_date,
                updated_at=now,
            )
            tx.replace_renewal_option(updated)
            tx.record_change(
                entity_type="lease_renewal_option",
                entity_id=option_id,
                action="status_changed",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="lease_renewal_decision_corrected"
                if correct_decision
                else "lease_renewal_decided",
                correlation_id=correlation,
            )
            return lease_id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "decide_renewal_option",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                {
                    "optionId": option_id,
                    "status": status,
                    "decidedOn": decision_date,
                    "notes": normalized_notes,
                    "notesSupplied": notes is not None,
                    **({"correctDecision": True} if correct_decision else {}),
                },
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    def update_renewal_option(
        self,
        lease_id: str,
        option_id: str,
        command: RenewalPatchCommand,
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> str:
            lease = _required_lease(tx, lease_id)
            if lease.status not in {"executed", "ended"}:
                raise LeaseConflictError("Renewal options require an executed or ended lease.")
            current = next(
                (item for item in tx.renewal_options(lease_id) if item.id == option_id), None
            )
            if current is None:
                raise KeyError
            if current.status != "open":
                raise LeaseConflictError("Only an open renewal option can be edited.")
            values = {field: getattr(current, field) for field in command.supplied_fields}
            for field in command.supplied_fields:
                value = getattr(command, field)
                values[field] = (
                    _optional(value, "Renewal notes", 2000)
                    if field == "notes"
                    else (None if value is None else _date(value, field.replace("_", " ").title()))
                )
            updated = replace(current, **values, updated_at=now)
            if updated.proposed_starts_on is None:
                raise LeaseError("Proposed start date is required.")
            if (
                updated.proposed_ends_on is not None
                and updated.proposed_ends_on <= updated.proposed_starts_on
            ):
                raise LeaseError("Proposed end date must follow its start date.")
            if replace(updated, updated_at=current.updated_at) == current:
                return _UnchangedLease(lease_id)
            tx.replace_renewal_option(updated)
            tx.record_change(
                entity_type="lease_renewal_option",
                entity_id=option_id,
                action="updated",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="lease_renewal_updated",
                correlation_id=correlation,
            )
            return lease_id

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "update_renewal_option",
                "lease",
                lease_id,
                expected_revision,
                idempotency_key,
                {"optionId": option_id, "command": _command_fields(command)},
            ),
            now=now,
            correlation=correlation,
            response_kind="lease",
        )

    @staticmethod
    def _retire_termination_proposal(
        tx: LeaseTransaction,
        proposal: LeaseTerminationProposal,
        **inputs: Unpack[RetireTerminationProposalInputs],
    ) -> None:
        validate_keywords(RetireTerminationProposalInputs, inputs)
        status = inputs["status"]
        decided_on = inputs["decided_on"]
        reason = inputs["reason"]
        correlation = inputs["correlation"]
        updated = replace(proposal, status=status, decided_on=decided_on)
        tx.replace_termination_proposal(updated)
        tx.record_change(
            entity_type="lease_termination_proposal",
            entity_id=proposal.id,
            action=status,
            before=proposal.to_dict(),
            after=updated.to_dict(),
            reason=reason,
            correlation_id=correlation,
        )

    def _close_open_termination_proposals(
        self,
        tx: LeaseTransaction,
        case_id: str,
        **inputs: Unpack[CloseOpenTerminationProposalsInputs],
    ) -> None:
        validate_keywords(CloseOpenTerminationProposalsInputs, inputs)
        status = inputs["status"]
        decided_on = inputs["decided_on"]
        reason = inputs["reason"]
        correlation = inputs["correlation"]
        for proposal in tx.termination_proposals(case_id):
            if proposal.status == "open":
                self._retire_termination_proposal(
                    tx,
                    proposal,
                    status=status,
                    decided_on=decided_on,
                    reason=reason,
                    correlation=correlation,
                )

    def _withdraw_pending_terminations(
        self, tx, cases, **inputs: Unpack[WithdrawPendingTerminationsInputs]
    ):
        validate_keywords(WithdrawPendingTerminationsInputs, inputs)
        today = inputs["today"]
        now = inputs["now"]
        reason = inputs["reason"]
        correlation = inputs["correlation"]
        for case in cases:
            if case.status not in {"requested", "under_review", "proposed"}:
                continue
            closed = replace(case, status="withdrawn", updated_at=now)
            tx.replace_termination_case(closed)
            self._close_open_termination_proposals(
                tx,
                case.id,
                status="withdrawn",
                decided_on=today,
                reason=reason,
                correlation=correlation,
            )
            tx.record_change(
                entity_type="lease_termination_case",
                entity_id=case.id,
                action="status_changed",
                before=case.to_dict(),
                after=closed.to_dict(),
                reason=reason,
                correlation_id=correlation,
            )

    @staticmethod
    def _move_out_correction_periods(tx, lease, periods, *, dependencies=None):
        vacancy_on = (
            tx.early_move_out_on(lease.id)
            if lease.status == "executed"
            else lease.actual_move_out_on
        )
        if lease.status not in {"executed", "ended", "terminated"} or vacancy_on is None:
            raise LeaseConflictError("Record a move-out before correcting its date.")
        occupied = next(
            (
                period
                for period in periods
                if period.source_kind == "lease"
                and period.source_id == lease.id
                and period.record_state == "valid"
                and period.occupancy_status == "occupied"
                and period.ends_on == vacancy_on
            ),
            None,
        )
        vacant = next(
            (
                period
                for period in periods
                if period.source_kind == "lease"
                and period.source_id == lease.id
                and period.record_state == "valid"
                and period.occupancy_status == "vacant"
                and period.starts_on == vacancy_on
                and period.ends_on is None
            ),
            None,
        )
        if occupied is None or vacant is None:
            raise LeaseConflictError(
                "Review later occupancy or changes to the recorded vacancy before correcting move-out."
            )
        if "post_move_out" in tx.finalized_inspection_report_kinds(lease.id):
            raise LeaseConflictError("A finalized move-out inspection needs reconciliation first.")
        if dependencies is None:
            dependencies = tx.move_out_financial_dependencies(lease.id)
        if dependencies:
            raise LeaseConflictError(
                "Reconcile the financial records linked to this move-out before correcting the date."
            )
        return occupied, vacant

    def correct_move_out(
        self,
        lease_id: str,
        *,
        expected_revision: int,
        expected_lease_revision: int,
        idempotency_key: str,
        **inputs: Unpack[CorrectMoveOutInputs],
    ) -> dict[str, object]:
        validate_keywords(CorrectMoveOutInputs, inputs)
        actual_move_out_on = inputs["actual_move_out_on"]
        reason = inputs["reason"]
        confirmed = inputs["confirmed"]
        _timeline_concurrency(expected_revision, idempotency_key)
        if confirmed is not True:
            raise LeaseError("Explicit move-out correction confirmation is required.")
        new_date = (
            _date(actual_move_out_on, "First vacant day")
            if actual_move_out_on is not None
            else None
        )
        correction_reason = _text(reason, "Correction reason", 1000)
        correlation, now = str(uuid4()), _now()
        payload = {
            "actualMoveOutOn": new_date,
            "reason": correction_reason,
            "confirmed": confirmed,
            "expectedSpaceRevision": expected_revision,
        }

        def write(tx: LeaseTransaction):
            lease = _required_lease(tx, lease_id)
            occupied, vacant = self._move_out_correction_periods(
                tx, lease, tx.occupancy_periods(lease.space_id)
            )
            _validate_corrected_move_out(tx, lease, new_date, occupied, vacant)
            case = None
            if lease.status == "terminated":
                case = next(
                    (item for item in tx.termination_cases(lease.id) if item.status == "completed"),
                    None,
                )
                if case is None or case.completed_on != lease.actual_move_out_on:
                    raise LeaseConflictError(
                        "Review the completed termination record before correcting move-out."
                    )
            replacements = (
                replace(
                    occupied,
                    ends_on=new_date,
                    ended_at=None if new_date is None else occupied.ended_at,
                ),
                replace(vacant, record_state="cancelled", cancelled_at=now)
                if new_date is None
                else replace(vacant, starts_on=new_date),
            )
            operation = self._apply_lease_timeline(
                tx,
                lease,
                "correct_move_out",
                now,
                correlation,
                # Retire the open vacancy before reopening the occupied period.
                replacements=replacements[::-1] if new_date is None else replacements,
                inserts=(),
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                request_context=payload,
            )
            for before, after in zip((occupied, vacant), replacements, strict=True):
                tx.record_change(
                    entity_type="space_occupancy",
                    entity_id=before.id,
                    action="corrected",
                    before=before.to_dict(),
                    after=after.to_dict(),
                    reason=correction_reason,
                    correlation_id=correlation,
                )
            if case is not None:
                updated_case = replace(case, completed_on=new_date, updated_at=now)
                tx.replace_termination_case(updated_case)
                tx.record_change(
                    entity_type="lease_termination_case",
                    entity_id=case.id,
                    action="move_out_corrected",
                    before=case.to_dict(),
                    after=updated_case.to_dict(),
                    reason=correction_reason,
                    correlation_id=correlation,
                )
            updated = replace(
                lease,
                actual_move_out_on=new_date if lease.status != "executed" else None,
                updated_at=now,
            )
            tx.replace_lease(updated)
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action="move_out_corrected",
                before=lease.to_dict(),
                after=updated.to_dict(),
                reason=correction_reason,
                correlation_id=correlation,
            )
            return lease.id, operation

        return self._command_write(
            write,
            LeaseCommandIdentity(
                "correct_move_out",
                "lease",
                lease_id,
                expected_lease_revision,
                idempotency_key,
                payload,
            ),
            now=now,
            correlation=correlation,
            response_kind="timeline",
        )

    def _close(self, lease_id: str, **inputs: Unpack[CloseInputs]) -> dict[str, object]:
        validate_keywords(CloseInputs, inputs)
        status = inputs["status"]
        reason = inputs["reason"]
        move_out_on = inputs["move_out_on"]
        confirmed = inputs["confirmed"]
        termination_case_id = inputs.get("termination_case_id", None)
        expected_revision = inputs["expected_revision"]
        expected_lease_revision = inputs["expected_lease_revision"]
        idempotency_key = inputs["idempotency_key"]
        _timeline_concurrency(expected_revision, idempotency_key)
        if confirmed is not True:
            raise LeaseError("Explicit move-out confirmation is required.")
        move_out = _date(move_out_on, "Actual move-out date")
        correlation, now = str(uuid4()), _now()

        def write(tx: LeaseTransaction) -> tuple[str, dict[str, object]]:
            lease, today, recorded_move_out, cases = _lease_for_closure(
                tx, lease_id, move_out, status
            )
            _validate_close_date(lease, status, recorded_move_out, move_out, today)
            accepted_case = _accepted_termination(cases, status, termination_case_id, reason)
            if move_out <= lease.occupancy_starts_on:
                raise LeaseError("Actual move-out must follow occupancy start.")
            periods, owned = _closing_occupancy(tx, lease, move_out, recorded_move_out)
            replacements = ()
            inserts = ()
            if recorded_move_out is None:
                ended = replace(owned, ends_on=move_out, ended_at=now)
                vacant = SpaceOccupancyPeriod(
                    str(uuid4()),
                    lease.space_id,
                    "vacant",
                    move_out,
                    None,
                    "valid",
                    None,
                    "lease",
                    lease.id,
                    "Vacant after early move-out"
                    if status == "early_move_out"
                    else f"Vacant after {status} lease",
                    now,
                    None,
                    None,
                )
                replacements, inserts = (ended,), (vacant,)
            operation = self._apply_lease_timeline(
                tx,
                lease,
                status,
                now,
                correlation,
                replacements=replacements,
                inserts=inserts,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                request_context={
                    "actualMoveOutOn": move_out,
                    "endReason": reason,
                    "terminationCaseId": termination_case_id,
                },
            )
            updated = lease
            if status != "early_move_out":
                updated = replace(
                    lease,
                    status=status,
                    actual_move_out_on=move_out,
                    end_reason=reason,
                    updated_at=now,
                )
                tx.replace_lease(updated)
            if status == "terminated":
                case = accepted_case
                completed = replace(case, status="completed", completed_on=move_out, updated_at=now)
                tx.replace_termination_case(completed)
                self._close_open_termination_proposals(
                    tx,
                    case.id,
                    status="withdrawn",
                    decided_on=today,
                    reason="lease_terminated",
                    correlation=correlation,
                )
                tx.record_change(
                    entity_type="lease_termination_case",
                    entity_id=case.id,
                    action="completed",
                    before=case.to_dict(),
                    after=completed.to_dict(),
                    reason="lease_terminated",
                    correlation_id=correlation,
                )
            elif status == "ended":
                self._withdraw_pending_terminations(
                    tx, cases, today=today, now=now, reason="lease_ended", correlation=correlation
                )
            if recorded_move_out is None:
                tx.record_change(
                    entity_type="space_occupancy",
                    entity_id=ended.id,
                    action="ended",
                    before=owned.to_dict(),
                    after=ended.to_dict(),
                    reason=f"lease_{status}",
                    correlation_id=correlation,
                )
                tx.record_change(
                    entity_type="space_occupancy",
                    entity_id=vacant.id,
                    action="created",
                    before=None,
                    after=vacant.to_dict(),
                    reason=f"lease_{status}",
                    correlation_id=correlation,
                )
            tx.record_change(
                entity_type="lease",
                entity_id=lease.id,
                action=status,
                before=lease.to_dict(),
                after=updated.to_dict(),
                reason=f"lease_{status}",
                correlation_id=correlation,
            )
            return lease.id, operation

        return self._command_write(
            write,
            LeaseCommandIdentity(
                ("complete_termination_case" if termination_case_id else status),
                "lease",
                lease_id,
                expected_lease_revision,
                idempotency_key,
                {
                    "actualMoveOutOn": move_out,
                    "endReason": reason,
                    "terminationCaseId": termination_case_id,
                    "confirmed": confirmed,
                    "expectedSpaceRevision": expected_revision,
                },
            ),
            now=now,
            correlation=correlation,
            response_kind="timeline",
        )

    def _participant(
        self,
        tx: LeaseTransaction,
        lease: Lease,
        command: ParticipantCommand,
        now: str,
        participant_id: str | None = None,
    ) -> LeaseParticipant:
        if not tx.tenant_profile_active(command.tenant_party_id):
            raise LeaseConflictError("Lease participants require active tenant profiles.")
        starts_on = command.starts_on or lease.contract_starts_on
        ends_on = command.ends_on or lease.contract_ends_on
        _participant_range(lease, starts_on, ends_on)
        return LeaseParticipant(
            participant_id or str(uuid4()),
            lease.id,
            command.tenant_party_id,
            command.participant_role,
            starts_on,
            ends_on,
            command.notes,
            now,
            now,
        )

    @staticmethod
    def _starting_occupancy(tx: LeaseTransaction, lease: Lease) -> SpaceOccupancyPeriod:
        periods = tx.occupancy_periods(lease.space_id)
        start = lease.occupancy_starts_on
        if any(item.record_state == "valid" and item.starts_on > start for item in periods):
            raise LeaseConflictError(
                "A current or scheduled occupancy transition conflicts with this lease."
            )
        active = next(
            (
                item
                for item in periods
                if item.record_state == "valid"
                and item.starts_on <= start
                and (item.ends_on is None or item.ends_on > start)
            ),
            None,
        )
        if active is None:
            raise LeaseConflictError("The space occupancy timeline is incomplete.")
        predecessor_id, option_id = tx.lease_origin(lease.id)
        if predecessor_id and option_id:
            predecessor = _required_lease(tx, predecessor_id)
            if (
                active.source_kind == "lease"
                and active.source_id == predecessor_id
                and active.occupancy_status == "occupied"
            ):
                LeaseService._validate_continuous_renewal(tx, lease, predecessor)
                return active
            if (
                active.occupancy_status != "vacant"
                or predecessor.actual_move_out_on is None
                or predecessor.actual_move_out_on > start
            ):
                raise LeaseConflictError(
                    "The linked renewal requires the prior lease’s occupancy or a recorded "
                    "vacancy after its move-out. Review the rental’s occupancy history."
                )
        if active.source_kind != "manual":
            prior_lease = (
                tx.lease(active.source_id)
                if active.source_kind == "lease" and active.source_id
                else None
            )
            reusable_vacancy = (
                active.occupancy_status == "vacant"
                and prior_lease is not None
                and prior_lease.status in {"ended", "terminated"}
            )
            if (
                active.occupancy_status == "vacant"
                and prior_lease is not None
                and prior_lease.status == "executed"
            ):
                raise LeaseConflictError(
                    "Move-out is recorded, but the prior lease is still active. "
                    "End or complete termination of the prior lease before signing."
                )
            if not reusable_vacancy:
                raise LeaseConflictError("Another source owns the space occupancy timeline.")
        return active

    @staticmethod
    def _validate_continuous_renewal(
        tx: LeaseTransaction, lease: Lease, predecessor: Lease
    ) -> None:
        start = lease.occupancy_starts_on
        continuing_roles = {"primary_tenant", "co_tenant", "business_signatory"}
        prior_tenants = {
            participant.tenant_party_id
            for participant in tx.participants(predecessor.id)
            if participant.participant_role in continuing_roles
            and participant.starts_on < start
            and (participant.ends_on is None or participant.ends_on >= start)
        }
        continued = any(
            participant.tenant_party_id in prior_tenants
            and participant.participant_role in continuing_roles
            and _active_on(participant.starts_on, participant.ends_on, start)
            for participant in tx.participants(lease.id)
        )
        if predecessor.status != "executed":
            raise LeaseConflictError("Review the prior lease and its recorded occupancy.")
        if any(case.status == "accepted" for case in tx.termination_cases(predecessor.id)):
            raise LeaseConflictError("Resolve the prior lease’s accepted termination first.")
        if predecessor.contract_ends_on is None:
            raise LeaseConflictError(
                "The prior lease has no fixed end date. Review its agreement and occupancy "
                "before recording a successor."
            )
        if predecessor.contract_ends_on != start or lease.contract_starts_on != start:
            raise LeaseConflictError(
                "For continuous occupancy, the contract and occupancy must start the day "
                "after the prior lease’s last covered day."
            )
        if not continued:
            raise LeaseConflictError(
                "A continuous renewal requires at least one continuing tenant or business signatory."
            )

    @staticmethod
    def _is_reusable_ended_lease_vacancy(
        tx: LeaseTransaction, active: SpaceOccupancyPeriod
    ) -> bool:
        prior_lease = (
            tx.lease(active.source_id)
            if active.source_kind == "lease" and active.source_id
            else None
        )
        return (
            active.occupancy_status == "vacant"
            and prior_lease is not None
            and prior_lease.status in {"ended", "terminated"}
        )

    @staticmethod
    def _existing_occupancy(
        tx: LeaseTransaction, lease: Lease, today: str
    ) -> tuple[SpaceOccupancyPeriod, ...]:
        if tx.lease_origin(lease.id)[1] is not None:
            return (LeaseService._starting_occupancy(tx, lease),)

        start = lease.occupancy_starts_on
        periods = [
            item for item in tx.occupancy_periods(lease.space_id) if item.record_state == "valid"
        ]
        active = next(
            (item for item in periods if _active_on(item.starts_on, item.ends_on, start)), None
        )
        later = sorted(
            (item for item in periods if item.starts_on > start), key=lambda item: item.starts_on
        )
        if later:
            # A sole current manual record can confirm the same tenancy after an
            # unrecorded stretch. Never replace a recorded vacancy or another tenancy.
            current = later[-1]
            earlier = ((active,) if active is not None else ()) + tuple(later[:-1])
            if (
                current.source_kind == "manual"
                and current.starts_on <= today
                and current.ends_on is None
            ):
                if not earlier and current.occupancy_status in {"unknown", "occupied"}:
                    return (current,)
                if (
                    len(earlier) == 1
                    and earlier[0].source_kind == "manual"
                    and earlier[0].occupancy_status == "unknown"
                    and earlier[0].ends_on == current.starts_on
                    and current.occupancy_status == "occupied"
                ):
                    return (*earlier, current)
            raise LeaseConflictError(
                "An occupancy transition after move-in needs review on the rental."
            )
        if active is not None and (
            active.ends_on is not None
            or (
                not LeaseService._is_reusable_ended_lease_vacancy(tx, active)
                and (active.source_kind != "manual" or active.occupancy_status == "vacant")
            )
        ):
            raise LeaseConflictError(
                "The recorded occupancy conflicts with this move-in. Review the rental's occupancy history."
            )
        return (active,) if active is not None else ()

    def _begin_lease_occupancy(
        self, tx: LeaseTransaction, lease: Lease, **inputs: Unpack[BeginLeaseOccupancyInputs]
    ) -> tuple[SpaceOccupancyPeriod, dict[str, object]]:
        validate_keywords(BeginLeaseOccupancyInputs, inputs)
        now = inputs["now"]
        correlation = inputs["correlation"]
        expected_revision = inputs["expected_revision"]
        idempotency_key = inputs["idempotency_key"]
        request_context = inputs["request_context"]
        record_existing = inputs.get("record_existing", False)
        start = lease.occupancy_starts_on
        if record_existing:
            affected = self._existing_occupancy(tx, lease, _property_today(tx, lease.space_id))
        else:
            active = self._starting_occupancy(tx, lease)
            affected = (active,) if active is not None else ()
        period = SpaceOccupancyPeriod(
            str(uuid4()),
            lease.space_id,
            "occupied",
            start,
            None,
            "valid",
            None,
            "lease",
            lease.id,
            "Occupied under executed lease",
            now,
            None,
            None,
        )
        replacements = tuple(
            replace(item, record_state="superseded", superseded_by_id=period.id, ended_at=now)
            if item.starts_on >= start
            else replace(item, ends_on=start, ended_at=now)
            for item in affected
        )
        operation = self._apply_lease_timeline(
            tx,
            lease,
            "execute",
            now,
            correlation,
            replacements=replacements,
            inserts=(period,),
            expected_revision=expected_revision,
            idempotency_key=idempotency_key,
            request_context=request_context,
            authorized_replacement_ids=frozenset(item.id for item in affected),
        )
        for before, after in zip(affected, replacements, strict=True):
            tx.record_change(
                entity_type="space_occupancy",
                entity_id=before.id,
                action="superseded" if after.record_state == "superseded" else "ended",
                before=before.to_dict(),
                after=after.to_dict(),
                reason="existing_lease_recorded" if record_existing else "lease_executed",
                correlation_id=correlation,
            )
        return period, operation

    @staticmethod
    def _settled_void_activity_sources(
        tx: LeaseTransaction, lease_id: str, *, dependencies: list[str] | None = None
    ) -> list[str]:
        deps = (
            tx.move_out_financial_dependencies(lease_id) if dependencies is None else dependencies
        )
        sources: list[str] = []
        if (
            tx.has_rent_expectations(lease_id)
            or "rent_charges" in deps
            or "rent_receipts" in deps
            or "scheduled_checks" in deps
        ):
            sources.append("rent")
        if {"deposit_receipts", "deposit_settlements", "deposit_transfers"}.intersection(deps):
            sources.append("deposit")
        if not sources and tx.has_active_financial_activity(lease_id):
            sources.extend(("rent", "deposit"))
        if tx.finalized_inspection_report_kinds(lease_id):
            sources.append("inspections")
        return sources

    @classmethod
    def _has_settled_void_activity(cls, tx: LeaseTransaction, lease_id: str) -> bool:
        return bool(cls._settled_void_activity_sources(tx, lease_id))

    @staticmethod
    def _apply_lease_timeline(
        tx: LeaseTransaction,
        lease: Lease,
        action: str,
        now: str,
        correlation: str,
        **inputs: Unpack[ApplyLeaseTimelineInputs],
    ) -> dict[str, object]:
        """Commit a complete lease-owned timeline change through portfolio.

        Portfolio derives the fingerprint from this complete typed change set.
        """
        validate_keywords(ApplyLeaseTimelineInputs, inputs)
        replacements = inputs["replacements"]
        inserts = inputs["inserts"]
        expected_revision = inputs["expected_revision"]
        idempotency_key = inputs["idempotency_key"]
        request_context = inputs["request_context"]
        authorized_replacement_ids = inputs.get("authorized_replacement_ids", frozenset())
        space = tx.space(lease.space_id)
        if space is None:
            raise LeaseConflictError("The lease space was not found.")
        return tx.apply_source_timeline(
            SourceTimelineChangeSet(
                space_id=lease.space_id,
                replacements=replacements,
                inserts=inserts,
                source_kind="lease",
                source_id=lease.id,
                action=action,
                expected_revision=expected_revision,
                idempotency_key=idempotency_key,
                correlation_id=correlation,
                committed_at=now,
                request_context=request_context,
                authorized_replacement_ids=authorized_replacement_ids,
            )
        )

    @staticmethod
    def _with_source_operation(
        lease: dict[str, object], operation: dict[str, object]
    ) -> dict[str, object]:
        return {**lease, "revision": operation["revision"], "operationId": operation["operationId"]}

    def _store_source_response(
        self,
        tx: LeaseTransaction,
        lease_id: str,
        operation: dict[str, object],
    ) -> dict[str, object]:
        snapshot = tx.lease_snapshot(lease_id)
        today = _property_today(tx, snapshot[0].space_id)
        attention = self._transaction_inspection_attention(tx, snapshot[0], today=today)
        occ_ends = tx.lease_occupancy_ends({lease_id})
        response = self._with_source_operation(
            _view(
                snapshot,
                inspection_attention=attention,
                today=today,
                occupancy_ends_on=occ_ends.get(lease_id),
            ),
            operation,
        )
        context = operation.get("requestContext")
        if isinstance(context, dict) and context.get("recordedAfterMoveIn"):
            response["recordedAfterMoveIn"] = True
        if operation["action"] == "early_move_out" or (
            operation["action"] == "correct_move_out" and snapshot[0].status == "executed"
        ):
            response["earlyMoveOutOn"] = operation["requestContext"]["actualMoveOutOn"]
            if response["earlyMoveOutOn"] is not None:
                response["occupancyState"] = "ended"
        tx.store_source_timeline_consumer_result(str(operation["operationId"]), response)
        return {**operation, "consumerResult": response}

    @staticmethod
    def _transaction_inspection_attention(
        tx: LeaseTransaction, lease: Lease, *, today: str | None = None
    ) -> dict[str, str]:
        return inspection_attention(
            lease_status=lease.status,
            occupancy_starts_on=lease.occupancy_starts_on,
            actual_move_out_on=lease.actual_move_out_on,
            finalized_report_kinds=tx.finalized_inspection_report_kinds(lease.id),
            effective_on=today or _property_today(tx, lease.space_id),
        )

    def get_command_operation(
        self,
        *,
        operation_id: str | None = None,
        idempotency_key: str | None = None,
        lease_id: str | None = None,
    ) -> dict[str, object]:
        if (operation_id is None) == (idempotency_key is None):
            raise LeaseError("Provide exactly one operation ID or idempotency key.")
        if idempotency_key is not None:
            _timeline_concurrency(0, idempotency_key)
        receipt = self.unit_of_work.command_operation(
            operation_id=operation_id, idempotency_key=idempotency_key
        )
        if receipt is None or (lease_id is not None and receipt["lease_id"] != lease_id):
            raise LeaseNotFoundError("Lease command operation was not found.")
        return {
            "operationId": receipt["id"],
            "idempotencyKey": receipt["idempotency_key"],
            "leaseId": receipt["lease_id"],
            "action": receipt["action"],
            "expectedLeaseRevision": receipt["expected_revision"],
            "leaseRevision": receipt["result_revision"],
            "effective": bool(receipt["effective"]),
            "requestFingerprint": receipt["request_fingerprint"],
            "correlationId": receipt["correlation_id"],
            "committedAt": receipt["created_at"],
            "response": loads(receipt["response_json"]),
        }

    def _command_write(
        self,
        mutation,
        identity: LeaseCommandIdentity,
        *,
        now: str,
        correlation: str,
        response_kind: str,
    ) -> dict[str, object]:
        _timeline_concurrency(identity.expected_revision, identity.idempotency_key)
        if identity.action == "create" and identity.expected_revision != 0:
            raise LeaseError("Lease creation requires revision zero.")
        request = identity.request_json()
        request_hash = fingerprint(request)

        def write(tx: LeaseTransaction):
            existing = tx.command_operation(identity.idempotency_key)
            if existing is not None:
                if existing["request_fingerprint"] != request_hash:
                    raise LeaseConflictError(
                        "Lease idempotency key was reused with a different request."
                    )
                return loads(existing["response_json"])
            before, case = self._command_target(tx, identity)
            spec = LEASE_COMMAND_SPECS[identity.action]
            scope = SpecAuditScope(
                spec=spec,
                correlation_id=correlation,
                record_change=tx.record_change,
            )

            class _ObservedLeaseTx:
                def __getattr__(self, name):
                    return getattr(tx, name)

                def record_change(self, **kwargs):
                    tx.record_change(**kwargs)
                    scope.observe(
                        EmittedAudit(
                            entity_type=str(kwargs["entity_type"]),
                            entity_id=str(kwargs["entity_id"]),
                            action=str(kwargs["action"]),
                        )
                    )

            early_moves, accepted_cases = _prior_command_facts(tx, before, identity, case)
            changed = mutation(_ObservedLeaseTx())
            effective, source_operation, result_id, lease, operation_id = _command_result(
                tx, changed, response_kind
            )
            revised = (
                replace(lease, lease_revision=identity.expected_revision + 1, updated_at=now)
                if effective
                else lease
            )
            if effective:
                tx.replace_lease(revised)
            before_dict = None if before is None else before.to_dict()
            scope.emit_chain_snapshot(
                revised.id,
                before=before_dict,
                after=revised.to_dict(),
                reason="lease_command_committed",
            )
            if source_operation is not None:
                response = self._store_source_response(tx, revised.id, source_operation)[
                    "consumerResult"
                ]
            elif response_kind == "termination_case":
                response = {
                    **_termination_view(*tx.termination_case_snapshot(result_id)),
                    "leaseRevision": revised.lease_revision,
                    "operationId": operation_id,
                }
            else:
                snapshot = tx.lease_snapshot(revised.id)
                today = _property_today(tx, revised.space_id)
                occ_ends = tx.lease_occupancy_ends({revised.id})
                extra = (
                    {"revision": identity.payload["expectedSpaceRevision"]}
                    if response_kind == "timeline"
                    else {}
                )
                response = {
                    **_view(
                        snapshot,
                        inspection_attention=self._transaction_inspection_attention(
                            tx, revised, today=today
                        ),
                        today=today,
                        occupancy_ends_on=occ_ends.get(revised.id),
                    ),
                    "operationId": operation_id,
                    **extra,
                }
            response_json = canonical_json(response)
            receipt: LeaseCommandReceipt = {
                "id": operation_id,
                "lease_id": revised.id,
                "idempotency_key": identity.idempotency_key,
                "action": identity.action,
                "expected_revision": identity.expected_revision,
                "result_revision": revised.lease_revision,
                "effective": int(effective),
                "request_json": request,
                "request_fingerprint": request_hash,
                "response_json": response_json,
                "response_fingerprint": fingerprint(response_json),
                "correlation_id": correlation,
                "created_at": now,
            }
            vctx = VariantContext(
                row=receipt,
                request=loads(request),
                response=response,
                previous=before_dict,
                extra={"early_moves": early_moves, "accepted_cases": accepted_cases},
            )
            scope.verify_before_commit(
                effective=effective,
                aggregate_entity_id=revised.id,
                ctx=vctx,
            )
            tx.insert_command_operation(receipt)
            tx.record_change(
                entity_type=LEASE_RECEIPT_ADAPTER.operation_entity_type,
                entity_id=operation_id,
                action=LEASE_RECEIPT_ADAPTER.operation_audit_action,
                before=None,
                after=dict(LEASE_RECEIPT_ADAPTER.marker_snapshot_fn(receipt)),
                reason="lease_command_recorded",
                correlation_id=correlation,
            )
            return response

        return self._write(write)

    def _write(self, operation, label: str = "Lease"):
        try:
            return self.unit_of_work.write(operation)
        except KeyError as error:
            raise LeaseNotFoundError(f"{label} was not found.") from error

    def _draft_signing_readiness(self, tx, lease, today, origin):
        predecessor_id, renewal_option_id = origin
        continuity_starts_on = existing_blocker = existing_occupancy = None
        signing = [
            {"code": code, "message": message, "partyIds": party_ids}
            for code, message, party_ids in self._signing_checks(tx, lease)
        ]
        if lease.occupancy_starts_on < today:
            try:
                affected = self._existing_occupancy(tx, lease, today)
                period = affected[-1] if affected else None
                if renewal_option_id and period and period.source_id == predecessor_id:
                    if period.occupancy_status == "occupied":
                        continuity_starts_on = lease.occupancy_starts_on
                existing_occupancy = {
                    "status": period.occupancy_status if period else "unrecorded",
                    "startsOn": period.starts_on if period else None,
                    "endsOn": period.ends_on if period else None,
                }
            except (LeaseError, LeaseConflictError) as error:
                existing_blocker = str(error)
        else:
            try:
                period = self._starting_occupancy(tx, lease)
                if (
                    renewal_option_id
                    and period.source_id == predecessor_id
                    and period.occupancy_status == "occupied"
                ):
                    continuity_starts_on = lease.occupancy_starts_on
            except LeaseConflictError as error:
                signing.append({"code": "occupancy", "message": str(error), "partyIds": []})
        return signing, continuity_starts_on, existing_blocker, existing_occupancy

    def _void_readiness(self, tx, lease, owned, successor, review):
        today, move_out_dependencies = review
        void, void_sources = None, []
        if successor is not None:
            void = "Void or remove the linked successor lease before voiding."
            void_sources = ["renewal"]
        elif owned.ends_on is not None:
            void = "Occupancy has already ended or been handed off on this rental."
            void_sources = ["occupancy", "move_out"]
        elif lease.occupancy_starts_on < today:
            void = "This lease cannot be voided after occupancy begins."
            void_sources = ["occupancy", "move_out"]
        else:
            void_activity_sources = self._settled_void_activity_sources(
                tx, lease.id, dependencies=move_out_dependencies
            )
            if void_activity_sources:
                void = "This lease already has rent charges, payments or a finalized inspection."
                if "deposit_transfers" in move_out_dependencies:
                    void = "Void the deposit carryover on the renewal account before voiding this lease."
                void_sources = void_activity_sources
        return void, void_sources

    def _move_out_correction_blocker(self, tx, lease, periods, move_out_dependencies):
        try:
            self._move_out_correction_periods(
                tx, lease, periods, dependencies=move_out_dependencies
            )
        except LeaseConflictError as error:
            return str(error)
        return None

    def _validate_signed_void(self, tx, lease):
        if lease.status != "executed":
            raise LeaseError("Only a draft or executed lease can be voided.")
        today = _property_today(tx, lease.space_id)
        cases = tx.termination_cases(lease.id)
        if any(case.status == "accepted" for case in cases):
            raise LeaseConflictError(
                "Record rescission of the accepted termination agreement before voiding."
            )
        if tx.lease_successors(lease, include_void=False):
            raise LeaseConflictError(
                "Void or remove the linked successor lease before voiding this lease."
            )
        if lease.occupancy_starts_on < today:
            raise LeaseConflictError("A lease cannot be voided after occupancy begins.")
        if self._has_settled_void_activity(tx, lease.id):
            raise LeaseConflictError(
                "This lease cannot be voided once rent charges, payments or finalized inspections exist."
            )
        return today, cases

    def _command_target(self, tx, identity):
        case = None
        before = None
        if identity.target_kind == "termination_case":
            case = tx.termination_case(identity.target_id)
            if case is None:
                raise KeyError(identity.target_id)
            before = _required_lease(tx, case.lease_id)
        elif identity.target_kind == "lease":
            before = _required_lease(tx, identity.target_id)
        if before is not None and before.lease_revision != identity.expected_revision:
            snapshot = tx.lease_snapshot(before.id)
            today = _property_today(tx, before.space_id)
            occ_ends = tx.lease_occupancy_ends({before.id})
            raise LeaseConflictError(
                "Lease revision is stale.",
                current_status=_view(
                    snapshot,
                    inspection_attention=self._transaction_inspection_attention(
                        tx, before, today=today
                    ),
                    today=today,
                    occupancy_ends_on=occ_ends.get(before.id),
                ),
            )
        return before, case


def _command_fields(command) -> dict[str, object]:
    return {
        field: value.isoformat() if isinstance(value, date) else value
        for field in sorted(command.supplied_fields)
        for value in [getattr(command, field)]
    }


def lease_patch_payload(command: LeasePatchCommand):
    payload = _command_fields(command)
    return {
        **payload,
        **({"policy_changes": command.policy_changes} if command.policy_changes else {}),
        **(
            {
                "participant_dates": sorted(
                    command.participant_dates, key=lambda row: row["participantId"]
                )
            }
            if command.participant_dates
            else {}
        ),
    }


def _required_lease(tx: LeaseTransaction, lease_id: str) -> Lease:
    lease = tx.lease(lease_id)
    if lease is None:
        raise KeyError
    return lease


def _check_termination_end(lease: Lease, ends_on: str, rent_through: str | None = None) -> None:
    if ends_on < lease.contract_starts_on:
        raise LeaseError("Termination cannot precede the lease start.")
    if lease.contract_ends_on and ends_on > lease.contract_ends_on:
        raise LeaseError("For an ending after the contract ends, use Record lease end.")
    if rent_through is not None and rent_through < lease.contract_starts_on:
        raise LeaseError("The last rent-responsible day cannot precede the lease start.")


def _timeline_concurrency(expected_revision: int, idempotency_key: str) -> None:
    if type(expected_revision) is not int or expected_revision < 0:
        raise LeaseError("Expected revision must be a non-negative integer.")
    if (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or len(idempotency_key) > 200
    ):
        raise LeaseError("Idempotency key must be a nonblank value of at most 200 characters.")


def _require_draft(lease: Lease) -> None:
    if lease.status != "draft":
        raise LeaseConflictError("Only a draft lease can be edited.")


def _bounded_clause(value, name, minimum, maximum):
    if value is not None and (type(value) is not int or not minimum <= value <= maximum):
        raise LeaseError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _lease_policies(kind, changes, prior=None):
    if not changes.keys() <= POLICY_NAMES:
        raise LeaseError("Unsupported lease policy field.")
    values = dict(changes)
    if "utilities" in values:
        try:
            values["utilities"] = utility_json(values["utilities"])
        except ValueError as error:
            raise LeaseError(str(error)) from error
    for key, options in POLICY_ENUMS.items():
        if values.get(key) is not None and values[key] not in options:
            raise LeaseError(f"Unsupported {key.replace('_', ' ')}.")
    for key, maximum in (("early_termination_terms", 1000), ("policy_notes", 2000)):
        if key in values:
            values[key] = _optional(values[key], key.replace("_", " ").capitalize(), maximum)
    if "max_occupants" in values:
        _bounded_clause(values["max_occupants"], "Occupancy cap", 1, 100)
    required = _normalize_insurance(values, prior)
    if kind != "residential" and (
        values.get("pet_policy", getattr(prior, "pet_policy", None)) is not None
        or required is not None
    ):
        raise LeaseError("Pet and renter’s insurance clauses are available on residential leases.")
    return values


def _term_clauses(lease, command, prior):
    changes = command.clause_changes
    if not changes.keys() <= TERM_NAMES:
        raise LeaseError("Unsupported rent or deposit clause.")
    values = {name: changes.get(name, getattr(prior, name, None)) for name in TERM_NAMES}
    method = values["proration_method"]
    if method is None and "proration_method" in changes:
        raise LeaseError("Choose a proration method.")
    method = values["proration_method"] = method or "actual_days"
    if method not in {"actual_days", "thirty_day_month", "none"}:
        raise LeaseError("Choose a supported proration method.")
    if method == "thirty_day_month" and command.payment_frequency != "monthly":
        raise LeaseError("30-day month proration requires monthly rent.")
    behavior = values["end_of_term_behavior"]
    if behavior is not None and (
        lease.contract_ends_on is None
        or behavior not in {"month_to_month", "fixed_end", "renewal_required"}
    ):
        raise LeaseError("Choose an end-of-term clause only for a fixed term.")
    _bounded_clause(values["deposit_return_window_days"], "Deposit return window", 0, 365)
    _bounded_clause(
        values["deposit_interest_rate_basis_points"], "Annual deposit interest rate", 0, 100000
    )
    values["notice_clause"] = _optional(values["notice_clause"], "Notice clause", 1000)
    values["deposit_rule_reference"] = _optional(
        values["deposit_rule_reference"], "Deposit rule reference", 500
    )
    return values


def _term(
    lease: Lease, command: TermCommand, now: str, prior: LeaseTerm | None = None
) -> LeaseTerm:
    clauses = _term_clauses(lease, command, prior)
    term_id = str(uuid4())
    recurring = tuple(
        LeaseTermRecurringCharge(
            id=str(uuid4()),
            lease_term_id=term_id,
            charge_kind=item.charge_kind,
            label=item.label,
            amount_minor=item.amount_minor,
            prorate=item.prorate,
            sort_order=index,
            created_at=now,
        )
        for index, item in enumerate(command.recurring_charges)
    )
    return LeaseTerm(
        term_id,
        lease.id,
        lease.contract_starts_on,
        lease.contract_ends_on,
        command.base_rent_minor,
        command.currency_code,
        command.payment_frequency,
        command.payment_due_day,
        command.agreed_security_deposit_minor,
        now,
        **clauses,
        recurring_charges=recurring,
    )


def _draft_participant_date_changes(participants, updated_lease, supplied, now):
    dates = {row["participantId"]: row for row in supplied}
    if len(dates) != len(supplied) or dates.keys() - {row.id for row in participants}:
        raise LeaseConflictError("Select each participant on this draft only once.")
    changes = []
    for current in participants:
        row = dates.get(current.id)
        start = _date(row.get("startsOn"), "Participant start date") if row else current.starts_on
        end = (
            _date(row["endsOn"], "Participant end date")
            if row and row.get("endsOn")
            else (None if row else current.ends_on)
        )
        _participant_range(updated_lease, start, end)
        if (start, end) != (current.starts_on, current.ends_on):
            changes.append(
                (current, replace(current, starts_on=start, ends_on=end, updated_at=now))
            )
    return changes


def _participant_range(lease: Lease, starts_on: str, ends_on: str | None) -> None:
    start = _date(starts_on, "Participant start date")
    end = None if ends_on is None else _date(ends_on, "Participant end date")
    if start < lease.contract_starts_on or (
        lease.contract_ends_on is not None and start >= lease.contract_ends_on
    ):
        raise LeaseError("Participant dates must fall within the lease contract.")
    if end is not None and (
        end <= start or (lease.contract_ends_on is not None and end > lease.contract_ends_on)
    ):
        raise LeaseError(
            "Participant end date must follow its start and remain within the contract."
        )


def _active_on(starts_on: str, ends_on: str | None, when: str) -> bool:
    return starts_on <= when and (ends_on is None or ends_on > when)


def _zone_today(time_zone: str | None) -> str:
    return datetime.now(ZoneInfo(time_zone) if time_zone else UTC).date().isoformat()


def _property_today(tx: LeaseTransaction, space_id: str) -> str:
    space = tx.space(space_id)
    prop = tx.property(space.property_id) if space is not None else None
    return _zone_today(prop.time_zone if prop is not None else None)


def _occupancy_state(
    status: str, starts_on: str, today: str, *, occupancy_ends_on: str | None = None
) -> str:
    if status in {"ended", "terminated", "void"}:
        return "ended"
    if status == "executed":
        if occupancy_ends_on is not None and occupancy_ends_on <= today:
            return "ended"
        return "scheduled" if starts_on > today else "current"
    return "none"


def _view(
    snapshot: tuple[
        Lease,
        list[LeaseTerm],
        list[LeaseParticipant],
        list[LeaseRenewalOption],
        list[dict[str, object]],
    ],
    *,
    inspection_attention=None,
    today: str | None = None,
    occupancy_ends_on: str | None = None,
) -> dict[str, object]:
    lease, terms, participants, renewals, files = snapshot
    return {
        **lease.to_dict(),
        "occupancyState": _occupancy_state(
            lease.status,
            lease.occupancy_starts_on,
            today or _zone_today(None),
            occupancy_ends_on=occupancy_ends_on,
        ),
        "terms": [item.to_dict() for item in terms],
        "participants": [item.to_dict() for item in participants],
        "renewalOptions": [item.to_dict() for item in renewals],
        "files": files,
        "inspectionAttention": inspection_attention
        or {"preMoveIn": "not_available", "postMoveOut": "not_available"},
    }


def _termination_view(
    item: LeaseTerminationCase,
    proposals: list[LeaseTerminationProposal],
    files: list[dict[str, object]],
    lease_revision: int | None = None,
) -> dict[str, object]:
    return {
        **item.to_dict(),
        "proposals": [proposal.to_dict() for proposal in proposals],
        "files": files,
        **({"leaseRevision": lease_revision} if lease_revision is not None else {}),
    }


def _date(value: object, label: str) -> str:
    if type(value) is date:
        return value.isoformat()
    if not isinstance(value, str):
        raise LeaseError(f"{label} must be a calendar date.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise LeaseError(f"{label} must be a valid ISO date.") from error


def _text(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str) or not (text := value.strip()) or len(text) > limit:
        raise LeaseError(f"{label} must contain 1 to {limit} characters.")
    return text


def _currency_code(value: object) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 3
        or not value.isascii()
        or any(character < "A" or character > "Z" for character in value)
    ):
        raise LeaseError("Currency must be exactly three ASCII uppercase letters.")
    return value


def _optional(value: object, label: str, limit: int) -> str | None:
    if value is None:
        return None
    return _text(value, label, limit)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _require_correctable_start(tx, lease):
    if tx.early_move_out_on(lease.id) is not None:
        raise LeaseConflictError("Early move-out is already recorded for this lease.")
    if lease.status != "executed":
        raise LeaseError("Only an executed lease can have its start date corrected.")
    if tx.has_rent_expectations(lease.id):
        raise LeaseConflictError(
            "Start date cannot be corrected after rent expectations have been generated."
        )
    if tx.has_active_financial_activity(lease.id):
        raise LeaseConflictError(
            "Start date cannot be corrected after rent or deposit payments exist."
        )


def _validate_corrected_termination_dates(tx, lease, new_start, new_occ):
    for case in tx.termination_cases(lease.id):
        if case.status not in {"requested", "under_review", "proposed", "accepted"}:
            continue
        if new_start > case.requested_termination_on or new_occ >= case.expected_move_out_on:
            raise LeaseError("Start date must precede the open termination request dates.")
        for proposal in tx.termination_proposals(case.id):
            if proposal.status not in {"open", "accepted"}:
                continue
            if (
                new_start > proposal.proposed_termination_on
                or new_occ >= proposal.expected_move_out_on
                or (
                    proposal.rent_responsibility_ends_on is not None
                    and new_start > proposal.rent_responsibility_ends_on
                )
            ):
                raise LeaseError("Start date must precede the termination proposal dates.")


def _corrected_participants(tx, lease, updated_lease):
    new_start = updated_lease.contract_starts_on
    old_start = lease.contract_starts_on
    now = updated_lease.updated_at
    new_occ = updated_lease.occupancy_starts_on
    participants = tx.participants(lease.id)
    resulting_participants: list[LeaseParticipant] = []
    updated_participants: list[tuple[LeaseParticipant, LeaseParticipant]] = []
    for participant in participants:
        participant_start = (
            new_start
            if participant.starts_on == old_start or participant.starts_on < new_start
            else participant.starts_on
        )
        _participant_range(updated_lease, participant_start, participant.ends_on)
        if participant_start != participant.starts_on:
            updated_participant = replace(participant, starts_on=participant_start, updated_at=now)
            updated_participants.append((participant, updated_participant))
            resulting_participants.append(updated_participant)
        else:
            resulting_participants.append(participant)

    required_roles = (
        {"primary_tenant", "co_tenant"}
        if lease.lease_kind == "residential"
        else {"business_signatory"}
    )
    if not any(
        item.participant_role in required_roles
        and _active_on(item.starts_on, item.ends_on, new_occ)
        for item in resulting_participants
    ):
        required_label = "tenant" if lease.lease_kind == "residential" else "business signatory"
        raise LeaseError(
            f"Start date requires at least one active {required_label} on occupancy start."
        )
    return updated_participants


def _is_adjustable_predecessor(period: SpaceOccupancyPeriod) -> bool:
    return period.source_kind == "manual" or (
        period.source_kind == "lease" and period.occupancy_status == "vacant"
    )


def _restore_superseded_periods(
    periods: list[SpaceOccupancyPeriod],
    owned_id: str,
    new_occ: str,
    now: str,
) -> list[tuple[SpaceOccupancyPeriod, SpaceOccupancyPeriod]]:
    superseded = sorted(
        (
            item
            for item in periods
            if item.record_state == "superseded"
            and item.superseded_by_id == owned_id
            and item.starts_on < new_occ
        ),
        key=lambda item: item.starts_on,
    )
    restored: list[tuple[SpaceOccupancyPeriod, SpaceOccupancyPeriod]] = []
    for item in superseded:
        ends_on = new_occ if item.ends_on is None or item.ends_on > new_occ else item.ends_on
        updated = replace(
            item,
            record_state="valid",
            superseded_by_id=None,
            ends_on=ends_on,
            ended_at=item.ended_at or now,
        )
        restored.append((item, updated))
    return restored


def _adjust_predecessor_period(
    predecessor: SpaceOccupancyPeriod,
    owned_id: str,
    target_end: str,
    now: str,
) -> SpaceOccupancyPeriod:
    if not _is_adjustable_predecessor(predecessor) or target_end < predecessor.starts_on:
        raise LeaseConflictError(
            "Start date conflicts with an earlier occupancy period on this unit."
        )
    if target_end == predecessor.starts_on:
        return replace(
            predecessor,
            record_state="superseded",
            superseded_by_id=owned_id,
            ends_on=None,
            ended_at=now,
        )
    return replace(predecessor, ends_on=target_end)


def _occupancy_replacements(periods, lease, new_occ, occ_audits, *, now):
    owned = next(
        (
            item
            for item in periods
            if item.source_kind == "lease"
            and item.source_id == lease.id
            and item.record_state == "valid"
            and item.occupancy_status == "occupied"
        ),
        None,
    )
    if owned is None:
        raise LeaseConflictError("The lease-owned occupancy period is missing.")
    if owned.ends_on is not None and new_occ >= owned.ends_on:
        raise LeaseError("Occupancy start date must precede the occupancy end date.")
    predecessor = next(
        (
            item
            for item in periods
            if item.id != owned.id
            and item.record_state == "valid"
            and item.ends_on == owned.starts_on
        ),
        None,
    )
    updated_owned = replace(owned, starts_on=new_occ)
    replacements: list[SpaceOccupancyPeriod] = [updated_owned]
    occ_audits.append((owned, updated_owned))
    authorized: set[str] = set()
    restored = _restore_superseded_periods(periods, owned.id, new_occ, now)
    for before, after in restored:
        replacements.append(after)
        occ_audits.append((before, after))
        authorized.add(before.id)
    if predecessor is not None:
        target_end = restored[0][0].starts_on if restored else new_occ
        if target_end != predecessor.ends_on:
            updated_predecessor = _adjust_predecessor_period(predecessor, owned.id, target_end, now)
            replacements.append(updated_predecessor)
            occ_audits.append((predecessor, updated_predecessor))
            authorized.add(predecessor.id)
    return replacements, authorized


def _corrected_start_terms(tx, lease, new_start, new_occ):
    if lease.contract_ends_on is not None and new_start >= lease.contract_ends_on:
        raise LeaseError("Contract start date must precede the contract end date.")
    if new_occ < new_start or (
        lease.contract_ends_on is not None and new_occ >= lease.contract_ends_on
    ):
        raise LeaseError("Occupancy start must fall within the contract range.")
    terms = tx.terms(lease.id)
    if not terms:
        raise LeaseConflictError("The lease is missing its initial terms.")
    if len(terms) > 1 and new_start >= terms[1].effective_on:
        raise LeaseError("Contract start date must precede the next lease term.")
    return terms


def _require_independent_start(tx, lease, periods, old_occ):
    predecessor_id, _ = tx.lease_origin(lease.id)
    if predecessor_id is not None and any(
        item.source_kind == "lease"
        and item.source_id == predecessor_id
        and item.record_state == "valid"
        and item.occupancy_status == "occupied"
        and item.ends_on == old_occ
        for item in periods
    ):
        raise LeaseConflictError(
            "Start date cannot be corrected for a continuous renewal after handoff."
        )


def _validate_predecessor(tx, command):
    if command.predecessor_lease_id is not None:
        previous = _required_lease(tx, command.predecessor_lease_id)
        if previous.space_id != command.space_id:
            raise LeaseConflictError("A linked lease must use the same rental.")
        if tx.lease_successor(previous) is not None:
            raise LeaseConflictError(
                "This lease already has a successor. Open it from the original lease."
            )
        if command.renewal_option_id is None:
            if previous.status != "void":
                raise LeaseConflictError("A replacement requires a voided predecessor.")
            if tx.lease_origin(previous.id)[1] is not None:
                raise LeaseConflictError(
                    "Create a fresh renewal draft from the original lease’s exercised option."
                )
        elif previous.status not in {"executed", "ended"} or not any(
            option.id == command.renewal_option_id and option.status == "exercised"
            for option in tx.renewal_options(previous.id)
        ):
            raise LeaseConflictError("Choose an exercised renewal option from the original lease.")


def _draft_dates_and_notes(lease, command):
    start = lease.contract_starts_on
    end = lease.contract_ends_on
    occupancy = lease.occupancy_starts_on
    notes = lease.notes
    if "contract_starts_on" in command.supplied_fields:
        start = _date(command.contract_starts_on, "Contract start date")
    if "contract_ends_on" in command.supplied_fields:
        end = (
            None
            if command.contract_ends_on is None
            else _date(command.contract_ends_on, "Contract end date")
        )
    if "occupancy_starts_on" in command.supplied_fields:
        occupancy = _date(command.occupancy_starts_on, "Occupancy start date")
    if "notes" in command.supplied_fields:
        notes = _optional(command.notes, "Lease notes", 4000)
    if end is not None and end <= start:
        raise LeaseError("Contract end date must follow its start date.")
    if occupancy < start or (end is not None and occupancy >= end):
        raise LeaseError("Occupancy start must fall within the contract range.")
    return start, end, occupancy, notes


def _continuous_occupancy(lease, successor, successor_option_id, periods):
    continuous = (
        successor is not None
        and successor_option_id is not None
        and any(
            period.source_id == lease.id
            and period.source_kind == "lease"
            and period.record_state == "valid"
            and period.occupancy_status == "occupied"
            and period.ends_on == successor.occupancy_starts_on
            and lease.actual_move_out_on is None
            and successor.status in {"executed", "ended", "terminated"}
            for period in periods
        )
    )
    continuous = continuous and any(
        period.source_id == successor.id
        and period.source_kind == "lease"
        and period.record_state == "valid"
        and period.occupancy_status == "occupied"
        and period.starts_on == successor.occupancy_starts_on
        for period in periods
    )
    return continuous


def _move_out_readiness(lease, periods, continuous, early_move_out):
    move_out_blocker = None
    owned = next(
        (
            item
            for item in periods
            if item.source_kind == "lease"
            and item.source_id == lease.id
            and item.record_state == "valid"
            and item.occupancy_status == "occupied"
        ),
        None,
    )
    if continuous:
        move_out_blocker = "A signed successor continues occupancy on this rental."
    elif owned is None or (owned.ends_on is not None and owned.ends_on != early_move_out):
        move_out_blocker = "Review rental occupancy before recording move-out."
    return owned, move_out_blocker


def _start_correction_blocker(tx, lease, early_move_out):
    correction, correction_sources = None, []
    if early_move_out is not None:
        correction = "Early move-out is already recorded for this lease."
        correction_sources = ["move_out"]
    elif tx.has_rent_expectations(lease.id):
        correction = "The lease already has generated rent charges."
        correction_sources = ["rent"]
    elif tx.has_active_financial_activity(lease.id):
        correction = "The lease already has recorded rent or deposit payments."
        correction_sources = ["rent", "deposit"]
    return correction, correction_sources


def _proposal_to_rescind(tx, case_id, notes):
    if notes is None:
        raise LeaseError("Record why the accepted agreement was rescinded.")
    previous = next(
        (item for item in tx.termination_proposals(case_id) if item.status == "accepted"),
        None,
    )
    if previous is None:
        raise LeaseConflictError("The accepted agreement needs review.")
    return previous


def _lease_for_closure(tx, lease_id, move_out, status):
    lease = _required_lease(tx, lease_id)
    today = _property_today(tx, lease.space_id)
    if move_out > today:
        raise LeaseError("Actual move-out cannot be in the future.")
    if lease.status != "executed":
        raise LeaseError("Only an executed lease can be ended or terminated.")
    recorded_move_out = tx.early_move_out_on(lease_id)
    cases = tx.termination_cases(lease_id)
    if status != "terminated" and any(item.status == "accepted" for item in cases):
        raise LeaseConflictError("Complete the accepted termination case instead.")
    return lease, today, recorded_move_out, cases


def _prior_command_facts(tx, before, identity, case):
    early_moves = {}
    if before and identity.action in {"ended", "terminated", "complete_termination_case"}:
        early_moves[before.id] = tx.early_move_out_on(before.id)
    accepted_cases = set()
    if identity.action == "accept_termination_proposal" and case.status == "accepted":
        accepted_cases.add(case.id)
    return early_moves, accepted_cases


def _case_for_acceptance(tx, case_id, accepted):
    case = tx.termination_case(case_id)
    if case is None:
        raise KeyError
    lease = _required_lease(tx, case.lease_id)
    if lease.status != "executed":
        raise LeaseConflictError("Only an executed lease can accept a termination proposal.")
    if case.status not in {"proposed", "accepted"}:
        raise LeaseConflictError("This termination case has no proposal to accept.")
    if accepted > _property_today(tx, lease.space_id):
        raise LeaseError("The agreement acceptance date cannot be in the future.")
    if case.accepted_on is not None and accepted < case.accepted_on:
        raise LeaseError("A replacement agreement cannot predate the previous acceptance.")
    return case, lease


def _validate_withdrawal(tx, case_id, notes):
    if notes is None:
        raise LeaseError("Record why the replacement proposal was withdrawn.")
    if not any(item.status == "open" for item in tx.termination_proposals(case_id)):
        raise LeaseConflictError("There is no open replacement proposal to withdraw.")


def _void_occupancy(tx, lease):
    periods = tx.occupancy_periods(lease.space_id)
    owned = next(
        (
            item
            for item in periods
            if item.source_kind == "lease"
            and item.source_id == lease.id
            and item.record_state == "valid"
            and item.occupancy_status == "occupied"
        ),
        None,
    )
    if owned is None:
        raise LeaseConflictError("The lease-owned occupancy period is missing.")
    if owned.ends_on is not None:
        raise LeaseConflictError(
            "A lease cannot be voided after occupancy has ended or been handed off."
        )
    return periods, owned


def _validate_corrected_move_out(tx, lease, new_date, occupied, vacant):
    if new_date is None and lease.status != "executed":
        raise LeaseError("Only an early vacancy on a signed lease can be removed.")
    if new_date == vacant.starts_on:
        raise LeaseError("Enter a different first vacant day.")
    if new_date is not None and (
        new_date > _property_today(tx, lease.space_id) or new_date <= occupied.starts_on
    ):
        raise LeaseError(
            "The first vacant day must follow occupancy start and cannot be in the future."
        )
    if (
        lease.status == "ended"
        and lease.contract_ends_on is not None
        and new_date is not None
        and new_date < lease.contract_ends_on
        and not tx.early_move_out_on(lease.id)
    ):
        raise LeaseConflictError("A normal move-out correction cannot precede the contract end.")
    if (
        lease.status == "executed"
        and lease.contract_ends_on is not None
        and new_date is not None
        and new_date >= lease.contract_ends_on
    ):
        raise LeaseError("The corrected early vacancy must precede the contract end.")


def _validate_close_date(lease, status, recorded_move_out, move_out, today):
    if status == "early_move_out":
        if recorded_move_out is not None:
            raise LeaseConflictError("Early move-out is already recorded on this lease.")
        if lease.contract_ends_on is not None and move_out >= lease.contract_ends_on:
            raise LeaseConflictError(
                "Use Record lease end for vacancy at or after the contract end."
            )
    elif recorded_move_out is not None:
        if move_out != recorded_move_out:
            raise LeaseConflictError("Use the first vacant date already recorded for this lease.")
        if status == "ended" and (lease.contract_ends_on is None or today < lease.contract_ends_on):
            raise LeaseConflictError("Resolve termination before ending this lease early.")
    elif (
        status == "ended"
        and lease.contract_ends_on is not None
        and move_out < lease.contract_ends_on
    ):
        raise LeaseConflictError(
            "Use Record early move-out to record vacancy before the contract ends."
        )


def _accepted_termination(cases, status, termination_case_id, reason):
    accepted_case = None
    if status == "terminated":
        accepted_case = next(
            (
                item
                for item in cases
                if item.status == "accepted"
                and (termination_case_id is None or item.id == termination_case_id)
            ),
            None,
        )
        if accepted_case is None:
            raise LeaseConflictError("The accepted termination case is missing.")
        expected_reason = termination_end_reason(accepted_case.reason)
        if reason != expected_reason:
            raise LeaseConflictError(
                "Lease termination reason must match the accepted termination case."
            )
    return accepted_case


def _closing_occupancy(tx, lease, move_out, recorded_move_out):
    periods = tx.occupancy_periods(lease.space_id)
    owned = next(
        (
            item
            for item in periods
            if item.source_kind == "lease"
            and item.source_id == lease.id
            and item.record_state == "valid"
            and item.occupancy_status == "occupied"
        ),
        None,
    )
    if owned is None or owned.starts_on >= move_out:
        raise LeaseConflictError("The lease-owned occupancy period cannot be closed safely.")
    if recorded_move_out is not None and (
        owned.ends_on != recorded_move_out
        or not any(
            period.source_kind == "lease"
            and period.source_id == lease.id
            and period.occupancy_status == "vacant"
            and period.record_state in {"valid", "superseded"}
            and period.starts_on == recorded_move_out
            for period in periods
        )
    ):
        raise LeaseConflictError("The previously recorded vacancy needs occupancy review.")
    if recorded_move_out is None and owned.ends_on is not None:
        raise LeaseConflictError("The lease-owned occupancy period cannot be closed safely.")
    return periods, owned


def _command_result(tx, changed, response_kind):
    effective = not isinstance(changed, _UnchangedLease)
    source_operation = None
    if not effective:
        result_id = changed.lease_id
        lease = _required_lease(tx, result_id)
        operation_id = str(uuid4())
    elif response_kind == "timeline":
        result_id, source_operation = changed
        lease = _required_lease(tx, result_id)
        operation_id = (
            str(source_operation["operationId"]) if source_operation is not None else str(uuid4())
        )
    elif response_kind == "termination_case":
        result_id = changed
        case = tx.termination_case(result_id)
        lease = _required_lease(tx, case.lease_id)
        operation_id = str(uuid4())
    else:
        result_id = changed
        lease = _required_lease(tx, result_id)
        operation_id = str(uuid4())
    return effective, source_operation, result_id, lease, operation_id


def _normalize_insurance(values, prior):
    required = values.get(
        "renters_insurance_required", getattr(prior, "renters_insurance_required", None)
    )
    minimum = values.get(
        "renters_insurance_min_liability_minor",
        getattr(prior, "renters_insurance_min_liability_minor", None),
    )
    if required is not None and type(required) is not bool:
        raise LeaseError("Choose whether renter’s insurance is required.")
    if (
        "renters_insurance_required" in values
        and required is not True
        and "renters_insurance_min_liability_minor" not in values
    ):
        values["renters_insurance_min_liability_minor"] = minimum = None
    if minimum is not None and required is not True:
        raise LeaseError("Minimum liability coverage requires renter’s insurance.")
    _bounded_clause(minimum, "Minimum liability coverage", 1, 9999999999)
    return required


class _RequiredDirectoryPageInputs(TypedDict):
    identity: tuple[str, str]


class DirectoryPageInputs(_RequiredDirectoryPageInputs, total=False):
    status: str | None
    property_id: str | None
    tenant_party_id: str | None
    space_id: str | None
    cursor: str | None
    limit: int
    review_due: bool


class ExecuteInputs(TypedDict):
    executed_on: str
    confirmed: bool


class MoveOutInputs(TypedDict):
    actual_move_out_on: str
    confirmed: bool


class TerminateInputs(MoveOutInputs):
    end_reason: str


class AcceptTerminationProposalInputs(TypedDict):
    accepted_on: str
    confirmed: bool


class _RequiredCorrectStartDateInputs(TypedDict):
    contract_starts_on: str
    reason: str


class CorrectStartDateInputs(_RequiredCorrectStartDateInputs, total=False):
    occupancy_starts_on: str | None


class _RequiredDecideRenewalOptionInputs(TypedDict):
    status: str
    decided_on: str


class DecideRenewalOptionInputs(_RequiredDecideRenewalOptionInputs, total=False):
    notes: str | None
    correct_decision: bool


class RetireTerminationProposalInputs(TypedDict):
    status: str
    decided_on: str | None
    reason: str
    correlation: str


class CloseOpenTerminationProposalsInputs(TypedDict):
    status: str
    decided_on: str
    reason: str
    correlation: str


class WithdrawPendingTerminationsInputs(TypedDict):
    today: str
    now: str
    reason: str
    correlation: str


class CorrectMoveOutInputs(TypedDict):
    actual_move_out_on: str | None
    reason: str
    confirmed: bool


class _RequiredCloseInputs(TypedDict):
    status: str
    reason: str | None
    move_out_on: str
    confirmed: bool
    expected_revision: int
    expected_lease_revision: int
    idempotency_key: str


class CloseInputs(_RequiredCloseInputs, total=False):
    termination_case_id: str | None


class _RequiredBeginLeaseOccupancyInputs(TypedDict):
    now: str
    correlation: str
    expected_revision: int
    idempotency_key: str
    request_context: dict[str, object]


class BeginLeaseOccupancyInputs(_RequiredBeginLeaseOccupancyInputs, total=False):
    record_existing: bool


class _RequiredApplyLeaseTimelineInputs(TypedDict):
    replacements: tuple[SpaceOccupancyPeriod, ...]
    inserts: tuple[SpaceOccupancyPeriod, ...]
    expected_revision: int
    idempotency_key: str
    request_context: dict[str, object]


class ApplyLeaseTimelineInputs(_RequiredApplyLeaseTimelineInputs, total=False):
    authorized_replacement_ids: frozenset[str]
