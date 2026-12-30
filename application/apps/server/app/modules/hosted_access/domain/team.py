"""Domain helpers and typed errors for SEC-002 team lifecycle & invitations."""

from __future__ import annotations

import re

from app.modules.hosted_access.application.managed_provider import ProviderDenied
from app.modules.hosted_access.domain.models import HostedAccessError

DEFAULT_DISPLAY_NAME = "Team Member"
MAX_DISPLAY_NAME_LEN = 120
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_FORBIDDEN_CHARS_RE = re.compile(r"[<>]+")
_WHITESPACE_RE = re.compile(r"\s+")


class InviteDenied(ProviderDenied):
    """Typed invitation error mapped to exact HTTP status & code."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__()
        self.code = code
        self.message = message
        self.status = status


class GoogleStepUpRequired(ProviderDenied):
    """Raised when Primary transfer step-up requires Google authentication."""

    code = "google_step_up_required"
    status = 409


class TeamError(HostedAccessError):
    """Structured error returned by /api/hosted/team/* endpoints."""


def sanitize_display_name(raw: str | None, *, strict: bool = False) -> str:
    """Trim, strip control chars, and forbid email-like '@' strings in display names."""
    if raw is None:
        if strict:
            raise TeamError("invalid_display_name", "Display name cannot be empty.", 400)
        return DEFAULT_DISPLAY_NAME
    cleaned = _CONTROL_RE.sub("", raw)
    if strict and ("@" in cleaned or "<" in cleaned or ">" in cleaned):
        raise TeamError(
            "invalid_display_name",
            "Display name must be non-empty and must not contain '@', '<', or '>'.",
            400,
        )
    cleaned = _FORBIDDEN_CHARS_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if not cleaned or "@" in cleaned:
        if strict:
            raise TeamError(
                "invalid_display_name",
                "Display name must be non-empty and must not contain an email address.",
                400,
            )
        return DEFAULT_DISPLAY_NAME
    cleaned = cleaned[:MAX_DISPLAY_NAME_LEN].strip()
    if not cleaned:
        if strict:
            raise TeamError("invalid_display_name", "Display name cannot be empty.", 400)
        return DEFAULT_DISPLAY_NAME
    return cleaned
