"""Atomic versioned host-release staging (/opt/epm/releases/<tag>) and symlink activation."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile

from app.modules.host_agent.infrastructure.host_bundle import (
    MAX_BUNDLE_MEMBER_BYTES,
    BundleManifest,
    parse_bundle_manifest,
    verify_host_bundle_archive_members,
)
from app.modules.host_agent.infrastructure.release_manifest import (
    HEX64_RE,
    RESERVED_RELEASE_NAMES,
    TAG_RE,
    assert_not_symlinked,
    fsync_directory,
)

DEFAULT_RELEASES_ROOT = Path("/opt/epm/releases")
DEFAULT_VENVS_ROOT = Path("/opt/epm/venvs")
CURRENT_LINK_NAME = "current"
PREVIOUS_LINK_NAME = "previous"
STAGING_PREFIX = ".staging-"
MOUNTINFO_MIN_FIELDS = 5


class ReleaseStagingError(RuntimeError):
    """Raised when staging, verifying, activating, or pruning host releases fails closed."""


@dataclass(frozen=True)
class StagedHostRelease:
    release_tag: str
    release_dir: Path
    manifest: BundleManifest
    venv_dir: Path
    already_staged: bool


@dataclass(frozen=True)
class ActivationResult:
    release_tag: str
    current_link: Path
    previous_link: Path
    previous_tag: str | None
    changed: bool


@dataclass(frozen=True)
class ReleasePruneResult:
    protected_tags: tuple[str, ...]
    removed_tags: tuple[str, ...]
    removed_staging_dirs: tuple[str, ...]


def venv_dir_for_lock(python_lock_sha256: str, *, venvs_root: Path = DEFAULT_VENVS_ROOT) -> Path:
    """Return canonical lock-keyed venv path (/opt/epm/venvs/<lock[:12]>)."""
    norm = python_lock_sha256.strip().lower().removeprefix("sha256:")
    if not HEX64_RE.fullmatch(norm):
        raise ReleaseStagingError(f"Invalid python_lock_sha256: {python_lock_sha256!r}")
    assert_not_symlinked(venvs_root)
    return venvs_root / norm[:12]


def _validate_tag(tag: str) -> str:
    if not TAG_RE.fullmatch(tag) or tag in RESERVED_RELEASE_NAMES:
        raise ReleaseStagingError(f"Invalid or reserved release tag: {tag!r}")
    return tag


def _read_single_segment_link(link_path: Path) -> str | None:
    if not link_path.exists() and not link_path.is_symlink():
        return None
    if not link_path.is_symlink():
        raise ReleaseStagingError(f"Expected symlink at {link_path}, found non-symlink")
    raw_target = os.readlink(link_path)
    if (
        not raw_target
        or "/" in raw_target
        or "\\" in raw_target
        or raw_target in {".", ".."}
        or raw_target in RESERVED_RELEASE_NAMES
        or not TAG_RE.fullmatch(raw_target)
    ):
        raise ReleaseStagingError(
            f"Unsafe or non-canonical release symlink target at {link_path}: {raw_target!r}"
        )
    return raw_target


def _atomic_replace_symlink(releases_root: Path, link_name: str, target_tag: str) -> Path:
    _validate_tag(target_tag)
    assert_not_symlinked(releases_root)
    link_path = releases_root / link_name
    if link_path.exists() and not link_path.is_symlink():
        raise ReleaseStagingError(f"Refusing to replace non-symlink path: {link_path}")
    tmp_name = f".{link_name}.tmp.{os.getpid()}.{os.urandom(4).hex()}"
    tmp_link = releases_root / tmp_name
    try:
        os.symlink(target_tag, tmp_link)
        os.replace(tmp_link, link_path)
        fsync_directory(releases_root)
    except BaseException:
        tmp_link.unlink(missing_ok=True)
        raise
    return link_path


def _ensure_traversable_root(root: Path) -> None:
    """Create missing directories with explicit 0o755 (umask-safe) and verify root permissions."""
    assert_not_symlinked(root)
    missing: list[Path] = []
    cursor = root
    while not cursor.exists():
        if cursor.is_symlink():
            raise ReleaseStagingError(f"Symlink ancestor forbidden: {cursor}")
        missing.append(cursor)
        parent = cursor.parent
        if parent == cursor:
            break
        cursor = parent
    for directory in reversed(missing):
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
        fsync_directory(directory.parent)
    assert_not_symlinked(root)
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ReleaseStagingError(f"Releases root is not a directory: {root}")
    mode = stat.S_IMODE(info.st_mode)
    if mode & 0o022 or (mode & 0o555) != 0o555:
        raise ReleaseStagingError(
            f"Unsafe releases root permissions ({oct(mode)}) on {root}; expected traversable non-writable"
        )


def _ensure_safe_dir_chain(root: Path, rel_parent: PurePosixPath) -> None:
    current = root
    for part in rel_parent.parts:
        current = current / part
        if current.is_symlink():
            raise ReleaseStagingError(f"Symlink encountered during staging: {current}")
        if not current.exists():
            current.mkdir(mode=0o755)
            current.chmod(0o755)
        elif not current.is_dir():
            raise ReleaseStagingError(f"Non-directory encountered at {current}")


def _write_staged_file(root: Path, relpath: str, data: bytes, mode: int) -> None:
    rel = PurePosixPath(relpath)
    if rel.parent != PurePosixPath("."):
        _ensure_safe_dir_chain(root, rel.parent)
    target = root / rel
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags, mode)
    with os.fdopen(fd, "wb") as handle:
        os.fchmod(handle.fileno(), mode)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _read_regular_file_with_mode(
    path: Path, *, expected_mode: str, max_bytes: int = MAX_BUNDLE_MEMBER_BYTES
) -> bytes:
    """Single-FD O_NOFOLLOW read verifying regular file type, exact mode, and size cap."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ReleaseStagingError(f"Missing or unreadable staged file {path}: {exc}") from exc
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ReleaseStagingError(f"Non-regular staged file: {path}")
        actual_mode = f"0{stat.S_IMODE(info.st_mode):03o}"
        if actual_mode != expected_mode:
            raise ReleaseStagingError(
                f"Staged file mode mismatch for {path.name}: got {actual_mode}, expected {expected_mode}"
            )
        if info.st_size > max_bytes:
            raise ReleaseStagingError(f"Staged file exceeds size cap: {path}")
        data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ReleaseStagingError(f"Staged file grew past size cap: {path}")
        return data


def _verify_file_on_disk(
    release_dir: Path, relpath: str, expected_sha: str, expected_size: int, expected_mode: str
) -> None:
    file_path = release_dir / relpath
    data = _read_regular_file_with_mode(
        file_path, expected_mode=expected_mode, max_bytes=max(expected_size, 1)
    )
    if len(data) != expected_size or sha256(data).hexdigest() != expected_sha:
        raise ReleaseStagingError(f"Staged file checksum/size mismatch for {relpath}")


def _verify_dir_mode_0755(directory: Path) -> None:
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ReleaseStagingError(f"Expected directory at {directory}")
    if stat.S_IMODE(info.st_mode) != 0o755:
        raise ReleaseStagingError(
            f"Staged directory mode mismatch for {directory}: "
            f"got {oct(stat.S_IMODE(info.st_mode))}, expected 0o755"
        )


def _expected_dir_relpaths(expected_files: set[str]) -> set[str]:
    expected_dirs: set[str] = set()
    for relpath in expected_files:
        parent = PurePosixPath(relpath).parent
        while parent != PurePosixPath("."):
            expected_dirs.add(parent.as_posix())
            parent = parent.parent
    return expected_dirs


def _verify_staged_tree_entries(release_dir: Path, expected_files: set[str]) -> None:
    _verify_dir_mode_0755(release_dir)
    actual_files: set[str] = set()
    actual_dirs: set[str] = set()
    for path in sorted(release_dir.rglob("*")):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ReleaseStagingError(f"Unexpected symlink inside staged release: {path}")
        rel = path.relative_to(release_dir).as_posix()
        if stat.S_ISDIR(info.st_mode):
            _verify_dir_mode_0755(path)
            actual_dirs.add(rel)
        elif stat.S_ISREG(info.st_mode):
            actual_files.add(rel)
        else:
            raise ReleaseStagingError(f"Unexpected special file inside staged release: {path}")
    expected_dirs = _expected_dir_relpaths(expected_files)
    if actual_dirs != expected_dirs:
        raise ReleaseStagingError(
            f"Staged release directory drift in {release_dir} "
            f"(missing={sorted(expected_dirs - actual_dirs)}, "
            f"extra={sorted(actual_dirs - expected_dirs)})"
        )
    if actual_files != expected_files:
        raise ReleaseStagingError(
            f"Staged release inventory drift in {release_dir} "
            f"(missing={sorted(expected_files - actual_files)}, "
            f"extra={sorted(actual_files - expected_files)})"
        )


def _verify_release_dir_contents(release_dir: Path, *, expected_tag: str) -> BundleManifest:
    assert_not_symlinked(release_dir)
    if not release_dir.is_dir():
        raise ReleaseStagingError(f"Staged release directory missing: {release_dir}")
    raw_manifest = _read_regular_file_with_mode(
        release_dir / "bundle-manifest.json", expected_mode="0644"
    )
    manifest = parse_bundle_manifest(raw_manifest)
    if manifest.release_tag != expected_tag:
        raise ReleaseStagingError(
            f"Staged directory expected tag {expected_tag!r} does not match "
            f"bundle-manifest.json release_tag {manifest.release_tag!r}"
        )
    expected_files = {entry.path for entry in manifest.files} | {"bundle-manifest.json"}
    _verify_staged_tree_entries(release_dir, expected_files)
    for entry in manifest.files:
        _verify_file_on_disk(release_dir, entry.path, entry.sha256, entry.size_bytes, entry.mode)
    return manifest


def verify_staged_release_dir(release_dir: Path) -> BundleManifest:
    """Verify a staged /opt/epm/releases/<tag> directory on disk against its bundle-manifest.json."""
    _validate_tag(release_dir.name)
    return _verify_release_dir_contents(release_dir, expected_tag=release_dir.name)


def _write_verified_members_into(members_map: dict[str, tuple[bytes, str]], dest_dir: Path) -> None:
    created_dirs: set[Path] = {dest_dir}
    for relpath in sorted(members_map):
        data, mode_str = members_map[relpath]
        _write_staged_file(dest_dir, relpath, data, int(mode_str, 8))
        parent = (dest_dir / relpath).parent
        while parent != dest_dir and parent not in created_dirs:
            created_dirs.add(parent)
            parent = parent.parent
    for directory in sorted(created_dirs, key=lambda p: len(p.parts), reverse=True):
        fsync_directory(directory)


def stage_host_bundle(
    archive_path: Path,
    *,
    releases_root: Path = DEFAULT_RELEASES_ROOT,
    venvs_root: Path = DEFAULT_VENVS_ROOT,
    expected_sha256: str | None = None,
    expected_release_tag: str | None = None,
) -> StagedHostRelease:
    """Verify and atomically unpack a host bundle into /opt/epm/releases/<tag>."""
    assert_not_symlinked(releases_root)
    assert_not_symlinked(venvs_root)
    manifest, members_map = verify_host_bundle_archive_members(
        archive_path, expected_sha256=expected_sha256
    )
    _validate_tag(manifest.release_tag)
    if expected_release_tag is not None and manifest.release_tag != expected_release_tag:
        raise ReleaseStagingError(
            f"Bundle release_tag {manifest.release_tag!r} does not match expected "
            f"{expected_release_tag!r}"
        )
    _ensure_traversable_root(releases_root)
    target_dir = releases_root / manifest.release_tag
    venv_dir = venv_dir_for_lock(manifest.python_lock_sha256, venvs_root=venvs_root)

    if target_dir.is_symlink():
        raise ReleaseStagingError(f"Symlink target directory forbidden: {target_dir}")
    if target_dir.exists():
        existing = verify_staged_release_dir(target_dir)
        if existing != manifest:
            raise ReleaseStagingError(
                f"Existing staged release {target_dir} disagrees with bundle manifest"
            )
        return StagedHostRelease(
            release_tag=manifest.release_tag,
            release_dir=target_dir,
            manifest=existing,
            venv_dir=venv_dir,
            already_staged=True,
        )

    staging_dir = Path(
        tempfile.mkdtemp(prefix=f"{STAGING_PREFIX}{manifest.release_tag}-", dir=releases_root)
    )
    try:
        os.chmod(staging_dir, 0o755)
        _write_verified_members_into(members_map, staging_dir)
        verified = _verify_release_dir_contents(staging_dir, expected_tag=manifest.release_tag)
        if verified != manifest:
            raise ReleaseStagingError("Staged release manifest verification mismatch")
        os.rename(staging_dir, target_dir)
        fsync_directory(releases_root)
    except BaseException:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    return StagedHostRelease(
        release_tag=manifest.release_tag,
        release_dir=target_dir,
        manifest=manifest,
        venv_dir=venv_dir,
        already_staged=False,
    )


def _restore_previous_link(
    releases_root: Path, previous_link: Path, existing_previous: str | None
) -> None:
    try:
        if existing_previous is None:
            previous_link.unlink(missing_ok=True)
            fsync_directory(releases_root)
        else:
            _atomic_replace_symlink(releases_root, PREVIOUS_LINK_NAME, existing_previous)
    except OSError:
        pass


def activate_staged_release(
    release_tag: str, *, releases_root: Path = DEFAULT_RELEASES_ROOT
) -> ActivationResult:
    """Atomically flip /opt/epm/releases/current -> <release_tag>, preserving previous."""
    _validate_tag(release_tag)
    assert_not_symlinked(releases_root)
    current_link = releases_root / CURRENT_LINK_NAME
    previous_link = releases_root / PREVIOUS_LINK_NAME
    prior_tag = _read_single_segment_link(current_link)
    existing_previous = _read_single_segment_link(previous_link)

    verify_staged_release_dir(releases_root / release_tag)

    if prior_tag == release_tag:
        return ActivationResult(
            release_tag=release_tag,
            current_link=current_link,
            previous_link=previous_link,
            previous_tag=existing_previous,
            changed=False,
        )

    previous_updated = False
    if prior_tag is not None:
        _atomic_replace_symlink(releases_root, PREVIOUS_LINK_NAME, prior_tag)
        previous_updated = True
    try:
        _atomic_replace_symlink(releases_root, CURRENT_LINK_NAME, release_tag)
    except BaseException:
        if previous_updated:
            _restore_previous_link(releases_root, previous_link, existing_previous)
        raise
    return ActivationResult(
        release_tag=release_tag,
        current_link=current_link,
        previous_link=previous_link,
        previous_tag=prior_tag,
        changed=True,
    )


def rollback_staged_release(
    *, releases_root: Path = DEFAULT_RELEASES_ROOT, target_tag: str | None = None
) -> ActivationResult:
    """Atomically roll back /opt/epm/releases/current to previous or an explicit staged tag."""
    assert_not_symlinked(releases_root)
    if target_tag is None:
        resolved = _read_single_segment_link(releases_root / PREVIOUS_LINK_NAME)
        if resolved is None:
            raise ReleaseStagingError(
                f"No previous release symlink found at {releases_root / PREVIOUS_LINK_NAME}"
            )
        current_tag = _read_single_segment_link(releases_root / CURRENT_LINK_NAME)
        if resolved == current_tag:
            raise ReleaseStagingError(
                f"Cannot roll back: releases/previous and releases/current both point to {resolved!r}"
            )
    else:
        resolved = _validate_tag(target_tag)
    return activate_staged_release(resolved, releases_root=releases_root)


def _referenced_tags_in_processes(
    releases_root: Path, running_process_data: Iterable[bytes]
) -> set[str]:
    pattern = re.compile(
        re.escape(str(releases_root).encode("utf-8"))
        + rb"/((?:\.staging-)?[A-Za-z0-9][A-Za-z0-9._-]*)"
    )
    referenced: set[str] = set()
    for blob in running_process_data:
        for match in pattern.findall(blob):
            name = match.decode("utf-8", errors="ignore")
            if name and name not in RESERVED_RELEASE_NAMES:
                referenced.add(name)
    return referenced


def _assert_no_mount_under(target: Path) -> None:
    mountinfo = Path("/proc/self/mountinfo")
    if not mountinfo.is_file():
        return
    for line in mountinfo.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) < MOUNTINFO_MIN_FIELDS:
            continue
        mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), parts[4]))
        if mount.is_relative_to(target):
            raise ReleaseStagingError(f"Refusing to prune mountpoint inside {target}: {mount}")


def _assert_safe_prune_dir(directory: Path) -> None:
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or bool(stat.S_IMODE(info.st_mode) & 0o022):
        raise ReleaseStagingError(
            f"Refusing unsafe directory permissions during prune: {directory}"
        )


def _should_remove_entry(entry: Path, protected: set[str], live_refs: set[str]) -> str | None:
    if entry.name in RESERVED_RELEASE_NAMES or entry.is_symlink():
        return None
    if not entry.is_dir():
        return None
    if entry.name.startswith(STAGING_PREFIX):
        return "staging" if entry.name not in live_refs else None
    if entry.name in protected or not TAG_RE.fullmatch(entry.name):
        return None
    return "release"


def _collect_protected_tags(
    releases_root: Path,
    extra_protected_tags: Iterable[str],
    live_refs: set[str],
) -> set[str]:
    protected: set[str] = set(extra_protected_tags)
    for link_name in (CURRENT_LINK_NAME, PREVIOUS_LINK_NAME):
        target = _read_single_segment_link(releases_root / link_name)
        if target is not None:
            protected.add(target)
    protected.update(live_refs)
    return protected


def _remove_pruned_entry(releases_root: Path, entry: Path) -> None:
    _assert_no_mount_under(entry)
    _assert_safe_prune_dir(releases_root)
    _assert_safe_prune_dir(entry)
    shutil.rmtree(entry)


def prune_staged_releases(
    *,
    releases_root: Path = DEFAULT_RELEASES_ROOT,
    running_process_data: Iterable[bytes] = (),
    extra_protected_tags: Iterable[str] = (),
    apply: bool = False,
) -> ReleasePruneResult:
    """Safely prune unreferenced staged release dirs, protecting current, previous, and live procs."""
    assert_not_symlinked(releases_root)
    if not releases_root.exists():
        return ReleasePruneResult(protected_tags=(), removed_tags=(), removed_staging_dirs=())
    if not releases_root.is_dir():
        raise ReleaseStagingError(f"Releases root is not a directory: {releases_root}")

    live_refs = _referenced_tags_in_processes(releases_root, running_process_data)
    protected = _collect_protected_tags(releases_root, extra_protected_tags, live_refs)

    if apply and not shutil.rmtree.avoids_symlink_attacks:
        raise ReleaseStagingError("Safe symlink-resistant directory removal unavailable")

    removed_tags: list[str] = []
    removed_staging: list[str] = []
    for entry in sorted(releases_root.iterdir(), key=lambda p: p.name):
        kind = _should_remove_entry(entry, protected, live_refs)
        if kind is None:
            continue
        (removed_staging if kind == "staging" else removed_tags).append(entry.name)
        if apply:
            _remove_pruned_entry(releases_root, entry)

    if apply and (removed_tags or removed_staging):
        fsync_directory(releases_root)

    return ReleasePruneResult(
        protected_tags=tuple(sorted(protected)),
        removed_tags=tuple(removed_tags),
        removed_staging_dirs=tuple(removed_staging),
    )


def _cmd_stage(args: argparse.Namespace) -> int:
    result = stage_host_bundle(
        Path(args.archive),
        releases_root=Path(args.releases_root),
        venvs_root=Path(args.venvs_root),
        expected_sha256=args.expected_sha256,
        expected_release_tag=args.expected_tag,
    )
    print(
        json.dumps(
            {
                "release_tag": result.release_tag,
                "release_dir": str(result.release_dir),
                "venv_dir": str(result.venv_dir),
                "already_staged": result.already_staged,
            }
        )
    )
    return 0


def _cmd_activate(args: argparse.Namespace) -> int:
    result = activate_staged_release(args.release_tag, releases_root=Path(args.releases_root))
    print(
        json.dumps(
            {
                "release_tag": result.release_tag,
                "previous_tag": result.previous_tag,
                "changed": result.changed,
            }
        )
    )
    return 0


def _cmd_rollback(args: argparse.Namespace) -> int:
    result = rollback_staged_release(releases_root=Path(args.releases_root), target_tag=args.to_tag)
    print(
        json.dumps(
            {
                "release_tag": result.release_tag,
                "previous_tag": result.previous_tag,
                "changed": result.changed,
            }
        )
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Atomic host release staging & activation CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    stage = sub.add_parser("stage", help="Verify and unpack host bundle into releases/<tag>")
    stage.add_argument("--archive", required=True)
    stage.add_argument("--expected-sha256", default=None)
    stage.add_argument("--expected-tag", default=None)
    stage.add_argument("--releases-root", default=str(DEFAULT_RELEASES_ROOT))
    stage.add_argument("--venvs-root", default=str(DEFAULT_VENVS_ROOT))
    stage.set_defaults(func=_cmd_stage)

    activate = sub.add_parser("activate", help="Atomically flip releases/current -> <tag>")
    activate.add_argument("--release-tag", required=True)
    activate.add_argument("--releases-root", default=str(DEFAULT_RELEASES_ROOT))
    activate.set_defaults(func=_cmd_activate)

    rollback = sub.add_parser("rollback", help="Atomically roll back releases/current")
    rollback.add_argument("--to-tag", default=None)
    rollback.add_argument("--releases-root", default=str(DEFAULT_RELEASES_ROOT))
    rollback.set_defaults(func=_cmd_rollback)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
