"""Authorized streaming ZIP delivery, revocation override and cleanup retry scheduler."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
import random
import threading
from uuid import uuid4

from app.modules.exports.application.authorization import ExportAuthPrincipal
from app.modules.exports.application.spool_ports import (
    ACTIVE_STREAM_GRACE_MS,
    MAX_CONCURRENT_DOWNLOADS_PER_WORKSPACE,
    DeliveryStorePort,
    EncryptedSpoolPort,
)
from app.modules.exports.application.store_ports import SecurityAuditEventRequest
from app.modules.exports.application.worker_ports import ExportExecutionError, HostCapacityPort
from app.modules.exports.domain.lifecycle import (
    PENDING_JOB_STATES,
    ArtifactState,
    ExportActorKind,
    ExportEventType,
    ExportJobState,
    ExportOperationRecord,
)
from app.modules.exports.domain.package_docs import build_download_filename


class ExportDeliveryError(RuntimeError):
    """Typed non-PII delivery error mapped cleanly to HTTP status codes."""

    def __init__(self, code: str, status_code: int, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.status_code = status_code
        self.message = message


class ExportStreamAbortedError(ExportDeliveryError):
    """Raised mid-stream when revocation, deletion, or grace expiry terminates transfer."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, 410, message)


class ManagedDownloadIterator:
    """Closeable chunk iterator that guarantees download-slot release even if never started."""

    def __init__(
        self,
        inner: Iterator[bytes],
        release_slot: Callable[[], None],
    ) -> None:
        self._inner = inner
        self._release_slot = release_slot
        self._started = False
        self._closed = False

    def __iter__(self) -> ManagedDownloadIterator:
        return self

    def __next__(self) -> bytes:
        if self._closed:
            raise StopIteration
        self._started = True
        try:
            return next(self._inner)
        except StopIteration:
            self.close()
            raise
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._started and hasattr(self._inner, "close"):
                self._inner.close()
        finally:
            self._release_slot()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


@dataclass(frozen=True)
class PreparedDownloadStream:
    """Authorized download metadata, strict response headers and streaming chunk iterator."""

    operation_id: str
    filename: str
    package_bytes: int
    headers: Mapping[str, str]
    chunks: ManagedDownloadIterator


def build_download_headers(filename: str, package_bytes: int) -> dict[str, str]:
    """Strict non-cacheable, no-sniff ZIP attachment headers over TLS."""
    return {
        "Content-Type": "application/zip",
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Content-Length": str(package_bytes),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store, no-cache, must-revalidate, private",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
    }


@dataclass(frozen=True)
class StreamOpenContext:
    """Bound context for opening an authorized ZIP stream."""

    workspace_id: str
    operation: ExportOperationRecord
    principal: ExportAuthPrincipal
    check_still_authorized: Callable[[], None]
    now_ms_fn: Callable[[], int]


@dataclass(frozen=True)
class _ActiveStreamParams:
    artifact_handle: str
    expected_sha256: str
    package_bytes: int
    stream_started_ms: int
    grace_deadline_ms: int
    correlation_id: str


class ExportDeliveryService:
    """Streams published ZIP artifacts with 2-stream cap, 5-min grace & instant revocation."""

    def __init__(
        self,
        store: DeliveryStorePort,
        spool: EncryptedSpoolPort,
        *,
        max_concurrent_downloads: int = MAX_CONCURRENT_DOWNLOADS_PER_WORKSPACE,
        active_stream_grace_ms: int = ACTIVE_STREAM_GRACE_MS,
        mid_stream_poll_interval_ms: int = 250,
    ) -> None:
        self._store = store
        self._spool = spool
        self._max_concurrent = max_concurrent_downloads
        self._grace_ms = active_stream_grace_ms
        self._poll_interval_ms = mid_stream_poll_interval_ms
        self._lock = threading.Lock()
        self._active_by_workspace: dict[str, int] = {}
        self._active_by_operation: dict[str, int] = {}
        self._revoked_operations: set[str] = set()
        self._revoked_sessions: set[str] = set()

    def active_downloads_for_operation(self, operation_id: str) -> int:
        with self._lock:
            return self._active_by_operation.get(operation_id, 0)

    def signal_operation_revoked(self, operation_id: str) -> None:
        """Immediately override grace on any in-flight stream and block new opens."""
        with self._lock:
            self._revoked_operations.add(operation_id)

    def signal_session_revoked(self, session_id: str) -> None:
        """Immediately terminate in-flight streams owned by one signed-out session."""
        with self._lock:
            self._revoked_sessions.add(session_id)

    def _acquire_download_slot(self, workspace_id: str, operation_id: str) -> None:
        with self._lock:
            current = self._active_by_workspace.get(workspace_id, 0)
            if current >= self._max_concurrent:
                raise ExportDeliveryError(
                    "concurrent_downloads_limit",
                    429,
                    "Two export downloads are already active for this workspace.",
                )
            self._active_by_workspace[workspace_id] = current + 1
            self._active_by_operation[operation_id] = (
                self._active_by_operation.get(operation_id, 0) + 1
            )

    def _release_download_slot(self, workspace_id: str, operation_id: str) -> None:
        with self._lock:
            ws_cnt = max(0, self._active_by_workspace.get(workspace_id, 1) - 1)
            if ws_cnt == 0:
                self._active_by_workspace.pop(workspace_id, None)
            else:
                self._active_by_workspace[workspace_id] = ws_cnt
            op_cnt = max(0, self._active_by_operation.get(operation_id, 1) - 1)
            if op_cnt == 0:
                self._active_by_operation.pop(operation_id, None)
            else:
                self._active_by_operation[operation_id] = op_cnt

    def _record_stream_event(
        self,
        ctx: StreamOpenContext,
        *,
        event_type: ExportEventType,
        correlation_id: str,
        bytes_sent: int,
        reason_code: str | None = None,
    ) -> None:
        self._store.record_security_event(
            SecurityAuditEventRequest(
                workspace_id=ctx.workspace_id,
                workspace_generation=ctx.operation.workspace_generation,
                operation_id=ctx.operation.operation_id,
                event_type=event_type,
                actor_kind=ctx.principal.actor_kind,
                actor_id=ctx.principal.member_id,
                session_id=ctx.principal.session_id,
                correlation_id=correlation_id,
                reason_code=reason_code,
                measurements={"bytes_sent": bytes_sent},
            ),
            now_ms=ctx.now_ms_fn(),
        )

    def _check_fast_stream_guards(
        self,
        ctx: StreamOpenContext,
        params: _ActiveStreamParams,
        now_ms: int,
    ) -> None:
        op_id = ctx.operation.operation_id
        session_id = ctx.principal.session_id
        with self._lock:
            if op_id in self._revoked_operations:
                raise ExportStreamAbortedError("stream_revoked", "Export stream was revoked.")
            if session_id is not None and session_id in self._revoked_sessions:
                raise ExportStreamAbortedError(
                    "session_revoked", "Export download session was signed out during transfer."
                )
        try:
            ctx.check_still_authorized()
        except Exception as exc:
            raise ExportStreamAbortedError(
                getattr(exc, "code", "authorization_revoked"),
                "Export download authorization was revoked during transfer.",
            ) from exc
        if (
            ctx.principal.reactivation_deadline_ms is not None
            and now_ms > ctx.principal.reactivation_deadline_ms
        ):
            raise ExportStreamAbortedError(
                "reactivation_deadline_expired",
                "Export-only reactivation window expired during transfer.",
            )
        if now_ms > params.grace_deadline_ms:
            raise ExportStreamAbortedError(
                "stream_grace_expired",
                "Export artifact expiry grace window elapsed during transfer.",
            )

    def _check_mid_stream_guards(
        self,
        ctx: StreamOpenContext,
        params: _ActiveStreamParams,
        last_db_poll_ms: list[int],
    ) -> None:
        now_ms = ctx.now_ms_fn()
        self._check_fast_stream_guards(ctx, params, now_ms)
        if now_ms - last_db_poll_ms[0] < self._poll_interval_ms:
            return
        last_db_poll_ms[0] = now_ms
        latest = self._store.get_operation(
            ctx.workspace_id, ctx.operation.operation_id, now_ms=now_ms
        )
        if latest is None or latest.artifact_state in {
            ArtifactState.DELETED,
            ArtifactState.INVALIDATED,
            ArtifactState.UNAVAILABLE,
        }:
            raise ExportStreamAbortedError(
                "artifact_revoked_or_deleted",
                "Export artifact was deleted or invalidated during transfer.",
            )
        if (
            latest.artifact_state == ArtifactState.EXPIRED
            and now_ms > params.stream_started_ms + self._grace_ms
        ):
            raise ExportStreamAbortedError(
                "stream_grace_expired",
                "Export active stream grace window elapsed.",
            )

    def _validate_artifact_ready(
        self,
        ctx: StreamOpenContext,
        now_ms: int,
    ) -> tuple[str, str, int, str, int]:
        op = ctx.operation
        session_id = ctx.principal.session_id
        with self._lock:
            if op.operation_id in self._revoked_operations:
                raise ExportDeliveryError(
                    "artifact_unavailable", 410, "Export artifact has been revoked."
                )
            if session_id is not None and session_id in self._revoked_sessions:
                raise ExportDeliveryError("session_revoked", 401, "Session has been signed out.")
        if (
            op.artifact_state != ArtifactState.AVAILABLE
            or op.artifact_handle is None
            or op.package_bytes is None
            or op.snapshot_at_utc is None
            or op.expires_at is None
        ):
            raise ExportDeliveryError(
                "artifact_unavailable", 410, "Export artifact is no longer available."
            )
        if now_ms >= op.expires_at:
            self._store.get_operation(ctx.workspace_id, op.operation_id, now_ms=now_ms)
            raise ExportDeliveryError(
                "artifact_expired", 410, "Export artifact has expired and is no longer available."
            )
        transient = self._store.get_transient_result(
            ctx.workspace_id, op.operation_id, now_ms=now_ms
        )
        if transient is None or not self._spool.artifact_exists(op.artifact_handle):
            self._store.mark_artifact_unavailable(
                ctx.workspace_id, op.operation_id, reason_code="artifact_missing", now_ms=now_ms
            )
            raise ExportDeliveryError(
                "artifact_unavailable", 410, "Export artifact file is missing on server."
            )
        try:
            actual_size = self._spool.verify_artifact_readable(op.operation_id, op.artifact_handle)
            if actual_size != op.package_bytes:
                raise ExportExecutionError("artifact_size_mismatch", "Artifact size mismatch.")
        except ExportExecutionError as exc:
            self._store.mark_artifact_unavailable(
                ctx.workspace_id, op.operation_id, reason_code=exc.code, now_ms=now_ms
            )
            raise ExportDeliveryError(
                "artifact_unavailable", 410, "Export artifact failed pre-stream integrity check."
            ) from exc
        return op.artifact_handle, transient[1], op.package_bytes, op.snapshot_at_utc, op.expires_at

    def _finalize_stream_audit(
        self,
        ctx: StreamOpenContext,
        params: _ActiveStreamParams,
        *,
        completed: bool,
        aborted_code: str | None,
        bytes_sent: int,
    ) -> None:
        if completed:
            self._record_stream_event(
                ctx,
                event_type=ExportEventType.STREAM_COMPLETED,
                correlation_id=params.correlation_id,
                bytes_sent=bytes_sent,
            )
        elif aborted_code is not None:
            self._record_stream_event(
                ctx,
                event_type=ExportEventType.STREAM_ABORTED,
                correlation_id=params.correlation_id,
                bytes_sent=bytes_sent,
                reason_code=aborted_code,
            )
        else:
            self._record_stream_event(
                ctx,
                event_type=ExportEventType.STREAM_UNKNOWN_DELIVERY,
                correlation_id=params.correlation_id,
                bytes_sent=bytes_sent,
                reason_code="client_disconnected_mid_stream",
            )

    def _make_chunk_generator(
        self,
        ctx: StreamOpenContext,
        params: _ActiveStreamParams,
    ) -> Iterator[bytes]:
        last_db_poll_ms = [params.stream_started_ms - self._poll_interval_ms]
        bytes_sent = 0
        completed = False
        aborted_code: str | None = None
        try:
            for chunk in self._spool.iter_artifact_chunks(
                ctx.operation.operation_id,
                params.artifact_handle,
                expected_sha256=params.expected_sha256,
            ):
                self._check_mid_stream_guards(ctx, params, last_db_poll_ms)
                bytes_sent += len(chunk)
                yield chunk
            completed = bytes_sent == params.package_bytes
        except ExportStreamAbortedError as exc:
            aborted_code = exc.code
            raise
        except ExportExecutionError as exc:
            aborted_code = exc.code
            raise ExportStreamAbortedError(exc.code, exc.message) from exc
        finally:
            self._finalize_stream_audit(
                ctx,
                params,
                completed=completed,
                aborted_code=aborted_code,
                bytes_sent=bytes_sent,
            )

    def open_download_stream(self, ctx: StreamOpenContext) -> PreparedDownloadStream:
        """Validate availability & open a bounded streaming ZIP download with audit reconciliation."""
        now_ms = ctx.now_ms_fn()
        handle, expected_sha256, pkg_bytes, snap_utc, expires_at = self._validate_artifact_ready(
            ctx, now_ms
        )
        filename = build_download_filename(
            snap_utc, is_partial=(ctx.operation.lifecycle_state == ExportJobState.PARTIAL)
        )
        headers = build_download_headers(filename, pkg_bytes)
        self._acquire_download_slot(ctx.workspace_id, ctx.operation.operation_id)

        grace_deadline_ms = max(expires_at, now_ms + self._grace_ms)
        if ctx.principal.reactivation_deadline_ms is not None:
            grace_deadline_ms = min(grace_deadline_ms, ctx.principal.reactivation_deadline_ms)
        params = _ActiveStreamParams(
            artifact_handle=handle,
            expected_sha256=expected_sha256,
            package_bytes=pkg_bytes,
            stream_started_ms=now_ms,
            grace_deadline_ms=grace_deadline_ms,
            correlation_id=f"dl_stream:{ctx.operation.operation_id}:{uuid4().hex[:12]}",
        )
        managed = ManagedDownloadIterator(
            self._make_chunk_generator(ctx, params),
            lambda: self._release_download_slot(ctx.workspace_id, ctx.operation.operation_id),
        )
        return PreparedDownloadStream(
            operation_id=ctx.operation.operation_id,
            filename=filename,
            package_bytes=pkg_bytes,
            headers=headers,
            chunks=managed,
        )


@dataclass(frozen=True)
class CleanupBackoffConfig:
    base_backoff_ms: int = 1_000
    max_backoff_ms: int = 60_000
    jitter_fn: Callable[[int], int] = lambda span: random.randint(0, max(0, span))


@dataclass
class _PendingCleanupItem:
    workspace_id: str
    operation_id: str
    artifact_handle: str | None
    staging_token: str | None
    attempts: int = 0
    next_retry_ms: int = 0


class CleanupRetryScheduler:
    """Bounded exponential backoff + jitter cleanup queue retaining reservations until verified."""

    def __init__(
        self,
        store: DeliveryStorePort,
        spool: EncryptedSpoolPort,
        capacity: HostCapacityPort,
        config: CleanupBackoffConfig | None = None,
    ) -> None:
        cfg = config or CleanupBackoffConfig()
        self._store = store
        self._spool = spool
        self._capacity = capacity
        self._base_backoff_ms = cfg.base_backoff_ms
        self._max_backoff_ms = cfg.max_backoff_ms
        self._jitter_fn = cfg.jitter_fn
        self._pending: dict[str, _PendingCleanupItem] = {}

    @property
    def pending_backlog_count(self) -> int:
        return len(self._pending)

    @property
    def has_cleanup_alert(self) -> bool:
        return any(item.attempts >= 1 for item in self._pending.values())

    def schedule(
        self,
        workspace_id: str,
        operation_id: str,
        *,
        artifact_handle: str | None = None,
        staging_token: str | None = None,
        now_ms: int,
    ) -> None:
        existing = self._pending.get(operation_id)
        if existing is not None:
            if artifact_handle is not None:
                existing.artifact_handle = artifact_handle
            if staging_token is not None:
                existing.staging_token = staging_token
            return
        self._pending[operation_id] = _PendingCleanupItem(
            workspace_id=workspace_id,
            operation_id=operation_id,
            artifact_handle=artifact_handle,
            staging_token=staging_token,
            attempts=0,
            next_retry_ms=now_ms,
        )

    def _can_remove_artifact(self, item: _PendingCleanupItem, now_ms: int) -> tuple[bool, int]:
        op = self._store.get_operation(item.workspace_id, item.operation_id, now_ms=now_ms)
        if op is None:
            return True, 1
        if op.lifecycle_state in PENDING_JOB_STATES or op.artifact_state == ArtifactState.AVAILABLE:
            return False, op.workspace_generation
        return True, op.workspace_generation

    def _record_cleanup_failed(
        self,
        item: _PendingCleanupItem,
        *,
        workspace_generation: int,
        now_ms: int,
    ) -> None:
        self._store.record_security_event(
            SecurityAuditEventRequest(
                workspace_id=item.workspace_id,
                workspace_generation=workspace_generation,
                operation_id=item.operation_id,
                event_type=ExportEventType.CLEANUP_FAILED,
                actor_kind=ExportActorKind.SYSTEM,
                actor_id="system:cleanup",
                correlation_id=f"clean_fail:{item.operation_id}:{item.attempts}:{now_ms}",
                reason_code="cleanup_retry_pending",
                measurements={"attempts": item.attempts},
            ),
            now_ms=now_ms,
        )

    def run_due(
        self,
        *,
        now_ms: int,
        active_readers_fn: Callable[[str], int] | None = None,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Attempt due cleanups; returns (cleaned_op_ids, deferred_or_failed_op_ids)."""
        cleaned: list[str] = []
        deferred: list[str] = []
        for op_id, item in list(self._pending.items()):
            if item.next_retry_ms > now_ms:
                continue
            if active_readers_fn is not None and active_readers_fn(op_id) > 0:
                item.next_retry_ms = now_ms + self._base_backoff_ms
                deferred.append(op_id)
                continue
            can_remove, ws_gen = self._can_remove_artifact(item, now_ms)
            if not can_remove:
                item.next_retry_ms = now_ms + self._base_backoff_ms
                deferred.append(op_id)
                continue
            stg_ok = self._spool.cleanup_staging(item.staging_token)
            art_ok = self._spool.cleanup_artifact(item.artifact_handle)
            if stg_ok and art_ok:
                self._capacity.release_reservation(op_id)
                self._store.mark_artifact_cleaned(item.workspace_id, op_id, now_ms=now_ms)
                self._pending.pop(op_id, None)
                cleaned.append(op_id)
            else:
                item.attempts += 1
                exp_delay = min(
                    self._max_backoff_ms,
                    self._base_backoff_ms * (2 ** min(item.attempts - 1, 10)),
                )
                item.next_retry_ms = now_ms + exp_delay + self._jitter_fn(exp_delay // 4)
                self._record_cleanup_failed(item, workspace_generation=ws_gen, now_ms=now_ms)
                deferred.append(op_id)
        return tuple(cleaned), tuple(deferred)
