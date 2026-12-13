"""Local-only workspace status and explicit initialization endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import AwareDatetime, BaseModel, ConfigDict

from app.modules.workspace.application.backup_service import BackupError, BackupService
from app.modules.workspace.application.runtime import WorkspaceRuntime
from app.modules.workspace.application.service import (
    WorkspaceError,
    WorkspaceNotInitializedError,
    WorkspaceService,
)


class BackupStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lastSuccessAt: AwareDatetime | None
    needsAttention: bool


def build_router(
    service: WorkspaceService,
    runtime: WorkspaceRuntime | None = None,
    backups: BackupService | None = None,
) -> APIRouter:
    router = APIRouter()

    startup_error, require_writer_lock, ready_manifest = _startup_helpers(runtime, service)

    _register_health(ready_manifest, router, service, startup_error)

    @router.get("/api/workspace")
    def workspace_status() -> dict[str, object]:
        if error := startup_error():
            status_code = (
                status.HTTP_404_NOT_FOUND
                if isinstance(error, WorkspaceNotInitializedError)
                else status.HTTP_503_SERVICE_UNAVAILABLE
            )
            raise HTTPException(status_code=status_code, detail=str(error))
        if (cached := ready_manifest()) is not None:
            return {"path": str(service.paths.root), "manifest": cached.to_dict()}
        try:
            manifest = service.open()
        except WorkspaceNotInitializedError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except WorkspaceError as error:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(error)
            ) from error
        return {"path": str(service.paths.root), "manifest": manifest.to_dict()}

    _register_initialization(require_writer_lock, router, runtime, service)

    @router.get(
        "/api/workspace/backup-status",
        response_model=BackupStatusResponse,
        operation_id="getWorkspaceBackupStatus",
    )
    def backup_status() -> BackupStatusResponse:
        if startup_error() or not backups or (runtime and not runtime.ready):
            raise HTTPException(status_code=503, detail="Backup status is unavailable.")
        try:
            current = backups.backup_status()
        except BackupError as error:
            raise HTTPException(status_code=503, detail="Backup status is unavailable.") from error
        return BackupStatusResponse(
            lastSuccessAt=current["lastSuccessAt"],
            needsAttention=bool(current["lastFailure"] or current["lastRetentionFailure"]),
        )

    return router


def _startup_helpers(runtime, service):
    def startup_error() -> WorkspaceError | None:
        return runtime.error if runtime and runtime.startup_attempted else None

    def require_writer_lock() -> None:
        if runtime and not runtime.can_write:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(runtime.error)
            )

    def ready_manifest():
        if (
            runtime is not None
            and runtime.ready
            and runtime.manifest is not None
            and service.paths.manifest.is_file()
            and service.paths.database.is_file()
        ):
            try:
                service.workspace_store_factory(service.paths.database).ping()
            except Exception as error:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(error)
                ) from error
            return runtime.manifest
        return None

    return startup_error, require_writer_lock, ready_manifest


def _register_health(ready_manifest, router, service, startup_error):
    @router.get("/health")
    def health() -> dict[str, str]:
        if error := startup_error():
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error))
        if ready_manifest() is not None:
            return {"status": "ok"}
        try:
            service.open()
        except WorkspaceNotInitializedError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
            ) from error
        except WorkspaceError as error:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(error)
            ) from error
        return {"status": "ok"}


def _register_initialization(require_writer_lock, router, runtime, service):
    @router.post("/api/workspace/initialize", status_code=status.HTTP_201_CREATED)
    def initialize_workspace() -> dict[str, object]:
        require_writer_lock()
        try:
            manifest = service.initialize()
        except WorkspaceError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        if runtime and runtime.startup_attempted:
            runtime.refresh()
            if runtime.error:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(runtime.error)
                )
        return {"path": str(service.paths.root), "manifest": manifest.to_dict()}
