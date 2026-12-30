"""Readiness, durable preferences and incomplete-form recovery use cases."""

import json
import re
from contextlib import nullcontext
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, NotRequired, TypedDict, Unpack
from uuid import NAMESPACE_URL, uuid4, uuid5

from pydantic import ValidationError

from app.modules.operator.application.ports import OperatorUnitOfWork, RecoveryEditAuthority
from app.modules.operator.application.cursors import ReadCursor, decode_cursor, read_revision
from app.modules.operator.application.recovery_schemas import validate_payload
from app.platform.actor_context import (
    InsufficientCapabilityError,
    assert_actor_capability,
    current_operator_actor,
    current_support_actor,
)
from app.modules.operator.domain.models import (
    MAX_ACTIVE_RECOVERY,
    MAX_ACTIVE_RECOVERY_PER_MEMBER,
    MAX_ACTIVE_RECOVERY_WORKSPACE,
    OperatorConflict,
    OperatorError,
    OperatorNotFound,
    OperatorStorageFailure,
    OperatorUnavailable,
    Preferences,
    RecoverySourceChanged,
    canonical,
    concurrency,
    fingerprint,
    identifier,
    source_identifier,
    audit_metadata,
)


def require_recoverable_source(state, unavailable_message):
    if state == "source_changed":
        raise RecoverySourceChanged(
            "The source record changed. Review the current record before saving your edits."
        )
    if state == "invalid_purpose":
        raise OperatorError("Choose an allowed evidence purpose for this record.")
    if state != "available":
        raise OperatorConflict(unavailable_message)


class OperatorServiceOptions(TypedDict):
    runtime: Callable[[], Any]
    now: NotRequired[Callable[[], datetime]]
    capabilities: NotRequired[tuple[str, ...] | list[str]]
    capability_checks: NotRequired[Mapping[str, Callable[[], bool]] | None]
    recovery_authority: NotRequired[RecoveryEditAuthority | None]
    member_context_provider: NotRequired[Callable[[], dict[str, Any] | None] | None]
    removed_member_ids_provider: NotRequired[Callable[[], frozenset[str]] | None]
    removed_draft_sweeper: NotRequired[Callable[[], int] | None]


class SaveRecoveryOptions(TypedDict):
    form_key: str
    schema_version: int
    payload: Any
    expected_revision: int
    idempotency_key: str
    source_kind: NotRequired[str | None]
    source_id: NotRequired[str | None]
    base_source_revision: NotRequired[str | None]


class OperatorService:
    def __init__(
        self,
        unit_of_work: OperatorUnitOfWork,
        **options: Unpack[OperatorServiceOptions],
    ):
        self.unit_of_work = unit_of_work
        self.runtime = options["runtime"]
        self.now = options.get("now", lambda: datetime.now(UTC))
        self.capabilities = tuple(options.get("capabilities", ()))
        self.capability_checks = options.get("capability_checks") or {}
        self.recovery_authority = options.get("recovery_authority")
        self.member_context_provider = options.get("member_context_provider")
        self.removed_member_ids_provider = options.get("removed_member_ids_provider")
        self.removed_draft_sweeper = options.get("removed_draft_sweeper")

    @staticmethod
    def _current_member_id() -> str | None:
        actor = current_operator_actor()
        return actor.member_id if actor is not None else None

    def _preference_scope_id(self) -> str:
        return self._current_member_id() or "workspace"

    def _removed_member_ids(self) -> frozenset[str]:
        if self.removed_member_ids_provider is None:
            return frozenset()
        return frozenset(self.removed_member_ids_provider())

    def _check_recovery_access(self, current: Mapping, *, allow_orphan: bool = False) -> None:
        actor = current_operator_actor()
        if actor is None or actor.member_id is None:
            return
        owner = current.get("owner_member_id")
        if owner is None or owner == actor.member_id:
            assert_actor_capability("recovery.self.write")
            return
        if (
            allow_orphan
            and current["status"] == "outcome_unknown"
            and owner in self._removed_member_ids()
        ):
            assert_actor_capability("recovery.orphaned.reconcile")
            return
        raise InsufficientCapabilityError(
            "recovery.orphaned.reconcile" if allow_orphan else "recovery.self.write"
        )

    def _write_recovery(self, record_id, operation):
        authority = self.recovery_authority
        with authority.mutation(record_id) if authority else nullcontext():
            return self.unit_of_work.write(operation)

    def instant(self):
        value = self.now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise OperatorUnavailable("Operator clock is unavailable.")
        return value.astimezone(UTC)

    def ready(self, write=False):
        identity = self.runtime()
        if identity.state != "ready" or (write and not identity.can_write):
            raise OperatorUnavailable("Open and validate the workspace before this operation.")
        return identity

    def changes(self):
        """Bounded change signal, not a time-sensitive Home freshness guarantee."""
        identity = self.ready()
        instant = self.instant()
        marker = self.unit_of_work.read(lambda tx: tx.source_marker())
        return {
            "workspaceId": identity.workspace_id,
            "runtimeEpoch": identity.epoch,
            "sourceRevision": read_revision((identity.workspace_id, identity.epoch), marker),
            "serverTimeUtc": instant.isoformat(),
        }

    def bootstrap(self):
        identity = self.runtime()
        state, reason_code = identity.state, identity.reason_code
        preferences = None
        recovery_actions = []
        if state == "ready":
            try:
                preferences = self.preferences()
            except OperatorUnavailable:
                state, reason_code = "busy", "workspace_busy"
            except OperatorStorageFailure:
                state, reason_code = "unavailable", "operator_storage_failure"
            if state != "ready":
                recovery_actions = [
                    {
                        "kind": "api_operation",
                        "action": "getOperatorBootstrap",
                        "label": "Retry the workspace readiness check.",
                    }
                ]
        else:
            recovery_actions = [
                {
                    "kind": "setup_guidance",
                    "action": "workspace_setup",
                    "label": "Use the local workspace setup command.",
                }
            ]
        ready = state == "ready"
        current_member = (
            self.member_context_provider()
            if ready and self.member_context_provider is not None
            else None
        )
        return {
            "contractVersion": 1,
            "serverTimeUtc": self.instant().isoformat(),
            "state": state,
            "workspaceId": identity.workspace_id if identity.state == "ready" else None,
            "runtimeEpoch": identity.epoch,
            "canWrite": ready and identity.can_write,
            "reasonCode": reason_code,
            "capabilities": list(
                dict.fromkeys(
                    (
                        *self.capabilities,
                        *(key for key, check in self.capability_checks.items() if check()),
                    )
                )
            )
            if ready
            else [],
            "capabilityVersion": 1,
            "preferencesState": "available" if ready else "unavailable",
            "preferences": preferences,
            "recoveryActions": recovery_actions,
            "degradedModules": list(identity.degraded_modules) if ready else [],
            "currentMember": current_member,
        }

    def preferences(self):
        self.ready()
        scope_id = self._preference_scope_id()
        return self.unit_of_work.read(lambda tx: preference_view(tx.preferences(scope_id)))

    def update_preferences(
        self,
        *,
        appearance,
        destination_order,
        hidden_destination_ids,
        expected_revision,
        idempotency_key,
    ):
        self.ready(True)
        concurrency(expected_revision, idempotency_key)
        scope_id = self._preference_scope_id()
        try:
            requested = Preferences(
                appearance=appearance,
                destination_order=destination_order,
                hidden_destination_ids=hidden_destination_ids,
            )
        except ValidationError as error:
            raise OperatorError("Navigation or appearance preferences are invalid.") from error
        request = {
            "kind": "preferences",
            "value": requested.model_dump(mode="json"),
            "expectedRevision": expected_revision,
        }
        instant = self.instant()

        def write(tx):
            replay = replay_operation(tx, idempotency_key, request, expected_entity_id=scope_id)
            if replay is not None:
                return replay
            current = tx.preferences(scope_id)
            check_revision(current.revision, expected_revision)
            updated = requested.model_copy(
                update={"revision": current.revision + 1, "updated_at": instant.isoformat()}
            )
            tx.save_preferences(updated, scope_id)
            result = preference_view(updated)
            return record_operation(
                tx,
                idempotency_key,
                request,
                "operator_preferences",
                scope_id,
                "updated",
                expected_revision,
                result,
                preference_view(current),
                instant,
            )

        return self.unit_of_work.write(write)

    def save_recovery(
        self,
        record_id,
        **options: Unpack[SaveRecoveryOptions],
    ):
        form_key = options["form_key"]
        schema_version = options["schema_version"]
        payload = options["payload"]
        expected_revision = options["expected_revision"]
        idempotency_key = options["idempotency_key"]
        source_kind = options.get("source_kind")
        source_id = options.get("source_id")
        base_source_revision = options.get("base_source_revision")
        self.ready(True)
        identifier(record_id)
        concurrency(expected_revision, idempotency_key)
        payload = validate_payload(form_key, schema_version, payload)
        if (source_kind is None) != (source_id is None) or (
            source_kind is None and base_source_revision is not None
        ):
            raise OperatorError("Related source kind and ID must be supplied together.")
        if source_id is not None:
            source_identifier(source_kind, source_id)
        if base_source_revision is not None and (
            not isinstance(base_source_revision, str) or not 1 <= len(base_source_revision) <= 100
        ):
            raise OperatorError("Invalid base source revision.")
        request = {
            "kind": "recovery_save",
            "id": record_id,
            "formKey": form_key,
            "schemaVersion": schema_version,
            "payload": payload,
            "expectedRevision": expected_revision,
            "sourceKind": source_kind,
            "sourceId": source_id,
            "baseSourceRevision": base_source_revision,
        }
        instant = self.instant()

        owner_member_id = self._current_member_id()

        def write(tx):
            replay = replay_operation(tx, idempotency_key, request)
            if replay is not None:
                return replay
            current = tx.recovery(record_id)
            if current is not None:
                self._check_recovery_access(current)
            check_revision(current["revision"] if current else 0, expected_revision)
            if current and (current["form_key"] != form_key or current["status"] != "active"):
                raise OperatorConflict("This recovery record cannot be overwritten.")
            if current is None:
                _check_new_recovery_capacity(tx, owner_member_id)
            value = {
                "id": record_id,
                "form_key": form_key,
                "schema_version": schema_version,
                "payload_json": canonical(payload),
                "revision": expected_revision + 1,
                "status": "active",
                "source_kind": source_kind,
                "source_id": source_id,
                "base_source_revision": base_source_revision,
                "attempt_key": None,
                "request_fingerprint": None,
                "receipt_json": None,
                "saved_at": instant.isoformat(),
                "expires_at": (instant + timedelta(days=30)).isoformat(),
                "owner_member_id": (
                    current["owner_member_id"] if current is not None else owner_member_id
                ),
            }
            state = tx.validate_recovery(value)
            require_recoverable_source(
                state, "The source is unavailable, changed, or has an official draft."
            )
            tx.save_recovery(value)
            return record_operation(
                tx,
                idempotency_key,
                request,
                "operator_recovery",
                record_id,
                "saved",
                expected_revision,
                recovery_view(value, instant, state),
                recovery_metadata(current),
                instant,
            )

        return self._write_recovery(record_id, write)

    def recovery_edit_revision(self, record_id):
        return self.recovery_edit_info(record_id)[0]

    def recovery_edit_info(self, record_id) -> tuple[int, str | None, str | None]:
        self.ready()
        identifier(record_id)

        def read(tx):
            value = tx.recovery(record_id)
            if value is None:
                return 0, None, None
            return value["revision"], value["status"], value.get("owner_member_id")

        return self.unit_of_work.read(read)

    def recovery(self, record_id):
        self.ready()
        identifier(record_id)
        instant = self.instant()

        def read(tx):
            value = require_recovery(tx, record_id)
            self._check_recovery_access(value, allow_orphan=True)
            if value["status"] == "quarantined":
                raise OperatorConflict(
                    "This unfinished form was quarantined during workspace remediation "
                    "and cannot be resumed."
                )
            compatible = value["schema_version"] == 1
            if value["status"] == "active":
                state = tx.validate_recovery(value) if compatible else "schema_incompatible"
            else:
                state = "not_reusable"
            return recovery_view(value, instant, state)

        return self.unit_of_work.read(read)

    def recovery_page(self, *, limit=50, cursor=None, orphaned: bool = False):
        runtime = self.ready()
        if type(limit) is not int or not 1 <= limit <= 100:
            raise OperatorError("Recovery page size must be 1–100.")
        member_id = self._current_member_id()
        orphaned_owner_ids = None
        if orphaned:
            assert_actor_capability("recovery.orphaned.reconcile")
            orphaned_owner_ids = tuple(sorted(self._removed_member_ids()))
        elif member_id is not None:
            assert_actor_capability("recovery.self.write")
        if self.removed_draft_sweeper is not None:
            self.removed_draft_sweeper()
        instant = self.instant()

        def read(tx):
            identity = (runtime.workspace_id, runtime.epoch)
            source_revision = read_revision(identity, tx.source_marker())
            filters = {"limit": limit, **({"orphaned": True} if orphaned else {})}
            continuation = (
                decode_cursor(
                    cursor,
                    endpoint="recovery",
                    filters=filters,
                    identity=identity,
                    source_revision=source_revision,
                    now=instant,
                )
                if cursor
                else None
            )
            after = continuation.last if continuation else None
            as_of = continuation.as_of if continuation else instant.isoformat()
            total, rows = tx.recovery_page(
                limit=limit,
                after=after,
                owner_member_id=None if orphaned else member_id,
                orphaned_owner_ids=orphaned_owner_ids,
            )
            selected = rows[:limit]
            # Lists contain metadata only; source revalidation occurs on load.
            return {
                "items": [
                    {**recovery_metadata(row), "label": row.get("label")} for row in selected
                ],
                "matchingTotal": total,
                "nextCursor": ReadCursor(
                    "recovery",
                    filters,
                    identity,
                    source_revision,
                    as_of,
                    (selected[-1]["saved_at"], selected[-1]["id"]),
                ).encode()
                if len(rows) > limit
                else None,
                "asOf": as_of,
                "sourceRevision": source_revision,
            }

        return self.unit_of_work.read(read)

    def discard_recovery(self, record_id, *, expected_revision, idempotency_key):
        return self._recovery_transition(record_id, "discarded", expected_revision, idempotency_key)

    def reconcile_recovery(self, record_id, *, expected_revision, idempotency_key):
        return self._recovery_transition(
            record_id, "reconciled", expected_revision, idempotency_key
        )

    def return_recovery(self, record_id, *, expected_revision, idempotency_key):
        """Close an uncommitted identity before returning its retained input to editing."""
        self.ready(True)
        identifier(record_id)
        concurrency(expected_revision, idempotency_key)
        instant = self.instant()

        def write(tx):
            current = require_recovery(tx, record_id)
            self._check_recovery_access(current, allow_orphan=True)
            request = {
                "kind": "recovery_returned",
                "id": record_id,
                "expectedRevision": expected_revision,
            }
            # Use the original recorded request for idempotent retries after state advanced.
            existing = tx.operation(idempotency_key)
            if existing is not None:
                original = json.loads(existing["request_json"])
                if any(original.get(key) != value for key, value in request.items()):
                    raise OperatorConflict("This operation key belongs to another request.")
                return json.loads(existing["result_json"])
            check_revision(current["revision"], expected_revision)
            if current["status"] != "outcome_unknown":
                raise OperatorConflict("Only an unresolved submission can return to editing.")
            receipt = tx.resolve_attempt(current)
            if receipt is not None:
                raise OperatorConflict(
                    "This submission succeeded. Check submission to open its result."
                )
            request.update(
                attemptKey=current["attempt_key"], requestFingerprint=current["request_fingerprint"]
            )
            tx.close_attempt(current, instant)
            value = {
                **current,
                "revision": expected_revision + 1,
                "status": "active",
                "attempt_key": None,
                "request_fingerprint": None,
                "receipt_json": None,
                "saved_at": instant.isoformat(),
                "expires_at": (instant + timedelta(days=30)).isoformat(),
            }
            tx.save_recovery(value)
            return record_operation(
                tx,
                idempotency_key,
                request,
                "operator_recovery",
                record_id,
                "saved",
                expected_revision,
                recovery_view(value, instant, tx.validate_recovery(value)),
                recovery_metadata(current),
                instant,
            )

        return self._write_recovery(record_id, write)

    def prepare_attempt(
        self,
        record_id,
        *,
        attempt_key,
        request_fingerprint=None,
        expected_revision,
        idempotency_key,
    ):
        self.ready(True)
        identifier(record_id)
        identifier(attempt_key)
        concurrency(expected_revision, idempotency_key)
        if request_fingerprint is not None and (
            not isinstance(request_fingerprint, str)
            or not re.fullmatch("[0-9a-f]{64}", request_fingerprint)
        ):
            raise OperatorError("The owning command fingerprint must be lowercase SHA-256.")
        request = {
            "kind": "recovery_attempt",
            "id": record_id,
            "attemptKey": attempt_key,
            "requestFingerprint": request_fingerprint,
            "expectedRevision": expected_revision,
        }
        instant = self.instant()

        def write(tx):
            replay = replay_operation(tx, idempotency_key, request)
            if replay is not None:
                return replay
            current = require_recovery(tx, record_id)
            self._check_recovery_access(current)
            check_revision(current["revision"], expected_revision)
            if current["status"] != "active":
                raise OperatorConflict("This form cannot begin a recoverable command attempt.")
            if current["expires_at"] <= instant.isoformat():
                raise OperatorConflict("Refresh this form before starting an attempt.")
            require_recoverable_source(
                tx.validate_recovery(current), "Refresh this form before starting an attempt."
            )
            from app.modules.operator.application.command_forms import source_owns_fingerprint

            if tx.attempt_closed(current, attempt_key):
                raise OperatorConflict("This attempt was closed. Start a new submission.")
            if source_owns_fingerprint(current["form_key"]):
                calculated = tx.attempt_fingerprint(current, attempt_key)
                if request_fingerprint is not None and calculated != request_fingerprint:
                    raise OperatorConflict("The attempted command does not match the saved form.")
            else:
                if request_fingerprint is None:
                    raise OperatorError("The owning command fingerprint is required.")
                calculated = request_fingerprint
            value = {
                **current,
                "revision": expected_revision + 1,
                "status": "outcome_unknown",
                "attempt_key": attempt_key,
                "request_fingerprint": calculated,
            }
            tx.save_recovery(value)
            return record_operation(
                tx,
                idempotency_key,
                request,
                "operator_recovery",
                record_id,
                "saved",
                expected_revision,
                recovery_view(value, instant, "outcome_unknown"),
                recovery_metadata(current),
                instant,
            )

        return self._write_recovery(record_id, write)

    def remediate_corrupt_recovery(
        self,
        record_id,
        *,
        expected_revision,
        idempotency_key,
        reason=None,
        on_remediated=None,
    ):
        """Reconcile a corrupt recovery record to its owning committed receipt or quarantine it."""
        self.ready(True)
        identifier(record_id)
        concurrency(expected_revision, idempotency_key)
        instant = self.instant()

        def write(tx):
            existing = tx.operation(idempotency_key)
            if existing is not None:
                return _replay_remediated_recovery(existing, record_id, expected_revision)
            current = require_recovery(tx, record_id)
            check_revision(current["revision"], expected_revision)
            if current["status"] == "quarantined":
                raise OperatorConflict("This recovery record is already quarantined.")
            value, action, request = _build_remediated_recovery(
                tx, current, expected_revision, instant
            )
            tx.save_recovery(value)
            return record_operation(
                tx,
                idempotency_key,
                request,
                "operator_recovery",
                record_id,
                action,
                expected_revision,
                recovery_view(value, instant, "not_reusable"),
                recovery_metadata(current),
                instant,
                reason=reason,
                on_recorded=on_remediated,
            )

        if current_support_actor() is not None:
            result = self.unit_of_work.write(write)
            authority = self.recovery_authority
            if (
                result.get("status") == "quarantined"
                and authority is not None
                and hasattr(authority, "release_for_remediation")
            ):
                authority.release_for_remediation(record_id)
            return result
        return self._write_recovery(record_id, write)

    def sync_member_profile(self, member_id: str, display_name: str, status_label: str) -> None:
        """Idempotently upsert non-secret display metadata into workspace_member_profiles."""
        identifier(member_id)
        timestamp = self.instant().isoformat()

        def write(tx):
            tx.upsert_member_profile(member_id, display_name, status_label, timestamp=timestamp)

        self.unit_of_work.write(write)

    def discard_active_recovery_for_removed_member(self, member_id: str) -> int:
        """Discard all active drafts for a removed member while leaving outcome_unknown intact."""
        identifier(member_id)
        instant = self.instant()
        discarded_ids: list[str] = []

        def write(tx):
            rows = tx.active_recoveries_for_owner(member_id)
            for current in rows:
                record_id = current["id"]
                expected_revision = current["revision"]
                idem_key = str(
                    uuid5(
                        NAMESPACE_URL,
                        f"epm:removed-member-discard:{record_id}:{expected_revision}",
                    )
                )
                request = {
                    "kind": "recovery_discarded",
                    "id": record_id,
                    "expectedRevision": expected_revision,
                }
                if replay_operation(tx, idem_key, request) is not None:
                    continue
                value = {**current, "status": "discarded", "revision": expected_revision + 1}
                tx.save_recovery(value)
                record_operation(
                    tx,
                    idem_key,
                    request,
                    "operator_recovery",
                    record_id,
                    "discarded",
                    expected_revision,
                    recovery_view(value, instant, "not_reusable"),
                    recovery_metadata(current),
                    instant,
                    reason="Active draft discarded after workspace member removal.",
                )
                discarded_ids.append(record_id)
            return len(discarded_ids)

        count = self.unit_of_work.write(write)
        authority = self.recovery_authority
        if authority is not None and hasattr(authority, "release_for_remediation"):
            for record_id in discarded_ids:
                authority.release_for_remediation(record_id)
        return count

    def _recovery_transition(self, record_id, action, expected_revision, idempotency_key):
        self.ready(True)
        identifier(record_id)
        concurrency(expected_revision, idempotency_key)
        instant = self.instant()
        request = {
            "kind": "recovery_" + action,
            "id": record_id,
            "expectedRevision": expected_revision,
        }

        def write(tx):
            replay = replay_operation(tx, idempotency_key, request)
            if replay is not None:
                return replay
            current = require_recovery(tx, record_id)
            self._check_recovery_access(current, allow_orphan=action == "reconciled")
            check_revision(current["revision"], expected_revision)
            if current["status"] in {"discarded", "expired", "quarantined"}:
                raise OperatorConflict("This recovery record is terminal.")
            value = dict(current)
            if action == "reconciled":
                if current["status"] != "outcome_unknown":
                    raise OperatorConflict("Only unresolved attempts need reconciliation.")
                receipt = tx.resolve_attempt(current)
                if receipt is None:
                    raise OperatorConflict("The owning command outcome is still unknown.")
                value["receipt_json"] = canonical(receipt)
            elif current["status"] == "outcome_unknown":
                raise OperatorConflict("An unresolved command cannot be discarded.")
            value.update(status=action, revision=expected_revision + 1)
            tx.save_recovery(value)
            return record_operation(
                tx,
                idempotency_key,
                request,
                "operator_recovery",
                record_id,
                action,
                expected_revision,
                recovery_view(value, instant, "not_reusable"),
                recovery_metadata(current),
                instant,
            )

        return self._write_recovery(record_id, write)


def _check_new_recovery_capacity(tx, owner_member_id: str | None) -> None:
    if owner_member_id is not None:
        if (
            tx.active_recovery_count(owner_member_id=owner_member_id)
            >= MAX_ACTIVE_RECOVERY_PER_MEMBER
            or tx.active_recovery_count() >= MAX_ACTIVE_RECOVERY_WORKSPACE
        ):
            raise OperatorConflict(
                "Recovery capacity is exhausted; reconcile or discard saved forms first."
            )
    elif tx.active_recovery_count() >= MAX_ACTIVE_RECOVERY:
        raise OperatorConflict(
            "Recovery capacity is exhausted; reconcile or discard saved forms first."
        )


def preference_view(value):
    return {
        "appearance": value.appearance,
        "destinationOrder": list(value.destination_order),
        "hiddenDestinationIds": list(value.hidden_destination_ids),
        "revision": value.revision,
        "updatedAt": value.updated_at,
    }


def recovery_metadata(value):
    if value is None:
        return None
    return {
        "id": value["id"],
        "formKey": value["form_key"],
        "schemaVersion": value["schema_version"],
        "revision": value["revision"],
        "status": value["status"],
        "savedAt": value["saved_at"],
        "expiresAt": value["expires_at"],
        "sourceKind": value["source_kind"],
        "sourceId": value["source_id"],
        "baseSourceRevision": value["base_source_revision"],
    }


def recovery_view(value, instant, state):
    expired = value["status"] != "outcome_unknown" and value["expires_at"] <= instant.isoformat()
    if value["status"] == "outcome_unknown":
        state = "outcome_unknown"
    elif value["status"] != "active":
        state = "not_reusable"
    return {
        **recovery_metadata(value),
        "payload": json.loads(value["payload_json"]),
        "attemptKey": value["attempt_key"],
        "requestFingerprint": value["request_fingerprint"],
        "receipt": json.loads(value["receipt_json"]) if value["receipt_json"] else None,
        "reuseState": "expired" if expired else state,
        "asOf": instant.isoformat(),
    }


def require_recovery(tx, record_id):
    value = tx.recovery(record_id)
    if value is None:
        raise OperatorNotFound("Recovery record was not found.")
    return value


def check_revision(current, expected):
    if current != expected:
        raise OperatorConflict(
            "The record changed. Reload before saving.", current_revision=current
        )


def replay_operation(tx, key, request, *, expected_entity_id: str | None = None):
    operation = tx.operation(key)
    if operation is None:
        return None
    if operation["request_fingerprint"] != fingerprint(request):
        raise OperatorConflict("This idempotency key was used for a different request.")
    if expected_entity_id is not None and operation["entity_id"] != expected_entity_id:
        raise OperatorConflict("This idempotency key was used for a different request.")
    return json.loads(operation["result_json"])


def _replay_remediated_recovery(existing, record_id, expected_revision):
    original = json.loads(existing["request_json"])
    if (
        existing["entity_type"] != "operator_recovery"
        or existing["entity_id"] != record_id
        or existing["expected_revision"] != expected_revision
        or original.get("remediated") is not True
        or original.get("kind") not in {"recovery_reconciled", "recovery_quarantined"}
    ):
        raise OperatorConflict("This idempotency key was used for a different request.")
    return json.loads(existing["result_json"])


def _build_remediated_recovery(tx, current, expected_revision, instant):
    matched = tx.resolve_remediation_outcome(current)
    if matched is not None:
        receipt, authoritative_fp = matched
        request = {
            "kind": "recovery_reconciled",
            "id": current["id"],
            "expectedRevision": expected_revision,
            "remediated": True,
        }
        value = {
            **current,
            "revision": expected_revision + 1,
            "status": "reconciled",
            "request_fingerprint": authoritative_fp,
            "receipt_json": canonical(receipt),
        }
        return value, "reconciled", request
    closed = tx.close_attempt_for_quarantine(current, instant)
    request = {
        "kind": "recovery_quarantined",
        "id": current["id"],
        "expectedRevision": expected_revision,
        "remediated": True,
        "closedAttemptKey": closed[0] if closed is not None else None,
        "closedRequestFingerprint": closed[1] if closed is not None else None,
    }
    value = {
        **current,
        "revision": expected_revision + 1,
        "status": "quarantined",
    }
    return value, "quarantined", request


def record_operation(tx, key, request, *details, reason=None, on_recorded=None):
    entity_type, entity_id, action, expected, result, before, instant = details
    operation_id, correlation = str(uuid4()), str(uuid4())
    result = {**result, "operationId": operation_id}
    metadata = audit_metadata(result)
    change_args = {"reason": reason} if reason is not None else {}
    tx.record_change(
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        before=before,
        after=metadata,
        correlation_id=correlation,
        occurred_at=instant,
        **change_args,
    )
    operation = {
        "id": operation_id,
        "idempotency_key": key,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": action,
        "request_fingerprint": fingerprint(request),
        "request_json": canonical(request),
        "expected_revision": expected,
        "resulting_revision": expected + 1,
        "result_json": canonical(result),
        "correlation_id": correlation,
        "created_at": instant.isoformat(),
        "recovery_id": entity_id if entity_type == "operator_recovery" else None,
    }
    tx.insert_operation(operation)
    tx.record_change(
        entity_type="operator_operation",
        entity_id=operation_id,
        action="recorded",
        before=None,
        after={
            "entityType": entity_type,
            "entityId": entity_id,
            "action": action,
            "revision": expected + 1,
        },
        correlation_id=correlation,
        occurred_at=instant,
        **change_args,
    )
    if on_recorded is not None:
        on_recorded(tx, correlation, instant)
    return result
