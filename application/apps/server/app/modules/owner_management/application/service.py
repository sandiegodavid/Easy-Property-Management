from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps, loads
from typing import NotRequired, TypedDict, Unpack
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.modules.owner_management.application.ports import OwnerConcernUnitOfWork
from app.modules.owner_management.application.commands import (
    ConcernCommand,
    snapshot_view,
    execute_concern_command,
    fingerprint as command_fingerprint,
)
from app.platform.command_history import EmittedAudit
from app.modules.owner_management.domain.models import (
    ACTIVE_STATUSES,
    PRIORITIES,
    TERMINAL_STATUSES,
    Concern,
    ConcernCreateCommand,
    FollowUpInput,
    OwnerConcernConflictError,
    OwnerConcernError,
    OwnerConcernNotFoundError,
    text,
    timestamp,
    uuid,
)


class TransitionOptions(TypedDict):
    confirmed: bool
    narrative: NotRequired[str | None]
    task_review_token: NotRequired[str | None]
    expected_revision: int
    idempotency_key: str


class ConversationChoiceScope(TypedDict, total=False):
    concern_id: str | None
    property_id: str | None
    owner_id: str | None


class OwnerConcernService:
    def __init__(self, unit_of_work: OwnerConcernUnitOfWork, *, now=lambda: datetime.now(UTC)):
        self.unit_of_work = unit_of_work
        self.now = now

    def create(self, command: ConcernCreateCommand, *, expected_revision: int) -> dict[str, object]:
        payload = asdict(command)
        payload.pop("idempotency_key")
        for field in ("duplicate_review_token", "correction_reason"):
            if payload[field] is None:
                payload.pop(field)
        fingerprint = _fingerprint(payload | {"idempotency_key": command.idempotency_key})
        receipt = ConcernCommand(
            "create", None, expected_revision, command.idempotency_key, payload
        )

        def operation(tx):
            stamp = _stamp(self.now())

            def mutate(scope, _before, correlation):
                resolved = replace(command, raised_at_utc=command.raised_at_utc or stamp)
                context = self._context(tx, resolved)
                self._future_limit(resolved.raised_at_utc)
                if command.originating_communication_id and not tx.originating_communication(
                    command.originating_communication_id,
                    command.owner_party_id,
                    command.property_id,
                ):
                    raise OwnerConcernError(
                        "Originating communication is not compatible with the selected owner and property."
                    )
                if command.replaces_concern_id:
                    _validate_replacement_source(tx, command)
                self._check_duplicate_concerns(tx, command)
                item = Concern(
                    str(uuid4()),
                    command.owner_party_id,
                    str(context["owner_display_name"]),
                    command.property_id,
                    str(context["property_display_name"]),
                    command.space_id,
                    context.get("space_display_name"),
                    command.lease_id,
                    context.get("lease_display"),
                    command.tenant_party_id,
                    context.get("tenant_display_name"),
                    command.originating_communication_id,
                    command.concern_type,
                    command.summary,
                    command.description,
                    command.priority,
                    "open",
                    resolved.raised_at_utc,
                    str(context["time_zone"]),
                    stamp,
                    stamp,
                    None,
                    None,
                    None,
                    None,
                    command.replaces_concern_id,
                    (context.get("occupancy_status") or "unknown")
                    if command.concern_type == "vacancy"
                    else None,
                    (context.get("availability_status") or "unknown")
                    if command.concern_type == "vacancy"
                    else None,
                    context.get("available_on") if command.concern_type == "vacancy" else None,
                    command.idempotency_key,
                    fingerprint,
                )
                tx.insert_concern(item)
                audit_after = item.to_dict() | {
                    "historicalSelectionReason": command.historical_selection_reason,
                    "duplicateReason": command.duplicate_reason,
                    **(
                        {"correctionReason": command.correction_reason}
                        if command.correction_reason
                        else {}
                    ),
                }
                scope.emit_chain_snapshot(
                    item.id,
                    before=None,
                    after=audit_after,
                    reason="owner_concern_created",
                )
                task = None
                if command.follow_up:
                    task = self._create_follow_up(
                        tx,
                        scope,
                        item,
                        command.follow_up,
                        (
                            command.idempotency_key,
                            command_fingerprint(receipt.request()),
                            correlation,
                            stamp,
                            None,
                        ),
                    )
                return item, self._view(tx, item), True, task

            return execute_concern_command(
                tx, receipt, view=self._current_view, stamp=stamp, mutate=mutate
            )

        return self.unit_of_work.write(operation)

    def patch(
        self,
        concern_id: str,
        values: dict[str, object],
        *,
        expected_revision: int,
        idempotency_key: str,
    ) -> dict[str, object]:
        uuid(concern_id, "Concern ID")
        allowed = {"summary", "description", "priority"}
        if not set(values).issubset(allowed):
            raise OwnerConcernError("Patch contains unsupported fields.")
        receipt = ConcernCommand("patch", concern_id, expected_revision, idempotency_key, values)

        def operation(tx):
            stamp = _stamp(self.now())

            def mutate(scope, current, _correlation):
                if current.status not in ACTIVE_STATUSES:
                    raise OwnerConcernConflictError(
                        "Only active concerns can be edited.", "active_required"
                    )
                summary = (
                    text(values["summary"], "Summary", 240, required=True)
                    if "summary" in values
                    else current.summary
                )
                description = (
                    text(values["description"], "Description", 10_000, required=True)
                    if "description" in values
                    else current.description
                )
                priority = values.get("priority", current.priority)
                if priority not in PRIORITIES:
                    raise OwnerConcernError("Concern priority is invalid.")
                if (summary, description, priority) == (
                    current.summary,
                    current.description,
                    current.priority,
                ):
                    return current, self._view(tx, current), False, None
                updated = replace(
                    current,
                    summary=summary,
                    description=description,
                    priority=priority,
                    updated_at_utc=stamp,
                    revision=current.revision + 1,
                )
                tx.replace_concern(updated)
                scope.emit_chain_snapshot(
                    current.id,
                    before=current.to_dict(),
                    after=updated.to_dict(),
                    reason="owner_concern_updated",
                )
                return updated, self._view(tx, updated), True, None

            return execute_concern_command(
                tx, receipt, view=self._current_view, stamp=stamp, mutate=mutate
            )

        return self.unit_of_work.write(operation)

    def transition(
        self,
        concern_id: str,
        target: str,
        **options: Unpack[TransitionOptions],
    ) -> dict[str, object]:
        confirmed = options["confirmed"]
        narrative = options.get("narrative")
        task_review_token = options.get("task_review_token")
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        uuid(concern_id, "Concern ID")
        if confirmed is not True:
            raise OwnerConcernError("Explicit confirmation is required.")
        if target not in {"in_progress", "open", "resolved", "dismissed"}:
            raise OwnerConcernError("Concern status is invalid.")
        receipt = ConcernCommand(
            target,
            concern_id,
            expected_revision,
            idempotency_key,
            {"confirmed": confirmed, "narrative": narrative}
            | ({"task_review_token": task_review_token} if task_review_token is not None else {}),
        )

        def operation(tx):
            stamp = _stamp(self.now())

            def mutate(scope, current, _correlation):
                return self._apply_transition_mutation(
                    tx,
                    scope,
                    current,
                    (concern_id, target, narrative, task_review_token, stamp),
                )

            return execute_concern_command(
                tx, receipt, view=self._current_view, stamp=stamp, mutate=mutate
            )

        return self.unit_of_work.write(operation)

    def _apply_transition_mutation(self, tx, scope, current, request):
        concern_id, target, narrative, task_review_token, stamp = request
        _validate_transition_allowed(tx, concern_id, current, (target, task_review_token))
        narrative_value = _resolve_transition_narrative(tx, current, target, narrative)
        updated = replace(
            current,
            status=target,
            updated_at_utc=stamp,
            resolved_at_utc=stamp if target == "resolved" else None,
            resolution_summary=narrative_value if target == "resolved" else None,
            dismissed_at_utc=stamp if target == "dismissed" else None,
            dismissal_reason=narrative_value if target == "dismissed" else None,
            revision=current.revision + 1,
        )
        tx.replace_concern(updated)
        audit_after = updated.to_dict() | (
            {"reopenReason": narrative_value}
            if target == "open" and current.status in TERMINAL_STATUSES
            else {}
        )
        scope.emit_chain_snapshot(
            current.id,
            before=current.to_dict(),
            after=audit_after,
            reason="owner_concern_status_changed",
        )
        return updated, self._view(tx, updated), True, None

    def follow_up(
        self,
        concern_id: str,
        follow_up: FollowUpInput,
        idempotency_key: str,
        *,
        expected_revision: int,
    ) -> dict[str, object]:
        if not isinstance(follow_up, FollowUpInput):
            raise OwnerConcernError("Follow-up input is invalid.")
        uuid(concern_id, "Concern ID")
        uuid(idempotency_key, "Idempotency key")
        receipt = ConcernCommand(
            "follow_up", concern_id, expected_revision, idempotency_key, asdict(follow_up)
        )

        def operation(tx):
            stamp = _stamp(self.now())

            def mutate(scope, concern, correlation):
                if concern.status not in ACTIVE_STATUSES:
                    raise OwnerConcernConflictError(
                        "This concern is closed. Reopen it before adding a follow-up task.",
                        "lifecycle_conflict",
                    )
                updated = replace(concern, revision=concern.revision + 1, updated_at_utc=stamp)
                tx.replace_concern(updated)
                task = self._create_follow_up(
                    tx,
                    scope,
                    updated,
                    follow_up,
                    (
                        idempotency_key,
                        command_fingerprint(receipt.request()),
                        correlation,
                        stamp,
                        concern,
                    ),
                )
                return updated, self._view(tx, updated), True, task

            return execute_concern_command(
                tx, receipt, view=self._current_view, stamp=stamp, mutate=mutate
            )

        return self.unit_of_work.write(operation)

    def command_operation(self, operation_id: str) -> dict[str, object]:
        self._identifier(operation_id)
        return self.unit_of_work.read(
            lambda tx: snapshot_view(
                loads(_required(tx.command_operation(operation_id))["result_json"])
            )
        )

    def command_operation_by_key(self, key: str) -> dict[str, object]:
        self._identifier(key)
        return self.unit_of_work.read(
            lambda tx: snapshot_view(
                loads(_required(tx.command_operation_by_key(key))["result_json"])
            )
        )

    @staticmethod
    def _identifier(value):
        if not isinstance(value, str) or uuid(value, "Operation identity") != value:
            raise OwnerConcernError("Operation identity must be a canonical UUID.")

    def get(self, concern_id: str) -> dict[str, object]:
        uuid(concern_id, "Concern ID")
        return self.unit_of_work.read(
            lambda tx: self._view(tx, _required(tx.concern(concern_id)), live=True)
        )

    def files(self, concern_id: str, *, history=False, offset=0):
        return self.unit_of_work.read(
            lambda tx: tx.files(
                _required(tx.concern(concern_id)).id, history=history, offset=offset
            )
        )

    def linked_conversations(self, concern_id, offset):
        return self.unit_of_work.read(
            lambda tx: tx.linked_conversations(_required(tx.concern(concern_id)), offset)
        )

    def conversation_origins(self, communication_id: str):
        return self.unit_of_work.read(
            lambda tx: tx.conversation_origins(communication_id, self.now())
        )

    def conversation_choices(
        self,
        query: str,
        cursor: str | None,
        limit: int,
        **scope_options: Unpack[ConversationChoiceScope],
    ):
        concern_id = scope_options.get("concern_id")
        property_id = scope_options.get("property_id")
        owner_id = scope_options.get("owner_id")
        query = query.strip()
        scope = [concern_id, property_id, owner_id, query]
        after = None
        if cursor:
            try:
                cursor_scope, marker, stamp, item_id = loads(urlsafe_b64decode(cursor).decode())
                if cursor_scope != scope:
                    raise ValueError
                timestamp(stamp, "Conversation cursor time")
                uuid(item_id, "Conversation cursor record")
                after = (stamp, item_id)
            except Exception as error:
                raise OwnerConcernError(
                    "Conversation choices changed. Start the search again."
                ) from error

        def read(tx):
            source_marker = tx.read_marker()
            if cursor and source_marker != marker:
                raise OwnerConcernConflictError(
                    "Conversation choices changed. Start the search again.",
                    "concern_cursor_changed",
                )
            target = _required(tx.concern(concern_id)).property_id if concern_id else property_id
            rows = tx.conversation_choices((target, concern_id, owner_id), query, after, limit + 1)
            last = rows[limit - 1] if len(rows) > limit else None
            return {
                "items": rows[:limit],
                "nextCursor": urlsafe_b64encode(
                    dumps(
                        [scope, source_marker, last["occurredAtUtc"], last["id"]],
                        separators=(",", ":"),
                    ).encode()
                ).decode()
                if last
                else None,
            }

        return self.unit_of_work.read(read)

    def unlink_conversation(
        self, concern_id: str, communication_id: str, link_id: str, reason: str
    ) -> None:
        reason = text(reason, "Reason for unlinking", 1000, required=True)

        def write(tx):
            try:
                tx.unlink_conversation(
                    _required(tx.concern(concern_id)), communication_id, (link_id, reason)
                )
            except ValueError as error:
                raise OwnerConcernError(str(error)) from error

        self.unit_of_work.write(write)

    def link_conversation(self, concern_id: str, communication_id: str) -> None:
        def write(tx):
            concern = _required(tx.concern(concern_id))
            try:
                tx.link_conversation(concern, communication_id)
            except KeyError as error:
                raise OwnerConcernNotFoundError("Conversation not found.") from error
            except ValueError as error:
                raise OwnerConcernError(str(error)) from error

        self.unit_of_work.write(write)

    def list(
        self, *, page_size: int = 100, cursor: str | None = None, **filters
    ) -> tuple[list[dict[str, object]], str | None]:
        _validate_concern_list_filters(page_size, filters)
        capture = self.now().astimezone(UTC).replace(second=0, microsecond=0)
        binding = sha256(dumps([page_size, filters], sort_keys=True).encode()).hexdigest()
        cursor_values, marker = _decode_concern_list_cursor(cursor, binding, filters, capture)
        if filters.get("queue") in ("needs_action", "waiting"):
            filters["queue_as_of"] = capture
        date_filters = {
            key: filters.pop(key, None)
            for key in ("raised_local_on_or_after", "raised_local_on_or_before")
        }

        def read(tx):
            source_marker = tx.read_marker()
            if cursor and source_marker != marker:
                raise OwnerConcernConflictError(
                    "The concern queue changed. Return to the first page with the current filters.",
                    "concern_cursor_changed",
                )
            rows, scanned_cursor, scan_limited = _scan_concern_list_rows(
                tx, page_size, cursor_values, (filters, date_filters)
            )
            items = rows[:page_size]
            views = self._list_summaries(tx, items, filters.get("queue_as_of"))
            next_cursor = _build_concern_next_cursor(
                (rows, items, page_size),
                (scan_limited, scanned_cursor),
                (binding, capture, source_marker),
            )
            return views, next_cursor

        return self.unit_of_work.read(read)

    def _list_summaries(self, tx, items, queue_as_of):
        ids = [item.id for item in items]
        task_counts = tx.active_task_counts(ids)
        communications = tx.communication_counts(ids)
        previews = tx.attention_previews(ids, queue_as_of or self.now().astimezone(UTC))
        return [
            {
                **self._summary(item, task_counts.get(item.id, 0), communications.get(item.id, 0)),
                "nextFollowUp": previews.get(item.id),
            }
            for item in items
        ]

    def _check_duplicate_concerns(self, tx, command):
        match = {
            "owner_party_id": command.owner_party_id,
            "property_id": command.property_id,
            "concern_type": command.concern_type,
            "space_id": command.space_id,
            "lease_id": command.lease_id,
            "tenant_party_id": command.tenant_party_id,
        }
        versions = tx.duplicate_versions(**match)
        review_token = _fingerprint([match, versions])
        if versions and (
            not command.duplicate_confirmed or command.duplicate_review_token != review_token
        ):
            candidates = tx.duplicate_candidates(**match)
            raise OwnerConcernConflictError(
                "Likely duplicate owner concerns require independent-concern confirmation.",
                "duplicate_review_required",
                {
                    "reviewToken": review_token,
                    "candidateConcernIds": [candidate.id for candidate in candidates],
                    "candidates": [self._summary(candidate, 0, 0) for candidate in candidates],
                },
            )

    def _context(self, tx, command):
        try:
            zone = tx.context(
                owner_party_id=command.owner_party_id,
                property_id=command.property_id,
                space_id=command.space_id,
                lease_id=command.lease_id,
                tenant_party_id=command.tenant_party_id,
                raised_on="",
                historical=command.historical_selection_confirmed,
                concern_type=command.concern_type,
            )["time_zone"]
            raised_on = _local_date(command.raised_at_utc, zone)
            if command.historical_selection_confirmed and raised_on >= _local_date(
                _stamp(self.now()), zone
            ):
                raise OwnerConcernError(
                    "Historical selection requires a genuinely backdated concern."
                )
            return tx.context(
                owner_party_id=command.owner_party_id,
                property_id=command.property_id,
                space_id=command.space_id,
                lease_id=command.lease_id,
                tenant_party_id=command.tenant_party_id,
                raised_on=raised_on,
                historical=command.historical_selection_confirmed,
                concern_type=command.concern_type,
            )
        except KeyError as error:
            raise OwnerConcernNotFoundError(str(error)) from error
        except ValueError as error:
            raise OwnerConcernError(str(error)) from error

    def _create_follow_up(self, tx, scope, concern, follow_up, meta):
        key, fingerprint, correlation, stamp, before = meta
        task = tx.create_task(
            {
                "title": follow_up.title,
                "notes": follow_up.notes,
                "priority": follow_up.priority,
                "due_at_utc": follow_up.due_at_utc,
                "due_timezone": follow_up.due_timezone,
                "is_all_day": False,
                "related_entity_type": "owner_concern",
                "related_entity_id": concern.id,
                "related_label": concern.summary,
            },
            correlation_id=correlation,
        )
        scope.observe(EmittedAudit("task", task.id, "created"))
        scope.emit(
            EmittedAudit(
                entity_type="owner_concern",
                entity_id=concern.id,
                action="follow_up_created",
                before=before.to_dict() if before is not None else None,
                after={**concern.to_dict(), "taskId": task.id},
            ),
            reason="owner_concern_follow_up_created",
        )
        operation = {
            "id": str(uuid4()),
            "idempotency_key": key,
            "request_fingerprint": fingerprint,
            "concern_id": concern.id,
            "task_id": task.id,
            "correlation_id": correlation,
            "created_at_utc": stamp,
        }
        tx.insert_follow_up_operation(operation)
        scope.emit(
            EmittedAudit(
                entity_type="owner_concern_follow_up_operation",
                entity_id=operation["id"],
                action="created",
                before=None,
                after={"id": operation["id"], "concernId": concern.id, "taskId": task.id},
            ),
            reason="owner_concern_follow_up_operation_created",
        )
        return task

    def _current_view(self, tx, concern):
        return self._view(tx, concern, live=True)

    def _view(self, tx, concern, *, live=False):
        data = snapshot_view(concern.to_dict())
        tasks = tx.task_views([concern.id]).get(concern.id, [])
        data["followUpTasks"] = (
            tasks
            if live
            else [
                {key: task[key] for key in ("id", "status", "title", "dueAtUtc")} for task in tasks
            ]
        )
        data["linkedCommunicationCount"] = tx.communication_counts([concern.id]).get(concern.id, 0)
        data.update(tx.detail_projection(concern, live=live))
        if live:
            active_tasks = tx.active_task_versions(concern.id)
            data["activeFollowUpCount"] = len(active_tasks)
            data["taskReviewToken"] = _fingerprint([concern.id, active_tasks])
            data["nextFollowUp"] = tx.attention_previews(
                [concern.id], self.now().astimezone(UTC)
            ).get(concern.id)
        return data

    def _summary(self, concern, active_task_count, communication_count):
        return {
            "id": concern.id,
            "ownerPartyId": concern.owner_party_id,
            "ownerDisplayNameSnapshot": concern.owner_display_name_snapshot,
            "propertyId": concern.property_id,
            "propertyDisplayNameSnapshot": concern.property_display_name_snapshot,
            "spaceId": concern.space_id,
            "spaceDisplayNameSnapshot": concern.space_display_name_snapshot,
            "leaseDisplaySnapshot": concern.lease_display_snapshot,
            "concernType": concern.concern_type,
            "summary": concern.summary,
            "priority": concern.priority,
            "status": concern.status,
            "raisedAtUtc": concern.raised_at_utc,
            "propertyTimezoneSnapshot": concern.property_timezone_snapshot,
            "activeFollowUpCount": active_task_count,
            "linkedCommunicationCount": communication_count,
        }

    def _future_limit(self, raised_at):
        if datetime.fromisoformat(raised_at) > self.now().astimezone(UTC).replace(
            microsecond=0
        ) + timedelta(minutes=5):
            raise OwnerConcernError("Raised time may not be more than five minutes in the future.")


def _required(value):
    if value is None:
        raise OwnerConcernNotFoundError("Owner concern was not found.")
    return value


def _stamp(value):
    return value.astimezone(UTC).isoformat()


def _local_date(value, zone):
    return datetime.fromisoformat(value).astimezone(ZoneInfo(zone)).date().isoformat()


def _fingerprint(value):
    return sha256(
        dumps(
            value,
            default=lambda item: getattr(item, "__dict__", str(item)),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _cursor(value):
    try:
        rank, raised, item_id = loads(urlsafe_b64decode(value.encode()).decode())
        if type(rank) is not int or rank not in range(4):
            raise ValueError
        timestamp(raised, "Cursor raised time")
        uuid(item_id, "Cursor ID")
        return rank, raised, item_id
    except Exception as error:
        raise OwnerConcernError("Cursor is invalid.") from error


def _encode_cursor(item):
    rank = {"urgent": 0, "high": 1, "normal": 2, "low": 3}[item.priority]
    return urlsafe_b64encode(
        dumps([rank, item.raised_at_utc, item.id], separators=(",", ":")).encode()
    ).decode()


def _validate_replacement_source(tx, command):
    source = _required(tx.concern(command.replaces_concern_id))
    replacements = tx.duplicate_candidates(replaces_concern_id=source.id)
    if source.status != "dismissed" or replacements:
        raise OwnerConcernConflictError(
            "A replacement requires one dismissed concern without an existing replacement.",
            "replacement_conflict",
            {"successorId": replacements[0].id} if replacements else {},
        )
    if all(
        getattr(command, field) == getattr(source, field)
        for field in (
            "owner_party_id",
            "property_id",
            "concern_type",
            "space_id",
            "lease_id",
            "tenant_party_id",
            "originating_communication_id",
        )
    ):
        raise OwnerConcernError(
            "The concern context is unchanged. Reopen the original concern to continue there."
        )


def _validate_transition_allowed(tx, concern_id, current, request):
    target, task_review_token = request
    allowed = {
        "open": {"in_progress", "resolved", "dismissed"},
        "in_progress": {"open", "resolved", "dismissed"},
        "resolved": {"open"},
        "dismissed": {"open"},
    }
    if target not in allowed[current.status]:
        raise OwnerConcernConflictError(
            "Requested concern transition is not allowed.", "lifecycle_conflict"
        )
    if target in TERMINAL_STATUSES:
        tasks = tx.active_task_versions(concern_id)
        if (tasks or task_review_token is not None) and task_review_token != _fingerprint(
            [concern_id, tasks]
        ):
            raise OwnerConcernConflictError(
                "Related tasks changed or need review. Review the latest concern before closing.",
                "task_review_required",
            )


def _resolve_transition_narrative(tx, current, target, narrative):
    if target == "open" and current.status in TERMINAL_STATUSES:
        replacements = tx.duplicate_candidates(replaces_concern_id=current.id)
        if replacements:
            raise OwnerConcernConflictError(
                "This concern has a replacement. Continue in the replacement concern.",
                "replacement_conflict",
            )
        try:
            # A reopen creates active work, but must not re-adjudicate
            # historical owner, space, lease, or tenant lifecycle facts.
            tx.active_property(current.property_id)
        except KeyError as error:
            raise OwnerConcernNotFoundError(str(error)) from error
        except ValueError as error:
            raise OwnerConcernError(str(error)) from error
        return text(narrative, "Reopen reason", 4000, required=True)
    if target == "resolved":
        return text(narrative, "Resolution summary", 4000, required=True)
    if target == "dismissed":
        return text(narrative, "Dismissal reason", 4000, required=True)
    return None


def _validate_concern_list_filters(page_size: int, filters: dict[str, object]) -> None:
    if type(page_size) is not int or not 1 <= page_size <= 500:
        raise OwnerConcernError("Page size must be between 1 and 500.")
    for field, values in (
        ("concern_type", {"general_rental", "lease", "tenant", "vacancy"}),
        ("priority", PRIORITIES),
        ("status", ACTIVE_STATUSES | TERMINAL_STATUSES),
        ("queue", {"active", "closed", "needs_action", "waiting", "all"}),
    ):
        if filters.get(field) is not None and filters[field] not in values:
            raise OwnerConcernError(f"{field} is invalid.")
    for field in ("active_task", "linked_communication"):
        if filters.get(field) is not None and type(filters[field]) is not bool:
            raise OwnerConcernError(f"{field} must be a boolean.")
    for field in ("raised_local_on_or_after", "raised_local_on_or_before"):
        if filters.get(field) is not None:
            try:
                datetime.fromisoformat(f"{filters[field]}T00:00:00")
            except (TypeError, ValueError) as error:
                raise OwnerConcernError(f"{field} must be an ISO calendar date.") from error
    if (
        filters.get("raised_local_on_or_after")
        and filters.get("raised_local_on_or_before")
        and filters["raised_local_on_or_after"] > filters["raised_local_on_or_before"]
    ):
        raise OwnerConcernError("Raised local-date range is invalid.")


def _decode_concern_list_cursor(cursor, binding, filters, capture):
    if not cursor:
        return None, None
    try:
        cursor_binding, captured, marker, boundary = loads(urlsafe_b64decode(cursor).decode())
        cursor_values = _cursor(boundary)
        if cursor_binding != binding or (
            filters.get("queue") in {"waiting", "needs_action"} and captured != capture.isoformat()
        ):
            raise ValueError
        return cursor_values, marker
    except Exception as error:
        raise OwnerConcernConflictError(
            "The concern queue changed. Return to the first page with the current filters.",
            "concern_cursor_changed",
        ) from error


def _scan_concern_list_rows(tx, page_size, cursor_values, query_bundle):
    filters, date_filters = query_bundle
    if not any(date_filters.values()):
        return tx.concern_page(limit=page_size + 1, cursor=cursor_values, **filters), None, False
    rows = []
    scan_cursor = cursor_values
    scanned_cursor = None
    scanned = 0
    while len(rows) <= page_size and scanned < 2_000:
        batch = tx.concern_page(limit=200, cursor=scan_cursor, **filters)
        if not batch:
            break
        scanned += len(batch)
        scan_cursor = _cursor(_encode_cursor(batch[-1]))
        scanned_cursor = scan_cursor
        rows.extend(item for item in batch if _matches_raised_date_window(item, date_filters))
        if len(batch) < 200:
            break
    scan_limited = scanned >= 2_000 and len(rows) <= page_size
    return rows, scanned_cursor, scan_limited


def _matches_raised_date_window(item, date_filters) -> bool:
    after = date_filters["raised_local_on_or_after"]
    before = date_filters["raised_local_on_or_before"]
    local = _local_date(item.raised_at_utc, item.property_timezone_snapshot)
    return (not after or local >= after) and (not before or local <= before)


def _build_concern_next_cursor(page_state, scan_state, cursor_meta):
    rows, items, page_size = page_state
    scan_limited, scanned_cursor = scan_state
    binding, capture, source_marker = cursor_meta
    next_cursor = _encode_cursor(items[-1]) if len(rows) > page_size and items else None
    if next_cursor is None and scan_limited and scanned_cursor is not None:
        next_cursor = urlsafe_b64encode(
            dumps(list(scanned_cursor), separators=(",", ":")).encode()
        ).decode()
    if next_cursor:
        next_cursor = urlsafe_b64encode(
            dumps(
                [binding, capture.isoformat(), source_marker, next_cursor],
                separators=(",", ":"),
            ).encode()
        ).decode()
    return next_cursor
