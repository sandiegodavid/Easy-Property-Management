"""Explicit workspace initialization and validation."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from app.modules.workspace.domain.models import WORKSPACE_FORMAT_VERSION, WorkspaceManifest
from app.modules.workspace.infrastructure.sqlite_store import (
    SQLiteWorkspaceStore,
    WorkspaceDatabaseError,
)
from app.modules.workspace.infrastructure.store_factory import create_workspace_store
from app.platform.config import LocalConfig, load_local_config, repository_root
from app.platform.module_integrity import ModuleIntegrityReport
from app.platform.product_migrations import (
    ProductSchemaError,
    initialize_latest_schema,
    validate_latest_schema,
    validate_tiered_schema,
)


class WorkspaceError(RuntimeError):
    """Raised when a configured workspace cannot be safely initialized or opened."""


class WorkspaceNotInitializedError(WorkspaceError):
    """Raised instead of silently creating a workspace during ordinary startup."""


class WorkspaceFormatError(WorkspaceError):
    """The retained workspace requires a different supported application format."""


@dataclass(frozen=True)
class WorkspacePaths:
    root: Path

    @property
    def manifest(self) -> Path:
        return self.root / "workspace.json"

    @property
    def database(self) -> Path:
        return self.root / "database" / "property-management.sqlite"

    @property
    def files(self) -> Path:
        return self.root / "files"

    @property
    def exports(self) -> Path:
        return self.root / "exports"

    @property
    def backups(self) -> Path:
        return self.root / "backups"


class WorkspaceService:
    def __init__(
        self,
        config: LocalConfig,
        workspace_store_factory=create_workspace_store,
        *,
        application_directory: Path | None = None,
    ) -> None:
        self.config = config
        self.paths = WorkspacePaths(root=config.workspace_path)
        self.workspace_store_factory = workspace_store_factory
        self.application_directory = application_directory

    @classmethod
    def from_local_config(cls, config_path: Path | None) -> "WorkspaceService":
        return cls(load_local_config(config_path))

    def initialize(
        self, *, in_place: bool = False, assigned_id: UUID | None = None
    ) -> WorkspaceManifest:
        """Explicitly create a new workspace or validate the one already at this path."""
        self._validate_external_location()
        if self.paths.manifest.exists():
            current = self.open()
            if assigned_id and current.workspace_id != str(assigned_id):
                raise WorkspaceError("This workspace belongs to a different assignment.")
            return current

        if self.paths.root.exists() and any(self.paths.root.iterdir()):
            raise WorkspaceError(
                f"Workspace location is not empty and has no manifest: {self.paths.root}. "
                "Choose an empty folder or open a valid existing workspace."
            )

        manifest = WorkspaceManifest(
            workspace_id=str(assigned_id or uuid4()),
            format_version=WORKSPACE_FORMAT_VERSION,
            created_at=datetime.now(UTC),
            database_path="database/property-management.sqlite",
        )
        if in_place:
            return self._initialize_in_place(manifest)
        staging_paths = WorkspacePaths(root=self._staging_root())
        try:
            self._create_workspace_layout(staging_paths)
            initialize_latest_schema(
                staging_paths.database, application_directory=self.application_directory
            )
            self.workspace_store_factory(staging_paths.database).persist_identity(manifest)
            self._secure_file(staging_paths.database)
            self._write_manifest(staging_paths, manifest)
            self._validate_workspace_database(staging_paths, manifest, integrity_check=True)
            self._publish_staging_workspace(staging_paths)
        except (OSError, WorkspaceDatabaseError, ProductSchemaError) as error:
            self._discard_staging_workspace(staging_paths)
            raise WorkspaceError(
                f"Unable to initialize workspace at {self.paths.root}: {error}"
            ) from error
        return self.open()

    def _initialize_in_place(self, manifest: WorkspaceManifest) -> WorkspaceManifest:
        """Initialize inside an existing prepared workspace root without replacing its inode."""
        try:
            self._create_workspace_layout(self.paths)
            initialize_latest_schema(
                self.paths.database, application_directory=self.application_directory
            )
            self.workspace_store_factory(self.paths.database).persist_identity(manifest)
            self._secure_file(self.paths.database)
            self._write_manifest(self.paths, manifest)
            self._validate_workspace_database(self.paths, manifest, integrity_check=True)
            self._secure_existing_workspace_paths()
        except (OSError, WorkspaceDatabaseError, ProductSchemaError) as error:
            if self.paths.root.exists():
                for child in list(self.paths.root.iterdir()):
                    if child.is_dir() and not child.is_symlink():
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink(missing_ok=True)
            raise WorkspaceError(
                f"Unable to initialize workspace at {self.paths.root}: {error}"
            ) from error
        return self.open()

    def open(self, *, integrity_check: bool = False) -> WorkspaceManifest:
        """Validate an existing workspace strictly and enforce private local permissions."""
        manifest, _ = self.open_tiered(integrity_check=integrity_check, allow_degraded=False)
        return manifest

    def open_tiered(
        self, *, integrity_check: bool = False, allow_degraded: bool = True
    ) -> tuple[WorkspaceManifest, dict[str, ModuleIntegrityReport]]:
        """Validate workspace structure; optionally isolate Tier 2 module integrity errors."""
        self._validate_external_location()
        self._validate_workspace_paths()
        if not self.paths.manifest.is_file():
            raise WorkspaceNotInitializedError(
                f"No workspace manifest found at {self.paths.manifest}. "
                "Run initialize-workspace explicitly or select an existing workspace."
            )
        try:
            raw_manifest = json.loads(self.paths.manifest.read_text(encoding="utf-8"))
            manifest = WorkspaceManifest.from_dict(raw_manifest)
        except (OSError, json.JSONDecodeError, ValueError) as error:
            raise WorkspaceError(f"Workspace manifest is invalid: {error}") from error

        if manifest.format_version != WORKSPACE_FORMAT_VERSION:
            raise WorkspaceFormatError(
                f"Unsupported workspace format {manifest.format_version}; "
                f"this version supports {WORKSPACE_FORMAT_VERSION}."
            )
        if manifest.database_path != "database/property-management.sqlite":
            raise WorkspaceError("Workspace manifest points to an unsupported database location.")

        try:
            degraded = self._validate_workspace_database(
                self.paths,
                manifest,
                integrity_check=integrity_check,
                allow_degraded=allow_degraded,
            )
        except (WorkspaceDatabaseError, ProductSchemaError) as error:
            raise WorkspaceError(f"Workspace database is invalid: {error}") from error
        try:
            self._secure_existing_workspace_paths()
        except OSError as error:
            raise WorkspaceError(f"Unable to secure workspace permissions: {error}") from error
        return manifest, degraded

    def _validate_workspace_database(
        self,
        paths: WorkspacePaths,
        manifest: WorkspaceManifest,
        *,
        integrity_check: bool,
        allow_degraded: bool = False,
    ) -> dict[str, ModuleIntegrityReport]:
        SQLiteWorkspaceStore(paths.database).verify(manifest, integrity_check=integrity_check)
        if allow_degraded:
            return validate_tiered_schema(
                paths.database, application_directory=self.application_directory
            )
        validate_latest_schema(paths.database, application_directory=self.application_directory)
        return {}

    def _validate_external_location(self) -> None:
        if self.paths.root.is_symlink():
            raise WorkspaceError("localWorkspacePath must not be a symbolic link.")
        repository_path = repository_root().resolve()
        workspace_path = self.paths.root.resolve()
        if workspace_path == repository_path or repository_path in workspace_path.parents:
            raise WorkspaceError(
                "localWorkspacePath must point outside the Git repository to keep user data out of version control."
            )

    def _validate_workspace_paths(self) -> None:
        """Required workspace paths must be real entries contained by the workspace root."""
        root = self.paths.root.resolve()
        for path in (
            self.paths.manifest,
            self.paths.database.parent,
            self.paths.database,
            self.paths.files,
            self.paths.exports,
            self.paths.backups,
        ):
            if not path.exists():
                continue
            if path.is_symlink():
                raise WorkspaceError(f"Workspace path must not be a symbolic link: {path}")
            resolved = path.resolve()
            if resolved != root and root not in resolved.parents:
                raise WorkspaceError(f"Workspace path escapes its configured root: {path}")

    def _staging_root(self) -> Path:
        return self.paths.root.parent / f".{self.paths.root.name}.initializing.{uuid4().hex}"

    def _create_workspace_layout(self, paths: WorkspacePaths) -> None:
        for directory in (
            paths.root,
            paths.database.parent,
            paths.files,
            paths.exports,
            paths.backups,
        ):
            self._secure_directory(directory)

    def _publish_staging_workspace(self, staging_paths: WorkspacePaths) -> None:
        if self.paths.root.exists():
            self.paths.root.rmdir()
        staging_paths.root.replace(self.paths.root)
        self._secure_existing_workspace_paths()

    def _discard_staging_workspace(self, staging_paths: WorkspacePaths) -> None:
        if staging_paths.root.exists():
            shutil.rmtree(staging_paths.root, ignore_errors=True)

    def _secure_existing_workspace_paths(self) -> None:
        self._validate_workspace_paths()
        self._secure_directory(self.paths.root)
        for directory in (
            self.paths.database.parent,
            self.paths.files,
            self.paths.exports,
            self.paths.backups,
        ):
            if directory.exists():
                self._secure_directory(directory)
        for file_path in (
            self.paths.manifest,
            self.paths.database,
            self.paths.database.with_name(f"{self.paths.database.name}-wal"),
            self.paths.database.with_name(f"{self.paths.database.name}-shm"),
        ):
            if file_path.exists():
                self._secure_file(file_path)

    @staticmethod
    def _secure_directory(directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            directory.chmod(0o700)

    @staticmethod
    def _secure_file(file_path: Path) -> None:
        if os.name == "posix":
            file_path.chmod(0o600)

    def _write_manifest(self, paths: WorkspacePaths, manifest: WorkspaceManifest) -> None:
        temporary_manifest = paths.manifest.with_name(f".{paths.manifest.name}.{uuid4().hex}.tmp")
        temporary_manifest.write_text(
            json.dumps(manifest.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        self._secure_file(temporary_manifest)
        temporary_manifest.replace(paths.manifest)
        self._secure_file(paths.manifest)
