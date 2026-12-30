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

# Normalized (lowercased, hyphen-to-underscore) parameter keys indicative of signed URLs,
# credentials, or private access tokens.
_SECRET_URL_PARAMS: frozenset[str] = frozenset(
    {
        "token",
        "access_token",
        "auth_token",
        "id_token",
        "refresh_token",
        "auth",
        "authorization",
        "bearer",
        "key",
        "api_key",
        "apikey",
        "client_secret",
        "sig",
        "signature",
        "x_amz_signature",
        "x_amz_credential",
        "x_amz_security_token",
        "x_amz_algorithm",
        "x_goog_signature",
        "x_goog_credential",
        "x_goog_algorithm",
        "googleaccessid",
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

# Deterministic patterns catching prohibited official IDs, bank/card data, secrets,
# storage locators and host staging paths while avoiding ordinary-English false positives.
_SSN_PATTERN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
_LABELED_OFFICIAL_ID_PATTERN = re.compile(
    r"(?i)\b(?:ssn|sin|itin|ein|tax\s*id|social\s*security(?:\s*(?:number|num|no|#))?)\b"
    r"\s*[:#=-]?\s*(?:\d{3}[ -]?\d{2}[ -]?\d{4}|\d{2}[ -]?\d{7})(?!\d)"
)
_MASKED_OFFICIAL_ID_PATTERN = re.compile(
    r"(?i)\b(?:ssn|sin|itin|ein|tax\s*id|social\s*security(?:\s*(?:number|num|no|#))?)\b"
    r"\s*[:#=-]?\s*(?:[*x•#]{2,3}[ -]?[*x•#]{2,3}[ -]?\d{4}|[*x•#]{2,}[ -]?\d{4})(?!\d)"
)
_CARD_CANDIDATE_PATTERN = re.compile(r"(?<!\d)\d(?:[ -]?\d){12,}(?!\d)")
_CANONICAL_UUID_PATTERN = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)
_ROUTING_OR_ACCOUNT_PATTERN = re.compile(
    r"(?i)\b(?:(?:routing|aba|bank\s*account)(?:\s*(?:number|num|no|#))?"
    r"|account\s*(?:number|num|no|#))\b\s*[:#=-]?\s*"
    r"(?:\d[\d -]{5,18}\d|[*x•#]{2,}[ -]?\d{4})(?!\d)"
)
_IBAN_PATTERN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
_LABELED_IBAN_PATTERN = re.compile(r"(?i)\biban\b\s*[:#=-]?\s*[a-z]{2}\d{2}[a-z0-9 ]{10,34}\b")
_LABELED_BIC_PATTERN = re.compile(
    r"(?i)\b(?:swift|bic)(?:\s*(?:code|number|num|no|#))?\s*[:#=-]\s*"
    r"[a-z]{4}[a-z]{2}[a-z0-9]{2}(?:[a-z0-9]{3})?\b"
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
_UNMASKED_DIGIT_GROUPS_PATTERN = re.compile(r"^\d+(?:[- .]\d+)+$")
_NUMERIC_LABEL_PATTERN = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]*|[0-9]+)$")
_MAX_MASKED_REF_DIGITS = 6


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


def _group_span_contains_luhn_card(groups: list[str]) -> bool:
    for start in range(len(groups)):
        combined = ""
        for end in range(start, len(groups)):
            combined += groups[end]
            if len(combined) > 19:
                break
            if len(combined) >= 13 and _passes_luhn(combined):
                return True
    return False


def _contains_payment_card_number(text: str) -> bool:
    cleaned = _CANONICAL_UUID_PATTERN.sub(" ", text)
    for match in _CARD_CANDIDATE_PATTERN.finditer(cleaned):
        groups = [part for part in re.split(r"[ -]+", match.group(0)) if part]
        if _group_span_contains_luhn_card(groups):
            return True
    return False


def _detect_prohibited_pattern(text: str) -> str | None:
    checks: tuple[tuple[str, bool], ...] = (
        ("prohibited_private_key", bool(_PEM_PATTERN.search(text))),
        ("prohibited_credential_token", bool(_JWT_PATTERN.search(text))),
        ("prohibited_credential_token", bool(_PROVIDER_SECRET_PATTERN.search(text))),
        ("prohibited_official_identifier", bool(_SSN_PATTERN.search(text))),
        ("prohibited_official_identifier", bool(_LABELED_OFFICIAL_ID_PATTERN.search(text))),
        ("prohibited_official_identifier", bool(_MASKED_OFFICIAL_ID_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", bool(_ROUTING_OR_ACCOUNT_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", bool(_IBAN_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", bool(_LABELED_IBAN_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", bool(_LABELED_BIC_PATTERN.search(text))),
        ("prohibited_bank_or_card_data", _contains_payment_card_number(text)),
        ("prohibited_storage_locator", bool(_OBJECT_LOCATOR_PATTERN.search(text))),
        ("prohibited_content_hash", bool(_CONTENT_HASH_PATTERN.search(text))),
        ("prohibited_staging_path", bool(_HOST_PATH_PATTERN.search(text))),
    )
    for code, matched in checks:
        if matched:
            return code
    return None


def _is_numeric_host_shorthand(host: str) -> bool:
    labels = host.split(".")
    return bool(labels) and all(bool(_NUMERIC_LABEL_PATTERN.match(label)) for label in labels)


def _is_private_or_local_host(hostname: str) -> bool:
    host = hostname.strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(_PRIVATE_HOST_SUFFIXES):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if _is_numeric_host_shorthand(host):
            return True
        return "." not in host
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and not mapped.is_global:
        return True
    return not ip.is_global


def _has_secret_params(param_string: str) -> bool:
    if not param_string:
        return False
    for param_name, _ in parse_qsl(param_string, keep_blank_values=True):
        normalized = param_name.strip().lower().replace("-", "_")
        if normalized in _SECRET_URL_PARAMS:
            return True
    return False


def _has_control_or_whitespace(text: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in text)


def validate_public_url(value: str | None) -> str | None:
    """Return None when URL is a safe public http(s) URL, else a safe rejection code."""
    if value is None or value == "":
        return None
    stripped = value.strip()
    if _has_control_or_whitespace(stripped):
        return "prohibited_invalid_url"
    try:
        parsed = urlsplit(stripped)
        _ = parsed.port
    except ValueError:
        return "prohibited_invalid_url"
    if parsed.scheme.lower() not in {"http", "https"}:
        return "prohibited_url_scheme"
    if parsed.username is not None or parsed.password is not None:
        return "prohibited_url_credentials"
    if not parsed.hostname or _is_private_or_local_host(parsed.hostname):
        return "prohibited_private_url_host"
    if _has_secret_params(parsed.query) or _has_secret_params(parsed.fragment):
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
    if not _SAFE_MASKED_REF_PATTERN.match(stripped):
        return "prohibited_raw_payment_reference"
    digit_count = sum(ch.isdigit() for ch in stripped)
    if digit_count > _MAX_MASKED_REF_DIGITS:
        return "prohibited_raw_payment_reference"
    if _UNMASKED_DIGIT_GROUPS_PATTERN.match(stripped):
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
    return PrivacyCheckResult(
        allowed=False,
        sanitized_value=None,
        violation=PrivacyViolation(
            code=code,
            field_name=field.name,
            is_required_field=not field.nullable,
        ),
    )
