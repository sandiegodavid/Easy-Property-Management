"""Read-only audit history endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.modules.audit.application.recorder import AuditHistoryRepository
from app.modules.audit.domain.models import (
    AuditPresentationPolicyError,
    AuditSnapshotPolicyRegistry,
)
from app.modules.workspace.application.runtime import WorkspaceRuntime


def _activity_window(
    occurred_after: datetime | None = None,
    occurred_before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return occurred_after, occurred_before, limit, offset


def _present_events(
    events,
    history_repository: AuditHistoryRepository,
    policy_registry: AuditSnapshotPolicyRegistry,
    *,
    activity_mode: bool,
) -> list[dict[str, object]]:
    hosted_refs = [
        event.actor_reference
        for event in events
        if event.actor_kind == "hosted_operator" and event.actor_reference
    ]
    profiles = (
        history_repository.member_profiles(hosted_refs)
        if hosted_refs and hasattr(history_repository, "member_profiles")
        else {}
    )
    presented: list[dict[str, object]] = []
    for event in events:
        policy = (
            policy_registry.activity_policy_for(event.entity_type, event.schema_version)
            if activity_mode
            else policy_registry.policy_for(event.entity_type, event.schema_version)
        )
        payload = event.to_dict(policy)
        if event.actor_kind == "hosted_operator" and event.actor_reference in profiles:
            display_name, status_label = profiles[event.actor_reference]
            payload["actorDisplayName"] = display_name
            payload["actorStatus"] = status_label
        presented.append(payload)
    return presented


def build_router(
    runtime: WorkspaceRuntime,
    repository: AuditHistoryRepository,
    policies: AuditSnapshotPolicyRegistry | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/audit", tags=["audit"])
    history_repository = repository
    policy_registry = policies or AuditSnapshotPolicyRegistry()

    def _open() -> None:
        if not runtime.ready or runtime.error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(runtime.error or "Workspace is not ready."),
            )

    @router.get("/events/{entity_type}/{entity_id}")
    def history(
        entity_type: str,
        entity_id: str,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> dict[str, object]:
        _open()
        events = history_repository.history(entity_type, entity_id, limit=limit, offset=offset)
        try:
            return {
                "events": _present_events(
                    events, history_repository, policy_registry, activity_mode=False
                )
            }
        except AuditPresentationPolicyError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
            ) from error

    @router.get("/events")
    def activity(
        correlation_id: str | None = None,
        action: str | None = None,
        actor_kind: str | None = None,
        window: tuple = Depends(_activity_window),
    ) -> dict[str, object]:
        _open()
        occurred_after, occurred_before, limit, offset = window
        if any(
            value is not None and (value.tzinfo is None or value.utcoffset() is None)
            for value in (occurred_after, occurred_before)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Audit date filters must include a timezone offset.",
            )
        try:
            events = history_repository.history(
                correlation_id=correlation_id,
                action=action,
                actor_kind=actor_kind,
                occurred_after=occurred_after,
                occurred_before=occurred_before,
                limit=limit,
                offset=offset,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
            ) from error
        try:
            return {
                "events": _present_events(
                    events, history_repository, policy_registry, activity_mode=True
                )
            }
        except AuditPresentationPolicyError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
            ) from error

    return router
