"""Explicit product feedback from authenticated hosted operators."""

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.platform.actor_context import current_operator_actor
from app.platform.api_errors import api_problem
from app.platform.hosted_contracts.values import EmailAddress

FeedbackSection = Literal[
    "home",
    "properties",
    "owners",
    "renters",
    "leasing",
    "money",
    "maintenance",
    "providers",
    "tasks",
    "conversations",
    "settings",
    "search",
]
_SCRIPT_URL = re.compile(r"https://script\.google\.com/macros/s/[A-Za-z0-9_-]+/exec")
_INVITE_FORM_URL = re.compile(
    r"https://(?:docs\.google\.com/forms/d/(?:e/)?[A-Za-z0-9_-]+/viewform|forms\.gle/[A-Za-z0-9_-]+)"
)


def configured_invite_request_url() -> str | None:
    url = os.environ.get("EPM_INVITE_REQUEST_URL", "").strip()
    if not url or not _INVITE_FORM_URL.fullmatch(url):
        return None
    return url


MAX_SCREENSHOTS = 3
MAX_SCREENSHOT_BYTES = 2 * 1024 * 1024
MAX_TOTAL_SCREENSHOT_BYTES = 5 * 1024 * 1024
MAX_SCREENSHOT_BASE64_CHARS = 2_800_000
ScreenshotContentType = Literal["image/png", "image/jpeg", "image/webp"]


def _matches_image_signature(content_type: ScreenshotContentType, raw: bytes) -> bool:
    if content_type == "image/png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/jpeg":
        return raw.startswith(b"\xff\xd8\xff")
    if content_type == "image/webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


class FeedbackScreenshot(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    filename: str = Field(min_length=1, max_length=120)
    contentType: ScreenshotContentType
    data: str = Field(min_length=1, max_length=MAX_SCREENSHOT_BASE64_CHARS)

    @field_validator("filename")
    @classmethod
    def _validate_filename(cls, value: str) -> str:
        cleaned = re.sub(r"[\x00-\x1f/\\]+", "_", value).strip(" .")
        if not cleaned:
            raise ValueError("Screenshot filename is required.")
        return cleaned[:120]

    @model_validator(mode="after")
    def _validate_image_payload(self) -> "FeedbackScreenshot":
        try:
            raw = base64.b64decode(self.data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Screenshot data must be valid base64.") from exc
        if not raw or len(raw) > MAX_SCREENSHOT_BYTES:
            raise ValueError("Each screenshot must be at most 2 MB.")
        if not _matches_image_signature(self.contentType, raw):
            raise ValueError("Screenshot content does not match its declared image type.")
        return self


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    submissionId: UUID
    category: Literal["issue", "improvement", "other"]
    message: str = Field(min_length=1, max_length=4000)
    pageUrl: str | None = Field(default=None, max_length=2000)
    replyEmail: EmailAddress | None = None
    section: FeedbackSection | None = None
    screenshots: list[FeedbackScreenshot] = Field(default_factory=list, max_length=MAX_SCREENSHOTS)

    @field_validator("pageUrl")
    @classmethod
    def _validate_page_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if any(ord(ch) < 32 for ch in value):
            raise ValueError("URL must not contain control characters.")
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("URL must be a valid http or https address.")
        return value

    @model_validator(mode="after")
    def _validate_total_screenshot_bytes(self) -> "FeedbackInput":
        total = sum(len(base64.b64decode(shot.data)) for shot in self.screenshots)
        if total > MAX_TOTAL_SCREENSHOT_BYTES:
            raise ValueError("Total screenshot size must be at most 5 MB.")
        return self


class FeedbackAvailability(BaseModel):
    enabled: bool
    inviteRequestUrl: str | None = None


class FeedbackReceipt(BaseModel):
    feedbackId: str


class _GoogleContentRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (
            code in {302, 303}
            and target.scheme == "https"
            and target.netloc == "script.googleusercontent.com"
            and req.full_url.startswith("https://script.google.com/")
        ):
            return Request(newurl, method="GET")
        return None


@dataclass(frozen=True)
class HostedFeedback:
    url: str
    secret: str
    support_contact: str

    @classmethod
    def configured(cls, support_contact: str | None):
        url = os.environ.get("EPM_FEEDBACK_SCRIPT_URL", "")
        key = os.environ.get("EPM_FEEDBACK_SIGNING_KEY", "")
        if not support_contact or not _SCRIPT_URL.fullmatch(url) or len(key) < 32:
            return None
        return cls(url, key, support_contact)

    def submit(self, submission: FeedbackInput, operator_id: str) -> str:
        feedback_id = self._sign(f"feedback:{operator_id}:{submission.submissionId}")[:32]
        payload = {
            **submission.model_dump(mode="json", exclude={"submissionId"}),
            "id": feedback_id,
            "actor": self._sign(f"feedback-actor:{operator_id}")[:32],
            "recipient": self.support_contact,
        }
        content = json.dumps(payload, separators=(",", ":"), ensure_ascii=True)
        stamp = int(datetime.now(UTC).timestamp())
        request = Request(
            self.url,
            data=json.dumps(
                {"sentAt": stamp, "payload": content, "signature": self._sign(f"{stamp}.{content}")}
            ).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        timeout = 20 if submission.screenshots else 8
        try:
            with build_opener(_GoogleContentRedirect()).open(request, timeout=timeout) as response:
                result = json.loads(response.read(2048))
        except HTTPError, URLError, TimeoutError, ValueError, OSError:
            result = None
        if isinstance(result, dict):
            if result.get("state") == "accepted" and result.get("id") == feedback_id:
                return feedback_id
            if result.get("state") == "rate_limited":
                raise api_problem(
                    429, "feedback_rate_limited", "Too many feedback submissions. Try again later."
                )
            if result.get("state") == "conflict":
                raise api_problem(
                    409,
                    "feedback_changed",
                    "This reference already belongs to a different submission.",
                )
        raise api_problem(
            503,
            "feedback_unavailable",
            "Feedback could not be confirmed. Retry with the same message.",
        )

    def _sign(self, value: str) -> str:
        return hmac.new(self.secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def product_feedback_router(
    delivery: HostedFeedback | None,
    *,
    invite_request_url: str | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/operator/feedback", tags=["operator"])

    @router.get("", operation_id="getOperatorFeedbackAvailability")
    def availability() -> FeedbackAvailability:
        has_actor = current_operator_actor() is not None
        return FeedbackAvailability(
            enabled=delivery is not None and has_actor,
            inviteRequestUrl=invite_request_url if has_actor else None,
        )

    @router.post("", operation_id="submitOperatorFeedback", status_code=202)
    def submit(submission: FeedbackInput) -> FeedbackReceipt:
        actor = current_operator_actor()
        if delivery is None or actor is None:
            raise api_problem(
                404, "feedback_disabled", "Feedback is unavailable in this deployment."
            )
        return FeedbackReceipt(feedbackId=delivery.submit(submission, actor.reference))

    return router
