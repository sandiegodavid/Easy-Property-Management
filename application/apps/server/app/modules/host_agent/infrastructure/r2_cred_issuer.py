"""Host-side epm-r2-cred-issuer: isolated parent R2 secret & Ed25519 token minter.

Implements Decision 2.1 of STORAGE-001:
- Sole holder of the parent Cloudflare R2 S3 secret key and Worker Ed25519 private signing
  key (loaded via systemd LoadCredential).
- Authenticates local callers strictly via kernel SO_PEERCRED UID against an explicit
  allowlist of pinned host system UIDs (`epm-blob-proxy`, `epm-evidence-gc`, erasure runner).
  Operator container UIDs are unconditionally denied.
- Verifies against read-only `inventory.sqlite` that the requested `operator_id` is assigned
  to this host (`deployment_id`).
- Locally signs 15-minute per-operator action-scoped R2 temporary credentials (Cloudflare R2
  HS256 JWT local-signing spec with explicit `actions` array and `paths.prefixPaths`) and
  Ed25519 Worker write tokens; client caches with 50% TTL proactive renewal and fail-closed
  expiry.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import signal
import socket
import sqlite3
import struct
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.modules.host_agent.infrastructure.backup_proxy import (
    _recv_exact,
    backup_proxy_listener,
)
from app.modules.host_agent.infrastructure.blob_contracts import (
    DEFAULT_TEMP_CRED_TTL_SECONDS,
    ERASURE_ACTIONS,
    GC_ACTIONS,
    PROXY_READ_ACTIONS,
    BlobProxyDenied,
    BlobProxyError,
    BlobProxyUnavailable,
    R2ScopedCredentials,
    WorkerWriteToken,
    backup_prefix,
    evidence_prefix,
    sign_worker_write_token,
    validate_canonical_uuid,
)
from app.modules.host_agent.infrastructure.unix_transport import _unique_object, peer_uid
from app.modules.hosted_recovery.infrastructure.r2_store import (
    validate_bucket_name,
    validate_r2_endpoint,
)
from app.platform.hosted_schema import validate_schema
from app.platform.schema_resources import HostedStore

ISSUER_PROTOCOL_VERSION = 1
MAX_ISSUER_FRAME_BYTES = 64 * 1024
MAX_SECRET_FILE_BYTES = 16 * 1024

CallerRole = Literal["blob_proxy", "evidence_gc", "erasure_runner"]


class OperatorAssignmentVerifier(Protocol):
    """Keyword-aware contract for verifying host assignment in inventory.sqlite."""

    def __call__(self, operator_id: str, *, allow_retired: bool = False) -> None: ...


@dataclass(frozen=True)
class IssuerUidAllowlist:
    """Pinned host system UIDs authorized to request credentials from epm-r2-cred-issuer."""

    blob_proxy_uid: int
    evidence_gc_uid: int | None = None
    erasure_runner_uid: int | None = None

    def resolve_role(self, caller_uid: int) -> CallerRole:
        if caller_uid == self.blob_proxy_uid:
            return "blob_proxy"
        if self.evidence_gc_uid is not None and caller_uid == self.evidence_gc_uid:
            return "evidence_gc"
        if self.erasure_runner_uid is not None and caller_uid == self.erasure_runner_uid:
            return "erasure_runner"
        raise BlobProxyDenied("Caller UID is not authorized to access epm-r2-cred-issuer.")


@dataclass(frozen=True)
class TempCredRequest:
    """Parameters for minting a scoped R2 temporary credential."""

    bucket: str
    prefix: str
    actions: tuple[str, ...]
    ttl_seconds: int = DEFAULT_TEMP_CRED_TTL_SECONDS


class R2TempCredentialProvider(Protocol):
    """Port for minting short-lived action- and prefix-scoped R2 S3 credentials."""

    def mint(self, request: TempCredRequest) -> R2ScopedCredentials: ...


@dataclass(frozen=True)
class ParentR2Config:
    """Parent Cloudflare R2 S3 credentials and bucket configuration (issuer-only custody)."""

    account_id: str
    endpoint_url: str
    evidence_bucket: str
    backup_bucket: str
    parent_access_key_id: str
    parent_secret_access_key: str


def load_parent_r2_config(path: Path) -> ParentR2Config:
    """Load and validate parent R2 issuer credentials JSON."""
    raw = path.read_bytes()
    if len(raw) > MAX_SECRET_FILE_BYTES:
        raise BlobProxyDenied("Parent R2 credentials file is too large.")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise BlobProxyDenied("Parent R2 credentials must be valid JSON.") from error
    required = {
        "account_id",
        "endpoint_url",
        "evidence_bucket",
        "backup_bucket",
        "parent_access_key_id",
        "parent_secret_access_key",
    }
    if not isinstance(parsed, dict) or set(parsed) != required:
        raise BlobProxyDenied("Parent R2 credentials JSON keys do not match contract.")
    vals = {}
    for key in required:
        val = parsed[key]
        if not isinstance(val, str) or not val.strip():
            raise BlobProxyDenied(f"Parent R2 credential field {key} must be non-empty.")
        vals[key] = val.strip()
    return ParentR2Config(
        account_id=vals["account_id"],
        endpoint_url=validate_r2_endpoint(vals["endpoint_url"]),
        evidence_bucket=validate_bucket_name(vals["evidence_bucket"]),
        backup_bucket=validate_bucket_name(vals["backup_bucket"]),
        parent_access_key_id=vals["parent_access_key_id"],
        parent_secret_access_key=vals["parent_secret_access_key"],
    )


def load_worker_signing_key(path: Path) -> Ed25519PrivateKey:
    """Load Ed25519 private signing key from PEM or raw 32-byte base64 file."""
    raw = path.read_bytes().strip()
    if not raw or len(raw) > MAX_SECRET_FILE_BYTES:
        raise BlobProxyDenied("Worker signing key file is empty or too large.")
    if raw.startswith(b"-----BEGIN"):
        loaded = serialization.load_pem_private_key(raw, password=None)
        if not isinstance(loaded, Ed25519PrivateKey):
            raise BlobProxyDenied("Worker signing key must be Ed25519.")
        return loaded
    try:
        decoded = base64.b64decode(raw, validate=True)
        return Ed25519PrivateKey.from_private_bytes(decoded)
    except ValueError as error:
        raise BlobProxyDenied("Invalid raw Ed25519 worker signing key.") from error


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class CloudflareR2TempCredentialProvider:
    """Locally signs Cloudflare R2 action-scoped temporary credentials via HS256 JWT.

    Per https://developers.cloudflare.com/r2/api/s3/temporary-credentials/ local signing:
    - Header: `{"alg": "HS256", "typ": "JWT"}`
    - Claims: `iss` (parent access key ID), `sub` (account ID), `aud` (R2 host),
      `bucket`, `actions` (explicit S3 action array; never `scope`),
      `paths: {"prefixPaths": [prefix], "objectPaths": []}`, `iat`, `exp`.
    - Signature: `HMAC-SHA256(parent_secret_access_key, f"{hdr}.{payload}")`
    - Derived `access_key_id = parent_access_key_id`
    - Derived `secret_access_key = sha256(jwt).hexdigest()`
    - Derived `session_token = base64("jwt/" + jwt)`
    """

    def __init__(self, config: ParentR2Config, *, clock: Callable[[], float] = time.time):
        self.config = config
        self._clock = clock
        self._audience = urlsplit(config.endpoint_url).netloc

    def mint(self, request: TempCredRequest) -> R2ScopedCredentials:
        if not request.actions:
            raise BlobProxyDenied("R2 temporary credentials require a non-empty actions list.")
        issued_at = int(self._clock())
        expires_at = issued_at + max(1, int(request.ttl_seconds))
        header = {"alg": "HS256", "typ": "JWT"}
        claims = {
            "iss": self.config.parent_access_key_id,
            "sub": self.config.account_id,
            "aud": self._audience,
            "bucket": request.bucket,
            "actions": list(request.actions),
            "paths": {"prefixPaths": [request.prefix], "objectPaths": []},
            "iat": issued_at,
            "exp": expires_at,
        }
        hdr_b64 = _b64url(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        pay_b64 = _b64url(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
        signing_input = f"{hdr_b64}.{pay_b64}".encode("ascii")
        sig = hmac.new(
            self.config.parent_secret_access_key.encode("utf-8"),
            signing_input,
            hashlib.sha256,
        ).digest()
        jwt_str = f"{hdr_b64}.{pay_b64}.{_b64url(sig)}"
        derived_secret = hashlib.sha256(jwt_str.encode("utf-8")).hexdigest()
        session_token = base64.b64encode(f"jwt/{jwt_str}".encode("utf-8")).decode("ascii")
        return R2ScopedCredentials(
            access_key_id=self.config.parent_access_key_id,
            secret_access_key=derived_secret,
            session_token=session_token,
            endpoint_url=self.config.endpoint_url,
            bucket=request.bucket,
            prefix=request.prefix,
            actions=request.actions,
            issued_at=issued_at,
            expires_at=expires_at,
        )


class LocalR2TempCredentialProvider:
    """In-memory temp credential minter for unit tests and local-test harness."""

    def __init__(
        self,
        *,
        endpoint_url: str = "https://00000000000000000000000000000000.r2.cloudflarestorage.com",
        clock: Callable[[], float] = time.time,
    ):
        self.endpoint_url = endpoint_url
        self._clock = clock
        self._lock = threading.Lock()
        self.issued: dict[str, R2ScopedCredentials] = {}

    def mint(self, request: TempCredRequest) -> R2ScopedCredentials:
        issued_at = int(self._clock())
        access_key = f"epmtemp_{secrets.token_hex(12)}"
        creds = R2ScopedCredentials(
            access_key_id=access_key,
            secret_access_key=secrets.token_hex(24),
            session_token=secrets.token_hex(24),
            endpoint_url=self.endpoint_url,
            bucket=request.bucket,
            prefix=request.prefix,
            actions=request.actions,
            issued_at=issued_at,
            expires_at=issued_at + request.ttl_seconds,
        )
        with self._lock:
            self.issued[access_key] = creds
        return creds

    def validate(self, access_key_id: str, *, action: str, bucket: str, key: str) -> None:
        """Enforce prefix, action, bucket, and expiry checks for local harness proofs."""
        with self._lock:
            creds = self.issued.get(access_key_id)
        if creds is None:
            raise BlobProxyDenied("Unknown temporary R2 credential.")
        if creds.is_expired(now=self._clock()):
            raise BlobProxyDenied("Temporary R2 credential has expired.")
        if creds.bucket != bucket:
            raise BlobProxyDenied("Temporary R2 credential bucket mismatch.")
        if action not in creds.actions:
            raise BlobProxyDenied(f"Temporary R2 credential denies action {action}.")
        if not key.startswith(creds.prefix):
            raise BlobProxyDenied("Temporary R2 credential denies key outside operator prefix.")


class InventoryOperatorVerifier:
    """Verifies operator host assignment against read-only host_inventory.sqlite."""

    def __init__(
        self,
        inventory_path: Path,
        *,
        expected_deployment_id: str,
        application_directory: Path,
    ):
        self.inventory_path = inventory_path
        self.expected_deployment_id = validate_canonical_uuid(
            expected_deployment_id, label="deployment_id"
        )
        self.application_directory = application_directory

    def _connect_ro(self) -> sqlite3.Connection:
        if (
            not self.inventory_path.is_absolute()
            or self.inventory_path.resolve() != self.inventory_path
        ):
            raise BlobProxyDenied("Inventory path must be canonical and absolute.")
        raw = sqlite3.connect(
            self.inventory_path.as_uri() + "?mode=ro",
            uri=True,
            isolation_level=None,
        )
        raw.execute("PRAGMA foreign_keys=ON")
        raw.execute("PRAGMA query_only=ON")
        return raw

    def verify_operator_assigned(self, operator_id: str, *, allow_retired: bool = False) -> None:
        op = validate_canonical_uuid(operator_id, label="operator_id")
        engine = create_engine("sqlite://", poolclass=NullPool, creator=self._connect_ro)
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("BEGIN")
                try:
                    validate_schema(
                        conn,
                        HostedStore.HOST_INVENTORY,
                        application_directory=self.application_directory,
                    )
                    self._assert_deployment_matches(conn)
                    self._assert_operator_row(conn, op, allow_retired=allow_retired)
                finally:
                    conn.rollback()
        except BlobProxyError:
            raise
        except Exception as error:
            raise BlobProxyUnavailable("Failed to verify operator in host inventory.") from error
        finally:
            engine.dispose()

    def _assert_deployment_matches(self, conn) -> None:
        rows = list(
            conn.exec_driver_sql("SELECT deployment_id FROM host_identity WHERE id = 1").mappings()
        )
        if len(rows) != 1 or rows[0]["deployment_id"] != self.expected_deployment_id:
            raise BlobProxyDenied("Host inventory deployment_id mismatch.")

    @staticmethod
    def _assert_operator_row(conn, operator_id: str, *, allow_retired: bool) -> None:
        sql = (
            "SELECT 1 FROM operator_principals WHERE operator_id = :op"
            if allow_retired
            else "SELECT 1 FROM operator_principals WHERE operator_id = :op AND retired_at IS NULL"
        )
        rows = list(conn.exec_driver_sql(sql, {"op": operator_id}).fetchall())
        if not rows:
            raise BlobProxyDenied("Operator is not assigned to this host.")


@dataclass(frozen=True)
class IssuerDependencies:
    """Configuration bundle for R2CredIssuerHandler."""

    deployment_id: str
    evidence_bucket: str
    backup_bucket: str
    allowlist: IssuerUidAllowlist
    inventory_verifier: OperatorAssignmentVerifier
    r2_provider: R2TempCredentialProvider
    worker_signing_key: Ed25519PrivateKey
    ttl_seconds: int = DEFAULT_TEMP_CRED_TTL_SECONDS
    clock: Callable[[], float] = time.time


class R2CredIssuerHandler:
    """Dispatches SO_PEERCRED-authenticated credential issuance requests."""

    def __init__(self, deps: IssuerDependencies):
        self.deps = deps
        self._deployment_id = validate_canonical_uuid(deps.deployment_id, label="deployment_id")

    def dispatch(self, caller_uid: int, payload: dict[str, object]) -> dict[str, object]:
        role = self.deps.allowlist.resolve_role(caller_uid)
        if payload.get("version") != ISSUER_PROTOCOL_VERSION:
            raise BlobProxyDenied("Unsupported credential issuer protocol version.")
        op = payload.get("op")
        operator_id = validate_canonical_uuid(payload.get("operator_id"), label="operator_id")
        if op == "issue_proxy_read_creds":
            return self._handle_proxy_read(role, operator_id)
        if op == "issue_worker_write_token":
            return self._handle_worker_token(role, operator_id)
        if op == "issue_gc_creds":
            return self._handle_gc_creds(role, operator_id)
        if op == "issue_erasure_creds":
            return self._handle_erasure_creds(role, operator_id)
        raise BlobProxyDenied("Unknown credential issuer operation.")

    def _handle_proxy_read(self, role: CallerRole, operator_id: str) -> dict[str, object]:
        if role != "blob_proxy":
            raise BlobProxyDenied("Only epm-blob-proxy may request proxy read credentials.")
        self.deps.inventory_verifier(operator_id, allow_retired=False)
        creds = self.deps.r2_provider.mint(
            TempCredRequest(
                bucket=self.deps.evidence_bucket,
                prefix=evidence_prefix(self._deployment_id, operator_id),
                actions=PROXY_READ_ACTIONS,
                ttl_seconds=self.deps.ttl_seconds,
            )
        )
        return {"ok": True, "credentials": creds.model_dump(mode="json")}

    def _handle_worker_token(self, role: CallerRole, operator_id: str) -> dict[str, object]:
        if role != "blob_proxy":
            raise BlobProxyDenied("Only epm-blob-proxy may request Worker write tokens.")
        self.deps.inventory_verifier(operator_id, allow_retired=False)
        token = sign_worker_write_token(
            self.deps.worker_signing_key,
            deployment_id=self._deployment_id,
            operator_id=operator_id,
            ttl_seconds=self.deps.ttl_seconds,
            now=int(self.deps.clock()),
        )
        return {"ok": True, "worker_token": token.model_dump(mode="json")}

    def _handle_gc_creds(self, role: CallerRole, operator_id: str) -> dict[str, object]:
        if role != "evidence_gc":
            raise BlobProxyDenied("Only epm-evidence-gc may request GC credentials.")
        self.deps.inventory_verifier(operator_id, allow_retired=False)
        creds = self.deps.r2_provider.mint(
            TempCredRequest(
                bucket=self.deps.evidence_bucket,
                prefix=evidence_prefix(self._deployment_id, operator_id),
                actions=GC_ACTIONS,
                ttl_seconds=self.deps.ttl_seconds,
            )
        )
        return {"ok": True, "credentials": creds.model_dump(mode="json")}

    def _handle_erasure_creds(self, role: CallerRole, operator_id: str) -> dict[str, object]:
        if role != "erasure_runner":
            raise BlobProxyDenied("Only the privileged erasure runner may request erasure creds.")
        self.deps.inventory_verifier(operator_id, allow_retired=True)
        evidence_creds = self.deps.r2_provider.mint(
            TempCredRequest(
                bucket=self.deps.evidence_bucket,
                prefix=evidence_prefix(self._deployment_id, operator_id),
                actions=ERASURE_ACTIONS,
                ttl_seconds=self.deps.ttl_seconds,
            )
        )
        backup_creds = self.deps.r2_provider.mint(
            TempCredRequest(
                bucket=self.deps.backup_bucket,
                prefix=backup_prefix(self._deployment_id, operator_id),
                actions=ERASURE_ACTIONS,
                ttl_seconds=self.deps.ttl_seconds,
            )
        )
        return {
            "ok": True,
            "evidence_credentials": evidence_creds.model_dump(mode="json"),
            "backup_credentials": backup_creds.model_dump(mode="json"),
        }


def _send_json_frame(conn: socket.socket, payload: dict[str, object]) -> None:
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(encoded) > MAX_ISSUER_FRAME_BYTES:
        raise BlobProxyUnavailable("Issuer frame exceeds maximum size.")
    conn.sendall(struct.pack("!I", len(encoded)) + encoded)


def _recv_json_frame(conn: socket.socket, *, deadline: float) -> dict[str, object]:
    length = struct.unpack("!I", _recv_exact(conn, 4, deadline=deadline))[0]
    if not 1 <= length <= MAX_ISSUER_FRAME_BYTES:
        raise BlobProxyDenied("Issuer frame length out of bounds.")
    raw = _recv_exact(conn, length, deadline=deadline)
    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, ValueError) as error:
        raise BlobProxyDenied("Malformed issuer JSON payload.") from error
    if not isinstance(parsed, dict):
        raise BlobProxyDenied("Issuer payload must be a JSON object.")
    return parsed


def handle_issuer_connection(
    conn: socket.socket, handler: R2CredIssuerHandler, *, timeout_seconds: float = 10.0
) -> None:
    """Serve one bounded credential-issuer request after SO_PEERCRED verification."""
    deadline = time.monotonic() + timeout_seconds
    conn.settimeout(timeout_seconds)
    try:
        caller_uid = peer_uid(conn)
        request = _recv_json_frame(conn, deadline=deadline)
        response = handler.dispatch(caller_uid, request)
    except BlobProxyError as error:
        response = {"ok": False, "error": {"code": error.code}}
    except Exception:
        response = {"ok": False, "error": {"code": BlobProxyUnavailable.code}}
    try:
        _send_json_frame(conn, response)
    except OSError:
        pass


class R2CredIssuerServer:
    """Threaded AF_UNIX server for epm-r2-cred-issuer.service."""

    def __init__(
        self, listener: socket.socket, handler: R2CredIssuerHandler, *, max_workers: int = 4
    ):
        self._listener = listener
        self._handler = handler
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="r2-issuer")
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._listener.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()

    def _serve_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            self._pool.submit(self._handle_and_close, conn)

    def _handle_and_close(self, conn: socket.socket) -> None:
        try:
            handle_issuer_connection(conn, self._handler)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "r2_cred_issuer connection failed: error=%s", type(exc).__name__
            )
        finally:
            conn.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._pool.shutdown(wait=True)


class UnixR2CredIssuerClient:
    """Client for epm-r2-cred-issuer with 50% TTL proactive renewal & fail-closed expiry."""

    def __init__(
        self,
        socket_path: Path,
        *,
        expected_issuer_uid: int,
        timeout_seconds: float = 10.0,
        clock: Callable[[], float] = time.time,
    ):
        if not socket_path.is_absolute() or socket_path.parent.resolve() != socket_path.parent:
            raise BlobProxyDenied("Credential issuer socket path must be canonical and absolute.")
        self.socket_path = socket_path
        self.expected_issuer_uid = expected_issuer_uid
        self.timeout_seconds = timeout_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._read_cache: dict[str, R2ScopedCredentials] = {}
        self._token_cache: dict[str, WorkerWriteToken] = {}

    def _request(self, payload: dict[str, object]) -> dict[str, object]:
        wire = {"version": ISSUER_PROTOCOL_VERSION, **payload}
        deadline = time.monotonic() + self.timeout_seconds
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                conn.settimeout(self.timeout_seconds)
                conn.connect(str(self.socket_path))
                if peer_uid(conn) != self.expected_issuer_uid:
                    raise BlobProxyDenied("Credential issuer peer UID mismatch.")
                _send_json_frame(conn, wire)
                resp = _recv_json_frame(conn, deadline=deadline)
        except BlobProxyError:
            raise
        except OSError as error:
            raise BlobProxyUnavailable("Credential issuer socket is unreachable.") from error
        if resp.get("ok") is True:
            return resp
        err = resp.get("error")
        code = err.get("code") if isinstance(err, dict) else None
        if code == BlobProxyDenied.code:
            raise BlobProxyDenied("Credential issuer denied request.")
        raise BlobProxyUnavailable("Credential issuer reported unavailability.")

    def get_proxy_read_credentials(self, operator_id: str) -> R2ScopedCredentials:
        """Return non-expired read-only R2 temp creds; renew at 50% TTL; fail closed on expiry."""
        op = validate_canonical_uuid(operator_id, label="operator_id")
        now = self._clock()
        with self._lock:
            cached = self._read_cache.get(op)
        if cached is not None and not cached.is_expired(now=now):
            if not cached.needs_renewal(now=now):
                return cached
            try:
                fresh = self._fetch_proxy_read_creds(op)
                with self._lock:
                    self._read_cache[op] = fresh
                return fresh
            except BlobProxyUnavailable:
                return cached
        fresh = self._fetch_proxy_read_creds(op)
        with self._lock:
            self._read_cache[op] = fresh
        return fresh

    def get_worker_write_token(self, operator_id: str) -> WorkerWriteToken:
        """Return non-expired Worker write token; renew at 50% TTL; fail closed on expiry."""
        op = validate_canonical_uuid(operator_id, label="operator_id")
        now = self._clock()
        with self._lock:
            cached = self._token_cache.get(op)
        if cached is not None and not cached.is_expired(now=now):
            if not cached.needs_renewal(now=now):
                return cached
            try:
                fresh = self._fetch_worker_token(op)
                with self._lock:
                    self._token_cache[op] = fresh
                return fresh
            except BlobProxyUnavailable:
                return cached
        fresh = self._fetch_worker_token(op)
        with self._lock:
            self._token_cache[op] = fresh
        return fresh

    def get_gc_credentials(self, operator_id: str) -> R2ScopedCredentials:
        op = validate_canonical_uuid(operator_id, label="operator_id")
        resp = self._request({"op": "issue_gc_creds", "operator_id": op})
        return R2ScopedCredentials.model_validate(resp["credentials"])

    def get_erasure_credentials(
        self, operator_id: str
    ) -> tuple[R2ScopedCredentials, R2ScopedCredentials]:
        op = validate_canonical_uuid(operator_id, label="operator_id")
        resp = self._request({"op": "issue_erasure_creds", "operator_id": op})
        return (
            R2ScopedCredentials.model_validate(resp["evidence_credentials"]),
            R2ScopedCredentials.model_validate(resp["backup_credentials"]),
        )

    def _fetch_proxy_read_creds(self, operator_id: str) -> R2ScopedCredentials:
        resp = self._request({"op": "issue_proxy_read_creds", "operator_id": operator_id})
        return R2ScopedCredentials.model_validate(resp["credentials"])

    def _fetch_worker_token(self, operator_id: str) -> WorkerWriteToken:
        resp = self._request({"op": "issue_worker_write_token", "operator_id": operator_id})
        return WorkerWriteToken.model_validate(resp["worker_token"])


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Host-side epm-r2-cred-issuer (isolated R2 temp creds + Worker token minter)."
    )
    parser.add_argument("--config", type=Path, help="Protected JSON configuration file.")
    parser.add_argument(
        "--socket", type=Path, default=Path("/run/epm-r2-cred-issuer/r2-cred-issuer.sock")
    )
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--deployment-id")
    parser.add_argument("--blob-proxy-uid", type=int)
    parser.add_argument("--evidence-gc-uid", type=int)
    parser.add_argument("--erasure-runner-uid", type=int)
    parser.add_argument("--parent-r2-file", type=Path)
    parser.add_argument("--worker-key-file", type=Path)
    parser.add_argument("--client-gid", type=int)
    parser.add_argument("--application-directory", type=Path)
    return parser


def _read_issuer_config(args: argparse.Namespace) -> dict[str, object]:
    config_path = args.config
    if config_path is None:
        cred_dir = os.environ.get("CREDENTIALS_DIRECTORY")
        if cred_dir:
            candidate = Path(cred_dir) / "r2-cred-issuer.json"
            if candidate.is_file():
                config_path = candidate
    if config_path is None:
        return {}
    raw = config_path.read_bytes()
    if len(raw) > MAX_SECRET_FILE_BYTES:
        raise BlobProxyDenied("r2-cred-issuer config file is too large.")
    loaded = json.loads(raw.decode("utf-8"))
    if not isinstance(loaded, dict):
        raise BlobProxyDenied("r2-cred-issuer config must be a JSON object.")
    return loaded


def _optional_positive_uid(value: object, *, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise BlobProxyDenied(f"{label} must be a positive integer.")
    return value


def resolve_cli_settings(args: argparse.Namespace) -> dict[str, object]:
    """Merge CLI flags with protected JSON config / LoadCredential and validate."""
    cfg = _read_issuer_config(args)
    cred_dir = (
        Path(os.environ["CREDENTIALS_DIRECTORY"]) if "CREDENTIALS_DIRECTORY" in os.environ else None
    )
    inventory_raw = args.inventory or cfg.get("inventory")
    deployment_id = args.deployment_id or cfg.get("deployment_id")
    blob_proxy_uid = (
        args.blob_proxy_uid if args.blob_proxy_uid is not None else cfg.get("blob_proxy_uid")
    )
    gc_uid = (
        args.evidence_gc_uid if args.evidence_gc_uid is not None else cfg.get("evidence_gc_uid")
    )
    erasure_uid = (
        args.erasure_runner_uid
        if args.erasure_runner_uid is not None
        else cfg.get("erasure_runner_uid")
    )
    client_gid = args.client_gid if args.client_gid is not None else cfg.get("client_gid")
    r2_file = (
        args.parent_r2_file
        or cfg.get("parent_r2_file")
        or (cred_dir / "r2-parent.json" if cred_dir else None)
    )
    key_file = (
        args.worker_key_file
        or cfg.get("worker_key_file")
        or (cred_dir / "worker-signing.key" if cred_dir else None)
    )
    if (
        inventory_raw is None
        or not isinstance(deployment_id, str)
        or not deployment_id
        or _optional_positive_uid(blob_proxy_uid, label="blob_proxy_uid") is None
        or r2_file is None
        or key_file is None
    ):
        raise BlobProxyDenied("Missing or invalid epm-r2-cred-issuer configuration fields.")
    app_dir_raw = args.application_directory or cfg.get("application_directory")
    return {
        "socket": Path(str(cfg.get("socket", args.socket))),
        "inventory": Path(str(inventory_raw)),
        "deployment_id": validate_canonical_uuid(deployment_id, label="deployment_id"),
        "blob_proxy_uid": int(blob_proxy_uid),  # type: ignore[arg-type]
        "evidence_gc_uid": _optional_positive_uid(gc_uid, label="evidence_gc_uid"),
        "erasure_runner_uid": _optional_positive_uid(erasure_uid, label="erasure_runner_uid"),
        "parent_r2_file": Path(str(r2_file)),
        "worker_key_file": Path(str(key_file)),
        "client_gid": _optional_positive_uid(client_gid, label="client_gid"),
        "application_directory": Path(str(app_dir_raw)) if app_dir_raw is not None else None,
    }


def main(argv: list[str] | None = None) -> int:
    """Run host-side epm-r2-cred-issuer.service until SIGTERM/SIGINT."""
    from app.platform.config import application_root

    args = build_cli_parser().parse_args(argv)
    settings = resolve_cli_settings(args)
    parent_cfg = load_parent_r2_config(settings["parent_r2_file"])  # type: ignore[arg-type]
    signing_key = load_worker_signing_key(settings["worker_key_file"])  # type: ignore[arg-type]
    app_dir = (settings["application_directory"] or application_root()).resolve()  # type: ignore[union-attr]
    verifier = InventoryOperatorVerifier(
        settings["inventory"].resolve(),  # type: ignore[union-attr]
        expected_deployment_id=str(settings["deployment_id"]),
        application_directory=app_dir,
    )
    handler = R2CredIssuerHandler(
        IssuerDependencies(
            deployment_id=str(settings["deployment_id"]),
            evidence_bucket=parent_cfg.evidence_bucket,
            backup_bucket=parent_cfg.backup_bucket,
            allowlist=IssuerUidAllowlist(
                blob_proxy_uid=int(settings["blob_proxy_uid"]),  # type: ignore[arg-type]
                evidence_gc_uid=settings["evidence_gc_uid"],  # type: ignore[arg-type]
                erasure_runner_uid=settings["erasure_runner_uid"],  # type: ignore[arg-type]
            ),
            inventory_verifier=verifier.verify_operator_assigned,
            r2_provider=CloudflareR2TempCredentialProvider(parent_cfg),
            worker_signing_key=signing_key,
        )
    )
    stop_event = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    with backup_proxy_listener(
        settings["socket"].resolve(),  # type: ignore[union-attr]
        client_gid=settings["client_gid"],  # type: ignore[arg-type]
    ) as listener:
        server = R2CredIssuerServer(listener, handler)
        server.start()
        try:
            while not stop_event.wait(0.5):
                pass
        finally:
            server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
