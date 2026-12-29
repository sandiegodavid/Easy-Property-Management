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
    RESERVED_RELEASE_NAMES,
    TAG_RE,
    assert_not_symlinked,
    fsync_directory,
    reject_secret_keys,
)

SOURCE_DATE_EPOCH = 1704067200
MAX_BUNDLE_MEMBER_BYTES = 64 * 1024 * 1024
MAX_BUNDLE_TOTAL_BYTES = 128 * 1024 * 1024
MAX_BUNDLE_MEMBERS = 5000
PRIVATE_KEY_RE = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
ALLOWED_FILE_MODES = frozenset({0o644, 0o755})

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


class HostBundleError(RuntimeError):
    """Raised when building or verifying a hosted release bundle fails closed."""


def _validate_bundle_relpath(raw: str) -> str:
    if not raw or "\\" in raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise ValueError(f"Unsafe or non-canonical bundle path: {raw!r}")
    path = PurePosixPath(raw)
    if (
        path.is_absolute()
        or str(path) != raw
        or any(part.startswith(".") or part == "__pycache__" for part in path.parts)
    ):
        raise ValueError(f"Unsafe or non-canonical bundle path: {raw!r}")
    return raw


def _mode_to_str(mode: int) -> Literal["0644", "0755"]:
    if mode == 0o755:
        return "0755"
    if mode == 0o644:
        return "0644"
    raise HostBundleError(f"Unsupported file permission mode: {oct(mode)}")


def _expected_mode_for_path(relpath: str) -> Literal["0644", "0755"]:
    if relpath.startswith("gcp/") and relpath.removeprefix("gcp/") in EXECUTABLE_GCP_FILES:
        return "0755"
    if relpath == "scripts/pilot0_release_cleanup.py":
        return "0755"
    return "0644"


def _required_exact_paths() -> set[str]:
    required = {
        "app/__init__.py",
        "alembic.ini",
        "database/hosted_ddl.py",
        "demo/dataset.json",
        "demo/seed.py",
        "dependencies.lock",
        "scripts/pilot0_release_cleanup.py",
        *(f"gcp/{name}" for name in ALLOWED_GCP_FILES),
    }
    for store, dirname in STORE_MIGRATION_DIRS.items():
        required.add(f"database/{dirname}/env.py")
        if store != "business":
            required.add(f"database/{dirname}/alembic.ini")
    return required


def _check_required_bundle_paths(path_set: set[str]) -> None:
    missing = sorted(_required_exact_paths() - path_set)
    if missing:
        raise ValueError(f"Host bundle missing required files: {missing}")
    for store, dirname in STORE_MIGRATION_DIRS.items():
        prefix = f"database/{dirname}/versions/"
        if not any(p.startswith(prefix) and p.endswith(".py") for p in path_set):
            raise ValueError(f"Host bundle missing migration revision for store {store}")


def _check_no_prefix_collisions(paths: list[str]) -> None:
    path_set = set(paths)
    for relpath in paths:
        parts = PurePosixPath(relpath).parts
        for idx in range(1, len(parts)):
            ancestor = "/".join(parts[:idx])
            if ancestor in path_set:
                raise ValueError(f"File/directory path collision in bundle: {ancestor!r}")


class BundleFileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Annotated[str, Field(min_length=1, max_length=512)]
    sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]
    size_bytes: Annotated[int, Field(ge=0, le=MAX_BUNDLE_MEMBER_BYTES)]
    mode: Literal["0644", "0755"] = "0644"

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
    files: Annotated[
        tuple[BundleFileEntry, ...], Field(min_length=1, max_length=MAX_BUNDLE_MEMBERS)
    ]

    @field_validator("release_tag")
    @classmethod
    def _reject_reserved_tag(cls, value: str) -> str:
        if value in RESERVED_RELEASE_NAMES:
            raise ValueError(f"Reserved release_tag is forbidden: {value!r}")
        return value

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
        _check_no_prefix_collisions(paths)
        _check_required_bundle_paths(set(paths))
        by_path = {entry.path: entry for entry in self.files}
        if by_path["dependencies.lock"].sha256 != self.python_lock_sha256:
            raise ValueError("manifest python_lock_sha256 does not match dependencies.lock entry")
        if by_path["demo/dataset.json"].sha256 != self.seed_dataset_sha256:
            raise ValueError("manifest seed_dataset_sha256 does not match demo/dataset.json entry")
        for entry in self.files:
            expected_mode = _expected_mode_for_path(entry.path)
            if entry.mode != expected_mode:
                raise ValueError(
                    f"Unexpected mode {entry.mode} for {entry.path} (expected {expected_mode})"
                )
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


def read_regular_bytes(path: Path, *, max_bytes: int = MAX_BUNDLE_MEMBER_BYTES) -> bytes:
    assert_not_symlinked(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise HostBundleError(f"Cannot safely read {path}: {exc}") from exc
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise HostBundleError(f"Not a regular file: {path}")
        if info.st_size > max_bytes:
            raise HostBundleError(f"File exceeds size cap ({info.st_size} bytes): {path}")
        data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise HostBundleError(f"File grew past size cap ({max_bytes} bytes): {path}")
        return data


_read_regular_bytes = read_regular_bytes


def _audit_no_private_key(relpath: str, data: bytes) -> None:
    if PRIVATE_KEY_RE.search(data):
        raise HostBundleError(f"Private key material forbidden in host bundle: {relpath}")


def _collect_app_files(app_dir: Path) -> dict[str, tuple[bytes, int]]:
    source_root = app_dir / "apps" / "server" / "app"
    assert_not_symlinked(source_root)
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
            collected[bundle_path] = (_read_regular_bytes(path), 0o644)
    if "app/__init__.py" not in collected:
        raise HostBundleError("Server app package missing app/__init__.py")
    return collected


def _collect_database_files(app_dir: Path) -> dict[str, tuple[bytes, int]]:
    db_root = app_dir / "database"
    assert_not_symlinked(db_root)
    collected: dict[str, tuple[bytes, int]] = {
        "alembic.ini": (_read_regular_bytes(app_dir / "alembic.ini"), 0o644),
        "database/hosted_ddl.py": (_read_regular_bytes(db_root / "hosted_ddl.py"), 0o644),
    }
    for store, dirname in STORE_MIGRATION_DIRS.items():
        store_dir = db_root / dirname
        assert_not_symlinked(store_dir)
        if not store_dir.is_dir():
            raise HostBundleError(f"Missing migration directory for store {store}: {store_dir}")
        if store != "business":
            collected[f"database/{dirname}/alembic.ini"] = (
                _read_regular_bytes(store_dir / "alembic.ini"),
                0o644,
            )
        collected[f"database/{dirname}/env.py"] = (_read_regular_bytes(store_dir / "env.py"), 0o644)
        versions_dir = store_dir / "versions"
        assert_not_symlinked(versions_dir)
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
        collected[rel] = (_read_regular_bytes(gcp_root / name), mode)
    dataset_bytes = _read_regular_bytes(demo_root / "dataset.json")
    seed_bytes = _read_regular_bytes(demo_root / "seed.py")
    lock_bytes = _read_regular_bytes(lock_file)
    collected["demo/dataset.json"] = (dataset_bytes, 0o644)
    collected["demo/seed.py"] = (seed_bytes, 0o644)
    collected["dependencies.lock"] = (lock_bytes, 0o644)
    collected["scripts/pilot0_release_cleanup.py"] = (
        _read_regular_bytes(app_dir / "scripts" / "pilot0_release_cleanup.py"),
        0o755,
    )
    return collected, sha256(lock_bytes).hexdigest(), sha256(dataset_bytes).hexdigest()


def _write_deterministic_tar_gz(output_archive: Path, entries: dict[str, tuple[bytes, int]]) -> str:
    assert_not_symlinked(output_archive)
    output_archive.parent.mkdir(parents=True, exist_ok=True)
    assert_not_symlinked(output_archive)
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
        fsync_directory(output_archive.parent)
        return digest_hex
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def build_host_bundle(spec: HostBundleBuildSpec) -> BuiltHostBundle:
    """Build a deterministic pre-merged host bundle archive containing app, all 6 stores, gcp, demo."""
    if not TAG_RE.fullmatch(spec.release_tag) or spec.release_tag in RESERVED_RELEASE_NAMES:
        raise HostBundleError(f"Invalid release_tag: {spec.release_tag!r}")
    assert_not_symlinked(spec.output_archive)
    entries: dict[str, tuple[bytes, int]] = {}
    entries.update(_collect_app_files(spec.application_dir))
    entries.update(_collect_database_files(spec.application_dir))
    gcp_demo, lock_sha, dataset_sha = _collect_gcp_and_demo_files(
        spec.application_dir, spec.lock_file
    )
    entries.update(gcp_demo)
    for relpath, (data, _mode) in entries.items():
        _audit_no_private_key(relpath, data)

    file_entries = tuple(
        BundleFileEntry(
            path=relpath,
            sha256=sha256(data).hexdigest(),
            size_bytes=len(data),
            mode=_mode_to_str(mode),
        )
        for relpath, (data, mode) in sorted(entries.items())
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


def _validate_tar_member_mode(member: tarfile.TarInfo, relpath: str) -> str:
    if member.mode & ~0o777:
        raise HostBundleError(
            f"Special permission bits forbidden in archive ({oct(member.mode)}): {relpath}"
        )
    perm = member.mode & 0o777
    if perm & 0o022:
        raise HostBundleError(f"Group/world writable permission forbidden ({oct(perm)}): {relpath}")
    if member.isdir():
        return f"0{perm:03o}"
    if perm not in ALLOWED_FILE_MODES:
        raise HostBundleError(f"Disallowed file mode ({oct(perm)}) for {relpath}")
    return _mode_to_str(perm)


def _read_single_member(
    archive: tarfile.TarFile, member: tarfile.TarInfo, relpath: str, remaining_total: int
) -> bytes:
    if member.size < 0 or member.size > MAX_BUNDLE_MEMBER_BYTES:
        raise HostBundleError(f"Archive member size out of bounds ({member.size}): {relpath}")
    if member.size > remaining_total:
        raise HostBundleError(
            f"Archive total decompressed size exceeds {MAX_BUNDLE_TOTAL_BYTES} bytes at {relpath}"
        )
    extracted = archive.extractfile(member)
    if extracted is None:
        raise HostBundleError(f"Unreadable archive member: {relpath}")
    read_cap = min(MAX_BUNDLE_MEMBER_BYTES, remaining_total)
    data = extracted.read(read_cap + 1)
    if len(data) > read_cap or len(data) != member.size:
        raise HostBundleError(f"Archive member size mismatch or cap exceeded: {relpath}")
    _audit_no_private_key(relpath, data)
    return data


def _read_verified_archive_members(
    archive_bytes: bytes,
    *,
    max_total_bytes: int = MAX_BUNDLE_TOTAL_BYTES,
    max_members: int = MAX_BUNDLE_MEMBERS,
) -> dict[str, tuple[bytes, str]]:
    members_map: dict[str, tuple[bytes, str]] = {}
    total_bytes = 0
    seen_count = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as archive:
            for member in archive.getmembers():
                seen_count += 1
                if seen_count > max_members + 1:
                    raise HostBundleError(f"Archive member count exceeds limit ({max_members})")
                relpath = _validate_bundle_relpath(member.name)
                mode_str = _validate_tar_member_mode(member, relpath)
                if member.isdir():
                    continue
                if not member.isreg():
                    raise HostBundleError(
                        f"Unsupported non-regular tar entry (type={member.type!r}): {member.name}"
                    )
                if relpath in members_map:
                    raise HostBundleError(f"Duplicate archive entry: {relpath}")
                data = _read_single_member(archive, member, relpath, max_total_bytes - total_bytes)
                total_bytes += len(data)
                members_map[relpath] = (data, mode_str)
    except HostBundleError:
        raise
    except (tarfile.TarError, gzip.BadGzipFile, OSError, ValueError) as exc:
        raise HostBundleError(f"Invalid host bundle archive: {exc}") from exc
    return members_map


def parse_bundle_manifest(raw_manifest: bytes) -> BundleManifest:
    def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise HostBundleError(f"Duplicate JSON key in bundle-manifest.json: {key!r}")
            result[key] = value
        return result

    try:
        parsed = json.loads(raw_manifest.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
        reject_secret_keys(parsed)
        return BundleManifest.model_validate(parsed)
    except HostBundleError:
        raise
    except Exception as exc:
        raise HostBundleError(f"Invalid bundle-manifest.json: {exc}") from exc


_parse_bundle_manifest = parse_bundle_manifest


def _verify_manifest_matches_members(
    manifest: BundleManifest, members_map: dict[str, tuple[bytes, str]]
) -> None:
    expected = {entry.path: entry for entry in manifest.files}
    actual_paths = set(members_map) - {"bundle-manifest.json"}
    missing = sorted(set(expected) - actual_paths)
    extra = sorted(actual_paths - set(expected))
    if missing or extra:
        raise HostBundleError(f"Bundle inventory mismatch (missing={missing}, extra={extra})")
    for relpath, entry in expected.items():
        data, mode_str = members_map[relpath]
        if len(data) != entry.size_bytes or sha256(data).hexdigest() != entry.sha256:
            raise HostBundleError(f"Checksum or size mismatch for {relpath}")
        if mode_str != entry.mode:
            raise HostBundleError(
                f"Mode mismatch for {relpath}: archive has {mode_str}, manifest has {entry.mode}"
            )
    lock_data = members_map["dependencies.lock"][0]
    if sha256(lock_data).hexdigest() != manifest.python_lock_sha256:
        raise HostBundleError("dependencies.lock does not match python_lock_sha256")
    dataset_data = members_map["demo/dataset.json"][0]
    if sha256(dataset_data).hexdigest() != manifest.seed_dataset_sha256:
        raise HostBundleError("demo/dataset.json does not match seed_dataset_sha256")


def verify_host_bundle_archive_members(
    archive_path: Path,
    *,
    expected_sha256: str | None = None,
    max_total_bytes: int = MAX_BUNDLE_TOTAL_BYTES,
    max_members: int = MAX_BUNDLE_MEMBERS,
) -> tuple[BundleManifest, dict[str, tuple[bytes, str]]]:
    """Strictly verify archive checksum, tar member safety, modes, manifest, and return members."""
    archive_bytes = _read_regular_bytes(archive_path, max_bytes=max_total_bytes)
    actual_sha = sha256(archive_bytes).hexdigest()
    if expected_sha256 is not None:
        want = expected_sha256.strip().lower().removeprefix("sha256:")
        if not HEX64_RE.fullmatch(want) or actual_sha != want:
            raise HostBundleError(
                f"Host bundle SHA-256 mismatch: expected {want}, got {actual_sha}"
            )
    members_map = _read_verified_archive_members(
        archive_bytes, max_total_bytes=max_total_bytes, max_members=max_members
    )
    manifest_entry = members_map.get("bundle-manifest.json")
    if manifest_entry is None:
        raise HostBundleError("Host bundle missing bundle-manifest.json")
    manifest = _parse_bundle_manifest(manifest_entry[0])
    _verify_manifest_matches_members(manifest, members_map)
    return manifest, members_map


def verify_host_bundle_archive(
    archive_path: Path,
    *,
    expected_sha256: str | None = None,
    max_total_bytes: int = MAX_BUNDLE_TOTAL_BYTES,
    max_members: int = MAX_BUNDLE_MEMBERS,
) -> BundleManifest:
    """Strictly verify archive checksum, tar member safety, modes, manifest inventory, and hashes."""
    manifest, _members = verify_host_bundle_archive_members(
        archive_path,
        expected_sha256=expected_sha256,
        max_total_bytes=max_total_bytes,
        max_members=max_members,
    )
    return manifest
