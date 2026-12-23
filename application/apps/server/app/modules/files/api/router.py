"""Bounded multipart file endpoints."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.modules.files.application.commands import FileRevisionConflict
from app.modules.files.application.errors import (
    LOCAL_MAX_FILE_BYTES,
    FileError,
    PublicationCleanupIncomplete,
)
from app.modules.files.application.service import FileService
from app.modules.files.infrastructure.upload_scratch import stage_upload_file_single_copy
from app.modules.workspace.application.runtime import WorkspaceRuntime


class _SnapshotResponse(FileResponse):
    def __init__(self, *args, on_close: Callable[[], None] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._on_close = on_close

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            Path(self.path).unlink(missing_ok=True)
            if self._on_close is not None:
                self._on_close()


class ArchiveFileLinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: StrictBool
    reason: str = Field(min_length=1, max_length=1000)
    expectedRevision: StrictInt = Field(ge=1)
    idempotencyKey: UUID


class FileLinkResponse(BaseModel):
    id: UUID
    fileId: UUID | None = None
    entityType: str
    entityId: UUID
    purpose: str
    createdAt: AwareDatetime
    archivedAt: AwareDatetime | None = None
    archiveReason: str | None = None
    revision: StrictInt = Field(ge=1)


class FileMetadataResponse(BaseModel):
    id: UUID
    originalName: str
    mediaType: str
    sizeBytes: StrictInt = Field(ge=0)
    contentSha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    storageProvider: Literal["local", "r2"]
    storageState: Literal["available", "missing", "quarantined"]
    integrityCheckState: Literal["verified", "verification_pending"] = "verified"
    verifiedAt: AwareDatetime
    createdAt: AwareDatetime
    links: list[FileLinkResponse]


class FileUploadResponse(FileMetadataResponse):
    operationId: UUID


class FileArchiveResponse(FileLinkResponse):
    operationId: UUID
    updatedAt: AwareDatetime


class FileConflictResponse(BaseModel):
    class Detail(BaseModel):
        code: str
        message: str
        current: FileLinkResponse | None = None

    detail: Detail


class CleanupAttentionResponse(BaseModel):
    # Local publications use a content digest.
    publicationId: str = Field(min_length=1, max_length=200)
    provider: Literal["local", "r2"]
    openedAt: AwareDatetime


class FileIntegrityAttentionResponse(BaseModel):
    count: StrictInt = Field(ge=0)
    outstanding: list[CleanupAttentionResponse]


def _file_http_error(error: FileError) -> HTTPException:
    status_by_code = {
        "file_not_found": 404,
        "file_content_unavailable": 409,
        "file_integrity_failed": 409,
        "file_provider_unavailable": 503,
        "publication_cleanup_incomplete": 503,
        "file_lifecycle_conflict": 409,
        "file_command_conflict": 409,
        "file_revision_conflict": 409,
        "file_too_large": 413,
        "file_type_not_allowed": 415,
        "file_type_mismatch": 422,
        "file_rate_limited": 429,
    }
    detail: dict[str, object] = {"code": error.code, "message": str(error)}
    headers: dict[str, str] | None = None
    retry_after = getattr(error, "retry_after_seconds", None)
    if retry_after is not None:
        headers = {"Retry-After": str(int(retry_after))}
    if isinstance(error, FileRevisionConflict):
        detail["current"] = error.current
    if isinstance(error, PublicationCleanupIncomplete):
        # Never expose provider locators or cleanup internals.  Operators do
        # get a durable, actionable signal when attention recording itself
        # needs repair after the owning transaction has released its lock.
        detail["repairRequired"] = True
        detail["attentionRecorded"] = error.attention_recording_failure is None
    return HTTPException(
        status_code=status_by_code.get(error.code, 400), detail=detail, headers=headers
    )


def build_router(
    service: FileService,
    runtime: WorkspaceRuntime,
) -> APIRouter:
    router = APIRouter(tags=["files"], responses={409: {"model": FileConflictResponse}})

    def require_ready(*, write: bool) -> None:
        if runtime.error or not runtime.ready:
            raise HTTPException(
                status_code=503, detail=str(runtime.error or "Workspace is not ready.")
            )
        if write and not runtime.can_write:
            raise HTTPException(status_code=503, detail="Workspace writer lock is unavailable.")

    _register_upload(router, service, require_ready)
    _register_recovery(router, service, require_ready)
    _register_metadata(router, service, require_ready)
    _register_content(router, service, require_ready)
    _register_lifecycle(router, service, require_ready)
    return router


def _register_upload(router, service, require_ready):
    @router.post(
        "/api/files",
        status_code=status.HTTP_201_CREATED,
        operation_id="uploadFile",
        response_model=FileUploadResponse,
    )
    def upload(
        file: UploadFile = File(...),
        entity_type: str = Form(...),
        entity_id: UUID = Form(...),
        purpose: str = Form(...),
        idempotency_key: UUID = Form(...),
    ) -> dict[str, object]:
        require_ready(write=True)
        max_bytes = getattr(service, "max_upload_bytes", LOCAL_MAX_FILE_BYTES)
        pool = getattr(service, "upload_scratch_pool", None)
        declared_size = getattr(file, "size", None) or 0
        staged_source = None
        try:
            with pool.reserve_if_needed(declared_size) if pool is not None else nullcontext():
                staged_source, _, _ = stage_upload_file_single_copy(file, max_bytes=max_bytes)
                result = service.upload(
                    staged_source,
                    file.filename or "attachment",
                    file.content_type,
                    entity_type=entity_type,
                    entity_id=str(entity_id),
                    purpose=purpose,
                    idempotency_key=str(idempotency_key),
                )
        except FileError as error:
            raise _file_http_error(error) from error
        except OSError as error:
            raise HTTPException(
                status_code=507, detail=f"Unable to stage upload: {error}"
            ) from error
        finally:
            if staged_source is not None:
                staged_source.close()
        return result


def _register_recovery(router, service, require_ready):
    @router.get(
        "/api/files/commands/by-key/{key}",
        operation_id="recoverFileCommandByKey",
        response_model=FileUploadResponse | FileArchiveResponse,
    )
    def recover_by_key(key: UUID):
        require_ready(write=False)
        try:
            return service.recover_command(key=str(key))
        except FileError as error:
            raise _file_http_error(error) from error

    @router.get(
        "/api/files/commands/{operation_id}",
        operation_id="recoverFileCommand",
        response_model=FileUploadResponse | FileArchiveResponse,
    )
    def recover_by_id(operation_id: UUID):
        require_ready(write=False)
        try:
            return service.recover_command(operation_id=str(operation_id))
        except FileError as error:
            raise _file_http_error(error) from error


def _register_metadata(router, service, require_ready):
    @router.get(
        "/api/files/integrity-attention",
        response_model=FileIntegrityAttentionResponse,
        operation_id="getFileIntegrityAttention",
    )
    def integrity_attention() -> dict[str, object]:
        """Read-only Settings projection for unresolved publication cleanup."""
        require_ready(write=False)
        outstanding = service.unit_of_work.outstanding_cleanup_attentions()
        return {"count": len(outstanding), "outstanding": outstanding}

    @router.get(
        "/api/file-links/{link_id}", response_model=FileLinkResponse, operation_id="getFileLink"
    )
    def file_link(link_id: UUID) -> dict[str, object]:
        require_ready(write=False)
        try:
            return service.get_link(str(link_id))
        except FileError as error:
            raise _file_http_error(error) from error

    @router.get(
        "/api/files/{file_id}", response_model=FileMetadataResponse, operation_id="getFileMetadata"
    )
    def metadata(file_id: UUID) -> dict[str, object]:
        require_ready(write=False)
        try:
            return service.get(str(file_id)).to_dict()
        except FileError as error:
            raise _file_http_error(error) from error


def _parse_suffix_range(end_s: str, size_bytes: int) -> tuple[int, int] | None:
    if not end_s.isdigit():
        return None
    suffix = int(end_s)
    if suffix <= 0:
        raise ValueError("unsatisfiable")
    return max(0, size_bytes - suffix), size_bytes - 1


def _parse_single_byte_range(header: str, size_bytes: int) -> tuple[int, int] | None:
    raw = header.strip()
    if not raw.lower().startswith("bytes="):
        return None
    spec = raw[6:].strip()
    if "," in spec or "-" not in spec:
        return None
    start_s, end_s = (part.strip() for part in spec.split("-", 1))
    if size_bytes <= 0:
        raise ValueError("unsatisfiable")
    if not start_s:
        return _parse_suffix_range(end_s, size_bytes)
    if not start_s.isdigit() or (end_s and not end_s.isdigit()):
        return None
    start = int(start_s)
    end = min(int(end_s), size_bytes - 1) if end_s else size_bytes - 1
    if start >= size_bytes or end < start:
        raise ValueError("unsatisfiable")
    return start, end


def _reserve_download_scratch(service: FileService, byte_count: int) -> Callable[[], None] | None:
    pool = getattr(service, "upload_scratch_pool", None)
    if pool is None:
        return None
    reservation = pool.acquire(byte_count)
    return lambda: pool.release(reservation)


def _stream_r2_range(service: FileService, item, range_header: str) -> Response | None:
    try:
        parsed = _parse_single_byte_range(range_header, item.size_bytes)
    except ValueError:
        return Response(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            headers={
                "Content-Range": f"bytes */{item.size_bytes}",
                "Accept-Ranges": "bytes",
                "Cache-Control": "no-store",
            },
        )
    if parsed is None:
        return None
    start, end = parsed
    release = _reserve_download_scratch(service, end - start + 1)
    try:
        path = service.content_range_path(item, start=start, end=end)
    except BaseException:
        if release is not None:
            release()
        raise
    headers = {
        "Content-Range": f"bytes {start}-{end}/{item.size_bytes}",
        "Content-Length": str(end - start + 1),
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    return _SnapshotResponse(
        path,
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=item.media_type,
        headers=headers,
        on_close=release,
    )


def _register_content(router, service, require_ready):
    @router.get(
        "/api/files/{file_id}/content",
        operation_id="downloadFileContent",
        response_class=FileResponse,
        responses={
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            },
            206: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                }
            },
        },
    )
    def content(file_id: UUID, request: Request):
        require_ready(write=False)
        try:
            item = service.get(str(file_id))
            range_header = request.headers.get("range")
            if range_header and service.supports_content_range(item):
                ranged = _stream_r2_range(service, item, range_header)
                if ranged is not None:
                    return ranged
            release = (
                _reserve_download_scratch(service, item.size_bytes)
                if item.storage_provider == "r2"
                else None
            )
            try:
                path = service.content_path(item, download=True)
            except BaseException:
                if release is not None:
                    release()
                raise
            # Starlette performs standards-compliant filename quoting and
            # RFC 5987 encoding; never interpolate a user filename into a
            # header ourselves.
            return _SnapshotResponse(
                path,
                media_type=item.media_type,
                filename=item.original_name,
                headers={
                    "Accept-Ranges": "bytes",
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "no-store",
                },
                on_close=release,
            )
        except FileError as error:
            raise _file_http_error(error) from error


def _register_lifecycle(router, service, require_ready):
    @router.post(
        "/api/file-links/{link_id}/archive",
        operation_id="archiveFileLink",
        response_model=FileArchiveResponse,
    )
    def archive_link(link_id: UUID, data: ArchiveFileLinkInput) -> dict[str, object]:
        require_ready(write=True)
        try:
            return service.archive_command(
                str(link_id),
                confirmed=data.confirmed,
                reason=data.reason,
                expected_revision=data.expectedRevision,
                idempotency_key=str(data.idempotencyKey),
            )
        except FileError as error:
            raise _file_http_error(error) from error
