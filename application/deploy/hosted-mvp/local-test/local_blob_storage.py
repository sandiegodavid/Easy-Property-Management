"""Local-test harness for STORAGE-001.1 (Cred Issuer + Local Create-Only Worker + Blob Proxy).

Wires a local HTTP Create-Only Evidence Worker (enforcing Ed25519 bearer tokens,
canonical key validation, operator prefix match, and `onlyIf` create-only -> 201 / 412),
`epm-r2-cred-issuer` over AF_UNIX, and `epm-blob-proxy` over AF_UNIX against a local
directory store and fake KMS — zero cloud credentials required.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.modules.host_agent.infrastructure.backup_proxy import backup_proxy_listener
from app.modules.host_agent.infrastructure.blob_contracts import (
    MAX_ENCRYPTED_BLOB_BYTES,
    BlobAlreadyExists,
    BlobProxyDenied,
    BlobProxyPolicy,
    generate_worker_signing_keypair,
    parse_evidence_object_key,
    verify_worker_write_token,
)
from app.modules.host_agent.infrastructure.blob_metrics import (
    BlobRateLimiter,
    ReloadablePolicyLoader,
    TransferMetricsStore,
)
from app.modules.host_agent.infrastructure.blob_proxy import (
    BlobCallerPrincipal,
    BlobProxyDependencies,
    BlobProxyHandler,
    BlobProxyServer,
    UnixBlobProxyClient,
)
from app.modules.host_agent.infrastructure.blob_reservations import BlobReservationStore
from app.modules.host_agent.infrastructure.blob_transport import (
    CreateOnlyWorkerClient,
    LocalFilesystemReadTransport,
)
from app.modules.host_agent.infrastructure.r2_cred_issuer import (
    IssuerDependencies,
    IssuerUidAllowlist,
    LocalR2TempCredentialProvider,
    R2CredIssuerHandler,
    R2CredIssuerServer,
    UnixR2CredIssuerClient,
)
from app.modules.hosted_recovery.domain.models import RecoveryCryptoError


class InMemoryKms:
    """Simple XOR/tag-verified KmsPort stub for local-test harness & unit tests."""

    def wrap_dek(self, key_ref: str, plaintext_dek: bytes, *, aad: bytes) -> bytes:
        tag = f"{key_ref}|".encode("utf-8") + base64.b64encode(aad) + b"|"
        return tag + plaintext_dek

    def unwrap_dek(self, key_ref: str, wrapped_dek: bytes, *, aad: bytes) -> bytes:
        prefix = f"{key_ref}|".encode("utf-8") + base64.b64encode(aad) + b"|"
        if not wrapped_dek.startswith(prefix):
            raise RecoveryCryptoError("KMS AAD or key_ref mismatch.")
        return wrapped_dek[len(prefix) :]


class LocalCreateOnlyWorkerServer:
    """Local HTTP emulation of the Cloudflare Create-Only Evidence Worker."""

    def __init__(
        self,
        *,
        public_key_b64: str,
        store: LocalFilesystemReadTransport,
        evidence_bucket: str = "epm-evidence",
        clock: Callable[[], float] = time.time,
    ):
        self.public_key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        self.store = store
        self.evidence_bucket = evidence_bucket
        self.clock = clock
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def start(self) -> None:
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5.0)

    def handle_put_request(
        self, auth_header: str, path: str, raw_content_length: str | None, rfile
    ) -> tuple[int, dict[str, object]]:
        if not auth_header.startswith("Bearer "):
            return 401, {"code": "missing_bearer_token"}
        try:
            claims = verify_worker_write_token(
                self.public_key, auth_header[len("Bearer ") :].strip(), now=self.clock()
            )
        except BlobProxyDenied:
            return 401, {"code": "invalid_token"}
        key = path.lstrip("/")
        try:
            dep, op, _ = parse_evidence_object_key(key)
        except BlobProxyDenied:
            return 400, {"code": "invalid_evidence_key"}
        if dep != claims["deployment_id"] or op != claims["operator_id"]:
            return 403, {"code": "operator_prefix_mismatch"}
        return self._write_validated_body(key, raw_content_length, rfile)

    def _write_validated_body(
        self, key: str, raw_content_length: str | None, rfile
    ) -> tuple[int, dict[str, object]]:
        if raw_content_length is None or not raw_content_length.isdigit():
            return 411, {"code": "content_length_required"}
        content_len = int(raw_content_length)
        if content_len > MAX_ENCRYPTED_BLOB_BYTES:
            return 413, {"code": "payload_too_large"}
        data = rfile.read(content_len)
        try:
            meta = self.store.write_create_only_direct(self.evidence_bucket, key, data)
        except BlobAlreadyExists:
            return 412, {"code": "blob_already_exists"}
        return 201, {"ok": True, "key": key, "etag": meta.etag, "size": meta.size}

    def _make_handler(self):
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def _send_json(self, status: int, body: dict[str, object]) -> None:
                encoded = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def do_GET(self) -> None:
                self._send_json(405, {"code": "method_not_allowed"})

            def do_DELETE(self) -> None:
                self._send_json(405, {"code": "method_not_allowed"})

            def do_PUT(self) -> None:
                status, body = parent.handle_put_request(
                    self.headers.get("Authorization", ""),
                    self.path,
                    self.headers.get("Content-Length"),
                    self.rfile,
                )
                self._send_json(status, body)

        return Handler


@dataclass
class LocalBlobStorageHarness:
    """End-to-end local harness for STORAGE-001.1 components."""

    root: Path
    deployment_id: str
    worker: LocalCreateOnlyWorkerServer
    issuer_server: R2CredIssuerServer
    issuer_client: UnixR2CredIssuerClient
    proxy_server: BlobProxyServer
    proxy_client: UnixBlobProxyClient
    cred_provider: LocalR2TempCredentialProvider
    read_store: LocalFilesystemReadTransport
    reservations: BlobReservationStore
    metrics: TransferMetricsStore
    _stack: ExitStack

    def close(self) -> None:
        self.proxy_server.stop()
        self.issuer_server.stop()
        self.worker.stop()
        self._stack.close()


@dataclass(frozen=True)
class HarnessConfig:
    """Configuration options for start_local_blob_storage_harness."""

    deployment_id: str
    principals: dict[int, BlobCallerPrincipal]
    assigned_operators: set[str]
    policy: BlobProxyPolicy | None = None
    ttl_seconds: int = 900
    clock: Callable[[], float] = time.time


def start_local_blob_storage_harness(root: Path, config: HarnessConfig) -> LocalBlobStorageHarness:
    """Start local Worker + Cred Issuer + Blob Proxy over AF_UNIX for tests & dev."""
    base = root.resolve()
    base.mkdir(parents=True, exist_ok=True)
    os.chmod(base, 0o700)

    priv_key, pub_b64 = generate_worker_signing_keypair()
    cred_provider = LocalR2TempCredentialProvider(clock=config.clock)
    read_store = LocalFilesystemReadTransport(base / "r2", cred_provider=cred_provider)
    worker = LocalCreateOnlyWorkerServer(
        public_key_b64=pub_b64, store=read_store, clock=config.clock
    )
    worker.start()

    uid = os.getuid()
    stack = ExitStack()
    issuer_sock = base / "r2-cred-issuer.sock"
    proxy_sock = base / "blob-proxy.sock"

    def _verify_op(operator_id: str, *, allow_retired: bool = False) -> None:
        del allow_retired
        if operator_id not in config.assigned_operators:
            raise BlobProxyDenied("Operator is not assigned to this host.")

    issuer_handler = R2CredIssuerHandler(
        IssuerDependencies(
            deployment_id=config.deployment_id,
            evidence_bucket="epm-evidence",
            backup_bucket="epm-backups",
            allowlist=IssuerUidAllowlist(blob_proxy_uid=uid),
            inventory_verifier=_verify_op,
            r2_provider=cred_provider,
            worker_signing_key=priv_key,
            ttl_seconds=config.ttl_seconds,
            clock=config.clock,
        )
    )
    issuer_listener = stack.enter_context(backup_proxy_listener(issuer_sock))
    issuer_server = R2CredIssuerServer(issuer_listener, issuer_handler)
    issuer_server.start()
    issuer_client = UnixR2CredIssuerClient(issuer_sock, expected_issuer_uid=uid, clock=config.clock)

    reservations = BlobReservationStore(base / "blob-reservations.sqlite")
    metrics = TransferMetricsStore(base / "transfer-metrics.sqlite")
    policy_loader = ReloadablePolicyLoader(default_policy=config.policy or BlobProxyPolicy())
    rate_limiter = BlobRateLimiter(policy_loader)

    def _resolve_peer(caller_uid: int) -> BlobCallerPrincipal:
        principal = config.principals.get(caller_uid)
        if principal is None:
            raise BlobProxyDenied("Caller UID is not an active operator principal.")
        return principal

    proxy_handler = BlobProxyHandler(
        BlobProxyDependencies(
            peer_resolver=_resolve_peer,
            cred_issuer=issuer_client,
            write_transport=CreateOnlyWorkerClient(worker.url),
            read_transport=read_store,
            kms=InMemoryKms(),
            reservations=reservations,
            metrics=metrics,
            rate_limiter=rate_limiter,
        )
    )
    proxy_listener = stack.enter_context(backup_proxy_listener(proxy_sock))
    proxy_server = BlobProxyServer(proxy_listener, proxy_handler)
    proxy_server.start()
    proxy_client = UnixBlobProxyClient(proxy_sock, expected_proxy_uid=uid)

    return LocalBlobStorageHarness(
        root=base,
        deployment_id=config.deployment_id,
        worker=worker,
        issuer_server=issuer_server,
        issuer_client=issuer_client,
        proxy_server=proxy_server,
        proxy_client=proxy_client,
        cred_provider=cred_provider,
        read_store=read_store,
        reservations=reservations,
        metrics=metrics,
        _stack=stack,
    )
