"""Host-side epm-r2-cred-issuer: isolated parent R2 secret & Ed25519 token minter.

Implements Decision 2.1 of STORAGE-001:
- Sole holder of the parent Cloudflare R2 API token and Worker Ed25519 private signing key
  (loaded via systemd LoadCredential).
- Authenticates local callers strictly via kernel SO_PEERCRED UID against an explicit
  allowlist of pinned host system UIDs (`epm-blob-proxy`, `epm-evidence-gc`, erasure runner).
  Operator container UIDs are unconditionally denied.
- Verifies against read-only `inventory.sqlite` that the requested `operator_id` is assigned
  to this host (`deployment_id`).
- Mints 15-minute per-operator action-scoped R2 temp credentials and Ed25519 Worker write
  tokens; client caches with 50% TTL proactive renewal and fail-closed expiry.
"""

from __future__ import annotations

import argparse
import base64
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
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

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
    """Parent Cloudflare R2 API token and bucket configuration (issuer-only custody)."""

    account_id: str
    endpoint_url: str
    evidence_bucket: str
    backup_bucket: str
    parent_access_key_id: str
    parent_api_token: str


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
        "parent_api_token",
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
        parent_api_token=vals["parent_api_token"],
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


class CloudflareR2TempCredentialProvider:
    """Calls Cloudflare's R2 temporary credentials API using the parent R2 API token."""

    def __init__(self, config: ParentR2Config, *, timeout_seconds: float = 10.0):
        self.config = config
        self.timeout_seconds = timeout_seconds

    def mint(self, request: TempCredRequest) -> R2ScopedCredentials:
        permission = (
            "object-read-only"
            if set(request.actions).issubset({"GetObject", "HeadObject"})
            else "object-read-write"
        )
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{self.config.account_id}/r2/temp-access-credentials"
        )
        payload = json.dumps(
            {
                "bucket": request.bucket,
                "parentAccessKeyId": self.config.parent_access_key_id,
                "permission": permission,
                "ttlSeconds": request.ttl_seconds,
                "prefixes": [request.prefix],
            }
        ).encode("utf-8")
        http_req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.config.parent_api_token}",
                "Content-Type": "application/json",
            },
        )
        issued_at = int(time.time())
        try:
            with urllib.request.urlopen(http_req, timeout=self.timeout_seconds) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            raise BlobProxyUnavailable("Failed to mint Cloudflare R2 temp credentials.") from error
        result = body.get("result") if isinstance(body, dict) and body.get("success") else None
        if not isinstance(result, dict):
            raise BlobProxyUnavailable("Cloudflare R2 temp credentials API returned failure.")
        return R2ScopedCredentials(
            access_key_id=str(result["accessKeyId"]),
            secret_access_key=str(result["secretAccessKey"]),
            session_token=str(result["sessionToken"]),
            endpoint_url=self.config.endpoint_url,
            bucket=request.bucket,
            prefix=request.prefix,
            actions=request.actions,
            issued_at=issued_at,
            expires_at=issued_at + request.ttl_seconds,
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
    inventory_verifier: Callable[[str, bool], None]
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
        self.deps.inventory_verifier(operator_id, False)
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
        self.deps.inventory_verifier(operator_id, False)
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
        self.deps.inventory_verifier(operator_id, False)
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
        self.deps.inventory_verifier(operator_id, True)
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
    parser.add_argument(
        "--socket", type=Path, default=Path("/run/epm-r2-cred-issuer/r2-cred-issuer.sock")
    )
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--deployment-id", required=True)
    parser.add_argument("--blob-proxy-uid", type=int, required=True)
    parser.add_argument("--evidence-gc-uid", type=int)
    parser.add_argument("--erasure-runner-uid", type=int)
    parser.add_argument("--parent-r2-file", type=Path)
    parser.add_argument("--worker-key-file", type=Path)
    parser.add_argument("--client-gid", type=int)
    parser.add_argument("--application-directory", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run host-side epm-r2-cred-issuer.service until SIGTERM/SIGINT."""
    from app.platform.config import application_root

    args = build_cli_parser().parse_args(argv)
    cred_dir = (
        Path(os.environ["CREDENTIALS_DIRECTORY"]) if "CREDENTIALS_DIRECTORY" in os.environ else None
    )
    r2_file = args.parent_r2_file or (cred_dir / "r2-parent.json" if cred_dir else None)
    key_file = args.worker_key_file or (cred_dir / "worker-signing.key" if cred_dir else None)
    if r2_file is None or key_file is None:
        raise BlobProxyDenied("Parent R2 credentials and Worker signing key are required.")
    parent_cfg = load_parent_r2_config(r2_file)
    signing_key = load_worker_signing_key(key_file)
    verifier = InventoryOperatorVerifier(
        args.inventory.resolve(),
        expected_deployment_id=args.deployment_id,
        application_directory=(args.application_directory or application_root()).resolve(),
    )
    handler = R2CredIssuerHandler(
        IssuerDependencies(
            deployment_id=args.deployment_id,
            evidence_bucket=parent_cfg.evidence_bucket,
            backup_bucket=parent_cfg.backup_bucket,
            allowlist=IssuerUidAllowlist(
                blob_proxy_uid=args.blob_proxy_uid,
                evidence_gc_uid=args.evidence_gc_uid,
                erasure_runner_uid=args.erasure_runner_uid,
            ),
            inventory_verifier=verifier.verify_operator_assigned,
            r2_provider=CloudflareR2TempCredentialProvider(parent_cfg),
            worker_signing_key=signing_key,
        )
    )
    stop_event = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    with backup_proxy_listener(args.socket.resolve(), client_gid=args.client_gid) as listener:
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
