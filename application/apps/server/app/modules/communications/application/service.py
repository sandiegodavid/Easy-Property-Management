"""COM-001 workflows.  All state changes go through one transaction port."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import TypedDict, Unpack
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.communications.application.ports import (
    CommunicationListQuery,
    CommunicationTransaction,
    CommunicationUnitOfWork,
)
from app.modules.communications.domain.models import (
    Communication,
    CommunicationLink,
    CommunicationOperation,
    CommunicationParticipant,
)


class CommunicationListOptions(TypedDict, total=False):
    status: str | None
    direction: str | None
    channel: str | None
    party_id: str | None
    entity_type: str | None
    entity_id: str | None
    limit: int
    cursor: str | None
    occurred_on_or_after: str | None
    occurred_on_or_before: str | None
    linked_task_status: str | None


DIRECTIONS = frozenset({"inbound", "outbound", "internal"})
CHANNELS = frozenset({"phone", "email", "sms", "in_person", "letter", "other"})
PARTICIPANT_ROLES = frozenset({"sender", "recipient", "reporter", "other"})
LINK_TYPES = frozenset(
    {
        "party",
        "property",
        "space",
        "lease",
        "rent_expectation",
        "rent_receipt",
        "renewal_option",
        "task",
        "maintenance_issue",
        "owner_concern",
        "intake_source",
    }
)


MAX_CHILDREN = 50


class CommunicationError(ValueError):
    code = "communication_validation"


class CommunicationNotFoundError(CommunicationError):
    code = "communication_not_found"


class CommunicationConflictError(CommunicationError):
    def __init__(self, message: str, code: str = "communication_conflict") -> None:
        super().__init__(message)
        self.code = code


class CommunicationStaleRevisionError(CommunicationConflictError):
    def __init__(self, current_revision: int) -> None:
        super().__init__("Communication revision has changed.", "stale_revision")
        self.current_revision = current_revision


class CommunicationChangedKeyError(CommunicationConflictError):
    def __init__(self) -> None:
        super().__init__("Idempotency key was reused with different input.", "idempotency_conflict")


@dataclass(frozen=True)
class ParticipantInput:
    party_id: str
    role: str
    party_contact_method_id: str | None = None

    def __post_init__(self) -> None:
        _uuid(self.party_id, "partyId")
        if self.party_contact_method_id is not None:
            _uuid(self.party_contact_method_id, "partyContactMethodId")
        if self.role not in PARTICIPANT_ROLES:
            raise CommunicationError("Participant role is invalid.")


@dataclass(frozen=True)
class LinkInput:
    entity_type: str
    entity_id: str

    def __post_init__(self) -> None:
        if self.entity_type not in LINK_TYPES:
            raise CommunicationError("Communication link type is unsupported.")
        _uuid(self.entity_id, "entityId")


@dataclass(frozen=True)
class FollowUpInput:
    title: str
    notes: str | None = None
    due_at_utc: str | None = None
    due_timezone: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.title, str) or not (title := self.title.strip()) or len(title) > 240:
            raise CommunicationError("Follow-up title must contain 1 to 240 characters.")
        object.__setattr__(self, "title", title)
        if self.notes is not None and (not isinstance(self.notes, str) or len(self.notes) > 10_000):
            raise CommunicationError("Follow-up notes are invalid.")
        if self.due_at_utc is not None:
            _instant(self.due_at_utc, "dueAtUtc")
            if not isinstance(self.due_timezone, str):
                raise CommunicationError("A follow-up due time requires dueTimezone.")
            _zone(self.due_timezone)


@dataclass(frozen=True)
class CommunicationCommand:
    direction: str
    channel: str
    subject: str
    body: str
    occurred_at_utc: str | None
    occurred_timezone: str | None
    participants: tuple[ParticipantInput, ...]
    links: tuple[LinkInput, ...] = ()
    follow_up: FollowUpInput | None = None
    record: bool = False

    def __post_init__(self) -> None:
        if self.direction not in DIRECTIONS or self.channel not in CHANNELS:
            raise CommunicationError("Direction or channel is invalid.")
        object.__setattr__(self, "subject", _text(self.subject, "subject", 240))
        object.__setattr__(self, "body", _text(self.body, "body", 10_000))
        if self.occurred_at_utc is not None:
            _instant(self.occurred_at_utc, "occurredAtUtc")
        if self.occurred_timezone is not None:
            _zone(self.occurred_timezone)
        _check_size(self.participants, self.links)
        if not isinstance(self.participants, tuple) or not self.participants:
            raise CommunicationError("At least one participant is required.")
        if any(not isinstance(item, ParticipantInput) for item in self.participants):
            raise CommunicationError("Participants are invalid.")
        if any(not isinstance(item, LinkInput) for item in self.links):
            raise CommunicationError("Links are invalid.")
        if self.follow_up is not None and not isinstance(self.follow_up, FollowUpInput):
            raise CommunicationError("Follow-up is invalid.")
        if not isinstance(self.record, bool):
            raise CommunicationError("record must be a boolean.")


@dataclass(frozen=True)
class PatchCommand:
    subject: str | None = None
    body: str | None = None
    occurred_at_utc: str | None = None
    occurred_timezone: str | None = None
    participants: tuple[ParticipantInput, ...] | None = None
    links: tuple[LinkInput, ...] | None = None
    direction: str | None = None
    channel: str | None = None

    def __post_init__(self) -> None:
        if self.direction is not None and self.direction not in DIRECTIONS:
            raise CommunicationError("Direction is invalid.")
        if self.channel is not None and self.channel not in CHANNELS:
            raise CommunicationError("Channel is invalid.")
        if self.subject is not None:
            object.__setattr__(self, "subject", _text(self.subject, "subject", 240))
        if self.body is not None:
            object.__setattr__(self, "body", _text(self.body, "body", 10_000))
        if self.occurred_at_utc is not None:
            _instant(self.occurred_at_utc, "occurredAtUtc")
        if self.occurred_timezone is not None:
            _zone(self.occurred_timezone)
        _check_size(self.participants, self.links)
        if self.participants is not None and (
            not self.participants
            or any(not isinstance(x, ParticipantInput) for x in self.participants)
        ):
            raise CommunicationError("At least one valid participant is required.")
        if self.links is not None and any(not isinstance(x, LinkInput) for x in self.links):
            raise CommunicationError("Links are invalid.")


class CommunicationService:
    def __init__(self, unit_of_work: CommunicationUnitOfWork) -> None:
        self.unit_of_work = unit_of_work

    def create(
        self, command: CommunicationCommand, idempotency_key: str, expected_revision: int
    ) -> dict[str, object]:
        idempotency_key = _metadata(idempotency_key, expected_revision)
        if not command.record and command.follow_up is not None:
            raise CommunicationError("Add a follow-up task when you record this draft.")
        request = _request("created", None, command, expected_revision)
        fingerprint = _digest(request)
        now = _now()
        correlation_id = str(uuid4())
        candidate = Communication(
            str(uuid4()),
            command.direction,
            command.channel,
            command.subject,
            command.body,
            _utc(command.occurred_at_utc) if command.occurred_at_utc else now,
            command.occurred_timezone or "UTC",
            "recorded" if command.record else "draft",
            now if command.record else None,
            None,
            None,
            None,
            now,
            now,
        )

        def operation(tx: CommunicationTransaction) -> dict[str, object]:
            prior = self._idempotent(tx, idempotency_key, fingerprint)
            if prior:
                return json.loads(prior.response_json)
            if expected_revision != 0:
                raise CommunicationStaleRevisionError(0)
            participants, links, zones = self._validated_children(
                tx, candidate.id, command.participants, command.links
            )
            communication = replace(
                candidate,
                occurred_timezone=command.occurred_timezone
                or next((zone for zone in zones if zone), "UTC"),
            )
            self._validate_timezone(communication.occurred_timezone, zones)
            tx.insert_communication(communication)
            for item in participants:
                tx.insert_participant(item)
            for item in links:
                tx.insert_link(item)
            self._audit_created(tx, communication, participants, links, correlation_id)
            if command.record:
                tx.record_change(
                    entity_type="communication",
                    entity_id=communication.id,
                    action="recorded",
                    before={**communication.to_dict(), "status": "draft", "recordedAt": None},
                    after=communication.to_dict(),
                    reason="communication_recorded",
                    correlation_id=correlation_id,
                )
            follow_up_task_id = None
            if command.follow_up:
                task = tx.create_follow_up(
                    communication=communication,
                    follow_up=command.follow_up,
                )
                task_id = str(task["id"])
                follow_up_task_id = task_id
                tx.record_change(
                    entity_type="task",
                    entity_id=task_id,
                    action="created",
                    before=None,
                    after=task,
                    reason="communication_follow_up",
                    correlation_id=correlation_id,
                )
                tx.record_change(
                    entity_type="communication",
                    entity_id=communication.id,
                    action="follow_up_created",
                    before=None,
                    after={"taskId": task_id},
                    reason="communication_follow_up",
                    correlation_id=correlation_id,
                )
            return self._complete(
                tx,
                "created",
                None,
                communication.id,
                idempotency_key,
                request,
                expected_revision,
                correlation_id,
                follow_up_task_id,
            )

        return self.unit_of_work.write(operation)

    def record(
        self,
        communication_id: str,
        follow_up: FollowUpInput | None,
        idempotency_key: str,
        expected_revision: int,
    ) -> dict[str, object]:
        _uuid(communication_id, "communicationId")
        idempotency_key = _metadata(idempotency_key, expected_revision)
        request = _request("recorded", communication_id, follow_up, expected_revision)
        fingerprint = _digest(request)

        def operation(tx: CommunicationTransaction) -> dict[str, object]:
            prior = self._idempotent(tx, idempotency_key, fingerprint)
            if prior:
                return json.loads(prior.response_json)
            current = self._require(tx, communication_id)
            self._revision(current, expected_revision)
            if current.status != "draft":
                raise CommunicationConflictError("Only drafts can be recorded.", "draft_required")
            # A draft is only a proposal: participant/contact eligibility is checked again
            # immediately before immutable history is created.
            tx.participant_snapshots(tx.participants(current.id))
            now = _now()
            correlation_id = str(uuid4())
            updated = replace(
                current,
                status="recorded",
                recorded_at=now,
                updated_at=now,
                revision=current.revision + 1,
            )
            links, zones = self._refresh_link_snapshots(tx, tx.links(current.id), correlation_id)
            self._validate_timezone(updated.occurred_timezone, zones)
            tx.replace_communication(updated)
            tx.record_change(
                entity_type="communication",
                entity_id=current.id,
                action="recorded",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="communication_recorded",
                correlation_id=correlation_id,
            )
            follow_up_task_id = None
            if follow_up:
                task = tx.create_follow_up(
                    communication=updated,
                    follow_up=follow_up,
                )
                task_id = str(task["id"])
                follow_up_task_id = task_id
                tx.record_change(
                    entity_type="task",
                    entity_id=task_id,
                    action="created",
                    before=None,
                    after=task,
                    reason="communication_follow_up",
                    correlation_id=correlation_id,
                )
                tx.record_change(
                    entity_type="communication",
                    entity_id=current.id,
                    action="follow_up_created",
                    before=None,
                    after={"taskId": task_id},
                    reason="communication_follow_up",
                    correlation_id=correlation_id,
                )
            return self._complete(
                tx,
                "recorded",
                current.id,
                current.id,
                idempotency_key,
                request,
                expected_revision,
                correlation_id,
                follow_up_task_id,
            )

        return self.unit_of_work.write(operation)

    def patch(
        self,
        communication_id: str,
        command: PatchCommand,
        idempotency_key: str,
        expected_revision: int,
    ) -> dict[str, object]:
        _uuid(communication_id, "communicationId")
        idempotency_key = _metadata(idempotency_key, expected_revision)
        request = _request("patched", communication_id, command, expected_revision)
        fingerprint = _digest(request)

        def operation(tx: CommunicationTransaction) -> dict[str, object]:
            return self._apply_patch(
                tx,
                (communication_id, command),
                (idempotency_key, expected_revision, request, fingerprint),
            )

        return self.unit_of_work.write(operation)

    def _apply_patch(self, tx: CommunicationTransaction, target, meta) -> dict[str, object]:
        communication_id, command = target
        idempotency_key, expected_revision, request, fingerprint = meta
        prior = self._idempotent(tx, idempotency_key, fingerprint)
        if prior:
            return json.loads(prior.response_json)
        current = self._require(tx, communication_id)
        self._revision(current, expected_revision)
        if current.status != "draft":
            raise CommunicationConflictError("Only drafts can be edited.", "draft_required")
        if self._unchanged(tx, current, command):
            return self._complete(
                tx,
                "patched",
                current.id,
                current.id,
                idempotency_key,
                request,
                expected_revision,
                str(uuid4()),
                None,
                "no_op",
            )
        correlation_id = str(uuid4())
        updated = replace(
            current,
            direction=command.direction or current.direction,
            channel=command.channel or current.channel,
            subject=command.subject if command.subject is not None else current.subject,
            body=command.body if command.body is not None else current.body,
            occurred_at_utc=_utc(command.occurred_at_utc)
            if command.occurred_at_utc
            else current.occurred_at_utc,
            occurred_timezone=command.occurred_timezone or current.occurred_timezone,
            updated_at=_now(),
            revision=current.revision + 1,
        )
        old_participants = tx.participants(current.id)
        old_links = tx.links(current.id)
        participants = (
            old_participants
            if command.participants is None
            else self._validated_children(tx, current.id, command.participants, ())[0]
        )
        links = (
            old_links
            if command.links is None
            else self._validated_children(tx, current.id, (), command.links)[1]
        )
        if command.links is None:
            links, zones = self._refresh_link_snapshots(tx, links, correlation_id)
        else:
            zones = [item.property_timezone_snapshot for item in links]
        if command.occurred_timezone is None and command.links is not None:
            updated = replace(
                updated, occurred_timezone=next((zone for zone in zones if zone), "UTC")
            )
        self._validate_timezone(updated.occurred_timezone, zones)
        tx.replace_communication(updated)
        tx.record_change(
            entity_type="communication",
            entity_id=current.id,
            action="updated",
            before=current.to_dict(),
            after=updated.to_dict(),
            reason="communication_updated",
            correlation_id=correlation_id,
        )
        if command.participants is not None:
            _replace_patched_participants(
                tx, current.id, old_participants, (participants, correlation_id)
            )
        if command.links is not None:
            _replace_patched_links(tx, current.id, old_links, (links, correlation_id))
        return self._complete(
            tx,
            "patched",
            current.id,
            current.id,
            idempotency_key,
            request,
            expected_revision,
            correlation_id,
            None,
        )

    def correct(
        self,
        source_id: str,
        command: CommunicationCommand,
        correction_reason: str,
        idempotency_key: str,
        expected_revision: int,
    ) -> dict[str, object]:
        _uuid(source_id, "communicationId")
        idempotency_key = _metadata(idempotency_key, expected_revision)
        reason = _text(correction_reason, "correctionReason", 1000)
        request = _request("corrected", source_id, (command, reason), expected_revision)
        fingerprint = _digest(request)
        now = _now()
        correlation_id = str(uuid4())

        def operation(tx: CommunicationTransaction) -> dict[str, object]:
            prior = self._idempotent(tx, idempotency_key, fingerprint)
            if prior:
                return json.loads(prior.response_json)
            source = self._require(tx, source_id)
            self._revision(source, expected_revision)
            if source.status != "recorded" or source.superseded_by_communication_id:
                raise CommunicationConflictError(
                    "Only a current recorded communication can be corrected.", "correction_conflict"
                )
            replacement = Communication(
                str(uuid4()),
                command.direction,
                command.channel,
                command.subject,
                command.body,
                _utc(command.occurred_at_utc)
                if command.occurred_at_utc
                else source.occurred_at_utc,
                command.occurred_timezone or source.occurred_timezone,
                "recorded",
                now,
                source.id,
                None,
                reason,
                now,
                now,
            )
            participants, links, zones = self._validated_children(
                tx, replacement.id, command.participants, command.links
            )
            self._validate_timezone(replacement.occurred_timezone, zones)
            superseded = replace(
                source,
                status="superseded",
                superseded_by_communication_id=replacement.id,
                updated_at=now,
                revision=source.revision + 1,
            )
            # Insert the child first so the source's forward foreign key is never dangling.
            tx.insert_communication(replacement)
            tx.replace_communication(superseded)
            for item in participants:
                tx.insert_participant(item)
            for item in links:
                tx.insert_link(item)
            tx.record_change(
                entity_type="communication",
                entity_id=source.id,
                action="superseded",
                before=source.to_dict(),
                after=superseded.to_dict(),
                reason="communication_corrected",
                correlation_id=correlation_id,
            )
            self._audit_created(tx, replacement, participants, links, correlation_id)
            follow_up_task_id = None
            if command.follow_up:
                task = tx.create_follow_up(
                    communication=replacement,
                    follow_up=command.follow_up,
                )
                task_id = str(task["id"])
                follow_up_task_id = task_id
                tx.record_change(
                    entity_type="task",
                    entity_id=task_id,
                    action="created",
                    before=None,
                    after=task,
                    reason="communication_follow_up",
                    correlation_id=correlation_id,
                )
                tx.record_change(
                    entity_type="communication",
                    entity_id=replacement.id,
                    action="follow_up_created",
                    before=None,
                    after={"taskId": task_id},
                    reason="communication_follow_up",
                    correlation_id=correlation_id,
                )
            return self._complete(
                tx,
                "corrected",
                source.id,
                replacement.id,
                idempotency_key,
                request,
                expected_revision,
                correlation_id,
                follow_up_task_id,
            )

        return self.unit_of_work.write(operation)

    def discard(
        self, communication_id: str, idempotency_key: str, expected_revision: int
    ) -> dict[str, object]:
        _uuid(communication_id, "communicationId")
        idempotency_key = _metadata(idempotency_key, expected_revision)
        request = _request("discarded", communication_id, None, expected_revision)
        fingerprint = _digest(request)

        def operation(tx: CommunicationTransaction) -> dict[str, object]:
            prior = self._idempotent(tx, idempotency_key, fingerprint)
            if prior:
                return json.loads(prior.response_json)
            current = self._require(tx, communication_id)
            self._revision(current, expected_revision)
            if current.status != "draft":
                raise CommunicationConflictError("Only a conversation draft can be discarded.")
            if tx.task_views(current.id):
                raise CommunicationConflictError(
                    "Remove or reassign the linked tasks before discarding this draft."
                )
            updated = replace(
                current, status="discarded", updated_at=_now(), revision=current.revision + 1
            )
            tx.replace_communication(updated)
            correlation_id = str(uuid4())
            tx.record_change(
                entity_type="communication",
                entity_id=current.id,
                action="discarded",
                before=current.to_dict(),
                after=updated.to_dict(),
                reason="communication_draft_discarded",
                correlation_id=correlation_id,
            )
            return self._complete(
                tx,
                "discarded",
                current.id,
                current.id,
                idempotency_key,
                request,
                expected_revision,
                correlation_id,
                None,
            )

        return self.unit_of_work.write(operation)

    def get(self, communication_id: str, offset=0) -> dict[str, object]:
        _uuid(communication_id, "communicationId")

        def read(tx: CommunicationTransaction):
            view = self._view(tx, communication_id)
            inherited = (
                tx.inherited_tasks(communication_id, offset, 51)
                if view["status"] == "recorded" and view["supersedesCommunicationId"]
                else []
            )
            return {
                **view,
                "earlierFollowUpTasks": inherited[:50],
                "nextEarlierOffset": offset + 50 if len(inherited) > 50 else None,
            }

        return self.unit_of_work.read(read)

    def receipt(self, operation_id: str) -> dict[str, object]:
        operation_id = _uuid(operation_id, "operationId")

        def read(tx: CommunicationTransaction) -> dict[str, object]:
            operation = tx.operation_by_id(operation_id)
            if operation is None:
                raise CommunicationNotFoundError("Communication operation was not found.")
            return json.loads(operation.response_json)

        return self.unit_of_work.read(read)

    def _revision(self, current: Communication, expected_revision: int) -> None:
        if current.revision != expected_revision:
            raise CommunicationStaleRevisionError(current.revision)

    def _unchanged(
        self, tx: CommunicationTransaction, current: Communication, command: PatchCommand
    ) -> bool:
        if not _scalar_fields_unchanged(current, command):
            return False
        if command.participants is not None and not _participants_unchanged(
            tx.participants(current.id), command.participants
        ):
            return False
        if command.links is not None and not _links_unchanged(tx.links(current.id), command.links):
            return False
        return True

    def _complete(
        self,
        tx: CommunicationTransaction,
        action: str,
        *details,
    ) -> dict[str, object]:
        (
            target,
            result,
            key,
            request,
            expected_revision,
            correlation_id,
            follow_up_task_id,
            *rest,
        ) = details
        outcome = rest[0] if rest else "applied"
        operation_id = str(uuid4())
        response = {**self._view(tx, result), "operationId": operation_id, "outcome": outcome}
        response_json = _canonical(response)
        tx.insert_operation(
            CommunicationOperation(
                operation_id,
                target,
                result,
                action,
                key,
                _digest(request),
                correlation_id,
                _now(),
                follow_up_task_id,
                expected_revision,
                int(response["revision"]),
                outcome,
                request,
                response_json,
            )
        )
        return json.loads(response_json)

    def list(
        self, **options: Unpack[CommunicationListOptions]
    ) -> tuple[list[dict[str, object]], str | None]:
        query, limit = _parse_communication_list_options(options)

        def read(tx: CommunicationTransaction):
            items, scanned_cursor = tx.list_views(query)
            tx.list_card_details(items[:limit])
            return items, scanned_cursor

        items, scanned_cursor = self.unit_of_work.read(read)
        page = items[:limit]
        next_cursor = (
            _encode_cursor(page[-1])
            if len(items) > limit and page
            else (_encode_cursor_values(scanned_cursor) if scanned_cursor else None)
        )
        return page, next_cursor

    def _idempotent(
        self, tx: CommunicationTransaction, key: str, fingerprint: str
    ) -> CommunicationOperation | None:
        existing = tx.operation(key)
        if existing is None:
            return None
        if existing.request_fingerprint != fingerprint:
            raise CommunicationChangedKeyError()
        return existing

    def _require(self, tx: CommunicationTransaction, item_id: str) -> Communication:
        item = tx.communication(item_id)
        if item is None:
            raise CommunicationNotFoundError("Communication was not found.")
        return item

    def _validated_children(
        self,
        tx: CommunicationTransaction,
        communication_id: str,
        participants: tuple[ParticipantInput, ...],
        links: tuple[LinkInput, ...],
    ) -> tuple[list[CommunicationParticipant], list[CommunicationLink], list[str | None]]:
        seen = set()
        output: list[CommunicationParticipant] = []
        snapshots = tx.participant_snapshots(participants)
        for item in participants:
            key = (item.party_id, item.party_contact_method_id, item.role)
            if key in seen:
                raise CommunicationError("Duplicate participant.")
            seen.add(key)
            party_name, contact = snapshots[item.party_id, item.party_contact_method_id]
            output.append(
                CommunicationParticipant(
                    str(uuid4()),
                    communication_id,
                    item.party_id,
                    item.party_contact_method_id,
                    item.role,
                    party_name,
                    contact,
                )
            )
        link_seen = set()
        output_links: list[CommunicationLink] = []
        zones: list[str | None] = []
        resolved = tx.link_zones(links)
        for item in links:
            key = (item.entity_type, item.entity_id)
            if key in link_seen:
                raise CommunicationError("Duplicate communication link.")
            link_seen.add(key)
            zone = resolved[key]
            zones.append(zone)
            output_links.append(
                CommunicationLink(
                    str(uuid4()),
                    communication_id,
                    item.entity_type,
                    item.entity_id,
                    zone,
                )
            )
        return output, output_links, zones

    def _validate_timezone(self, timezone: str, resolved_zones: list[str | None]) -> None:
        zones = {zone for zone in resolved_zones if zone}
        if len(zones) > 1 or (zones and timezone not in zones):
            raise CommunicationConflictError(
                "Linked property contexts require one matching time zone.", "timezone_conflict"
            )

    def _refresh_link_snapshots(
        self,
        tx: CommunicationTransaction,
        links: list[CommunicationLink],
        correlation_id: str,
    ) -> tuple[list[CommunicationLink], list[str | None]]:
        refreshed: list[CommunicationLink] = []
        zones: list[str | None] = []
        resolved = tx.link_zones(links)
        for link in links:
            zone = resolved[link.entity_type, link.entity_id]
            zones.append(zone)
            updated = replace(link, property_timezone_snapshot=zone)
            if updated != link:
                tx.replace_link(updated)
                tx.record_change(
                    entity_type="communication_link",
                    entity_id=link.id,
                    action="updated",
                    before=link.to_dict(),
                    after=updated.to_dict(),
                    reason="communication_link_timezone_refreshed",
                    correlation_id=correlation_id,
                )
            refreshed.append(updated)
        return refreshed, zones

    def _audit_created(
        self,
        tx: CommunicationTransaction,
        communication: Communication,
        participants: list[CommunicationParticipant],
        links: list[CommunicationLink],
        correlation_id: str,
    ) -> None:
        tx.record_change(
            entity_type="communication",
            entity_id=communication.id,
            action="created",
            before=None,
            after=communication.to_dict(),
            reason="communication_created",
            correlation_id=correlation_id,
        )
        for item in participants:
            tx.record_change(
                entity_type="communication_participant",
                entity_id=item.id,
                action="created",
                before=None,
                after=item.to_dict(),
                reason="communication_participant_created",
                correlation_id=correlation_id,
            )
        for item in links:
            tx.record_change(
                entity_type="communication_link",
                entity_id=item.id,
                action="created",
                before=None,
                after=item.to_dict(),
                reason="communication_link_created",
                correlation_id=correlation_id,
            )

    def _view(self, tx: CommunicationTransaction, communication_id: str) -> dict[str, object]:
        item = self._require(tx, communication_id)
        links = []
        stored = tx.links(item.id)
        contexts = tx.link_contexts(stored)
        for link in stored:
            value = link.to_dict()
            context = contexts.get((link.entity_type, link.entity_id))
            if context is not None:
                value["context"] = dict(context)
            links.append(value)
        return {
            **item.to_dict(),
            "participants": [x.to_dict() for x in tx.participants(item.id)],
            "links": links,
            "followUpTasks": tx.task_views(item.id),
        }


def _check_size(participants, links):
    if any(
        isinstance(items, (tuple, list)) and len(items) > MAX_CHILDREN
        for items in (participants, links)
    ):
        raise CommunicationError(
            f"Use at most {MAX_CHILDREN} participants and {MAX_CHILDREN} links."
        )


def _text(value: object, name: str, maximum: int) -> str:
    if not isinstance(value, str) or not (text := value.strip()) or len(text) > maximum:
        raise CommunicationError(f"{name} must contain 1 to {maximum} characters.")
    return text


def _uuid(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise CommunicationError(f"{name} must be a UUID.")
    try:
        return str(UUID(value))
    except ValueError as error:
        raise CommunicationError(f"{name} must be a UUID.") from error


def _zone(value: object) -> None:
    if not isinstance(value, str):
        raise CommunicationError("occurredTimezone must be an IANA time zone.")
    try:
        ZoneInfo(value)
    except ZoneInfoNotFoundError as error:
        raise CommunicationError("occurredTimezone must be an IANA time zone.") from error


def _instant(value: object, name: str) -> None:
    if not isinstance(value, str):
        raise CommunicationError(f"{name} must be an aware timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise CommunicationError(f"{name} must be an aware timestamp.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CommunicationError(f"{name} must be an aware timestamp.")


def _date(value: object, name: str) -> date:
    if not isinstance(value, str):
        raise CommunicationError(f"{name} must be an ISO date.")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise CommunicationError(f"{name} must be an ISO date.") from error


def _utc(value: str) -> str:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).isoformat()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _metadata(key: str, revision: int) -> str:
    key = _uuid(key, "idempotencyKey")
    if type(revision) is not int or revision < 0:
        raise CommunicationError("expectedRevision must be a nonnegative integer.")
    return key


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def command_fingerprint(
    action: str, target: str | None, command: object, expected_revision: int
) -> str:
    """Fingerprint the owning command contract for durable outcome reconciliation."""
    if action not in {"created", "patched", "recorded", "corrected"}:
        raise CommunicationError("Communication action is invalid.")
    if type(expected_revision) is not int or expected_revision < 0:
        raise CommunicationError("expectedRevision must be a nonnegative integer.")
    if target is not None:
        _uuid(target, "communicationId")
    return _digest(_request(action, target, command, expected_revision))


def _request(action: str, target: str | None, value: object, expected_revision: int) -> str:
    def encode(item: object) -> object:
        if hasattr(item, "__dict__"):
            return {key: encode(child) for key, child in item.__dict__.items()}
        if isinstance(item, tuple):
            return [encode(child) for child in item]
        return item

    return _canonical(
        {
            "action": action,
            "target": target,
            "value": encode(value),
            "expectedRevision": expected_revision,
        }
    )


def _cursor(value: str) -> tuple[str, str]:
    try:
        parsed = json.loads(base64.urlsafe_b64decode(value.encode()).decode())
        if not isinstance(parsed, dict) or not isinstance(parsed.get("occurredAtUtc"), str):
            raise ValueError
        return parsed["occurredAtUtc"], _uuid(parsed.get("id"), "cursor")
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        raise CommunicationError("cursor is invalid.") from error


def _encode_cursor(item: dict[str, object]) -> str:
    return base64.urlsafe_b64encode(
        json.dumps(
            {"occurredAtUtc": item["occurredAtUtc"], "id": item["id"]}, separators=(",", ":")
        ).encode()
    ).decode()


def _encode_cursor_values(value: tuple[str, str]) -> str:
    return base64.urlsafe_b64encode(
        json.dumps({"occurredAtUtc": value[0], "id": value[1]}, separators=(",", ":")).encode()
    ).decode()


def _replace_patched_participants(tx, communication_id, old_participants, replacement) -> None:
    participants, correlation_id = replacement
    tx.delete_participants(communication_id)
    for item in old_participants:
        tx.record_change(
            entity_type="communication_participant",
            entity_id=item.id,
            action="deleted",
            before=item.to_dict(),
            after=None,
            reason="communication_participant_replaced",
            correlation_id=correlation_id,
        )
    for item in participants:
        tx.insert_participant(item)
        tx.record_change(
            entity_type="communication_participant",
            entity_id=item.id,
            action="created",
            before=None,
            after=item.to_dict(),
            reason="communication_participant_replaced",
            correlation_id=correlation_id,
        )


def _replace_patched_links(tx, communication_id, old_links, replacement) -> None:
    links, correlation_id = replacement
    tx.delete_links(communication_id)
    for item in old_links:
        tx.record_change(
            entity_type="communication_link",
            entity_id=item.id,
            action="deleted",
            before=item.to_dict(),
            after=None,
            reason="communication_link_replaced",
            correlation_id=correlation_id,
        )
    for item in links:
        tx.insert_link(item)
        tx.record_change(
            entity_type="communication_link",
            entity_id=item.id,
            action="created",
            before=None,
            after=item.to_dict(),
            reason="communication_link_replaced",
            correlation_id=correlation_id,
        )


def _scalar_fields_unchanged(current: Communication, command: PatchCommand) -> bool:
    for name in ("subject", "body", "occurred_at_utc", "occurred_timezone", "direction", "channel"):
        value = getattr(command, name)
        if value is not None:
            if name == "occurred_at_utc":
                value = _utc(value)
            if value != getattr(current, name):
                return False
    return True


def _participants_unchanged(existing, requested) -> bool:
    actual = {(x.party_id, x.party_contact_method_id, x.role) for x in existing}
    supplied = [(x.party_id, x.party_contact_method_id, x.role) for x in requested]
    if len(supplied) != len(set(supplied)):
        raise CommunicationError("Duplicate participant.")
    return actual == set(supplied)


def _links_unchanged(existing, requested) -> bool:
    actual = {(x.entity_type, x.entity_id) for x in existing}
    supplied = [(x.entity_type, x.entity_id) for x in requested]
    if len(supplied) != len(set(supplied)):
        raise CommunicationError("Duplicate communication link.")
    return actual == set(supplied)


def _parse_communication_list_options(
    options: CommunicationListOptions,
) -> tuple[CommunicationListQuery, int]:
    status = options.get("status")
    direction = options.get("direction")
    channel = options.get("channel")
    party_id = options.get("party_id")
    entity_type = options.get("entity_type")
    entity_id = options.get("entity_id")
    limit = options.get("limit", 100)
    cursor = options.get("cursor")
    occurred_on_or_after = options.get("occurred_on_or_after")
    occurred_on_or_before = options.get("occurred_on_or_before")
    linked_task_status = options.get("linked_task_status")
    # The adapter owns bounded filtered queries; validation remains an app rule.
    _validate_comm_list_enums(status, direction, channel, linked_task_status)
    _validate_comm_list_targets(party_id, entity_type, entity_id, limit)
    start = _date(occurred_on_or_after, "occurredOnOrAfter") if occurred_on_or_after else None
    end = _date(occurred_on_or_before, "occurredOnOrBefore") if occurred_on_or_before else None
    if start and end and start > end:
        raise CommunicationError("Occurrence date range is invalid.")
    cursor_values = _cursor(cursor) if cursor else None
    return (
        CommunicationListQuery(
            status=status,
            direction=direction,
            channel=channel,
            party_id=party_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit + 1,
            cursor=cursor_values,
            occurred_on_or_after=start.isoformat() if start else None,
            occurred_on_or_before=end.isoformat() if end else None,
            task_status=linked_task_status,
        ),
        limit,
    )


def _validate_comm_list_enums(status, direction, channel, linked_task_status) -> None:
    if status is not None and status not in {"draft", "recorded", "superseded", "discarded"}:
        raise CommunicationError("Status is invalid.")
    if direction is not None and direction not in DIRECTIONS:
        raise CommunicationError("Direction is invalid.")
    if channel is not None and channel not in CHANNELS:
        raise CommunicationError("Channel is invalid.")
    if linked_task_status is not None and linked_task_status not in {
        "open",
        "in_progress",
        "completed",
        "cancelled",
    }:
        raise CommunicationError("linkedTaskStatus is invalid.")


def _validate_comm_list_targets(party_id, entity_type, entity_id, limit) -> None:
    if party_id is not None:
        _uuid(party_id, "partyId")
    if entity_type is not None and entity_type not in LINK_TYPES:
        raise CommunicationError("Link type is invalid.")
    if entity_id is not None:
        _uuid(entity_id, "entityId")
    if (entity_type is None) != (entity_id is None):
        raise CommunicationError("entityType and entityId must be provided together.")
    if not isinstance(limit, int) or not 1 <= limit <= 100:
        raise CommunicationError("limit must be between 1 and 100.")
