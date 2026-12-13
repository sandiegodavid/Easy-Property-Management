"""Transaction-bound audit recording port."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol, TypedDict, Unpack

from app.modules.audit.domain.models import (
    DEFAULT_SNAPSHOT_POLICY,
    ActorKind,
    AuditEvent,
    AuditSnapshotPolicy,
)
from app.platform.actor_context import current_operator_actor, current_support_actor
from app.platform.keyword_inputs import validate_keywords


class _RequiredBulkSummary(TypedDict):
    summary_entity_type: str
    summary_entity_id: str


class BulkSummary(_RequiredBulkSummary, total=False):
    reason: str | None


class _RequiredAuditChange(TypedDict):
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class AuditChange(_RequiredAuditChange, total=False):
    reason: str | None
    actor_reference: str | None
    correlation_id: str | None
    event_id: str | None
    occurred_at: datetime | None


class AuditEventRepository(Protocol):
    """Persistence port; domain use cases do not depend on SQLite."""

    def append(self, connection: Any, event: AuditEvent) -> None: ...
    def append_many(self, connection: Any, events: list[AuditEvent]) -> None: ...


class AuditHistoryRepository(Protocol):
    """Read port for record and global activity history."""

    def history(
        self, entity_type: str | None = None, entity_id: str | None = None, **filters: Any
    ) -> list[AuditEvent]: ...
    def latest_event_id(self, entity_type: str, entity_id: str) -> str | None: ...


class AuditRecorder:
    def __init__(
        self,
        repository: AuditEventRepository,
        snapshot_policy: AuditSnapshotPolicy = DEFAULT_SNAPSHOT_POLICY,
    ) -> None:
        self.repository = repository
        self.snapshot_policy = snapshot_policy

    def record_change(
        self,
        connection: Any,
        *,
        entity_type: str,
        entity_id: str,
        action: str,
        actor_kind: ActorKind = "local_operator",
        **options: Unpack[AuditChange],
    ) -> AuditEvent:
        validate_keywords(AuditChange, options)
        actor_reference = options.get("actor_reference", None)
        actor_kind, actor_reference = invocation_actor(actor_kind, actor_reference)
        event = AuditEvent.change(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            before_snapshot=options["before"],
            after_snapshot=options["after"],
            actor_kind=actor_kind,
            reason=options.get("reason"),
            actor_reference=actor_reference,
            correlation_id=options.get("correlation_id"),
            snapshot_policy=self.snapshot_policy,
            event_id=options.get("event_id"),
            occurred_at=options.get("occurred_at"),
        )
        self.repository.append(connection, event)
        return event

    def record_many(
        self,
        connection: Any,
        changes: list[dict[str, Any]],
        *,
        correlation_id: str,
        **options: Unpack[BulkSummary],
    ) -> list[AuditEvent]:
        """Record a bounded bulk operation plus one event per affected record."""
        validate_keywords(BulkSummary, options)
        if len(changes) > 500:
            raise ValueError("An audit bulk operation may contain at most 500 record changes.")
        events = []
        for change in changes:
            kind, reference = invocation_actor(
                change.get("actor_kind", "local_operator"), change.get("actor_reference")
            )
            events.append(
                AuditEvent.change(
                    **{**change, "actor_kind": kind, "actor_reference": reference},
                    correlation_id=correlation_id,
                    snapshot_policy=self.snapshot_policy,
                )
            )
        kind, reference = invocation_actor("system", None)
        summary = AuditEvent.change(
            entity_type=options["summary_entity_type"],
            entity_id=options["summary_entity_id"],
            action="operation_summary",
            before_snapshot=None,
            after_snapshot={"changedRecordCount": len(events)},
            actor_kind=kind,
            actor_reference=reference,
            reason=options.get("reason"),
            correlation_id=correlation_id,
            snapshot_policy=self.snapshot_policy,
        )
        self.repository.append_many(connection, [*events, summary])
        return [*events, summary]


def invocation_actor(kind: ActorKind, reference: str | None) -> tuple[ActorKind, str | None]:
    actor = current_operator_actor()
    if actor is not None:
        return ("hosted_operator", actor.reference)
    support = current_support_actor()
    if support is not None:
        return ("system", f"admin:{support.principal_id}")
    return (kind, reference)
