"""Deterministic pre-merged host bundle packaging and fail-closed archive verification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import gzip
from hashlib import sha256
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
import tempfile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.host_agent.infrastructure.release_manifest import (
    HEX64_RE,
    TAG_RE,
    _assert_not_symlinked,
    _fsync_directory,
)

SOURCE_DATE_EPOCH = 1704067200
MAX_BUNDLE_MEMBER_BYTES = 64 * 1024 * 1024
PRIVATE_KEY_RE = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")

ALL_HOSTED_STORES: tuple[str, ...] = (
    "admin",
    "admin-recovery",
    "business",
    "host-inventory",
    "hosted-access",
    "recovery",
)

STORE_MIGRATION_DIRS: dict[str, str] = {
    "admin": "admin-migrations",
    "admin-recovery": "admin-recovery-migrations",
    "business": "sqlite-migrations",
    "host-inventory": "host-inventory-migrations",
    "hosted-access": "hosted-access-migrations",
    "recovery": "recovery-migrations",
}

ALLOWED_GCP_FILES: tuple[str, ...] = (
    "candidate_onboarding.py",
    "candidate_protection.py",
    "capacity_observer.py",
    "install_services.py",
    "launch_operator.py",
    "operator_backup_runner.py",
    "pilot0-operator-defaults.json",
    "run_identity.py",
)

EXECUTABLE_GCP_FILES: frozenset[str] = frozenset(
    {
        "candidate_onboarding.py",
        "operator_backup_runner.py",
    }
)

SKIPPED_APP_DIRS: frozenset[str] = frozenset(
    {
        "tests",
        "__pycache__",
        "web_build",
        "admin_build",
        "central_build",
    }
)

SKIPPED_APP_FILES: frozenset[str] = frozenset(
    {
        "quota_actor.py",
        "project_quota_qualification.py",
    }
)

FORBIDDEN_MEMBER_PARTS: frozenset[str] = frozenset({".DS_Store", "__pycache__"})


class HostBundleError(RuntimeError):
    """Raised when building or verifying a hosted release bundle fails closed."""


def _validate_bundle_relpath(raw: str) -> str:
    path = PurePosixPath(raw)
    if (
        not raw
        or path.is_absolute()
        or str(path) != raw
        or "\\" in raw
        or any(part in {"..", "."} for part in path.parts)
        or any(part.startswith("._") or part in FORBIDDEN_MEMBER_PARTS for part in path.parts)
    ):
        raise ValueError(f"Unsafe or non-canonical bundle path: {raw!r}")
    return raw


class BundleFileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Annotated[str, Field(min_length=1, max_length=512)]
    sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]
    size_bytes: Annotated[int, Field(ge=0, le=MAX_BUNDLE_MEMBER_BYTES)]

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        return _validate_bundle_relpath(value)


class BundleManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    release_tag: Annotated[str, Field(pattern=TAG_RE.pattern)]
    created_at: Annotated[str, Field(min_length=10, max_length=64)]
    git_commit: Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")] | None = None
    python_lock_sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]
    seed_dataset_sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]
    included_stores: tuple[str, ...]
    files: tuple[BundleFileEntry, ...]

    @field_validator("created_at")
    @classmethod
    def _check_created_at(cls, value: str) -> str:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value

    @model_validator(mode="after")
    def _check_invariants(self) -> BundleManifest:
        if tuple(sorted(set(self.included_stores))) != ALL_HOSTED_STORES:
            raise ValueError(
                f"Host bundle must include all 6 stores {ALL_HOSTED_STORES}; "
                f"got {self.included_stores}"
            )
        paths = [entry.path for entry in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("Duplicate file entries in bundle-manifest.json")
        if "bundle-manifest.json" in paths:
            raise ValueError("bundle-manifest.json must not list itself")
        return self


@dataclass(frozen=True)
class HostBundleBuildSpec:
    application_dir: Path
    lock_file: Path
    output_archive: Path
    release_tag: str
    git_commit: str | None = None
    created_at: str | None = None


@dataclass(frozen=True)
class BuiltHostBundle:
    archive_path: Path
    sha256: str
    manifest: BundleManifest


def _read_regular_bytes(path: Path) -> bytes:
    _assert_not_symlinked(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise HostBundleError(f"Cannot safely read {path}: {exc}") from exc
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise HostBundleError(f"Not a regular file: {path}")
        if info.st_size > MAX_BUNDLE_MEMBER_BYTES:
            raise HostBundleError(f"File exceeds size cap ({info.st_size} bytes): {path}")
        return handle.read()


def _audit_no_private_key(relpath: str, data: bytes) -> None:
    if PRIVATE_KEY_RE.search(data):
        raise HostBundleError(f"Private key material forbidden in host bundle: {relpath}")


def _collect_app_files(app_dir: Path) -> dict[str, tuple[bytes, int]]:
    source_root = app_dir / "apps" / "server" / "app"
    _assert_not_symlinked(source_root)
    if not source_root.is_dir():
        raise HostBundleError(f"Missing server app directory: {source_root}")
    collected: dict[str, tuple[bytes, int]] = {}
    for path in sorted(source_root.rglob("*")):
        rel = path.relative_to(source_root)
        if any(part in SKIPPED_APP_DIRS for part in rel.parts):
            continue
        if path.name in SKIPPED_APP_FILES:
            continue
        if path.is_symlink():
            raise HostBundleError(f"Symlink forbidden inside server app tree: {path}")
        if path.is_file() and path.suffix == ".py":
            bundle_path = _validate_bundle_relpath("app/" + rel.as_posix())
            data = _read_regular_bytes(path)
            _audit_no_private_key(bundle_path, data)
            collected[bundle_path] = (data, 0o644)
    if "app/__init__.py" not in collected:
        raise HostBundleError("Server app package missing app/__init__.py")
    return collected


def _collect_database_files(app_dir: Path) -> dict[str, tuple[bytes, int]]:
    db_root = app_dir / "database"
    _assert_not_symlinked(db_root)
    collected: dict[str, tuple[bytes, int]] = {
        "alembic.ini": (_read_regular_bytes(app_dir / "alembic.ini"), 0o644),
        "database/hosted_ddl.py": (_read_regular_bytes(db_root / "hosted_ddl.py"), 0o644),
    }
    for store, dirname in STORE_MIGRATION_DIRS.items():
        store_dir = db_root / dirname
        _assert_not_symlinked(store_dir)
        if not store_dir.is_dir():
            raise HostBundleError(f"Missing migration directory for store {store}: {store_dir}")
        if store != "business":
            ini_rel = f"database/{dirname}/alembic.ini"
            collected[ini_rel] = (_read_regular_bytes(store_dir / "alembic.ini"), 0o644)
        env_rel = f"database/{dirname}/env.py"
        collected[env_rel] = (_read_regular_bytes(store_dir / "env.py"), 0o644)
        versions_dir = store_dir / "versions"
        versions = sorted(versions_dir.glob("*.py"))
        if not versions:
            raise HostBundleError(f"No migration revisions found for store {store}: {versions_dir}")
        for rev in versions:
            rel = _validate_bundle_relpath(f"database/{dirname}/versions/{rev.name}")
            collected[rel] = (_read_regular_bytes(rev), 0o644)
    return collected


def _collect_gcp_and_demo_files(
    app_dir: Path, lock_file: Path
) -> tuple[dict[str, tuple[bytes, int]], str, str]:
    gcp_root = app_dir / "deploy" / "hosted-mvp" / "gcp"
    demo_root = app_dir / "demo"
    collected: dict[str, tuple[bytes, int]] = {}
    for name in ALLOWED_GCP_FILES:
        mode = 0o755 if name in EXECUTABLE_GCP_FILES else 0o644
        rel = _validate_bundle_relpath(f"gcp/{name}")
        data = _read_regular_bytes(gcp_root / name)
        _audit_no_private_key(rel, data)
        collected[rel] = (data, mode)
    dataset_bytes = _read_regular_bytes(demo_root / "dataset.json")
    seed_bytes = _read_regular_bytes(demo_root / "seed.py")
    lock_bytes = _read_regular_bytes(lock_file)
    collected["demo/dataset.json"] = (dataset_bytes, 0o644)
    collected["demo/seed.py"] = (seed_bytes, 0o644)
    collected["dependencies.lock"] = (lock_bytes, 0o644)
    return collected, sha256(lock_bytes).hexdigest(), sha256(dataset_bytes).hexdigest()


def _write_deterministic_tar_gz(output_archive: Path, entries: dict[str, tuple[bytes, int]]) -> str:
    _assert_not_symlinked(output_archive)
    output_archive.parent.mkdir(parents=True, exist_ok=True)
    _assert_not_symlinked(output_archive)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{output_archive.name}.tmp.", dir=output_archive.parent
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as raw_handle:
            os.fchmod(raw_handle.fileno(), 0o644)
            with gzip.GzipFile(
                filename="", mode="wb", fileobj=raw_handle, mtime=SOURCE_DATE_EPOCH
            ) as gz_handle:
                with tarfile.open(
                    fileobj=gz_handle, mode="w", format=tarfile.PAX_FORMAT
                ) as archive:
                    for relpath in sorted(entries):
                        data, mode = entries[relpath]
                        info = tarfile.TarInfo(name=relpath)
                        info.size = len(data)
                        info.mode = mode
                        info.mtime = SOURCE_DATE_EPOCH
                        info.uid = 0
                        info.gid = 0
                        info.uname = "root"
                        info.gname = "root"
                        archive.addfile(info, io.BytesIO(data))
            raw_handle.flush()
            os.fsync(raw_handle.fileno())
        digest_hex = sha256(tmp_path.read_bytes()).hexdigest()
        os.replace(tmp_path, output_archive)
        _fsync_directory(output_archive.parent)
        return digest_hex
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def build_host_bundle(spec: HostBundleBuildSpec) -> BuiltHostBundle:
    """Build a deterministic pre-merged host bundle archive containing app, all 6 stores, gcp, demo."""
    if not TAG_RE.fullmatch(spec.release_tag):
        raise HostBundleError(f"Invalid release_tag: {spec.release_tag!r}")
    _assert_not_symlinked(spec.output_archive)
    entries: dict[str, tuple[bytes, int]] = {}
    entries.update(_collect_app_files(spec.application_dir))
    entries.update(_collect_database_files(spec.application_dir))
    gcp_demo, lock_sha, dataset_sha = _collect_gcp_and_demo_files(
        spec.application_dir, spec.lock_file
    )
    entries.update(gcp_demo)

    file_entries = tuple(
        BundleFileEntry(path=relpath, sha256=sha256(data).hexdigest(), size_bytes=len(data))
        for relpath, (data, _mode) in sorted(entries.items())
    )
    created = spec.created_at or datetime.fromtimestamp(SOURCE_DATE_EPOCH, UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    manifest = BundleManifest(
        release_tag=spec.release_tag,
        created_at=created,
        git_commit=spec.git_commit,
        python_lock_sha256=lock_sha,
        seed_dataset_sha256=dataset_sha,
        included_stores=ALL_HOSTED_STORES,
        files=file_entries,
    )
    manifest_bytes = (
        json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    entries["bundle-manifest.json"] = (manifest_bytes, 0o644)
    archive_sha = _write_deterministic_tar_gz(spec.output_archive, entries)
    return BuiltHostBundle(archive_path=spec.output_archive, sha256=archive_sha, manifest=manifest)


def _read_verified_archive_members(archive_bytes: bytes) -> dict[str, bytes]:
    members_map: dict[str, bytes] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
            for member in archive.getmembers():
                relpath = _validate_bundle_relpath(member.name)
                if member.isdir():
                    continue
                if not member.isreg():
                    raise HostBundleError(
                        f"Unsupported non-regular tar entry (type={member.type!r}): {member.name}"
                    )
                if relpath in members_map:
                    raise HostBundleError(f"Duplicate archive entry: {relpath}")
                if member.size > MAX_BUNDLE_MEMBER_BYTES:
                    raise HostBundleError(f"Archive member exceeds size cap: {relpath}")
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise HostBundleError(f"Unreadable archive member: {relpath}")
                data = extracted.read()
                _audit_no_private_key(relpath, data)
                members_map[relpath] = data
    except HostBundleError:
        raise
    except (tarfile.TarError, gzip.BadGzipFile, OSError, ValueError) as exc:
        raise HostBundleError(f"Invalid host bundle archive: {exc}") from exc
    return members_map


def _verify_manifest_matches_members(
    manifest: BundleManifest, members_map: dict[str, bytes]
) -> None:
    expected = {entry.path: entry for entry in manifest.files}
    actual_paths = set(members_map) - {"bundle-manifest.json"}
    missing = sorted(set(expected) - actual_paths)
    extra = sorted(actual_paths - set(expected))
    if missing or extra:
        raise HostBundleError(f"Bundle inventory mismatch (missing={missing}, extra={extra})")
    for relpath, entry in expected.items():
        data = members_map[relpath]
        if len(data) != entry.size_bytes or sha256(data).hexdigest() != entry.sha256:
            raise HostBundleError(f"Checksum or size mismatch for {relpath}")
    if "dependencies.lock" not in members_map or (
        sha256(members_map["dependencies.lock"]).hexdigest() != manifest.python_lock_sha256
    ):
        raise HostBundleError("dependencies.lock does not match python_lock_sha256")
    if "demo/dataset.json" not in members_map or (
        sha256(members_map["demo/dataset.json"]).hexdigest() != manifest.seed_dataset_sha256
    ):
        raise HostBundleError("demo/dataset.json does not match seed_dataset_sha256")


def verify_host_bundle_archive(
    archive_path: Path, *, expected_sha256: str | None = None
) -> BundleManifest:
    """Strictly verify archive checksum, tar member safety, manifest inventory, and hashes."""
    archive_bytes = _read_regular_bytes(archive_path)
    actual_sha = sha256(archive_bytes).hexdigest()
    if expected_sha256 is not None:
        want = expected_sha256.strip().lower().removeprefix("sha256:")
        if not HEX64_RE.fullmatch(want) or actual_sha != want:
            raise HostBundleError(
                f"Host bundle SHA-256 mismatch: expected {want}, got {actual_sha}"
            )
    members_map = _read_verified_archive_members(archive_bytes)
    raw_manifest = members_map.get("bundle-manifest.json")
    if raw_manifest is None:
        raise HostBundleError("Host bundle missing bundle-manifest.json")
    try:
        manifest = BundleManifest.model_validate_json(raw_manifest)
    except Exception as exc:
        raise HostBundleError(f"Invalid bundle-manifest.json: {exc}") from exc
    _verify_manifest_matches_members(manifest, members_map)
    return manifest
