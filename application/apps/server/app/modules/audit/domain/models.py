"""Portable audit event values and snapshot safety policies."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Mapping, Protocol, Sequence, TypedDict, Unpack
from uuid import UUID, uuid4

from app.platform.keyword_inputs import validate_keywords

ActorKind = Literal["local_operator", "hosted_operator", "system", "connector", "ai_assistant"]
ACTOR_KINDS = frozenset(
    {"local_operator", "hosted_operator", "system", "connector", "ai_assistant"}
)
OPERATOR_ACTOR_KINDS = frozenset({"local_operator", "hosted_operator"})
_SENSITIVE_FIELD = re.compile(
    r"(?:access|refresh|client)?_?(?:token|secret)|password|passphrase|api_?key|account_?number|credentials?",
    re.I,
)
_MISSING = object()


class _RequiredEventChange(TypedDict):
    before_snapshot: dict[str, Any] | None
    after_snapshot: dict[str, Any] | None


class EventChange(_RequiredEventChange, total=False):
    reason: str | None
    actor_reference: str | None
    event_id: str | None
    occurred_at: datetime | None
    snapshot_policy: AuditSnapshotPolicy


class AuditSnapshotPolicy(Protocol):
    """A domain-owned boundary for auditable fields and history presentation."""

    schema_version: int

    def validate(self, snapshot: Mapping[str, Any] | None) -> None: ...

    def redact(self, snapshot: Mapping[str, Any] | None) -> dict[str, Any] | None: ...

    def redact_reason(self, reason: str | None) -> str | None: ...

    def redact_actor_reference(
        self, actor_kind: ActorKind, actor_reference: str | None
    ) -> str | None: ...


@dataclass(frozen=True)
class DefaultAuditSnapshotPolicy:
    """Conservative shared policy until a domain supplies a narrower allowlist."""

    schema_version: int = 1

    def validate(self, snapshot: Mapping[str, Any] | None) -> None:
        _validate_value(snapshot, "$")
        if snapshot is not None:
            try:
                json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False)
            except (TypeError, ValueError) as error:
                raise ValueError("Audit snapshots must be portable JSON values.") from error

    def redact(self, snapshot: Mapping[str, Any] | None) -> dict[str, Any] | None:
        return None if snapshot is None else _redact_value(snapshot)

    def redact_reason(self, reason: str | None) -> str | None:
        return reason

    def redact_actor_reference(
        self, actor_kind: ActorKind, actor_reference: str | None
    ) -> str | None:
        return actor_reference

    def redact_entity_id(
        self,
        entity_id: str,
        before: Mapping[str, Any] | None = None,
        after: Mapping[str, Any] | None = None,
    ) -> str:
        return entity_id


DEFAULT_SNAPSHOT_POLICY = DefaultAuditSnapshotPolicy()


class AuditPresentationPolicyError(RuntimeError):
    """A persisted snapshot cannot safely be rendered without its owning policy."""


class AuditSnapshotPolicyRegistry:
    """Selects the owning domain's presentation policy for persisted snapshots."""

    def __init__(
        self,
        policies: Mapping[tuple[str, int], AuditSnapshotPolicy] | None = None,
        activity_policies: Mapping[tuple[str, int], AuditSnapshotPolicy] | None = None,
    ) -> None:
        self._policies = dict(policies or {})
        self._activity_policies = dict(activity_policies or {})

    def policy_for(self, entity_type: str, schema_version: int) -> AuditSnapshotPolicy:
        try:
            return self._policies[(entity_type, schema_version)]
        except KeyError as error:
            raise AuditPresentationPolicyError(
                f"No audit presentation policy is registered for {entity_type} schema version {schema_version}."
            ) from error

    def activity_policy_for(self, entity_type: str, schema_version: int) -> AuditSnapshotPolicy:
        return self._activity_policies.get(
            (entity_type, schema_version),
            self.policy_for(entity_type, schema_version),
        )


@dataclass(frozen=True)
class AuditEvent:
    id: str
    occurred_at: datetime
    entity_type: str
    entity_id: str
    action: str
    before_snapshot: dict[str, Any] | None
    after_snapshot: dict[str, Any] | None
    changed_fields: tuple[str, ...]
    reason: str | None
    actor_kind: ActorKind
    actor_reference: str | None
    correlation_id: str
    schema_version: int = 1

    @classmethod
    def change(
        cls,
        *,
        entity_type: str,
        entity_id: str,
        action: str,
        actor_kind: ActorKind = "local_operator",
        correlation_id: str | None = None,
        **options: Unpack[EventChange],
    ) -> "AuditEvent":
        validate_keywords(EventChange, options)
        before_snapshot = options["before_snapshot"]
        after_snapshot = options["after_snapshot"]
        actor_reference = options.get("actor_reference", None)
        occurred_at = options.get("occurred_at", None)
        snapshot_policy = options.get("snapshot_policy", DEFAULT_SNAPSHOT_POLICY)
        _validate_classification(entity_type, entity_id, action, actor_kind)
        validate_actor_reference(actor_kind, actor_reference)
        snapshot_policy.validate(before_snapshot)
        snapshot_policy.validate(after_snapshot)
        event_time = datetime.now(UTC) if occurred_at is None else _utc_datetime(occurred_at)
        return cls(
            _canonical_event_id(options.get("event_id")),
            event_time,
            entity_type,
            entity_id,
            action,
            before_snapshot,
            after_snapshot,
            changed_paths(before_snapshot, after_snapshot),
            options.get("reason"),
            actor_kind,
            actor_reference,
            correlation_id or str(uuid4()),
            snapshot_policy.schema_version,
        )

    def to_dict(self, snapshot_policy: AuditSnapshotPolicy) -> dict[str, Any]:
        return {
            "id": self.id,
            "occurredAt": self.occurred_at.isoformat(),
            "entityType": self.entity_type,
            "entityId": getattr(snapshot_policy, "redact_entity_id", lambda value, *_: value)(
                self.entity_id,
                self.before_snapshot,
                self.after_snapshot,
            ),
            "action": self.action,
            "before": snapshot_policy.redact(self.before_snapshot),
            "after": snapshot_policy.redact(self.after_snapshot),
            "changedFields": list(self.changed_fields),
            "reason": getattr(snapshot_policy, "redact_reason", lambda value: value)(self.reason),
            "actorKind": self.actor_kind,
            "actorReference": getattr(
                snapshot_policy, "redact_actor_reference", lambda _kind, value: value
            )(
                self.actor_kind,
                self.actor_reference,
            ),
            "correlationId": self.correlation_id,
            "schemaVersion": self.schema_version,
        }


def changed_paths(before: Any, after: Any, prefix: str = "") -> tuple[str, ...]:
    if before is _MISSING or after is _MISSING:
        return (prefix or "$",)
    if before == after:
        return ()
    if isinstance(before, dict) and isinstance(after, dict):
        return tuple(
            path
            for key in sorted(set(before) | set(after))
            for path in changed_paths(
                before.get(key, _MISSING),
                after.get(key, _MISSING),
                f"{prefix}.{key}" if prefix else key,
            )
        )
    return (prefix or "$",)


def validate_actor_reference(actor_kind: str, actor_reference: str | None) -> None:
    if actor_kind == "hosted_operator":
        try:
            valid = (
                isinstance(actor_reference, str) and str(UUID(actor_reference)) == actor_reference
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Hosted audit actors require a canonical operator UUID.")


def _validate_classification(
    entity_type: str, entity_id: str, action: str, actor_kind: str
) -> None:
    if not all(
        isinstance(value, str) and value.strip() for value in (entity_type, entity_id, action)
    ):
        raise ValueError("Audit entity type, entity ID, and action must be non-empty strings.")
    if actor_kind not in ACTOR_KINDS:
        raise ValueError(f"Unsupported audit actor kind: {actor_kind}")
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", action):
        raise ValueError(f"Unsupported audit action: {action}")


def _canonical_event_id(event_id: str | None) -> str:
    if event_id is None:
        return str(uuid4())
    if not isinstance(event_id, str):
        raise ValueError("Audit event ID must be a UUID string.")
    try:
        return str(UUID(event_id))
    except (ValueError, AttributeError) as error:
        raise ValueError("Audit event ID must be a UUID string.") from error


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Audit event time must be timezone-aware.")
    return value.astimezone(UTC)


def _validate_value(value: Any, path: str) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError(f"Audit snapshot key must be a string at {path}")
            child_path = f"{path}.{key}"
            if _is_sensitive_key(key):
                raise ValueError(f"Audit snapshots must not contain secret field: {child_path}")
            _validate_value(child, child_path)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, child in enumerate(value):
            _validate_value(child, f"{path}[{index}]")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"Audit snapshots must not contain non-finite numbers at {path}")


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            str(key): ("[redacted]" if _is_sensitive_key(str(key)) else _redact_value(child))
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(child) for child in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.lower())
    return bool(
        _SENSITIVE_FIELD.fullmatch(normalized)
        or normalized.endswith(("token", "secret", "apikey", "accountnumber"))
    )
