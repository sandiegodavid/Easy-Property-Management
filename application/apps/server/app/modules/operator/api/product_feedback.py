"""Hosted operator external Google Form links (feedback and invite request)."""

import os
import re

from fastapi import APIRouter
from pydantic import BaseModel

from app.platform.actor_context import current_operator_actor

_GOOGLE_FORM_URL = re.compile(
    r"https://(?:docs\.google\.com/forms/d/(?:e/)?[A-Za-z0-9_-]+/viewform|forms\.gle/[A-Za-z0-9_-]+)"
)


def _configured_google_form_url(env_var: str) -> str | None:
    url = os.environ.get(env_var, "").strip()
    if not url or not _GOOGLE_FORM_URL.fullmatch(url):
        return None
    return url


def configured_feedback_form_url() -> str | None:
    return _configured_google_form_url("EPM_FEEDBACK_FORM_URL")


def configured_invite_request_url() -> str | None:
    return _configured_google_form_url("EPM_INVITE_REQUEST_URL")


class FeedbackAvailability(BaseModel):
    feedbackFormUrl: str | None = None
    inviteRequestUrl: str | None = None


def product_feedback_router(
    *,
    feedback_form_url: str | None = None,
    invite_request_url: str | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/operator/feedback", tags=["operator"])

    @router.get("", operation_id="getOperatorFeedbackAvailability")
    def availability() -> FeedbackAvailability:
        has_actor = current_operator_actor() is not None
        return FeedbackAvailability(
            feedbackFormUrl=feedback_form_url if has_actor else None,
            inviteRequestUrl=invite_request_url if has_actor else None,
        )

    return router
