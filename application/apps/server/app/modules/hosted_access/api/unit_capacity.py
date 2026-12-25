"""Read-only unit previews and confirmed pre-commit rejection envelopes."""

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from time import time_ns
from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel

from app.modules.hosted_access.application.unit_capacity import (
    CapacitySnapshot,
    Reason,
    UnitDecision,
)
from app.platform.api_errors import api_problem, require_module_ready


class HostedWriteForbidden(BaseModel):
    code: Literal[
        "hosted_csrf_rejected",
        "hosted_headers_rejected",
        "hosted_route_forbidden",
        "hosted_capability_forbidden",
    ]
    message: str


class HostedWriteConflict(BaseModel):
    code: Literal["hosted_draft_lease_conflict"]
    message: str


class HostedWriteUnavailable(BaseModel):
    code: Literal[
        "maintenance_in_progress",
        "hosted_session_unavailable",
        "hosted_draft_store_unavailable",
        "hosted_storage_unavailable",
    ]
    message: str


class HostedWriteError[Problem](BaseModel):
    detail: Problem


class CapacityProblem(UnitDecision):
    code: Reason
    message: str
    outcome: Literal["rejected"]


class CapacityErrorResponse(BaseModel):
    detail: CapacityProblem


class EntitlementUnavailable(CapacityProblem):
    code: Literal["hosted_entitlement_unavailable"]
    reason: Literal["hosted_entitlement_unavailable"]


class CapacityWorkspaceUnavailable(BaseModel):
    code: Literal["workspace_unavailable"]
    message: str


class CapacityModuleDegraded(BaseModel):
    code: Literal["module_degraded"]
    message: str
    module: Literal["portfolio"]
    accessMode: Literal["blocked", "read_only"] | None = None
    diagnosticCode: str | None = None
    supportReference: str | None = None


class CapacityUnavailableResponse(BaseModel):
    detail: EntitlementUnavailable | CapacityWorkspaceUnavailable | CapacityModuleDegraded


class CapacityInputProblem(BaseModel):
    code: Literal["invalid_unit_delta", "request_validation"]
    message: str


class CapacityInputErrorResponse(BaseModel):
    detail: CapacityInputProblem


# Worker threads inherit the request context. Only the precommit validator can
# mark its reservation rejected, never a client header or response body.
_reservation = ContextVar("capacity_reservation", default=None)


@contextmanager
def capacity_reservation(outcome):
    token = _reservation.set(outcome)
    try:
        yield
    finally:
        _reservation.reset(token)


def confirmed_decision(decision: UnitDecision) -> UnitDecision:
    """Only for a known non-commit. Never infer a rejection from a failed submission."""
    if decision.reason is None:
        return decision
    if decision.reason == "unit_limit_exceeded":
        status = 409
        message = (
            f"This change needs {decision.excess} more "
            f"{'unit' if decision.excess == 1 else 'units'}. "
            f"You have {decision.available} available and use {decision.current} of {decision.limit}."
        )
    elif decision.reason == "subscription_restricted":
        status = 403
        message = "Your subscription does not currently allow changes. Review your workspace plan."
    else:
        status = 503
        message = "Your workspace plan could not be verified. Try again later."
    problem = api_problem(
        status, decision.reason, message, outcome="rejected", **decision.model_dump()
    )
    if (
        decision.reason == "hosted_entitlement_unavailable"
        and (reservation := _reservation.get()) is not None
    ):
        reservation.policy_rejected = True
    raise problem


def capacity_router(runtime, count: Callable[[], int]) -> APIRouter:
    router = APIRouter(tags=["portfolio"])

    @router.get(
        "/api/portfolio/unit-capacity",
        operation_id="previewUnitCapacity",
        response_model=UnitDecision,
        responses={
            403: {"model": CapacityErrorResponse},
            409: {"model": CapacityErrorResponse},
            422: {"model": CapacityInputErrorResponse},
            503: {"model": CapacityUnavailableResponse},
        },
    )
    def preview(
        request: Request, response: Response, delta: int = Query(ge=-2147483647, le=2147483647)
    ):
        """Preview a net unit change. No units are reserved and no command is submitted."""
        require_module_ready(runtime, "portfolio")
        response.headers["Cache-Control"] = "no-store"
        source = getattr(request.app.state, "entitlement_policy", None)
        snapshot = CapacitySnapshot.capture(source, count)
        if snapshot.current + delta < 0:
            raise api_problem(
                422, "invalid_unit_delta", "A change cannot remove more units than are active."
            )
        return confirmed_decision(snapshot.preview(delta, now=time_ns() // 1_000_000))

    return router
