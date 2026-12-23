"""Narrowly scoped host-side read-only inventory reader for epm-evidence-gc.

Runs under CAP_DAC_READ_SEARCH with PrivateNetwork=yes and AF_UNIX only so
epm-evidence-gc can keep an empty capability set and zero filesystem access to
mode-0700 operator workspace/control directories, while private directory
permissions remain strictly 0700.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import socket
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Protocol

from app.modules.host_agent.infrastructure.backup_proxy import peer_uid
from app.modules.host_agent.infrastructure.blob_contracts import (
    BlobProxyDenied,
    BlobProxyError,
    BlobProxyUnavailable,
    validate_canonical_uuid,
    validate_sha256_digest,
)
from app.modules.host_agent.infrastructure.blob_proxy import (
    _recv_stream_header,
    _send_stream_header,
)
from app.modules.host_agent.infrastructure.evidence_gc import (
    OperatorGcTarget,
    _collect_live_and_prior_digests,
    _load_ed25519_public_key,
    _validate_authoritative_inventory,
    discover_gc_targets_from_inventory,
)
from app.modules.workspace.infrastructure.r2_recovery import (
    EvidenceRefsVerificationError,
)

GC_READER_PROTOCOL_VERSION = 1
DEFAULT_GC_UID = 943
DEFAULT_GC_READER_UID = 944


class GcInventoryReaderPort(Protocol):
    """Port used by EvidenceGcRunner under each exclusive deletion fence."""

    def read_fenced_inventory(
        self,
        target: OperatorGcTarget,
        *,
        now_ms: int,
        max_inventory_age_seconds: int,
    ) -> set[str]: ...


class DirectGcInventoryReader:
    """Direct filesystem reader used in unit tests and single-UID local harnesses."""

    def read_fenced_inventory(
        self,
        target: OperatorGcTarget,
        *,
        now_ms: int,
        max_inventory_age_seconds: int,
    ) -> set[str]:
        inv_digests, active_ref = _validate_authoritative_inventory(
            target,
            now_ms=now_ms,
            max_inventory_age_seconds=max_inventory_age_seconds,
        )
        disk_digests = _collect_live_and_prior_digests(target.workspace_dir, active_ref)
        return inv_digests | disk_digests


class GcInventoryReaderHandler:
    """SO_PEERCRED-authenticated reader returning only verified SHA-256 digest sets."""

    def __init__(
        self,
        *,
        inventory_db: Path,
        data_root: Path,
        recovery_public_key: Path,
        allowed_caller_uid: int = DEFAULT_GC_UID,
    ):
        if allowed_caller_uid <= 0:
            raise BlobProxyDenied("allowed_caller_uid must be a non-root UID.")
        self.inventory_db = inventory_db
        self.data_root = data_root
        self.recovery_public_key = recovery_public_key
        self.allowed_caller_uid = allowed_caller_uid

    def dispatch(self, caller_uid: int, header: dict[str, object]) -> dict[str, object]:
        if caller_uid != self.allowed_caller_uid:
            raise BlobProxyDenied("Caller UID is not authorized for GC inventory reads.")
        if header.get("version") != GC_READER_PROTOCOL_VERSION:
            raise BlobProxyDenied("Unsupported GC inventory reader protocol version.")
        if header.get("op") != "read_fenced_inventory":
            raise BlobProxyDenied("Unknown GC inventory reader operation.")
        operator_id = validate_canonical_uuid(header.get("operator_id"), label="operator_id")
        now_ms = header.get("now_ms")
        max_age = header.get("max_inventory_age_seconds")
        if type(now_ms) is not int or now_ms <= 0:
            raise BlobProxyDenied("now_ms must be a positive integer.")
        if type(max_age) is not int or max_age <= 0:
            raise BlobProxyDenied("max_inventory_age_seconds must be a positive integer.")

        pub_key = _load_ed25519_public_key(self.recovery_public_key)
        targets = discover_gc_targets_from_inventory(
            self.inventory_db,
            data_root=self.data_root,
            recovery_public_key=pub_key,
        )
        target = next((item for item in targets if item.operator_id == operator_id), None)
        if target is None:
            raise EvidenceRefsVerificationError("Operator is not active in host inventory.")
        inv_digests, active_ref = _validate_authoritative_inventory(
            target, now_ms=now_ms, max_inventory_age_seconds=max_age
        )
        disk_digests = _collect_live_and_prior_digests(target.workspace_dir, active_ref)
        return {"ok": True, "referenced_digests": sorted(inv_digests | disk_digests)}


def handle_gc_reader_connection(
    conn: socket.socket,
    handler: GcInventoryReaderHandler,
    *,
    timeout_seconds: float = 30.0,
) -> None:
    """Serve one SO_PEERCRED-authenticated read-only GC inventory check."""
    deadline = time.monotonic() + timeout_seconds
    conn.settimeout(timeout_seconds)
    try:
        caller_uid = peer_uid(conn)
        header = _recv_stream_header(conn, deadline=deadline)
        response = handler.dispatch(caller_uid, header)
    except BlobProxyError as error:
        response = {"ok": False, "error": {"code": error.code, "message": str(error)}}
    except (EvidenceRefsVerificationError, sqlite3.Error, OSError) as error:
        response = {"ok": False, "error": {"code": "gc_inventory_blocked", "message": str(error)}}
    except Exception:
        response = {
            "ok": False,
            "error": {"code": "gc_inventory_blocked", "message": "Unexpected reader error."},
        }
    try:
        _send_stream_header(conn, response)
    except OSError:
        pass


class GcInventoryReaderServer:
    """Threaded AF_UNIX server for epm-evidence-gc-reader.service."""

    def __init__(
        self,
        listener: socket.socket,
        handler: GcInventoryReaderHandler,
        *,
        max_workers: int = 4,
    ):
        self._listener = listener
        self._handler = handler
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="gc-reader")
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
            handle_gc_reader_connection(conn, self._handler)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "gc_reader connection failed: error=%s", type(exc).__name__
            )
        finally:
            conn.close()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._pool.shutdown(wait=True)


class UnixGcInventoryReaderClient:
    """Client used by epm-evidence-gc to query epm-evidence-gc-reader over AF_UNIX."""

    def __init__(
        self,
        socket_path: Path,
        *,
        expected_reader_uid: int = DEFAULT_GC_READER_UID,
        timeout_seconds: float = 30.0,
    ):
        if expected_reader_uid <= 0:
            raise BlobProxyDenied("expected_reader_uid must be a non-root UID.")
        if not socket_path.is_absolute() or socket_path.parent.resolve() != socket_path.parent:
            raise BlobProxyDenied("GC inventory reader socket path must be canonical and absolute.")
        self.socket_path = socket_path
        self.expected_reader_uid = expected_reader_uid
        self.timeout_seconds = timeout_seconds

    def read_fenced_inventory(
        self,
        target: OperatorGcTarget,
        *,
        now_ms: int,
        max_inventory_age_seconds: int,
    ) -> set[str]:
        deadline = time.monotonic() + self.timeout_seconds
        req: dict[str, object] = {
            "version": GC_READER_PROTOCOL_VERSION,
            "op": "read_fenced_inventory",
            "operator_id": target.operator_id,
            "now_ms": int(now_ms),
            "max_inventory_age_seconds": int(max_inventory_age_seconds),
        }
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            conn.settimeout(self.timeout_seconds)
            conn.connect(str(self.socket_path))
            if peer_uid(conn) != self.expected_reader_uid:
                raise EvidenceRefsVerificationError("GC inventory reader peer UID mismatch.")
            _send_stream_header(conn, req)
            resp = _recv_stream_header(conn, deadline=deadline)
        except (BlobProxyUnavailable, OSError) as error:
            raise EvidenceRefsVerificationError(
                f"GC inventory reader unavailable: {error}"
            ) from error
        finally:
            conn.close()

        if resp.get("ok") is not True:
            err = resp.get("error") if isinstance(resp.get("error"), dict) else {}
            msg = str(err.get("message") or err.get("code") or "GC inventory check failed.")
            raise EvidenceRefsVerificationError(msg)
        raw_digests = resp.get("referenced_digests")
        if not isinstance(raw_digests, list):
            raise EvidenceRefsVerificationError("Malformed referenced_digests response.")
        return {validate_sha256_digest(d) for d in raw_digests}


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Narrowly scoped read-only AF_UNIX inventory reader for epm-evidence-gc."
    )
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=Path("/srv/epm/data"))
    parser.add_argument("--recovery-public-key", type=Path, required=True)
    parser.add_argument("--gc-uid", type=int, default=DEFAULT_GC_UID)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_cli_parser().parse_args(argv)
    handler = GcInventoryReaderHandler(
        inventory_db=args.inventory,
        data_root=args.data_root,
        recovery_public_key=args.recovery_public_key,
        allowed_caller_uid=args.gc_uid,
    )
    socket_path: Path = args.socket
    if socket_path.exists():
        socket_path.unlink()
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(str(socket_path))
        os.chmod(socket_path, 0o660)
        listener.listen(16)
        server = GcInventoryReaderServer(listener, handler)
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_a: stop.set())
        signal.signal(signal.SIGINT, lambda *_a: stop.set())
        server.start()
        try:
            while not stop.is_set():
                stop.wait(0.5)
        finally:
            server.stop()
    finally:
        listener.close()
        socket_path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
