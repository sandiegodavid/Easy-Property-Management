"""Read-only unit previews and confirmed pre-commit rejection envelopes."""

from collections.abc import Callable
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


class CapacityProblem(UnitDecision):
    code: Reason
    message: str
    outcome: Literal["rejected"]


class CapacityErrorResponse(BaseModel):
    detail: CapacityProblem


def confirmed_decision(decision: UnitDecision) -> UnitDecision:
    """Only for a known non-commit. Never infer a rejection from a failed submission."""
    if decision.reason is None:
        return decision
    if decision.reason == "unit_limit_exceeded":
        status = 409
        message = (
            f"This change needs {decision.required} more "
            f"{'unit' if decision.required == 1 else 'units'}. "
            f"You have {decision.available} available and use {decision.current} of {decision.limit}."
        )
    elif decision.reason == "subscription_restricted":
        status = 403
        message = "Your subscription does not currently allow changes. Review your workspace plan."
    else:
        status = 503
        message = "Your workspace plan could not be verified. Try again later."
    raise api_problem(status, decision.reason, message, outcome="rejected", **decision.model_dump())


def capacity_router(runtime, count: Callable[[], int]) -> APIRouter:
    router = APIRouter(tags=["portfolio"])

    @router.get(
        "/api/portfolio/unit-capacity",
        operation_id="previewUnitCapacity",
        response_model=UnitDecision,
        responses={code: {"model": CapacityErrorResponse} for code in (403, 409, 503)},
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
