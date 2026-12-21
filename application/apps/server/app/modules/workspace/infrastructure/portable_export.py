"""STORAGE-001.3: Streamed detached portable operator export (Decision 4.4).

Produces a self-contained, locally restorable EPMB encrypted archive with zero R2/KMS
dependencies while leaving the live hosted workspace untouched and keeping scratch usage
bounded to the SQLite snapshot only (O(1) inodes, <= 4 MiB RAM per streamed blob).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import struct
import zipfile
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.modules.files.infrastructure.cse_crypto import CseContext, decrypt_and_verify_full
from app.modules.files.infrastructure.evidence_keys import EvidenceKeyStore
from app.modules.files.infrastructure.r2_content_store import BlobProxyClientPort
from app.modules.files.infrastructure.schema_validation import (
    validate_file_data,
    validate_file_structure,
)
from app.modules.workspace.application.backup_models import BackupError
from app.modules.workspace.application.backup_policy import WorkspaceLockCoordinator
from app.modules.workspace.application.service import WorkspacePaths
from app.modules.workspace.domain.models import WORKSPACE_FORMAT_VERSION
from app.modules.workspace.infrastructure.encrypted_archive import (
    APPLICATION_VERSION,
    ARCHIVE_FORMAT_VERSION,
    ARCHIVE_MAGIC,
    CHUNK_SIZE,
    ArchiveContents,
    _derive_key,
    _decode_nonce,
    _serialize_header,
    decrypt_archive_to_zip,
    inspect_payload_zip,
    make_header,
    require_passphrase,
)
from app.platform.product_migrations import build_file_link_policy_registry, current_revision
from app.platform.sqlite_engine import create_sqlite_engine

SQLITE_SNAPSHOT_MAX_BYTES = 320 * 1024 * 1024
SQLITE_SNAPSHOT_MIN_INODES = 3


class PortableExportError(BackupError):
    """Raised when a streamed detached portable export cannot complete safely."""


@dataclass(frozen=True)
class ScratchHeadroom:
    available_bytes: int
    available_inodes: int


@dataclass(frozen=True)
class PortableExportConfig:
    workspace_root: Path
    scratch_dir: Path
    export_spool_dir: Path
    blob_proxy: BlobProxyClientPort | None = None
    key_store: EvidenceKeyStore | None = None
    cse_context: CseContext | None = None
    policy_registry: Mapping[str, object] | None = None
    headroom_probe: Callable[[Path], ScratchHeadroom] | None = None


@dataclass(frozen=True)
class PortableExportResult:
    export_id: str
    archive_path: Path
    archive_contents: ArchiveContents
    rewritten_r2_records: int
    exported_blobs: int


@dataclass(frozen=True)
class _RetainedBlobRow:
    storage_provider: str
    content_sha256: str
    size_bytes: int


def _default_headroom_probe(path: Path) -> ScratchHeadroom:
    stat = os.statvfs(path)
    return ScratchHeadroom(
        available_bytes=int(stat.f_bavail * stat.f_frsize),
        available_inodes=int(stat.f_favail),
    )


def _check_scratch_headroom(config: PortableExportConfig, db_size_bytes: int) -> None:
    probe = config.headroom_probe or _default_headroom_probe
    headroom = probe(config.scratch_dir)
    required_bytes = min(
        max(db_size_bytes + 4 * 1024 * 1024, 1024 * 1024), SQLITE_SNAPSHOT_MAX_BYTES
    )
    if db_size_bytes > SQLITE_SNAPSHOT_MAX_BYTES:
        raise PortableExportError(
            "Workspace SQLite database exceeds the 320 MiB scratch snapshot ceiling."
        )
    if (
        headroom.available_bytes < required_bytes
        or headroom.available_inodes < SQLITE_SNAPSHOT_MIN_INODES
    ):
        raise PortableExportError(
            "Insufficient scratch recovery-lane headroom for detached SQLite export snapshot."
        )


def _snapshot_sqlite(source_db: Path, detached_db: Path) -> None:
    detached_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(source_db.as_uri() + "?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(detached_db)) as dst,
    ):
        src.backup(dst)
        dst.commit()
    os.chmod(detached_db, 0o600)


def _rewrite_detached_db_to_local(
    detached_db: Path,
    *,
    verified_at_iso: str,
    policy_registry: Mapping[str, object],
) -> tuple[int, list[_RetainedBlobRow]]:
    """Fail closed if any retained file is unavailable; rewrite 'r2' rows to 'local'."""
    with closing(sqlite3.connect(detached_db)) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM main.sqlite_master "
                "WHERE type='table' AND name IN ('file_records', 'file_content_locations')"
            ).fetchall()
        }
        if tables != {"file_records", "file_content_locations"}:
            return 0, []
        rows = conn.execute(
            "SELECT r.id, l.storage_provider, l.storage_state, r.content_sha256, r.size_bytes "
            "FROM main.file_records r "
            "JOIN main.file_content_locations l ON l.file_id = r.id "
            "ORDER BY r.content_sha256, r.id"
        ).fetchall()
        distinct_blobs: dict[str, _RetainedBlobRow] = {}
        r2_ids: list[tuple[str, str]] = []
        for fid, provider, state, sha, size in rows:
            if state != "available":
                raise PortableExportError(
                    f"Portable export refused: retained file {fid} has storage_state={state!r}."
                )
            if provider == "r2":
                r2_ids.append((str(fid), str(sha)))
            if str(sha) not in distinct_blobs:
                distinct_blobs[str(sha)] = _RetainedBlobRow(
                    storage_provider=str(provider),
                    content_sha256=str(sha),
                    size_bytes=int(size),
                )
        if r2_ids:
            conn.execute("BEGIN IMMEDIATE")
            for fid, sha in r2_ids:
                conn.execute(
                    "UPDATE file_content_locations SET "
                    "storage_provider = 'local', "
                    "local_relative_path = ?, "
                    "r2_object_key = NULL, "
                    "encryption_format = NULL, "
                    "kek_id = NULL, "
                    "storage_state = 'available', "
                    "integrity_check_state = 'verified', "
                    "verified_at = ? "
                    "WHERE file_id = ?",
                    (f"managed/{sha}", verified_at_iso, fid),
                )
            conn.commit()
    _validate_detached_file_schema(detached_db, policy_registry)
    return len(r2_ids), [distinct_blobs[sha] for sha in sorted(distinct_blobs)]


def _validate_detached_file_schema(
    detached_db: Path, policy_registry: Mapping[str, object]
) -> None:
    engine = create_sqlite_engine(detached_db)
    try:
        with engine.connect() as conn:
            validate_file_structure(conn)
            validate_file_data(conn, policy_registry)
    except Exception as error:
        raise PortableExportError(
            f"Rewritten export database failed validation: {error}"
        ) from error
    finally:
        engine.dispose()


def _stream_file_into_zip(
    package: zipfile.ZipFile, source_path: Path, archive_path: str
) -> dict[str, Any]:
    hasher = hashlib.sha256()
    byte_size = 0
    info = zipfile.ZipInfo(archive_path)
    info.compress_type = zipfile.ZIP_DEFLATED
    with source_path.open("rb") as src, package.open(info, "w") as dst:
        while chunk := src.read(CHUNK_SIZE):
            dst.write(chunk)
            hasher.update(chunk)
            byte_size += len(chunk)
    return {"path": archive_path, "sha256": hasher.hexdigest(), "bytes": byte_size}


def _stream_blob_into_zip(
    package: zipfile.ZipFile,
    blob: _RetainedBlobRow,
    config: PortableExportConfig,
    workspace_paths: WorkspacePaths,
) -> dict[str, Any]:
    archive_path = f"workspace/files/managed/{blob.content_sha256}"
    info = zipfile.ZipInfo(archive_path)
    info.compress_type = zipfile.ZIP_DEFLATED
    hasher = hashlib.sha256()
    written = 0
    if blob.storage_provider == "r2":
        if config.blob_proxy is None or config.key_store is None or config.cse_context is None:
            raise PortableExportError(
                "R2 portable export requires blob proxy, key store, and context."
            )
        _, encrypted_stream = config.blob_proxy.get_blob_stream(blob.content_sha256)
        with package.open(info, "w") as dst:
            for plaintext_chunk in decrypt_and_verify_full(
                encrypted_stream,
                context=config.cse_context,
                kek_resolver=config.key_store.unwrap_key,
                expected_sha256_hex=blob.content_sha256,
                expected_plaintext_bytes=blob.size_bytes,
            ):
                dst.write(plaintext_chunk)
                hasher.update(plaintext_chunk)
                written += len(plaintext_chunk)
    else:
        local_path = workspace_paths.files / "managed" / blob.content_sha256
        if local_path.is_symlink() or not local_path.is_file():
            raise PortableExportError(f"Local retained blob missing: {blob.content_sha256}")
        with local_path.open("rb") as src, package.open(info, "w") as dst:
            while chunk := src.read(CHUNK_SIZE):
                dst.write(chunk)
                hasher.update(chunk)
                written += len(chunk)
    if written != blob.size_bytes or hasher.hexdigest() != blob.content_sha256:
        raise PortableExportError(f"Exported blob integrity mismatch: {blob.content_sha256}")
    return {"path": archive_path, "sha256": blob.content_sha256, "bytes": written}


def _encrypt_zip_to_spool(
    zip_path: Path,
    spool_archive_path: Path,
    header: dict[str, Any],
    passphrase: str,
) -> None:
    passphrase_bytes = require_passphrase(passphrase)
    header_bytes = _serialize_header(header)
    key = _derive_key(passphrase_bytes, header)
    nonce = _decode_nonce(header)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(header_bytes)
    with spool_archive_path.open("wb") as dst, zip_path.open("rb") as src:
        dst.write(ARCHIVE_MAGIC)
        dst.write(struct.pack(">I", len(header_bytes)))
        dst.write(header_bytes)
        while chunk := src.read(CHUNK_SIZE):
            dst.write(encryptor.update(chunk))
        dst.write(encryptor.finalize())
        dst.write(encryptor.tag)
        dst.flush()
        os.fsync(dst.fileno())
    os.chmod(spool_archive_path, 0o600)


def _stream_validate_export_archive(
    spool_archive_path: Path,
    passphrase: str,
    validation_dir: Path,
    policy_registry: Mapping[str, object],
) -> ArchiveContents:
    """Validate encrypted archive in O(1) scratch inodes without extracting evidence blobs."""
    val_zip = validation_dir / "validate.zip"
    val_db = validation_dir / "validate-db.sqlite"
    try:
        header = decrypt_archive_to_zip(spool_archive_path, passphrase, val_zip)
        contents = inspect_payload_zip(val_zip, header)
        with zipfile.ZipFile(val_zip) as package:
            with (
                package.open("workspace/database/property-management.sqlite") as src,
                val_db.open("wb") as dst,
            ):
                while chunk := src.read(CHUNK_SIZE):
                    dst.write(chunk)
        with closing(sqlite3.connect(val_db.as_uri() + "?mode=ro", uri=True)) as conn:
            check = conn.execute("PRAGMA integrity_check").fetchone()
            if not check or check[0] != "ok":
                raise PortableExportError("Validated export SQLite failed integrity_check.")
        _validate_detached_file_schema(val_db, policy_registry)
        return contents
    finally:
        val_zip.unlink(missing_ok=True)
        val_db.unlink(missing_ok=True)


def _publish_archive(spool_archive_path: Path, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        raise PortableExportError("Refusing to overwrite an existing export archive.")
    try:
        os.link(spool_archive_path, output_path)
        spool_archive_path.unlink(missing_ok=True)
    except OSError:
        # Cross-device publish: copy to hidden temp next to output, fsync, atomic link.
        hidden = output_path.parent / f".{output_path.name}.{uuid4().hex}.tmp"
        try:
            shutil.copy2(spool_archive_path, hidden)
            os.chmod(hidden, 0o600)
            os.link(hidden, output_path)
            hidden.unlink(missing_ok=True)
            spool_archive_path.unlink(missing_ok=True)
        except Exception:
            hidden.unlink(missing_ok=True)
            raise


class StreamedPortableExporter:
    """Executes Decision 4.4 streamed detached portable exports with zero R2/KMS restore deps."""

    def __init__(self, config: PortableExportConfig) -> None:
        self.config = config
        self.paths = WorkspacePaths(root=config.workspace_root)
        self.locks = WorkspaceLockCoordinator(self.paths)

    def export(
        self,
        passphrase: str,
        output_path: Path,
        *,
        on_blob_streamed: Callable[[str], None] | None = None,
    ) -> PortableExportResult:
        require_passphrase(passphrase)
        export_id = str(uuid4())
        policy_registry = (
            self.config.policy_registry
            if self.config.policy_registry is not None
            else build_file_link_policy_registry().as_mapping()
        )
        scratch_job_dir = self.config.scratch_dir / f"export-{export_id}"
        spool_zip_path = self.config.export_spool_dir / f"{export_id}.payload.zip.tmp"
        spool_archive_path = self.config.export_spool_dir / f"{export_id}.epm-export.tmp"
        validation_dir = self.config.export_spool_dir / f".validate-{export_id}"

        with self.locks.operation():
            try:
                self.config.export_spool_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                manifest_data = json.loads(self.paths.manifest.read_text(encoding="utf-8"))
                workspace_id = str(manifest_data["workspaceId"])
                db_size = self.paths.database.stat().st_size
                _check_scratch_headroom(self.config, db_size)

                detached_db = scratch_job_dir / "property-management.sqlite"
                _snapshot_sqlite(self.paths.database, detached_db)
                verified_at_iso = datetime.now(UTC).isoformat()
                rewritten_count, distinct_blobs = _rewrite_detached_db_to_local(
                    detached_db,
                    verified_at_iso=verified_at_iso,
                    policy_registry=policy_registry,
                )

                self._build_streamed_zip(
                    spool_zip_path,
                    detached_db=detached_db,
                    distinct_blobs=distinct_blobs,
                    workspace_id=workspace_id,
                    on_blob_streamed=on_blob_streamed,
                )
                header = make_header(workspace_id=workspace_id, package_type="export")
                _encrypt_zip_to_spool(spool_zip_path, spool_archive_path, header, passphrase)
                spool_zip_path.unlink(missing_ok=True)

                validation_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                contents = _stream_validate_export_archive(
                    spool_archive_path, passphrase, validation_dir, policy_registry
                )
                _publish_archive(spool_archive_path, output_path)
                return PortableExportResult(
                    export_id=export_id,
                    archive_path=output_path,
                    archive_contents=contents,
                    rewritten_r2_records=rewritten_count,
                    exported_blobs=len(distinct_blobs),
                )
            except PortableExportError:
                raise
            except Exception as error:
                raise PortableExportError(f"Portable export failed: {error}") from error
            finally:
                spool_zip_path.unlink(missing_ok=True)
                spool_archive_path.unlink(missing_ok=True)
                shutil.rmtree(validation_dir, ignore_errors=True)
                shutil.rmtree(scratch_job_dir, ignore_errors=True)

    def _build_streamed_zip(
        self,
        spool_zip_path: Path,
        *,
        detached_db: Path,
        distinct_blobs: list[_RetainedBlobRow],
        workspace_id: str,
        on_blob_streamed: Callable[[str], None] | None,
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        with zipfile.ZipFile(
            spool_zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as package:
            entries.append(
                _stream_file_into_zip(package, self.paths.manifest, "workspace/workspace.json")
            )
            entries.append(
                _stream_file_into_zip(
                    package, detached_db, "workspace/database/property-management.sqlite"
                )
            )
            for blob in distinct_blobs:
                entries.append(_stream_blob_into_zip(package, blob, self.config, self.paths))
                if on_blob_streamed is not None:
                    on_blob_streamed(blob.content_sha256)
            entries.sort(key=lambda item: item["path"])
            package_manifest = {
                "applicationVersion": APPLICATION_VERSION,
                "credentialsExcluded": True,
                "createdAt": datetime.now(UTC).isoformat(),
                "databaseSchemaRevision": current_revision(),
                "files": entries,
                "liveJournalFilesExcluded": True,
                "packageFormatVersion": ARCHIVE_FORMAT_VERSION,
                "packageType": "export",
                "sourceWorkspaceId": workspace_id,
                "workspaceFormatVersion": WORKSPACE_FORMAT_VERSION,
            }
            manifest_bytes = (json.dumps(package_manifest, indent=2, sort_keys=True) + "\n").encode(
                "utf-8"
            )
            package.writestr("backup-manifest.json", manifest_bytes)
        return entries
