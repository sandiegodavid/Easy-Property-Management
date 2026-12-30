"""Deterministic privacy, disclosure and sensitive-value boundaries for DATA-004."""

from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from urllib.parse import parse_qsl, urlsplit

from app.modules.exports.domain.models import (
    DisclosureOptions,
    ExportFieldDescriptor,
    FieldKind,
    FieldSensitivity,
)

# Query parameter names indicative of signed URLs, credentials, or private access tokens.
_SECRET_QUERY_PARAMS: frozenset[str] = frozenset(
    {
        "token",
        "access_token",
        "id_token",
        "refresh_token",
        "auth",
        "authorization",
        "key",
        "api_key",
        "apikey",
        "sig",
        "signature",
        "x-amz-signature",
        "x-amz-credential",
        "x-amz-security-token",
        "x-goog-signature",
        "x-goog-credential",
        "password",
        "passwd",
        "pwd",
        "secret",
        "session",
        "session_id",
        "jwt",
        "code",
    }
)

_PRIVATE_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".internal",
    ".invalid",
    ".lan",
    ".home.arpa",
)

# Deterministic patterns catching prohibited secrets, official IDs, locators and staging paths.
_SSN_PATTERN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_MASKED_SSN_PATTERN = re.compile(
    r"(?i)(?:ssn|sin|itin|ein|tax\s*id)[^a-z0-9]{0,6}[*x•#]{2,}-?\d{4}"
)
_CARD_CANDIDATE_PATTERN = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_ROUTING_ACCOUNT_PATTERN = re.compile(
    r"(?i)\b(?:routing|aba|iban|swift|bic|bank\s*account)\b[^a-z0-9]{0,4}[a-z0-9]{6,}"
)
_JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_PEM_PATTERN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_PROVIDER_SECRET_PATTERN = re.compile(
    r"\b(?:sk_(?:live|test)_[A-Za-z0-9]{16,}|pk_(?:live|test)_[A-Za-z0-9]{16,}"
    r"|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{20,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{20,})\b"
)
_OBJECT_LOCATOR_PATTERN = re.compile(
    r"(?i)(?:\b(?:r2|s3|gs|file)://[^\s]+|\bdeployments/[A-Za-z0-9._-]+/operators/[^\s]+)"
)
_CONTENT_HASH_PATTERN = re.compile(r"(?i)\bsha256:[0-9a-f]{32,64}\b")
_HOST_PATH_PATTERN = re.compile(
    r"(?:^|[\s'\"(=])(?:/(?:var|tmp|etc|opt/epm|private/var|home|Users)/[^\s'\",;]+)"
)

_SAFE_MASKED_REF_PATTERN = re.compile(r"^[A-Za-z0-9*•# ._-]{1,32}$")
_RAW_DIGIT_RUN_PATTERN = re.compile(r"\d{7,}")


@dataclass(frozen=True)
class PrivacyViolation:
    """Non-PII diagnostic describing why a field value was withheld or rejected."""

    code: str
    field_name: str
    is_required_field: bool


@dataclass(frozen=True)
class PrivacyCheckResult:
    """Outcome of deterministic privacy enforcement for one field value."""

    allowed: bool
    sanitized_value: str | None
    violation: PrivacyViolation | None = None


def _passes_luhn(digits: str) -> bool:
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        digit = int(char)
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def _contains_payment_card_number(text: str) -> bool:
    for match in _CARD_CANDIDATE_PATTERN.finditer(text):
        digits = "".join(ch for ch in match.group(0) if ch.isdigit())
        if 13 <= len(digits) <= 19 and _passes_luhn(digits):
            return True
    return False


def _detect_prohibited_pattern(text: str) -> str | None:
    checks: tuple[tuple[str, bool], ...] = (
        ("prohibited_private_key", bool(_PEM_PATTERN.search(text))),
        ("prohibited_credential_token", bool(_JWT_PATTERN.search(text))),
        ("prohibited_credential_token", bool(_PROVIDER_SECRET_PATTERN.search(text))),
        ("prohibited_official_identifier", bool(_SSN_PATTERN.search(text))),
        ("prohibited_official_identifier", bool(_MASKED_SSN_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", bool(_ROUTING_ACCOUNT_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", _contains_payment_card_number(text)),
        ("prohibited_storage_locator", bool(_OBJECT_LOCATOR_PATTERN.search(text))),
        ("prohibited_content_hash", bool(_CONTENT_HASH_PATTERN.search(text))),
        ("prohibited_staging_path", bool(_HOST_PATH_PATTERN.search(text))),
    )
    for code, matched in checks:
        if matched:
            return code
    return None


def _is_private_or_local_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(_PRIVATE_HOST_SUFFIXES):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_url(value: str | None) -> str | None:
    """Return None when URL is a safe public http(s) URL, else a safe rejection code."""
    if value is None or value == "":
        return None
    stripped = value.strip()
    parsed = urlsplit(stripped)
    if parsed.scheme.lower() not in {"http", "https"}:
        return "prohibited_url_scheme"
    if parsed.username is not None or parsed.password is not None:
        return "prohibited_url_credentials"
    if not parsed.hostname or _is_private_or_local_host(parsed.hostname):
        return "prohibited_private_url_host"
    for param_name, _ in parse_qsl(parsed.query, keep_blank_values=True):
        if param_name.strip().lower() in _SECRET_QUERY_PARAMS:
            return "prohibited_url_secret_param"
    return _detect_prohibited_pattern(stripped)


def validate_masked_payment_reference(value: str | None) -> str | None:
    """Return None when value is a safe masked payment reference, else a safe rejection code."""
    if value is None or value == "":
        return None
    stripped = value.strip()
    pattern_code = _detect_prohibited_pattern(stripped)
    if pattern_code is not None:
        return pattern_code
    if _RAW_DIGIT_RUN_PATTERN.search(stripped):
        return "prohibited_raw_payment_reference"
    if not _SAFE_MASKED_REF_PATTERN.match(stripped):
        return "prohibited_raw_payment_reference"
    return None


def evaluate_field_disclosure(
    field: ExportFieldDescriptor,
    disclosures: DisclosureOptions,
    *,
    is_required_only_row: bool = False,
    is_unsent_draft: bool = False,
) -> bool:
    """Return True if a column value may be populated under the current disclosure policy."""
    if is_required_only_row and not field.required_when_parent:
        return False
    if field.sensitivity == FieldSensitivity.PRIVATE_NOTE:
        return disclosures.include_private_notes
    if field.sensitivity == FieldSensitivity.COMMUNICATION_CONTENT:
        if is_unsent_draft:
            return (
                disclosures.include_unsent_communication_drafts
                and disclosures.include_communication_content
            )
        return disclosures.include_communication_content
    return True


def check_field_privacy(
    field: ExportFieldDescriptor,
    value: str | None,
) -> PrivacyCheckResult:
    """Run deterministic allowlist and sensitive-pattern checks on a string field value.

    Never echoes the offending raw value in ``PrivacyViolation``.
    """
    if value is None or value == "":
        return PrivacyCheckResult(allowed=True, sanitized_value=value)
    code: str | None
    if field.kind == FieldKind.PUBLIC_URL:
        code = validate_public_url(value)
    elif field.kind == FieldKind.MASKED_REFERENCE:
        code = validate_masked_payment_reference(value)
    else:
        code = _detect_prohibited_pattern(value)
    if code is None:
        return PrivacyCheckResult(allowed=True, sanitized_value=value)
    is_required = not field.nullable
    return PrivacyCheckResult(
        allowed=False,
        sanitized_value=None if not is_required else None,
        violation=PrivacyViolation(
            code=code,
            field_name=field.name,
            is_required_field=is_required,
        ),
    )
