"""Shared contracts, validators, and Ed25519 Worker tokens for STORAGE-001.1."""

from __future__ import annotations

import base64
import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_BLOB_KEY_RE = re.compile(
    r"^deployments/([0-9a-f-]{36})/operators/([0-9a-f-]{36})/blobs/([0-9a-f]{64})$"
)

MAX_ENCRYPTED_BLOB_BYTES = 104_857_600  # 100 MiB Workers single-request ceiling
DEFAULT_TEMP_CRED_TTL_SECONDS = 900  # 15 minutes
RENEWAL_FRACTION = 0.5  # Proactive renewal at 50% TTL (7.5 minutes)

PROXY_READ_ACTIONS: tuple[str, ...] = ("GetObject", "HeadObject")
GC_ACTIONS: tuple[str, ...] = ("ListObjectsV2", "HeadObject", "DeleteObject", "DeleteObjects")
ERASURE_ACTIONS: tuple[str, ...] = (
    "ListObjectsV2",
    "HeadObject",
    "DeleteObject",
    "DeleteObjects",
)

WORKER_TOKEN_SCOPE = "evidence_create_only"
TRANSFER_LEGS = frozenset(
    {
        "gce_out_worker_upload_bytes",
        "gce_out_tunnel_download_bytes",
        "gce_out_backup_upload_bytes",
        "r2_inbound_read_bytes",
    }
)


class BlobProxyError(Exception):
    """Base error for STORAGE-001 host credential issuer and blob proxy."""

    code: str = "blob_proxy_error"


class BlobProxyDenied(BlobProxyError):
    """Caller, scope, key, or prefix is unauthorized."""

    code: str = "blob_proxy_denied"


class BlobProxyUnavailable(BlobProxyError):
    """Upstream R2, Worker, KMS, issuer, or socket is unavailable."""

    code: str = "file_provider_unavailable"


class BlobAlreadyExists(BlobProxyError):
    """Create-only upload encountered an existing object (HTTP 412)."""

    code: str = "blob_already_exists"


class BlobNotFound(BlobProxyError):
    """Requested R2 object does not exist (HTTP 404)."""

    code: str = "blob_not_found"


class BlobLeaseExpired(BlobProxyError):
    """Reservation lease expired, missing, or fenced by GC before commit."""

    code: str = "lease_expired"


class BlobRateLimited(BlobProxyError):
    """Per-operator upload/download/concurrency rate limit exceeded."""

    code: str = "file_rate_limited"

    def __init__(self, message: str, *, retry_after_seconds: int = 60):
        super().__init__(message)
        self.retry_after_seconds = max(1, int(retry_after_seconds))


def validate_canonical_uuid(value: object, *, label: str = "identifier") -> str:
    """Validate and return a canonical lowercase hyphenated UUID string."""
    if not isinstance(value, str):
        raise BlobProxyDenied(f"{label} must be a canonical UUID string.")
    try:
        parsed = uuid.UUID(value)
    except ValueError as error:
        raise BlobProxyDenied(f"{label} is not a valid UUID.") from error
    canonical = str(parsed)
    if canonical != value:
        raise BlobProxyDenied(f"{label} must be canonical lowercase hyphenated UUID.")
    return canonical


def validate_sha256_digest(value: object) -> str:
    """Validate a lowercase 64-character hex SHA-256 digest."""
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise BlobProxyDenied("content_sha256 must be a 64-char lowercase hex string.")
    return value


def evidence_prefix(deployment_id: str, operator_id: str) -> str:
    """Return the canonical deployment- and operator-scoped R2 evidence prefix."""
    dep = validate_canonical_uuid(deployment_id, label="deployment_id")
    op = validate_canonical_uuid(operator_id, label="operator_id")
    return f"deployments/{dep}/operators/{op}/blobs/"


def backup_prefix(deployment_id: str, operator_id: str) -> str:
    """Return the canonical deployment- and operator-scoped R2 backup prefix."""
    dep = validate_canonical_uuid(deployment_id, label="deployment_id")
    op = validate_canonical_uuid(operator_id, label="operator_id")
    return f"deployments/{dep}/operators/{op}/"


def evidence_object_key(deployment_id: str, operator_id: str, content_sha256: str) -> str:
    """Return the exact R2 object key for an operator's evidence blob."""
    digest = validate_sha256_digest(content_sha256)
    return f"{evidence_prefix(deployment_id, operator_id)}{digest}"


def parse_evidence_object_key(key: str) -> tuple[str, str, str]:
    """Parse and validate a full evidence object key into (deployment_id, operator_id, sha256)."""
    if not isinstance(key, str):
        raise BlobProxyDenied("Evidence object key must be a string.")
    match = _BLOB_KEY_RE.fullmatch(key)
    if match is None:
        raise BlobProxyDenied("Evidence object key does not match canonical format.")
    dep = validate_canonical_uuid(match.group(1), label="deployment_id")
    op = validate_canonical_uuid(match.group(2), label="operator_id")
    digest = validate_sha256_digest(match.group(3))
    return dep, op, digest


class BlobObjectMetadata(BaseModel):
    """Metadata returned by head_blob / put_blob / get_blob."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    exists: bool
    key: str | None = None
    etag: str | None = None
    size: int | None = None
    content_range: str | None = None


class R2ScopedCredentials(BaseModel):
    """Short-lived action- and prefix-scoped Cloudflare R2 S3 credentials."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access_key_id: str = Field(min_length=1)
    secret_access_key: str = Field(min_length=1)
    session_token: str = Field(min_length=1)
    endpoint_url: str = Field(min_length=1)
    bucket: str = Field(min_length=1)
    prefix: str = Field(min_length=1)
    actions: tuple[str, ...]
    issued_at: int
    expires_at: int

    def is_expired(self, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        return current >= self.expires_at

    def needs_renewal(self, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        ttl = max(1, self.expires_at - self.issued_at)
        return current >= self.issued_at + (ttl * RENEWAL_FRACTION)


class WorkerWriteToken(BaseModel):
    """Short-lived operator-scoped Ed25519 bearer token for the Create-Only Worker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str = Field(min_length=1)
    deployment_id: str
    operator_id: str
    scope: Literal["evidence_create_only"] = WORKER_TOKEN_SCOPE
    issued_at: int
    expires_at: int

    def is_expired(self, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        return current >= self.expires_at

    def needs_renewal(self, *, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        ttl = max(1, self.expires_at - self.issued_at)
        return current >= self.issued_at + (ttl * RENEWAL_FRACTION)


class OperatorPolicyOverride(BaseModel):
    """Optional per-operator override inside /etc/epm/blob-proxy-policy.json."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    uploads_per_minute: int | None = Field(default=None, ge=1)
    uploads_per_day: int | None = Field(default=None, ge=1)
    upload_bytes_per_day: int | None = Field(default=None, ge=1)
    downloads_per_minute: int | None = Field(default=None, ge=1)
    max_concurrent_transfers: int | None = Field(default=None, ge=1)
    max_concurrent_large_videos: int | None = Field(default=None, ge=1)


class BlobProxyPolicy(BaseModel):
    """Reloadable host policy config (/etc/epm/blob-proxy-policy.json)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    uploads_per_minute: int = Field(default=30, ge=1)
    uploads_per_day: int = Field(default=300, ge=1)
    upload_bytes_per_day: int = Field(default=2_000_000_000, ge=1)
    downloads_per_minute: int = Field(default=120, ge=1)
    max_concurrent_transfers: int = Field(default=4, ge=1)
    max_concurrent_large_videos: int = Field(default=2, ge=1)
    large_video_threshold_bytes: int = Field(default=50_000_000, ge=1)
    orphan_grace_days: int = Field(default=7, ge=1)
    storage_soft_alert_bytes: int = Field(default=100_000_000_000, ge=1)
    storage_high_alert_bytes: int = Field(default=500_000_000_000, ge=1)
    egress_30d_soft_alert_bytes: int = Field(default=250 * 1024**3, ge=1)
    egress_30d_high_alert_bytes: int = Field(default=1000 * 1024**3, ge=1)
    operator_overrides: dict[str, OperatorPolicyOverride] = Field(default_factory=dict)

    @field_validator("operator_overrides")
    @classmethod
    def _validate_override_keys(
        cls, value: dict[str, OperatorPolicyOverride]
    ) -> dict[str, OperatorPolicyOverride]:
        for key in value:
            validate_canonical_uuid(key, label="operator_override_id")
        return value

    def effective_for(self, operator_id: str) -> EffectiveRateLimits:
        override = self.operator_overrides.get(operator_id)
        if override is None:
            return EffectiveRateLimits(
                uploads_per_minute=self.uploads_per_minute,
                uploads_per_day=self.uploads_per_day,
                upload_bytes_per_day=self.upload_bytes_per_day,
                downloads_per_minute=self.downloads_per_minute,
                max_concurrent_transfers=self.max_concurrent_transfers,
                max_concurrent_large_videos=self.max_concurrent_large_videos,
                large_video_threshold_bytes=self.large_video_threshold_bytes,
            )
        return EffectiveRateLimits(
            uploads_per_minute=override.uploads_per_minute or self.uploads_per_minute,
            uploads_per_day=override.uploads_per_day or self.uploads_per_day,
            upload_bytes_per_day=override.upload_bytes_per_day or self.upload_bytes_per_day,
            downloads_per_minute=override.downloads_per_minute or self.downloads_per_minute,
            max_concurrent_transfers=(
                override.max_concurrent_transfers or self.max_concurrent_transfers
            ),
            max_concurrent_large_videos=(
                override.max_concurrent_large_videos or self.max_concurrent_large_videos
            ),
            large_video_threshold_bytes=self.large_video_threshold_bytes,
        )


@dataclass(frozen=True)
class EffectiveRateLimits:
    """Resolved per-operator rate limits."""

    uploads_per_minute: int
    uploads_per_day: int
    upload_bytes_per_day: int
    downloads_per_minute: int
    max_concurrent_transfers: int
    max_concurrent_large_videos: int
    large_video_threshold_bytes: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))
    except ValueError as error:
        raise BlobProxyDenied("Invalid base64url token encoding.") from error


def generate_worker_signing_keypair() -> tuple[Ed25519PrivateKey, str]:
    """Generate a fresh Ed25519 keypair, returning (private_key, raw_public_key_b64)."""
    private_key = Ed25519PrivateKey.generate()
    pub_raw = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return private_key, base64.b64encode(pub_raw).decode("ascii")


def sign_worker_write_token(
    private_key: Ed25519PrivateKey,
    *,
    deployment_id: str,
    operator_id: str,
    ttl_seconds: int = DEFAULT_TEMP_CRED_TTL_SECONDS,
    now: int | None = None,
) -> WorkerWriteToken:
    """Mint a short-lived Ed25519 bearer token scoped to one operator's create-only writes."""
    dep = validate_canonical_uuid(deployment_id, label="deployment_id")
    op = validate_canonical_uuid(operator_id, label="operator_id")
    issued_at = int(time.time()) if now is None else int(now)
    expires_at = issued_at + max(1, int(ttl_seconds))
    claims = {
        "deployment_id": dep,
        "exp": expires_at,
        "iat": issued_at,
        "jti": str(uuid.uuid4()),
        "operator_id": op,
        "scope": WORKER_TOKEN_SCOPE,
    }
    payload_bytes = json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig_b64 = _b64url_encode(private_key.sign(payload_b64.encode("ascii")))
    return WorkerWriteToken(
        token=f"{payload_b64}.{sig_b64}",
        deployment_id=dep,
        operator_id=op,
        issued_at=issued_at,
        expires_at=expires_at,
    )


def verify_worker_write_token(
    public_key: Ed25519PublicKey,
    token: str,
    *,
    now: float | None = None,
    clock_skew_seconds: int = 30,
) -> dict[str, object]:
    """Verify an Ed25519 Worker write token and return validated claims."""
    if not isinstance(token, str) or token.count(".") != 1:
        raise BlobProxyDenied("Malformed worker bearer token.")
    payload_b64, sig_b64 = token.split(".", 1)
    signature = _b64url_decode(sig_b64)
    try:
        public_key.verify(signature, payload_b64.encode("ascii"))
    except InvalidSignature as error:
        raise BlobProxyDenied("Invalid worker bearer token signature.") from error
    try:
        claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise BlobProxyDenied("Malformed worker token claims.") from error
    if not isinstance(claims, dict):
        raise BlobProxyDenied("Worker token claims must be a JSON object.")
    _validate_worker_claims(claims, now=now, clock_skew_seconds=clock_skew_seconds)
    return claims


def _validate_worker_claims(
    claims: dict[str, object], *, now: float | None, clock_skew_seconds: int
) -> None:
    if claims.get("scope") != WORKER_TOKEN_SCOPE:
        raise BlobProxyDenied("Worker token scope mismatch.")
    validate_canonical_uuid(claims.get("deployment_id"), label="deployment_id")
    validate_canonical_uuid(claims.get("operator_id"), label="operator_id")
    exp = claims.get("exp")
    iat = claims.get("iat")
    if isinstance(exp, bool) or not isinstance(exp, int):
        raise BlobProxyDenied("Worker token exp must be an integer.")
    if isinstance(iat, bool) or not isinstance(iat, int):
        raise BlobProxyDenied("Worker token iat must be an integer.")
    current = time.time() if now is None else now
    if current >= exp or iat > current + clock_skew_seconds:
        raise BlobProxyDenied("Worker bearer token is expired or not yet valid.")
