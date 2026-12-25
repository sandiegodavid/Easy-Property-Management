"""Atomic versioned host-release staging (/opt/epm/releases/<tag>) and symlink activation."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile

from app.modules.host_agent.infrastructure.host_bundle import (
    BundleManifest,
    HostBundleError,
    parse_bundle_manifest,
    read_regular_bytes,
    verify_host_bundle_archive_members,
)
from app.modules.host_agent.infrastructure.release_manifest import (
    HEX64_RE,
    TAG_RE,
    assert_not_symlinked,
    fsync_directory,
)

DEFAULT_RELEASES_ROOT = Path("/opt/epm/releases")
DEFAULT_VENVS_ROOT = Path("/opt/epm/venvs")
CURRENT_LINK_NAME = "current"
PREVIOUS_LINK_NAME = "previous"
STAGING_PREFIX = ".staging-"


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
    if not TAG_RE.fullmatch(tag):
        raise ReleaseStagingError(f"Invalid release tag: {tag!r}")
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


def _verify_file_on_disk(
    release_dir: Path, relpath: str, expected_sha: str, expected_size: int, expected_mode: str
) -> None:
    file_path = release_dir / relpath
    if file_path.is_symlink() or not file_path.is_file():
        raise ReleaseStagingError(f"Missing or non-regular staged file: {file_path}")
    info = file_path.lstat()
    actual_mode = f"0{stat.S_IMODE(info.st_mode):03o}"
    if actual_mode != expected_mode:
        raise ReleaseStagingError(
            f"Staged file mode mismatch for {relpath}: got {actual_mode}, expected {expected_mode}"
        )
    data = read_regular_bytes(file_path)
    if len(data) != expected_size or sha256(data).hexdigest() != expected_sha:
        raise ReleaseStagingError(f"Staged file checksum/size mismatch for {relpath}")


def _verify_staged_tree_entries(release_dir: Path, expected_paths: set[str]) -> None:
    actual_relpaths: set[str] = set()
    for path in sorted(release_dir.rglob("*")):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ReleaseStagingError(f"Unexpected symlink inside staged release: {path}")
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ReleaseStagingError(f"Unexpected special file inside staged release: {path}")
        actual_relpaths.add(path.relative_to(release_dir).as_posix())
    if actual_relpaths != expected_paths:
        missing = sorted(expected_paths - actual_relpaths)
        extra = sorted(actual_relpaths - expected_paths)
        raise ReleaseStagingError(
            f"Staged release inventory drift in {release_dir} (missing={missing}, extra={extra})"
        )


def verify_staged_release_dir(release_dir: Path) -> BundleManifest:
    """Verify a staged /opt/epm/releases/<tag> directory on disk against its bundle-manifest.json."""
    assert_not_symlinked(release_dir)
    if not release_dir.is_dir():
        raise ReleaseStagingError(f"Staged release directory missing: {release_dir}")
    manifest_path = release_dir / "bundle-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ReleaseStagingError(f"Missing or non-regular bundle-manifest.json: {manifest_path}")
    manifest_mode = f"0{stat.S_IMODE(manifest_path.lstat().st_mode):03o}"
    if manifest_mode != "0644":
        raise ReleaseStagingError(
            f"Staged bundle-manifest.json mode mismatch: got {manifest_mode}, expected 0644"
        )
    raw_manifest = read_regular_bytes(manifest_path)
    manifest = parse_bundle_manifest(raw_manifest)
    if manifest.release_tag != release_dir.name:
        raise ReleaseStagingError(
            f"Staged directory name {release_dir.name!r} does not match "
            f"bundle-manifest.json release_tag {manifest.release_tag!r}"
        )
    expected_paths = {entry.path for entry in manifest.files} | {"bundle-manifest.json"}
    _verify_staged_tree_entries(release_dir, expected_paths)
    for entry in manifest.files:
        _verify_file_on_disk(release_dir, entry.path, entry.sha256, entry.size_bytes, entry.mode)
    return manifest


def _write_verified_members_into(members_map: dict[str, tuple[bytes, str]], dest_dir: Path) -> None:
    created_dirs: set[Path] = {dest_dir}
    for relpath in sorted(members_map):
        data, mode_str = members_map[relpath]
        mode = int(mode_str, 8)
        _write_staged_file(dest_dir, relpath, data, mode)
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
    if expected_release_tag is not None and manifest.release_tag != expected_release_tag:
        raise ReleaseStagingError(
            f"Bundle release_tag {manifest.release_tag!r} does not match expected "
            f"{expected_release_tag!r}"
        )
    releases_root.mkdir(parents=True, mode=0o755, exist_ok=True)
    assert_not_symlinked(releases_root)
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
        expected_manifest_path = staging_dir / "bundle-manifest.json"
        if not expected_manifest_path.is_file():
            raise HostBundleError("Staged archive missing bundle-manifest.json")
        if read_regular_bytes(expected_manifest_path) != members_map["bundle-manifest.json"][0]:
            raise ReleaseStagingError("Staged bundle-manifest.json checksum mismatch")
        for entry in manifest.files:
            _verify_file_on_disk(
                staging_dir, entry.path, entry.sha256, entry.size_bytes, entry.mode
            )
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

    target_dir = releases_root / release_tag
    verify_staged_release_dir(target_dir)

    if prior_tag == release_tag:
        return ActivationResult(
            release_tag=release_tag,
            current_link=current_link,
            previous_link=previous_link,
            previous_tag=existing_previous,
            changed=False,
        )

    if prior_tag is not None:
        _atomic_replace_symlink(releases_root, PREVIOUS_LINK_NAME, prior_tag)
    _atomic_replace_symlink(releases_root, CURRENT_LINK_NAME, release_tag)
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
    else:
        resolved = _validate_tag(target_tag)
    return activate_staged_release(resolved, releases_root=releases_root)


def _referenced_tags_in_processes(
    releases_root: Path, running_process_data: Iterable[bytes]
) -> set[str]:
    prefix = (str(releases_root) + "/").encode("utf-8")
    referenced: set[str] = set()
    for blob in running_process_data:
        start = 0
        while True:
            idx = blob.find(prefix, start)
            if idx < 0:
                break
            tail = blob[idx + len(prefix) :]
            end = 0
            while end < len(tail) and tail[end] not in (0, 32, 47, 58, 10, 13):
                end += 1
            candidate = tail[:end].decode("utf-8", errors="ignore")
            if candidate:
                referenced.add(candidate)
            start = idx + len(prefix)
    return referenced


def _should_remove_entry(entry: Path, protected: set[str], live_refs: set[str]) -> str | None:
    if entry.name in {CURRENT_LINK_NAME, PREVIOUS_LINK_NAME} or entry.is_symlink():
        return None
    if not entry.is_dir():
        return None
    if entry.name.startswith(STAGING_PREFIX):
        return "staging" if entry.name not in live_refs else None
    if entry.name in protected or not TAG_RE.fullmatch(entry.name):
        return None
    return "release"


def prune_staged_releases(
    *,
    releases_root: Path = DEFAULT_RELEASES_ROOT,
    running_process_data: Iterable[bytes] = (),
    extra_protected_tags: Iterable[str] = (),
    apply: bool = False,
) -> ReleasePruneResult:
    """Safely prune unreferenced staged release dirs, protecting current, previous, and live procs."""
    assert_not_symlinked(releases_root)
    if not releases_root.is_dir():
        return ReleasePruneResult(protected_tags=(), removed_tags=(), removed_staging_dirs=())

    protected: set[str] = set(extra_protected_tags)
    for link_name in (CURRENT_LINK_NAME, PREVIOUS_LINK_NAME):
        target = _read_single_segment_link(releases_root / link_name)
        if target is not None:
            protected.add(target)
    live_refs = _referenced_tags_in_processes(releases_root, running_process_data)
    protected.update(live_refs)

    removed_tags: list[str] = []
    removed_staging: list[str] = []
    for entry in sorted(releases_root.iterdir(), key=lambda p: p.name):
        kind = _should_remove_entry(entry, protected, live_refs)
        if kind == "staging":
            removed_staging.append(entry.name)
        elif kind == "release":
            removed_tags.append(entry.name)
        else:
            continue
        if apply:
            shutil.rmtree(entry)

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
