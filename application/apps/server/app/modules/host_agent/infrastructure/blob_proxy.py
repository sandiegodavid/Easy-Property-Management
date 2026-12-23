"""Host-side epm-blob-proxy: SO_PEERCRED UID -> R2 evidence & KMS proxy (STORAGE-001.1).

Zero parent R2 secrets enter this daemon; zero cloud credentials enter Operator containers.
- Authenticates callers exclusively by kernel SO_PEERCRED UID mapped via RO inventory.sqlite.
  Admin UID is unconditionally denied (no Admin offline decrypt invariant).
- Coordinates durable two-phase publication commit leases in `blob-reservations.sqlite`.
- Enforces reloadable per-operator rate limits & concurrency caps (`/etc/epm/blob-proxy-policy.json`).
- Wraps/unwraps per-workspace evidence KEKs via Cloud KMS (binding caller identity in AAD).
- Streams up to 100 MiB encrypted blobs over AF_UNIX in 256 KiB chunks (peak RAM <= 8 MiB).
- Records boundary-accurate UTC daily transfer rollups in `transfer-metrics.sqlite`.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import signal
import socket
import sqlite3
import struct
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.modules.host_agent.infrastructure.backup_proxy import (
    BackupProxyUnavailable,
    _recv_exact,
    backup_proxy_listener,
)
from app.modules.host_agent.infrastructure.blob_contracts import (
    MAX_ENCRYPTED_BLOB_BYTES,
    BlobAlreadyExists,
    BlobLeaseExpired,
    BlobNotFound,
    BlobObjectMetadata,
    BlobProxyDenied,
    BlobProxyError,
    BlobProxyUnavailable,
    BlobRateLimited,
    R2ScopedCredentials,
    WorkerWriteToken,
    evidence_object_key,
    evidence_prefix,
    validate_canonical_uuid,
    validate_sha256_digest,
)
from app.modules.host_agent.infrastructure.blob_metrics import (
    BlobRateLimiter,
    ReloadablePolicyLoader,
    TransferMetricsStore,
)
from app.modules.host_agent.infrastructure.blob_reservations import (
    DEFAULT_LEASE_TTL_SECONDS,
    BlobReservationStore,
    LeaseRecord,
    LeaseTarget,
)
from app.modules.host_agent.infrastructure.blob_transport import (
    STREAM_CHUNK_BYTES,
    ByteRange,
    CreateOnlyWorkerClient,
    EvidenceReadTransport,
    EvidenceWriteTransport,
    R2ReadOnlyClient,
)
from app.modules.host_agent.infrastructure.r2_cred_issuer import UnixR2CredIssuerClient
from app.modules.host_agent.infrastructure.unix_transport import _unique_object, peer_uid
from app.modules.hosted_recovery.application.ports import KmsPort
from app.modules.hosted_recovery.domain.models import (
    RecoveryCryptoError,
    canonical_json_bytes,
    validate_kms_key_ref,
)
from app.platform.hosted_schema import validate_schema
from app.platform.schema_resources import HostedStore

BLOB_PROXY_PROTOCOL_VERSION = 1
MAX_HEADER_BYTES = 16 * 1024
MAX_KMS_PAYLOAD_BYTES = 64 * 1024


@dataclass(frozen=True)
class BlobCallerPrincipal:
    """Authenticated Operator principal derived solely from kernel SO_PEERCRED UID."""

    uid: int
    deployment_id: str
    operator_id: str
    workspace_id: str
    namespace_prefix: str
    allowed_key_refs: frozenset[str]


class CredIssuerPort(Protocol):
    """Port for obtaining per-operator short-lived R2 read creds and Worker write tokens."""

    def get_proxy_read_credentials(self, operator_id: str) -> R2ScopedCredentials: ...

    def get_worker_write_token(self, operator_id: str) -> WorkerWriteToken: ...


class BlobPeerResolver:
    """Resolves kernel peer UID -> active Operator principal ONLY (denies Admin/unknown)."""

    def __init__(
        self,
        inventory_path: Path,
        *,
        expected_deployment_id: str,
        application_directory: Path,
        operator_key_refs: set[str] | frozenset[str],
    ):
        self.inventory_path = inventory_path
        self.expected_deployment_id = validate_canonical_uuid(
            expected_deployment_id, label="deployment_id"
        )
        self.application_directory = application_directory
        self.operator_key_refs = frozenset(validate_kms_key_ref(ref) for ref in operator_key_refs)
        if not self.operator_key_refs:
            raise ValueError("operator_key_refs must be non-empty.")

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

    def resolve(self, uid: int) -> BlobCallerPrincipal:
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
                    identity = list(
                        conn.exec_driver_sql(
                            "SELECT deployment_id FROM host_identity WHERE id = 1"
                        ).mappings()
                    )
                    if (
                        len(identity) != 1
                        or identity[0]["deployment_id"] != self.expected_deployment_id
                    ):
                        raise BlobProxyDenied("Host inventory deployment_id mismatch.")
                    rows = list(
                        conn.exec_driver_sql(
                            "SELECT operator_id, workspace_id FROM operator_principals "
                            "WHERE host_uid = :uid AND retired_at IS NULL",
                            {"uid": uid},
                        ).mappings()
                    )
                finally:
                    conn.rollback()
        except BlobProxyError:
            raise
        except Exception as error:
            raise BlobProxyUnavailable("Failed to query host inventory for peer UID.") from error
        finally:
            engine.dispose()
        if len(rows) != 1:
            raise BlobProxyDenied("Caller UID is not an active operator principal.")
        operator_id = validate_canonical_uuid(str(rows[0]["operator_id"]), label="operator_id")
        workspace_id = validate_canonical_uuid(str(rows[0]["workspace_id"]), label="workspace_id")
        return BlobCallerPrincipal(
            uid=uid,
            deployment_id=self.expected_deployment_id,
            operator_id=operator_id,
            workspace_id=workspace_id,
            namespace_prefix=evidence_prefix(self.expected_deployment_id, operator_id),
            allowed_key_refs=self.operator_key_refs,
        )


def _blob_kms_aad(principal: BlobCallerPrincipal, caller_aad: bytes) -> bytes:
    """Bind kernel-authenticated operator identity into Cloud KMS AAD."""
    return canonical_json_bytes(
        {
            "deployment_id": principal.deployment_id,
            "scope_kind": "operator_evidence",
            "operator_id": principal.operator_id,
            "workspace_id": principal.workspace_id,
            "namespace_prefix": principal.namespace_prefix,
            "caller_aad_b64": base64.b64encode(caller_aad).decode("ascii"),
        }
    )


@dataclass(frozen=True)
class BlobProxyDependencies:
    """Dependency bundle for BlobProxyHandler."""

    peer_resolver: Callable[[int], BlobCallerPrincipal]
    cred_issuer: CredIssuerPort
    write_transport: EvidenceWriteTransport
    read_transport: EvidenceReadTransport
    kms: KmsPort
    reservations: BlobReservationStore
    metrics: TransferMetricsStore
    rate_limiter: BlobRateLimiter
    emitter_id: str = "epm-blob-proxy"


@dataclass(frozen=True)
class StreamResponse:
    """Response header plus optional streamed body length, chunk iterator, and cleanup hook."""

    header: dict[str, object]
    body_len: int = 0
    chunks: Iterator[bytes] | None = None
    on_close: Callable[[], None] | None = None


def _socket_chunk_reader(conn: socket.socket, length: int, *, deadline: float) -> Iterator[bytes]:
    remaining = length
    while remaining > 0:
        to_read = min(STREAM_CHUNK_BYTES, remaining)
        try:
            chunk = _recv_exact(conn, to_read, deadline=deadline)
        except (BackupProxyUnavailable, OSError) as error:
            raise BlobProxyUnavailable("Blob proxy stream interrupted.") from error
        remaining -= len(chunk)
        yield chunk


def _send_stream_header(conn: socket.socket, header: dict[str, object]) -> None:
    encoded = json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(encoded) > MAX_HEADER_BYTES:
        raise BlobProxyUnavailable("Blob proxy response header exceeds size limit.")
    conn.sendall(struct.pack("!I", len(encoded)) + encoded)


def _recv_stream_header(conn: socket.socket, *, deadline: float) -> dict[str, object]:
    try:
        header_len = struct.unpack("!I", _recv_exact(conn, 4, deadline=deadline))[0]
    except (BackupProxyUnavailable, OSError) as error:
        raise BlobProxyUnavailable("Blob proxy header read interrupted.") from error
    if not 1 <= header_len <= MAX_HEADER_BYTES:
        raise BlobProxyDenied("Blob proxy header length out of bounds.")
    try:
        raw = _recv_exact(conn, header_len, deadline=deadline)
    except (BackupProxyUnavailable, OSError) as error:
        raise BlobProxyUnavailable("Blob proxy header read interrupted.") from error
    try:
        header = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, ValueError) as error:
        raise BlobProxyDenied("Malformed blob proxy header JSON.") from error
    if not isinstance(header, dict):
        raise BlobProxyDenied("Blob proxy header must be a JSON object.")
    return header


class BlobProxyHandler:
    """Dispatches SO_PEERCRED-authenticated blob, lease, and KMS operations."""

    def __init__(self, deps: BlobProxyDependencies):
        self.deps = deps

    def dispatch(
        self,
        caller_uid: int,
        header: dict[str, object],
        body_chunks: Iterator[bytes],
        *,
        on_admit: Callable[[], None] | None = None,
    ) -> StreamResponse:
        principal = self.deps.peer_resolver(caller_uid)
        if header.get("version") != BLOB_PROXY_PROTOCOL_VERSION:
            raise BlobProxyDenied("Unsupported blob proxy protocol version.")
        try:
            self.deps.metrics.record_heartbeat(self.deps.emitter_id)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "blob_proxy heartbeat failed: error=%s", type(exc).__name__
            )
        op = header.get("op")
        if op == "put_blob":
            return self._handle_put_blob(principal, header, body_chunks, on_admit=on_admit)
        if op == "head_blob":
            return self._handle_head_blob(principal, header)
        if op == "get_blob":
            return self._handle_get_blob(principal, header)
        if op in {"acquire_lease", "confirm_lease_for_commit", "release_lease"}:
            return self._handle_lease_op(principal, op, header)
        if op in {"kms_wrap", "kms_unwrap"}:
            return self._handle_kms_op(principal, op, header, body_chunks)
        raise BlobProxyDenied("Unknown blob proxy operation.")

    def _handle_put_blob(
        self,
        principal: BlobCallerPrincipal,
        header: dict[str, object],
        body_chunks: Iterator[bytes],
        *,
        on_admit: Callable[[], None] | None = None,
    ) -> StreamResponse:
        sha256_hex = validate_sha256_digest(header.get("content_sha256"))
        body_len = _require_non_neg_int(header.get("body_len"), label="body_len")
        if body_len > MAX_ENCRYPTED_BLOB_BYTES:
            raise BlobProxyDenied("Encrypted blob exceeds 100 MiB Workers ceiling.")
        full_key = evidence_object_key(principal.deployment_id, principal.operator_id, sha256_hex)
        is_large = self.deps.rate_limiter.acquire_upload(
            principal.operator_id, payload_bytes=body_len
        )
        counted = _CountingChunkIter(body_chunks)
        try:
            token = self.deps.cred_issuer.get_worker_write_token(principal.operator_id)
            if on_admit is not None:
                on_admit()
            meta = self.deps.write_transport.put_create_only(
                full_key=full_key,
                content_length=body_len,
                chunks=counted,
                write_token=token,
            )
            return StreamResponse(header={"ok": True, "meta": meta.model_dump(mode="json")})
        finally:
            self.deps.rate_limiter.release_upload(principal.operator_id, is_large=is_large)
            if counted.total_bytes > 0:
                try:
                    self.deps.metrics.record_transfer(
                        operator_id=principal.operator_id,
                        transfer_leg="gce_out_worker_upload_bytes",
                        byte_count=counted.total_bytes,
                    )
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "blob_proxy upload metrics failed: error=%s", type(exc).__name__
                    )

    def _handle_head_blob(
        self, principal: BlobCallerPrincipal, header: dict[str, object]
    ) -> StreamResponse:
        sha256_hex = validate_sha256_digest(header.get("content_sha256"))
        full_key = evidence_object_key(principal.deployment_id, principal.operator_id, sha256_hex)
        self.deps.rate_limiter.acquire_download(principal.operator_id)
        try:
            creds = self.deps.cred_issuer.get_proxy_read_credentials(principal.operator_id)
            meta = self.deps.read_transport.head_object(full_key=full_key, creds=creds)
            return StreamResponse(header={"ok": True, "meta": meta.model_dump(mode="json")})
        finally:
            self.deps.rate_limiter.release_download(principal.operator_id)

    def _handle_get_blob(
        self, principal: BlobCallerPrincipal, header: dict[str, object]
    ) -> StreamResponse:
        sha256_hex = validate_sha256_digest(header.get("content_sha256"))
        full_key = evidence_object_key(principal.deployment_id, principal.operator_id, sha256_hex)
        byte_range = _parse_optional_range(header)
        self.deps.rate_limiter.acquire_download(principal.operator_id)
        try:
            creds = self.deps.cred_issuer.get_proxy_read_credentials(principal.operator_id)
            meta, body_len, raw_chunks = self.deps.read_transport.get_object_stream(
                full_key=full_key, creds=creds, byte_range=byte_range
            )
        except Exception:
            self.deps.rate_limiter.release_download(principal.operator_id)
            raise

        read_bytes = 0
        released = False

        def _release_once() -> None:
            nonlocal released
            if released:
                return
            released = True
            self.deps.rate_limiter.release_download(principal.operator_id)
            if read_bytes > 0:
                try:
                    self.deps.metrics.record_transfer(
                        operator_id=principal.operator_id,
                        transfer_leg="r2_inbound_read_bytes",
                        byte_count=read_bytes,
                    )
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "blob_proxy download metrics failed: error=%s", type(exc).__name__
                    )

        def _metered_chunks() -> Iterator[bytes]:
            nonlocal read_bytes
            try:
                for chunk in raw_chunks:
                    read_bytes += len(chunk)
                    yield chunk
            finally:
                _release_once()

        return StreamResponse(
            header={"ok": True, "meta": meta.model_dump(mode="json"), "body_len": body_len},
            body_len=body_len,
            chunks=_metered_chunks(),
            on_close=_release_once,
        )

    def _handle_lease_op(
        self, principal: BlobCallerPrincipal, op: str, header: dict[str, object]
    ) -> StreamResponse:
        if op == "acquire_lease":
            sha256_hex = validate_sha256_digest(header.get("content_sha256"))
            owner = header.get("owner_container_instance_id")
            if not isinstance(owner, str) or not owner:
                raise BlobProxyDenied("owner_container_instance_id must be a non-empty string.")
            ttl = header.get("ttl_seconds", DEFAULT_LEASE_TTL_SECONDS)
            ttl_int = _require_non_neg_int(ttl, label="ttl_seconds")
            record = self.deps.reservations.acquire_lease(
                LeaseTarget(principal.deployment_id, principal.operator_id, sha256_hex),
                owner_container_instance_id=owner,
                ttl_seconds=max(1, ttl_int),
            )
            return StreamResponse(header={"ok": True, "lease": _lease_to_dict(record)})
        if op == "confirm_lease_for_commit":
            sha256_hex = validate_sha256_digest(header.get("content_sha256"))
            lease_id = validate_canonical_uuid(header.get("lease_id"), label="lease_id")
            record = self.deps.reservations.confirm_lease_for_commit(
                lease_id,
                LeaseTarget(principal.deployment_id, principal.operator_id, sha256_hex),
            )
            return StreamResponse(header={"ok": True, "lease": _lease_to_dict(record)})
        lease_id = validate_canonical_uuid(header.get("lease_id"), label="lease_id")
        released = self.deps.reservations.release_lease(
            lease_id, deployment_id=principal.deployment_id, operator_id=principal.operator_id
        )
        return StreamResponse(header={"ok": True, "released": released})

    def _handle_kms_op(
        self,
        principal: BlobCallerPrincipal,
        op: str,
        header: dict[str, object],
        body_chunks: Iterator[bytes],
    ) -> StreamResponse:
        body_len = _require_non_neg_int(header.get("body_len"), label="body_len")
        if body_len > MAX_KMS_PAYLOAD_BYTES:
            raise BlobProxyDenied("KMS payload exceeds maximum allowed size.")
        key_ref = _require_allowed_key_ref(principal, header.get("key_ref"))
        raw_aad = header.get("aad_b64")
        if not isinstance(raw_aad, str):
            raise BlobProxyDenied("aad_b64 must be a base64 string.")
        try:
            caller_aad = base64.b64decode(raw_aad.encode("ascii"), validate=True)
        except ValueError as error:
            raise BlobProxyDenied("Invalid aad_b64 encoding.") from error
        payload = b"".join(body_chunks)
        scoped_aad = _blob_kms_aad(principal, caller_aad)
        try:
            result = (
                self.deps.kms.wrap_dek(key_ref, payload, aad=scoped_aad)
                if op == "kms_wrap"
                else self.deps.kms.unwrap_dek(key_ref, payload, aad=scoped_aad)
            )
        except RecoveryCryptoError as error:
            raise BlobProxyDenied("KMS key operation failed.") from error
        except Exception as error:
            raise BlobProxyUnavailable("KMS provider unavailable.") from error
        return StreamResponse(
            header={"ok": True, "body_len": len(result)},
            body_len=len(result),
            chunks=iter((result,)),
        )


class _CountingChunkIter:
    def __init__(self, inner: Iterator[bytes]):
        self._inner = inner
        self.total_bytes = 0

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._inner:
            self.total_bytes += len(chunk)
            yield chunk


def _require_non_neg_int(value: object, *, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BlobProxyDenied(f"{label} must be a non-negative integer.")
    return value


def _parse_optional_range(header: dict[str, object]) -> ByteRange | None:
    start = header.get("range_start")
    end = header.get("range_end")
    if start is None and end is None:
        return None
    start_int = _require_non_neg_int(start, label="range_start")
    end_int = _require_non_neg_int(end, label="range_end")
    if end_int < start_int:
        raise BlobProxyDenied("range_end must be >= range_start.")
    return ByteRange(start=start_int, end=end_int)


def _require_allowed_key_ref(principal: BlobCallerPrincipal, key_ref: object) -> str:
    if not isinstance(key_ref, str):
        raise BlobProxyDenied("KMS key_ref must be a string.")
    try:
        validated = validate_kms_key_ref(key_ref)
    except ValueError as error:
        raise BlobProxyDenied("Invalid KMS key_ref.") from error
    if validated not in principal.allowed_key_refs:
        raise BlobProxyDenied("KMS key_ref is not authorized for operator scope.")
    return validated


def _lease_to_dict(record: LeaseRecord) -> dict[str, object]:
    return {
        "lease_id": record.lease_id,
        "deployment_id": record.deployment_id,
        "operator_id": record.operator_id,
        "content_sha256": record.content_sha256,
        "state": record.state,
        "owner_container_instance_id": record.owner_container_instance_id,
        "expires_at_ms": record.expires_at_ms,
    }


def _error_response_header(error: Exception) -> dict[str, object]:
    if isinstance(error, BlobRateLimited):
        return {
            "ok": False,
            "error": {"code": error.code, "retry_after": error.retry_after_seconds},
        }
    if isinstance(error, BlobProxyError):
        return {"ok": False, "error": {"code": error.code}}
    return {"ok": False, "error": {"code": BlobProxyUnavailable.code}}


def handle_blob_proxy_connection(
    conn: socket.socket, handler: BlobProxyHandler, *, timeout_seconds: float = 120.0
) -> None:
    """Serve one streaming blob-proxy request over AF_UNIX after SO_PEERCRED check."""
    deadline = time.monotonic() + timeout_seconds
    conn.settimeout(timeout_seconds)
    response: StreamResponse
    try:
        caller_uid = peer_uid(conn)
        header = _recv_stream_header(conn, deadline=deadline)
        body_len = _require_non_neg_int(header.get("body_len", 0), label="body_len")
        if body_len > MAX_ENCRYPTED_BLOB_BYTES:
            raise BlobProxyDenied("Request body exceeds maximum blob proxy ceiling.")
        chunks = _socket_chunk_reader(conn, body_len, deadline=deadline)
        on_admit = (
            (lambda: _send_stream_header(conn, {"ok": True, "continue": True}))
            if header.get("expect_continue") is True
            else None
        )
        response = handler.dispatch(caller_uid, header, chunks, on_admit=on_admit)
    except Exception as error:
        response = StreamResponse(header=_error_response_header(error))
    try:
        _send_stream_header(conn, response.header)
        if response.chunks is not None:
            for chunk in response.chunks:
                if chunk:
                    conn.sendall(chunk)
    except OSError:
        pass
    finally:
        if response.on_close is not None:
            response.on_close()


class BlobProxyServer:
    """Threaded AF_UNIX server for epm-blob-proxy.service."""

    def __init__(
        self,
        listener: socket.socket,
        handler: BlobProxyHandler,
        *,
        max_workers: int = 16,
        max_queued: int = 64,
    ):
        self._listener = listener
        self._handler = handler
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="blob-proxy")
        self._queue_slots = threading.BoundedSemaphore(max_queued)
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
            if not self._queue_slots.acquire(blocking=False):
                try:
                    _send_stream_header(
                        conn, {"ok": False, "error": {"code": BlobProxyUnavailable.code}}
                    )
                except OSError:
                    pass
                finally:
                    conn.close()
                continue
            self._pool.submit(self._handle_and_close, conn)

    def _handle_and_close(self, conn: socket.socket) -> None:
        try:
            handle_blob_proxy_connection(conn, self._handler)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "blob_proxy connection failed: error=%s", type(exc).__name__
            )
        finally:
            self._queue_slots.release()
            conn.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._pool.shutdown(wait=True)


class UnixBlobProxyClient:
    """Container-side streaming AF_UNIX client talking to epm-blob-proxy.service."""

    def __init__(
        self,
        socket_path: Path,
        *,
        expected_proxy_uid: int,
        timeout_seconds: float = 120.0,
    ):
        if not socket_path.is_absolute() or socket_path.parent.resolve() != socket_path.parent:
            raise BlobProxyDenied("Blob proxy socket path must be canonical and absolute.")
        self.socket_path = socket_path
        self.expected_proxy_uid = expected_proxy_uid
        self.timeout_seconds = timeout_seconds

    def _open_authenticated_socket(self) -> socket.socket:
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.settimeout(self.timeout_seconds)
            conn.connect(str(self.socket_path))
            if peer_uid(conn) != self.expected_proxy_uid:
                raise BlobProxyDenied("Blob proxy peer UID does not match expected host UID.")
            return conn
        except BlobProxyError:
            conn.close()
            raise
        except OSError as error:
            conn.close()
            raise BlobProxyUnavailable("Blob proxy socket is unreachable.") from error

    def _rpc(
        self,
        header: dict[str, object],
        *,
        body_len: int = 0,
        chunks: Iterable[bytes] = (),
        expect_continue: bool = False,
    ) -> tuple[dict[str, object], bytes]:
        deadline = time.monotonic() + self.timeout_seconds
        wire_header: dict[str, object] = {
            "version": BLOB_PROXY_PROTOCOL_VERSION,
            "body_len": body_len,
            **header,
        }
        if expect_continue:
            wire_header["expect_continue"] = True
        try:
            with self._open_authenticated_socket() as conn:
                _send_stream_header(conn, wire_header)
                if expect_continue:
                    admit_header = _recv_stream_header(conn, deadline=deadline)
                    _raise_if_error(admit_header)
                    if admit_header.get("continue") is not True:
                        raise BlobProxyUnavailable("Blob proxy did not admit upload body.")
                for chunk in chunks:
                    if chunk:
                        conn.sendall(chunk)
                resp_header = _recv_stream_header(conn, deadline=deadline)
                resp_len = int(resp_header.get("body_len", 0))
                try:
                    resp_body = _recv_exact(conn, resp_len, deadline=deadline) if resp_len else b""
                except (BackupProxyUnavailable, OSError) as error:
                    raise BlobProxyUnavailable("Blob proxy response body interrupted.") from error
        except BlobProxyError:
            raise
        except (BackupProxyUnavailable, OSError) as error:
            raise BlobProxyUnavailable("Blob proxy socket communication failed.") from error
        _raise_if_error(resp_header)
        return resp_header, resp_body

    def put_blob(
        self, content_sha256: str, *, content_length: int, chunks: Iterable[bytes]
    ) -> BlobObjectMetadata:
        digest = validate_sha256_digest(content_sha256)
        resp, _ = self._rpc(
            {"op": "put_blob", "content_sha256": digest},
            body_len=content_length,
            chunks=chunks,
            expect_continue=True,
        )
        return BlobObjectMetadata.model_validate(resp["meta"])

    def head_blob(self, content_sha256: str) -> BlobObjectMetadata:
        digest = validate_sha256_digest(content_sha256)
        resp, _ = self._rpc({"op": "head_blob", "content_sha256": digest})
        return BlobObjectMetadata.model_validate(resp["meta"])

    def get_blob_stream(
        self, content_sha256: str, *, byte_range: ByteRange | None = None
    ) -> tuple[BlobObjectMetadata, Iterator[bytes]]:
        """Stream decrypted-ready ciphertext chunks from epm-blob-proxy without buffering."""
        digest = validate_sha256_digest(content_sha256)
        deadline = time.monotonic() + self.timeout_seconds
        header: dict[str, object] = {
            "version": BLOB_PROXY_PROTOCOL_VERSION,
            "op": "get_blob",
            "content_sha256": digest,
            "body_len": 0,
        }
        if byte_range is not None:
            header["range_start"] = byte_range.start
            header["range_end"] = byte_range.end
        conn = self._open_authenticated_socket()
        try:
            _send_stream_header(conn, header)
            resp_header = _recv_stream_header(conn, deadline=deadline)
            _raise_if_error(resp_header)
            meta = BlobObjectMetadata.model_validate(resp_header["meta"])
            body_len = int(resp_header.get("body_len", 0))
        except BlobProxyError:
            conn.close()
            raise
        except (BackupProxyUnavailable, OSError) as error:
            conn.close()
            raise BlobProxyUnavailable("Blob proxy download handshake failed.") from error
        except Exception:
            conn.close()
            raise

        def _stream() -> Iterator[bytes]:
            try:
                yield from _socket_chunk_reader(conn, body_len, deadline=deadline)
            finally:
                conn.close()

        return meta, _stream()

    def acquire_lease(
        self,
        content_sha256: str,
        *,
        owner_container_instance_id: str,
        ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS,
    ) -> LeaseRecord:
        digest = validate_sha256_digest(content_sha256)
        resp, _ = self._rpc(
            {
                "op": "acquire_lease",
                "content_sha256": digest,
                "owner_container_instance_id": owner_container_instance_id,
                "ttl_seconds": ttl_seconds,
            }
        )
        return _dict_to_lease(resp["lease"])

    def confirm_lease_for_commit(self, lease_id: str, content_sha256: str) -> LeaseRecord:
        valid_id = validate_canonical_uuid(lease_id, label="lease_id")
        digest = validate_sha256_digest(content_sha256)
        resp, _ = self._rpc(
            {
                "op": "confirm_lease_for_commit",
                "lease_id": valid_id,
                "content_sha256": digest,
            }
        )
        return _dict_to_lease(resp["lease"])

    def release_lease(self, lease_id: str) -> bool:
        valid_id = validate_canonical_uuid(lease_id, label="lease_id")
        resp, _ = self._rpc({"op": "release_lease", "lease_id": valid_id})
        return bool(resp.get("released", False))

    def kms_wrap(self, key_ref: str, plaintext_kek: bytes, *, aad: bytes) -> bytes:
        validated = validate_kms_key_ref(key_ref)
        _, body = self._rpc(
            {
                "op": "kms_wrap",
                "key_ref": validated,
                "aad_b64": base64.b64encode(aad).decode("ascii"),
            },
            body_len=len(plaintext_kek),
            chunks=(plaintext_kek,),
        )
        return body

    def kms_unwrap(self, key_ref: str, wrapped_kek: bytes, *, aad: bytes) -> bytes:
        validated = validate_kms_key_ref(key_ref)
        _, body = self._rpc(
            {
                "op": "kms_unwrap",
                "key_ref": validated,
                "aad_b64": base64.b64encode(aad).decode("ascii"),
            },
            body_len=len(wrapped_kek),
            chunks=(wrapped_kek,),
        )
        return body


def _dict_to_lease(raw: object) -> LeaseRecord:
    if not isinstance(raw, dict):
        raise BlobProxyUnavailable("Blob proxy returned malformed lease record.")
    return LeaseRecord(
        lease_id=str(raw["lease_id"]),
        deployment_id=str(raw["deployment_id"]),
        operator_id=str(raw["operator_id"]),
        content_sha256=str(raw["content_sha256"]),
        state=raw["state"],
        owner_container_instance_id=str(raw["owner_container_instance_id"]),
        expires_at_ms=int(raw["expires_at_ms"]),
    )


def _raise_if_error(resp_header: dict[str, object]) -> None:
    if resp_header.get("ok") is True:
        return
    err = resp_header.get("error")
    code = err.get("code") if isinstance(err, dict) else None
    if code == BlobAlreadyExists.code:
        raise BlobAlreadyExists("Evidence blob already exists.")
    if code == BlobNotFound.code:
        raise BlobNotFound("Requested evidence blob was not found.")
    if code == BlobLeaseExpired.code:
        raise BlobLeaseExpired("Reservation lease expired or was fenced.")
    if code == BlobRateLimited.code:
        retry_after = int(err.get("retry_after", 60)) if isinstance(err, dict) else 60
        raise BlobRateLimited("Rate limit exceeded.", retry_after_seconds=retry_after)
    if code == BlobProxyDenied.code:
        raise BlobProxyDenied("Blob proxy denied request.")
    raise BlobProxyUnavailable("Blob proxy reported unavailability.")


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Host-side epm-blob-proxy (SO_PEERCRED -> Worker + R2 RO + KMS)."
    )
    parser.add_argument("--config", type=Path, help="Protected JSON configuration file.")
    parser.add_argument("--socket", type=Path, default=Path("/run/epm-blob-proxy/blob-proxy.sock"))
    parser.add_argument("--inventory", type=Path)
    parser.add_argument("--deployment-id")
    parser.add_argument("--operator-key-ref", action="append", default=[])
    parser.add_argument("--worker-url")
    parser.add_argument("--cred-issuer-socket", type=Path)
    parser.add_argument("--cred-issuer-uid", type=int)
    parser.add_argument("--reservations-db", type=Path)
    parser.add_argument("--metrics-db", type=Path)
    parser.add_argument("--policy-file", type=Path)
    parser.add_argument("--client-gid", type=int)
    parser.add_argument("--application-directory", type=Path)
    return parser


def _read_proxy_config(args: argparse.Namespace) -> dict[str, object]:
    config_path = args.config
    if config_path is None:
        cred_dir = os.environ.get("CREDENTIALS_DIRECTORY")
        if cred_dir:
            candidate = Path(cred_dir) / "blob-proxy.json"
            if candidate.is_file():
                config_path = candidate
    if config_path is None:
        return {}
    raw = config_path.read_bytes()
    if len(raw) > MAX_HEADER_BYTES:
        raise BlobProxyDenied("blob-proxy config file is too large.")
    loaded = json.loads(raw.decode("utf-8"))
    if not isinstance(loaded, dict):
        raise BlobProxyDenied("blob-proxy config must be a JSON object.")
    return loaded


def _require_pos_int(value: object, *, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise BlobProxyDenied(f"{label} must be a positive integer.")
    return value


def resolve_cli_settings(args: argparse.Namespace) -> dict[str, object]:
    """Merge CLI flags with protected JSON config and validate required fields."""
    cfg = _read_proxy_config(args)
    inventory_raw = args.inventory or cfg.get("inventory")
    deployment_id = args.deployment_id or cfg.get("deployment_id")
    operator_keys = list(args.operator_key_ref or cfg.get("operator_key_refs") or [])
    worker_url = args.worker_url or cfg.get("worker_url")
    issuer_sock = args.cred_issuer_socket or cfg.get("cred_issuer_socket")
    issuer_uid = (
        args.cred_issuer_uid if args.cred_issuer_uid is not None else cfg.get("cred_issuer_uid")
    )
    reservations_db = args.reservations_db or cfg.get("reservations_db")
    metrics_db = args.metrics_db or cfg.get("metrics_db")
    policy_file = args.policy_file or cfg.get("policy_file")
    client_gid = args.client_gid if args.client_gid is not None else cfg.get("client_gid")
    app_dir_raw = args.application_directory or cfg.get("application_directory")
    if (
        inventory_raw is None
        or not isinstance(deployment_id, str)
        or not operator_keys
        or not isinstance(worker_url, str)
        or not worker_url
        or issuer_sock is None
        or reservations_db is None
        or metrics_db is None
    ):
        raise BlobProxyDenied("Missing or invalid epm-blob-proxy configuration fields.")
    return {
        "socket": Path(str(cfg.get("socket", args.socket))),
        "inventory": Path(str(inventory_raw)),
        "deployment_id": validate_canonical_uuid(deployment_id, label="deployment_id"),
        "operator_key_refs": frozenset(str(k) for k in operator_keys),
        "worker_url": worker_url,
        "cred_issuer_socket": Path(str(issuer_sock)),
        "cred_issuer_uid": _require_pos_int(issuer_uid, label="cred_issuer_uid"),
        "reservations_db": Path(str(reservations_db)),
        "metrics_db": Path(str(metrics_db)),
        "policy_file": Path(str(policy_file)) if policy_file is not None else None,
        "client_gid": (
            _require_pos_int(client_gid, label="client_gid") if client_gid is not None else None
        ),
        "application_directory": Path(str(app_dir_raw)) if app_dir_raw is not None else None,
    }


def main(argv: list[str] | None = None) -> int:
    """Run host-side epm-blob-proxy.service until SIGTERM/SIGINT."""
    from app.modules.hosted_recovery.infrastructure.kms_provider import CloudKmsEnvelopeProvider
    from app.platform.config import application_root

    args = build_cli_parser().parse_args(argv)
    settings = resolve_cli_settings(args)
    app_dir = (settings["application_directory"] or application_root()).resolve()  # type: ignore[union-attr]
    resolver = BlobPeerResolver(
        settings["inventory"].resolve(),  # type: ignore[union-attr]
        expected_deployment_id=str(settings["deployment_id"]),
        application_directory=app_dir,
        operator_key_refs=settings["operator_key_refs"],  # type: ignore[arg-type]
    )
    policy_loader = ReloadablePolicyLoader(settings["policy_file"])  # type: ignore[arg-type]
    handler = BlobProxyHandler(
        BlobProxyDependencies(
            peer_resolver=resolver.resolve,
            cred_issuer=UnixR2CredIssuerClient(
                settings["cred_issuer_socket"].resolve(),  # type: ignore[union-attr]
                expected_issuer_uid=int(settings["cred_issuer_uid"]),  # type: ignore[arg-type]
            ),
            write_transport=CreateOnlyWorkerClient(str(settings["worker_url"])),
            read_transport=R2ReadOnlyClient(),
            kms=CloudKmsEnvelopeProvider(),
            reservations=BlobReservationStore(settings["reservations_db"].resolve()),  # type: ignore[union-attr]
            metrics=TransferMetricsStore(settings["metrics_db"].resolve()),  # type: ignore[union-attr]
            rate_limiter=BlobRateLimiter(policy_loader),
        )
    )
    stop_event = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())
    with backup_proxy_listener(
        settings["socket"].resolve(),  # type: ignore[union-attr]
        client_gid=settings["client_gid"],  # type: ignore[arg-type]
    ) as listener:
        server = BlobProxyServer(listener, handler)
        server.start()
        try:
            while not stop_event.wait(0.5):
                pass
        finally:
            server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
