"""Operator external Google Form links (feedback and invite request)."""

import re

from fastapi import APIRouter
from pydantic import BaseModel

from app.platform.actor_context import current_operator_actor

_GOOGLE_FORM_URL = re.compile(
    r"https://(?:docs\.google\.com/forms/d/(?:e/)?[A-Za-z0-9_-]+/viewform|forms\.gle/[A-Za-z0-9_-]+)"
)


def validated_google_form_url(url: str | None) -> str | None:
    """Validate an operator-configured Google Form URL fail-closed."""
    if not isinstance(url, str):
        return None
    stripped = url.strip()
    if not stripped or not _GOOGLE_FORM_URL.fullmatch(stripped):
        return None
    return stripped


class FeedbackAvailability(BaseModel):
    feedbackFormUrl: str | None = None
    inviteRequestUrl: str | None = None


def product_feedback_router(
    *,
    feedback_form_url: str | None = None,
    invite_request_url: str | None = None,
    require_actor: bool = True,
) -> APIRouter:
    router = APIRouter(prefix="/api/operator/feedback", tags=["operator"])

    @router.get("", operation_id="getOperatorFeedbackAvailability")
    def availability() -> FeedbackAvailability:
        allowed = (current_operator_actor() is not None) if require_actor else True
        return FeedbackAvailability(
            feedbackFormUrl=feedback_form_url if allowed else None,
            inviteRequestUrl=invite_request_url if allowed else None,
        )

    return router
