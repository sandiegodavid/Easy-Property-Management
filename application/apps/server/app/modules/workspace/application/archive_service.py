"""Packaging and complete validation of encrypted workspace archives."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict, Unpack

from app.modules.workspace.application.backup_models import BackupError, BackupResult, PackageType
from app.modules.workspace.application.backup_policy import secure_directory, secure_file
from app.modules.workspace.application.service import (
    WorkspaceError,
    WorkspacePaths,
    WorkspaceService,
)
from app.modules.workspace.domain.models import WorkspaceManifest
from app.modules.workspace.infrastructure.encrypted_archive import (
    APPLICATION_VERSION,
    ARCHIVE_FORMAT_VERSION,
    ArchiveContents,
    ArchiveError,
    create_payload_zip,
    decrypt_archive_to_zip,
    extract_payload_zip,
    file_inventory,
    inspect_payload_zip,
    make_header,
    write_encrypted_archive,
)
from app.platform.config import LocalConfig
from app.platform.keyword_inputs import validate_keywords
from app.platform.product_migrations import current_revision

RemoteMaterializer = Callable[[str, str, str | None, Path, str, int], None]


class ArchiveValidation(TypedDict, total=False):
    allow_degraded: bool
    degraded_modules: tuple[str, ...]


class WorkspaceArchiveService:
    def __init__(
        self,
        workspace_service: WorkspaceService,
        remote_materializer: RemoteMaterializer | None = None,
        *,
        staging_directory: Path | None = None,
    ) -> None:
        self.workspace_service = workspace_service
        self.remote_materializer = remote_materializer
        self.staging_directory = staging_directory

    @property
    def paths(self) -> WorkspacePaths:
        return self.workspace_service.paths

    def validate_workspace(self, *, allow_degraded: bool = False) -> WorkspaceManifest:
        manifest, _ = self.validate_workspace_tiered(allow_degraded=allow_degraded)
        return manifest

    def validate_workspace_tiered(
        self, *, allow_degraded: bool = False
    ) -> tuple[WorkspaceManifest, tuple[str, ...]]:
        manifest, degraded = self.workspace_service.open_tiered(
            integrity_check=True, allow_degraded=allow_degraded
        )
        self.assert_safe_file_tree(self.paths.files)
        self._validate_managed_file_records(self.paths.root, allow_remote=True)
        return manifest, tuple(sorted(degraded))

    def create(
        self,
        passphrase: str,
        package_type: PackageType,
        output_path: Path,
        *,
        validated_manifest: WorkspaceManifest | None = None,
        **options: Unpack[ArchiveValidation],
    ) -> BackupResult:
        validate_keywords(ArchiveValidation, options)
        allow_degraded = options.get("allow_degraded", False)
        degraded_modules = options.get("degraded_modules", ())
        if validated_manifest is None:
            manifest, detected = self.validate_workspace_tiered(allow_degraded=allow_degraded)
            degraded_modules = detected
        else:
            manifest = validated_manifest
        archive_written = False
        try:
            with tempfile.TemporaryDirectory(
                prefix="epm-package-", dir=self.staging_directory or self.paths.root.parent
            ) as temporary_directory:
                root = Path(temporary_directory)
                payload = root / "payload"
                self._stage_live_workspace(payload)
                package_manifest = self._package_manifest(manifest, package_type, payload)
                (payload / "backup-manifest.json").write_text(
                    json.dumps(package_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
                secure_file(payload / "backup-manifest.json")
                zip_path = root / "payload.zip"
                create_payload_zip(payload, zip_path)
                contents: ArchiveContents | None = None

                def validate_temporary_archive(temporary_archive: Path) -> None:
                    nonlocal contents
                    contents = self.validate_archive(
                        temporary_archive, passphrase, allow_degraded=allow_degraded
                    )

                write_encrypted_archive(
                    zip_path,
                    output_path,
                    make_header(workspace_id=manifest.workspace_id, package_type=package_type),
                    passphrase,
                    validator=validate_temporary_archive,
                )
                archive_written = True
                if contents is None:
                    raise BackupError("Archive validation did not return a result.")
        except (ArchiveError, OSError, sqlite3.Error) as error:
            if archive_written:
                output_path.unlink(missing_ok=True)
            raise BackupError(f"Unable to create {package_type}: {error}") from error
        except BackupError:
            if archive_written:
                output_path.unlink(missing_ok=True)
            raise
        return BackupResult(
            archive_path=output_path,
            archive_contents=contents,
            package_type=package_type,
            degraded_modules=degraded_modules,
        )

    def validate_archive(
        self, archive_path: Path, passphrase: str, *, allow_degraded: bool = False
    ) -> ArchiveContents:
        try:
            with tempfile.TemporaryDirectory(
                prefix="epm-archive-validation-", dir=self.staging_directory
            ) as temporary_directory:
                root = Path(temporary_directory)
                zip_path = root / "payload.zip"
                header = decrypt_archive_to_zip(
                    archive_path.expanduser().resolve(), passphrase, zip_path
                )
                contents = inspect_payload_zip(zip_path, header)
                workspace_root = root / "workspace"
                workspace_root.mkdir(mode=0o700)
                extract_payload_zip(zip_path, workspace_root, contents)
                self.validate_extracted_workspace(
                    workspace_root, contents, allow_degraded=allow_degraded
                )
                return contents
        except (ArchiveError, BackupError, WorkspaceError, OSError, sqlite3.Error) as error:
            raise BackupError(f"Archive validation failed: {error}") from error

    def validate_extracted_workspace(
        self,
        workspace_root: Path,
        contents: ArchiveContents,
        *,
        allow_degraded: bool = False,
    ) -> WorkspaceManifest:
        extracted = [
            {**item, "path": f"workspace/{item['path']}"} for item in file_inventory(workspace_root)
        ]
        if extracted != contents.manifest["files"]:
            raise BackupError("Restored files do not match the validated archive inventory.")
        self._create_runtime_directories(workspace_root)
        service = WorkspaceService(
            LocalConfig(
                config_path=self.workspace_service.config.config_path, workspace_path=workspace_root
            )
        )
        try:
            manifest, _ = service.open_tiered(integrity_check=True, allow_degraded=allow_degraded)
        except WorkspaceError as error:
            raise BackupError(f"Restored workspace is invalid: {error}") from error
        if manifest.workspace_id != contents.header["sourceWorkspaceId"]:
            raise BackupError("Archive workspace identity does not match its encrypted package.")
        self.assert_safe_file_tree(WorkspacePaths(workspace_root).files)
        # Portable archives are self-contained: no restored record may require S3.
        self._validate_managed_file_records(workspace_root, allow_remote=False)
        return manifest

    def _validate_managed_file_records(self, workspace_root: Path, *, allow_remote: bool) -> None:
        database = WorkspacePaths(workspace_root).database
        records = _managed_file_rows(database)
        files_root = WorkspacePaths(workspace_root).files.resolve()
        expected_paths: set[Path] = set()
        for (
            storage_provider,
            storage_state,
            relative_path,
            s3_bucket,
            s3_object_key,
            s3_version_id,
            expected_hash,
            expected_size,
        ) in records:
            if storage_state != "available":
                raise BackupError("Only available managed file content can be archived.")
            if storage_provider == "s3":
                if not allow_remote:
                    raise BackupError("Portable archives cannot contain remote file locations.")
                if (
                    self.remote_materializer is None
                    or not s3_bucket
                    or not s3_object_key
                    or not s3_version_id
                ):
                    raise BackupError(
                        "Remote file content cannot be verified by the configured backup service."
                    )
                with tempfile.TemporaryDirectory(prefix="epm-remote-validation-") as directory:
                    target = Path(directory) / expected_hash
                    try:
                        self.remote_materializer(
                            s3_bucket,
                            s3_object_key,
                            s3_version_id,
                            target,
                            expected_hash,
                            expected_size,
                        )
                    except Exception as error:
                        raise BackupError(
                            f"Remote file content failed verification: {error}"
                        ) from error
                continue
            if storage_provider != "local" or relative_path != f"managed/{expected_hash}":
                raise BackupError("A file record has an unsupported content location.")
            path = files_root / relative_path
            if path.is_symlink() or not path.is_file():
                raise BackupError("A file record points outside the managed workspace file store.")
            expected_paths.add(path)
            _verify_file_digest(expected_hash, expected_size, path)
        actual_paths = {path.resolve() for path in files_root.rglob("*") if path.is_file()}
        if actual_paths != expected_paths:
            raise BackupError("Workspace file storage contains temporary or unreferenced content.")

    def _stage_live_workspace(self, payload: Path) -> None:
        workspace = payload / "workspace"
        database = workspace / "database"
        files = workspace / "files"
        database.mkdir(parents=True)
        files.mkdir(parents=True)
        for directory in (workspace, database, files):
            secure_directory(directory)
        shutil.copy2(self.paths.manifest, workspace / "workspace.json")
        secure_file(workspace / "workspace.json")
        try:
            with (
                closing(sqlite3.connect(self.paths.database)) as source,
                closing(sqlite3.connect(database / self.paths.database.name)) as snapshot,
            ):
                source.backup(snapshot)
        except sqlite3.Error as error:
            raise BackupError(f"Unable to create a consistent SQLite snapshot: {error}") from error
        secure_file(database / self.paths.database.name)
        self.assert_safe_file_tree(self.paths.files)
        for source_file in self.paths.files.rglob("*"):
            if source_file.is_dir():
                continue
            target = files / source_file.relative_to(self.paths.files)
            target.parent.mkdir(parents=True, exist_ok=True)
            secure_directory(target.parent)
            shutil.copy2(source_file, target)
            secure_file(target)
        self._materialize_remote_files(workspace)

    def _materialize_remote_files(self, staged_workspace: Path) -> None:
        database = WorkspacePaths(staged_workspace).database
        with closing(sqlite3.connect(database)) as connection:
            records = connection.execute(
                "SELECT l.file_id, l.storage_state, l.s3_bucket, l.s3_object_key, l.s3_version_id, r.content_sha256, r.size_bytes "
                "FROM file_content_locations l JOIN file_records r ON r.id = l.file_id "
                "WHERE l.storage_provider = 's3'"
            ).fetchall()
            if records and self.remote_materializer is None:
                raise BackupError(
                    "Remote file content cannot be included by the configured backup service."
                )
            for file_id, storage_state, bucket, key, version_id, digest, size in records:
                if storage_state != "available" or not version_id:
                    raise BackupError("Only available remote file content can be materialized.")
                target = staged_workspace / "files" / "managed" / digest
                target.parent.mkdir(parents=True, exist_ok=True)
                secure_directory(target.parent)
                if target.exists():
                    if (
                        target.stat().st_size != size
                        or hashlib.sha256(target.read_bytes()).hexdigest() != digest
                    ):
                        raise BackupError(
                            "Materialized remote content conflicts with staged content."
                        )
                else:
                    try:
                        self.remote_materializer(bucket, key, version_id, target, digest, size)
                    except Exception as error:
                        target.unlink(missing_ok=True)
                        raise BackupError(
                            f"Remote file content could not be materialized: {error}"
                        ) from error
                secure_file(target)
                connection.execute(
                    "UPDATE file_content_locations SET storage_provider='local', storage_state='available', "
                    "local_relative_path=?, s3_bucket=NULL, s3_object_key=NULL, s3_version_id=NULL, "
                    "provider_etag=NULL, verified_at=? WHERE file_id=?",
                    (f"managed/{digest}", datetime.now(UTC).isoformat(), file_id),
                )
            connection.commit()

    @staticmethod
    def assert_safe_file_tree(root: Path) -> None:
        if not root.is_dir():
            raise BackupError("Workspace attachments directory is missing.")
        if root.is_symlink():
            raise BackupError("Workspace files directory must not be a symbolic link.")
        for path in root.rglob("*"):
            if path.is_symlink():
                raise BackupError("Workspace attachments must not contain symbolic links.")
            if not path.is_file() and not path.is_dir():
                raise BackupError("Workspace attachments contain an unsupported file type.")

    @staticmethod
    def _create_runtime_directories(root: Path) -> None:
        for directory in (root / "database", root / "files", root / "exports", root / "backups"):
            directory.mkdir(parents=True, exist_ok=True)
            secure_directory(directory)
        secure_directory(root)

    @staticmethod
    def _package_manifest(
        manifest: WorkspaceManifest, package_type: PackageType, payload: Path
    ) -> dict[str, object]:
        return {
            "applicationVersion": APPLICATION_VERSION,
            "credentialsExcluded": True,
            "createdAt": datetime.now(UTC).isoformat(),
            "files": file_inventory(payload),
            "liveJournalFilesExcluded": True,
            "packageFormatVersion": ARCHIVE_FORMAT_VERSION,
            "packageType": package_type,
            "workspaceFormatVersion": manifest.format_version,
            "databaseSchemaRevision": current_revision(),
            "sourceWorkspaceId": manifest.workspace_id,
        }


def _managed_file_rows(database):
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as connection:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='file_records'"
        ).fetchone()
        if not table:
            raise BackupError("Archive database is missing the required file_records table.")
        records = connection.execute(
            "SELECT l.storage_provider, l.storage_state, l.local_relative_path, l.s3_bucket, l.s3_object_key, "
            "l.s3_version_id, r.content_sha256, r.size_bytes "
            "FROM file_records r JOIN file_content_locations l ON l.file_id = r.id"
        ).fetchall()
        record_count = connection.execute("SELECT count(*) FROM file_records").fetchone()[0]
        if len(records) != record_count:
            raise BackupError("A managed file is missing its content location.")
    return records


def _verify_file_digest(expected_hash, expected_size, path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as content:
        while chunk := content.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
    if size != expected_size or digest.hexdigest() != expected_hash:
        raise BackupError("A managed file does not match its recorded size or content hash.")
