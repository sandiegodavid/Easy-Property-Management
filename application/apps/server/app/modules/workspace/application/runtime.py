"""Server-lifetime workspace ownership and readiness state."""

from __future__ import annotations

from collections.abc import Mapping
from threading import RLock
from types import MappingProxyType
from uuid import uuid4

from app.modules.workspace.application.service import (
    WorkspaceError,
    WorkspaceFormatError,
    WorkspaceNotInitializedError,
    WorkspaceService,
)
from app.modules.workspace.domain.models import WorkspaceManifest
from app.platform.locking import WorkspaceOperationInProgressError, WorkspaceOperationLock
from app.platform.module_integrity import ModuleIntegrityReport
from app.platform.product_migrations import validate_tiered_schema

_EMPTY_DEGRADED: Mapping[str, ModuleIntegrityReport] = MappingProxyType({})


def _integrity_signature(
    reports: Mapping[str, ModuleIntegrityReport],
) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((key, report.finding_digest) for key, report in reports.items()))


class WorkspaceRuntime:
    """Keeps one server instance responsible for an active local workspace."""

    def __init__(self, service: WorkspaceService, *, writer_lock=None) -> None:
        self.service = service
        self._lock = (
            writer_lock
            if writer_lock is not None
            else WorkspaceOperationLock(
                service.paths.root.parent / f".{service.paths.root.name}.server.lock"
            )
        )
        self._integrity_lock = RLock()
        self._degraded: Mapping[str, ModuleIntegrityReport] = _EMPTY_DEGRADED
        self.startup_attempted = False
        self.writer_lock_acquired = False
        self.error: WorkspaceError | None = None
        self.read_epoch = str(uuid4())
        self.workspace_id: str | None = None
        self.manifest: WorkspaceManifest | None = None

    @property
    def ready(self) -> bool:
        return self.startup_attempted and self.writer_lock_acquired and self.error is None

    @property
    def degraded_modules(self) -> Mapping[str, ModuleIntegrityReport]:
        """Return an immutable snapshot of currently degraded Tier 2 modules."""
        with self._integrity_lock:
            return self._degraded

    def is_module_degraded(self, module_key: str) -> bool:
        with self._integrity_lock:
            return module_key in self._degraded

    def is_module_read_blocked(self, module_key: str) -> bool:
        with self._integrity_lock:
            report = self._degraded.get(module_key)
            return report is not None and report.access_mode == "blocked"

    def is_module_blocked(self, module_key: str, *, write: bool = False) -> bool:
        """All writes on degraded modules are blocked; reads follow access_mode."""
        with self._integrity_lock:
            report = self._degraded.get(module_key)
            if report is None:
                return False
            return True if write else report.access_mode == "blocked"

    def degraded_operator_notices(self) -> list[dict[str, object]]:
        with self._integrity_lock:
            return [self._degraded[key].to_operator_notice() for key in sorted(self._degraded)]

    def replace_degraded_modules(
        self,
        updated: Mapping[str, ModuleIntegrityReport],
        *,
        scoped_modules: set[str] | None = None,
    ) -> bool:
        """Atomically update degraded reports and rotate read_epoch if state changed."""
        with self._integrity_lock:
            previous = self._degraded
            if scoped_modules is None:
                merged = dict(updated)
            else:
                merged = dict(previous)
                for module_key in scoped_modules:
                    if module_key in updated:
                        merged[module_key] = updated[module_key]
                    else:
                        merged.pop(module_key, None)
            changed = _integrity_signature(previous) != _integrity_signature(merged)
            self._degraded = MappingProxyType(merged) if merged else _EMPTY_DEGRADED
            if changed:
                self.read_epoch = str(uuid4())
            return changed

    def recheck_degraded_modules(self, *, modules: set[str] | None = None) -> bool:
        """Re-run Tier 2 validation for all or selected modules and update live state."""
        if not self.ready:
            return False
        updated = validate_tiered_schema(self.service.paths.database, modules=modules)
        return self.replace_degraded_modules(updated, scoped_modules=modules)

    @property
    def can_write(self) -> bool:
        return self.writer_lock_acquired

    @property
    def reason_code(self) -> str | None:
        if self.ready:
            return None
        if self.startup_attempted and not self.writer_lock_acquired:
            return "workspace_busy"
        if isinstance(self.error, WorkspaceNotInitializedError):
            return "workspace_missing"
        if isinstance(self.error, WorkspaceFormatError):
            return "workspace_migration_required"
        return "workspace_invalid" if self.error else "workspace_unavailable"

    def start(self) -> None:
        self.startup_attempted = True
        try:
            self._lock.__enter__()
        except WorkspaceOperationInProgressError as error:
            self.error = WorkspaceError(
                f"Another local server is already using this workspace: {error}"
            )
            return
        self.writer_lock_acquired = True
        self.refresh()

    def refresh(self) -> None:
        if not self.writer_lock_acquired:
            self.error = WorkspaceError("This server does not hold the workspace writer lock.")
            return
        try:
            manifest, degraded = self.service.open_tiered(integrity_check=True, allow_degraded=True)
        except WorkspaceError as error:
            self.error = error
            self.manifest = None
            with self._integrity_lock:
                self._degraded = _EMPTY_DEGRADED
        else:
            self.error = None
            self.workspace_id = manifest.workspace_id
            self.manifest = manifest
            with self._integrity_lock:
                self._degraded = MappingProxyType(dict(degraded)) if degraded else _EMPTY_DEGRADED
            self.read_epoch = str(uuid4())

    def stop(self) -> None:
        if self.writer_lock_acquired:
            self._lock.__exit__(None, None, None)
        self.writer_lock_acquired = False
