"""Conservative Pilot 0 host release cleanup helper.

Inspects and safely removes unused Docker containers, unused Docker images,
Docker build cache, and unreferenced
qualification/staging directories under /opt/epm.

Never touches running containers, the active Admin MANIFEST image, the offline
Python build base image, active/latest qualified_releases catalog entries,
explicitly retained rollback images, or any workspace/control/backup data under
/srv/epm/data.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
from typing import Iterable

OPT_ROOT = Path("/opt/epm")
RELEASES_ROOT = OPT_ROOT / "releases"
VENVS_ROOT = OPT_ROOT / "venvs"
ADMIN_RUN_IDENTITY = Path("/opt/epm/h0312/run_identity.py")
CURRENT_RELEASE_FILE = Path("/etc/epm/current-release.json")
PREVIOUS_RELEASE_FILE = Path("/etc/epm/previous-release.json")
IDENTITY_UNIT_FILE = Path("/etc/systemd/system/epm-h03-identity.service")
IDENTITY_UNIT_DROPIN_DIR = Path("/etc/systemd/system/epm-h03-identity.service.d")
ADMIN_SQLITE = Path("/srv/epm/data/host/h0312-identity/admin.sqlite")

CORE_OPT_PROTECTED = frozenset(
    {
        "agent-bundle",
        "demo",
        "h0312",
        "h07-onboarding",
        "host-agent",
        "host-agent-onboarding",
        "pilot0",
        "python",
        "releases",
        "tools",
        "venvs",
    }
)

OPT_REFERENCE_ROOTS = (
    Path("/etc/systemd/system"),
    Path("/usr/lib/systemd/system"),
    Path("/run/systemd/system"),
    Path("/etc/epm"),
    Path("/opt/epm/h0312"),
    Path("/opt/epm/pilot0"),
)

STAGING_DIR_RE = re.compile(r"^\.staging-[A-Za-z0-9][A-Za-z0-9._-]*$")
RELEASE_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
RESERVED_RELEASE_NAMES = frozenset({"current", "previous"})
OPT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
MANIFEST_RE = re.compile(r'^MANIFEST\s*=\s*"([0-9a-f]{64})"$', re.MULTILINE)
ENV_ADMIN_SHA_RE = re.compile(r"EPM_ADMIN_IMAGE_SHA=(?:sha256:)?([0-9a-f]{64})\b", re.IGNORECASE)
CONTAINER_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

MIN_SHORT_ID_LEN = 12
DU_COLUMNS = 2
MOUNTINFO_MIN_FIELDS = 5


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def normalize_digest(value: str) -> str:
    raw = value.strip().lower()
    if raw.startswith("sha256:"):
        raw = raw[7:]
    if re.fullmatch(r"[0-9a-f]{64}", raw):
        return f"sha256:{raw}"
    return value.strip()


@dataclass(frozen=True)
class ContainerRecord:
    container_id: str
    name: str
    image_id: str
    image_ref: str
    status: str
    running: bool


@dataclass(frozen=True)
class ImageRecord:
    image_id: str
    repository: str
    tag: str
    size: str
    created_at: str

    @property
    def short_id(self) -> str:
        raw = self.image_id[7:] if self.image_id.startswith("sha256:") else self.image_id
        return raw[:12]

    @property
    def display_ref(self) -> str:
        if self.repository == "<none>" or self.tag == "<none>":
            return f"{self.repository}:{self.tag}"
        return f"{self.repository}:{self.tag}"

    @property
    def remove_target(self) -> str:
        if self.repository != "<none>" and self.tag != "<none>":
            return f"{self.repository}:{self.tag}"
        return self.image_id


@dataclass
class ClassifiedImage:
    record: ImageRecord
    reasons: list[str] = field(default_factory=list)

    @property
    def protected(self) -> bool:
        return bool(self.reasons)


@dataclass
class ClassifiedOptDir:
    name: str
    size: str
    reasons: list[str] = field(default_factory=list)

    @property
    def protected(self) -> bool:
        return bool(self.reasons)


@dataclass(frozen=True)
class ImageProtectionContext:
    admin_manifest_digest: str | None = None
    release_pointer_digests: tuple[str, ...] = ()
    catalog_latest_digests: tuple[str, ...] = ()
    catalog_referenced_digests: tuple[str, ...] = ()
    keep_refs: tuple[str, ...] = ()


def matches_image_ref(image: ImageRecord, ref: str) -> bool:
    candidate = ref.strip()
    if not candidate:
        return False
    if candidate in {image.display_ref, image.image_id}:
        return True
    if normalize_digest(candidate) == image.image_id:
        return True
    raw_id = image.image_id[7:] if image.image_id.startswith("sha256:") else image.image_id
    raw_cand = candidate[7:] if candidate.startswith("sha256:") else candidate
    if len(raw_cand) >= MIN_SHORT_ID_LEN and re.fullmatch(r"[0-9a-f]+", raw_cand.lower()):
        return raw_id.startswith(raw_cand.lower())
    return False


@dataclass(frozen=True)
class _NormalizedProtection:
    running_by_image: dict[str, list[str]]
    stopped_by_image: dict[str, list[str]]
    manifest: str | None
    release_pointers: set[str]
    latest_catalog: set[str]
    referenced_catalog: set[str]
    keep_list: list[str]


def _image_protection_reasons(img: ImageRecord, prot: _NormalizedProtection) -> list[str]:
    reasons: list[str] = []
    norm_id = normalize_digest(img.image_id)
    reasons.extend(
        f"running container: {n}" for n in sorted(prot.running_by_image.get(norm_id, ()))
    )
    if prot.manifest and norm_id == prot.manifest:
        reasons.append("active Admin MANIFEST (/etc/epm/current-release.json or run_identity.py)")
    if norm_id in prot.release_pointers:
        reasons.append(
            "active/previous release pointer (/etc/epm/{current,previous}-release.json or systemd)"
        )
    if norm_id in prot.latest_catalog:
        reasons.append("latest qualified_releases catalog entry")
    if norm_id in prot.referenced_catalog:
        reasons.append("referenced by operator in admin.sqlite")
    if img.repository in {"python", "library/python"}:
        reasons.append("offline build base image (python)")
    matched_keep = next((ref for ref in prot.keep_list if matches_image_ref(img, ref)), None)
    if matched_keep is not None:
        reasons.append(f"explicit rollback retention ({matched_keep})")
    reasons.extend(
        f"pinned by stopped container: {n} (remove container first)"
        for n in sorted(prot.stopped_by_image.get(norm_id, ()))
    )
    return reasons


def classify_images(
    images: Iterable[ImageRecord],
    containers: Iterable[ContainerRecord],
    context: ImageProtectionContext | None = None,
) -> list[ClassifiedImage]:
    """Classify Docker images into protected vs removable."""
    ctx = context or ImageProtectionContext()
    running_by_image: dict[str, list[str]] = {}
    stopped_by_image: dict[str, list[str]] = {}
    for ctr in containers:
        norm_img = normalize_digest(ctr.image_id)
        target = running_by_image if ctr.running else stopped_by_image
        target.setdefault(norm_img, []).append(ctr.name)

    prot = _NormalizedProtection(
        running_by_image=running_by_image,
        stopped_by_image=stopped_by_image,
        manifest=(
            normalize_digest(ctx.admin_manifest_digest) if ctx.admin_manifest_digest else None
        ),
        release_pointers={normalize_digest(d) for d in ctx.release_pointer_digests if d},
        latest_catalog={normalize_digest(d) for d in ctx.catalog_latest_digests if d},
        referenced_catalog={normalize_digest(d) for d in ctx.catalog_referenced_digests if d},
        keep_list=[k.strip() for k in ctx.keep_refs if k.strip()],
    )

    image_list = list(images)
    for ref in prot.keep_list:
        require(
            any(matches_image_ref(img, ref) for img in image_list),
            f"Retained rollback image not found on host: {ref}",
        )

    return [
        ClassifiedImage(record=img, reasons=_image_protection_reasons(img, prot))
        for img in image_list
    ]


def references_in(data: bytes, root: Path) -> set[str]:
    prefix = re.escape(str(root).encode())
    return {
        name.decode()
        for name in re.findall(prefix + rb"/((?:\.staging-)?[A-Za-z0-9][A-Za-z0-9._-]*)", data)
    }


def scan_path(path: Path) -> Iterable[tuple[Path, bytes]]:
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink():
        yield path, os.readlink(path).encode()
        return
    if path.is_file():
        try:
            yield path, path.read_bytes()
        except OSError:
            return
    elif path.is_dir():
        try:
            children = list(path.iterdir())
        except OSError:
            return
        for child in children:
            yield from scan_path(child)


def _protect_opt_entry(
    opt_root: Path,
    entry: Path,
    protect,
) -> None:
    if not OPT_NAME_RE.fullmatch(entry.name):
        protect(entry.name, "unexpected directory name")
        return
    if entry.name in CORE_OPT_PROTECTED:
        protect(entry.name, "core Pilot 0 runtime directory")
    if entry.is_symlink() or not entry.is_dir():
        protect(entry.name, "not a regular directory")
        if entry.is_symlink():
            try:
                resolved = entry.resolve(strict=True)
            except OSError:
                return
            if resolved.is_relative_to(opt_root):
                protect(
                    resolved.relative_to(opt_root).parts[0],
                    f"symlink target of {entry.name}",
                )


def classify_opt_dirs(
    opt_root: Path,
    reference_roots: Iterable[Path],
    processes: Iterable[tuple[Path, bytes]],
    sizes: dict[str, str] | None = None,
) -> list[ClassifiedOptDir]:
    """Classify direct children of /opt/epm into protected vs removable."""
    info = opt_root.lstat()
    require(stat.S_ISDIR(info.st_mode), f"{opt_root} must be a real directory.")

    reasons_map: dict[str, set[str]] = {}

    def protect(name: str, reason: str) -> None:
        reasons_map.setdefault(name, set()).add(reason)

    entries = sorted(opt_root.iterdir(), key=lambda p: p.name)
    for entry in entries:
        _protect_opt_entry(opt_root, entry, protect)

    for ref_root in reference_roots:
        for path, data in scan_path(ref_root):
            for name in references_in(data, opt_root):
                protect(name, f"referenced by {path}")

    for path, data in processes:
        for name in references_in(data, opt_root):
            protect(name, f"running process: {path}")

    size_lookup = sizes or {}
    return [
        ClassifiedOptDir(
            name=entry.name,
            size=size_lookup.get(entry.name, "?"),
            reasons=sorted(reasons_map.get(entry.name, ())),
        )
        for entry in entries
    ]


def _read_release_link_target(link_path: Path) -> str | None:
    if not link_path.exists() and not link_path.is_symlink():
        return None
    if not link_path.is_symlink():
        raise ValueError(f"Expected symlink at {link_path}, found non-symlink")
    raw = os.readlink(link_path)
    if (
        not raw
        or "/" in raw
        or "\\" in raw
        or raw in {".", ".."}
        or raw in RESERVED_RELEASE_NAMES
        or RELEASE_TAG_RE.fullmatch(raw) is None
    ):
        raise ValueError(f"Unsafe release symlink target at {link_path}: {raw!r}")
    return raw


def _read_release_pointer_metadata(path: Path) -> tuple[str | None, str | None]:
    _assert_not_symlinked(path)
    if not path.exists():
        return None, None
    payload = json.loads(_read_regular_nofollow(path))
    require(isinstance(payload, dict), f"Malformed release pointer JSON: {path}")
    tag = payload.get("release_tag")
    require(
        isinstance(tag, str)
        and tag.strip() not in RESERVED_RELEASE_NAMES
        and RELEASE_TAG_RE.fullmatch(tag.strip()) is not None,
        f"Invalid release_tag in release pointer {path}: {tag!r}",
    )
    release_tag = tag.strip()
    lock_short: str | None = None
    bundle = payload.get("host_bundle")
    if bundle is not None:
        require(isinstance(bundle, dict), f"Invalid host_bundle in release pointer {path}")
        lock_sha = str(bundle.get("python_lock_sha256", "")).strip().lower()
        require(
            bool(re.fullmatch(r"[0-9a-f]{64}", lock_sha)),
            f"Invalid host_bundle.python_lock_sha256 in release pointer {path}",
        )
        lock_short = lock_sha[:12]
    return release_tag, lock_short


def _collect_dir_references(
    target_root: Path,
    reference_roots: Iterable[Path],
    processes: Iterable[tuple[Path, bytes]],
    protect,
) -> None:
    for ref_root in reference_roots:
        for path, data in scan_path(ref_root):
            for name in references_in(data, target_root):
                protect(name, f"referenced by {path}")
    for path, data in processes:
        for name in references_in(data, target_root):
            protect(name, f"running process: {path}")


@dataclass(frozen=True)
class ReleaseScanOptions:
    sizes: dict[str, str] | None = None
    pointer_files: tuple[Path, ...] = ()


@dataclass(frozen=True)
class HostState:
    containers: list[ContainerRecord]
    images: list[ClassifiedImage]
    opt_dirs: list[ClassifiedOptDir]
    staged_releases: list[ClassifiedOptDir]
    venvs: list[ClassifiedOptDir]


def _protect_release_links_and_pointers(
    releases_root: Path, pointer_files: Iterable[Path], protect
) -> None:
    for link_name in ("current", "previous"):
        target = _read_release_link_target(releases_root / link_name)
        if target is not None:
            protect(target, f"active symlink: releases/{link_name}")
    for pointer in pointer_files:
        tag, _lock = _read_release_pointer_metadata(pointer)
        if tag is not None:
            protect(tag, f"release pointer: {pointer.name}")


def classify_staged_releases(
    releases_root: Path,
    reference_roots: Iterable[Path],
    processes: Iterable[tuple[Path, bytes]],
    *,
    options: ReleaseScanOptions | None = None,
) -> list[ClassifiedOptDir]:
    """Classify /opt/epm/releases/<tag> protecting current, previous, pointers, refs, and procs."""
    _assert_not_symlinked(releases_root)
    if not releases_root.exists():
        return []
    require(releases_root.is_dir(), f"Releases root is not a directory: {releases_root}")
    opts = options or ReleaseScanOptions()
    reasons_map: dict[str, set[str]] = {}

    def protect(name: str, reason: str) -> None:
        reasons_map.setdefault(name, set()).add(reason)

    _protect_release_links_and_pointers(releases_root, opts.pointer_files, protect)
    _collect_dir_references(releases_root, reference_roots, processes, protect)

    size_lookup = opts.sizes or {}
    results: list[ClassifiedOptDir] = []
    for entry in sorted(releases_root.iterdir(), key=lambda p: p.name):
        if entry.name in RESERVED_RELEASE_NAMES:
            continue
        if entry.is_symlink() or not entry.is_dir():
            protect(entry.name, "not a regular directory")
        elif not OPT_NAME_RE.fullmatch(entry.name) and not STAGING_DIR_RE.fullmatch(entry.name):
            protect(entry.name, "unexpected release directory name")
        results.append(
            ClassifiedOptDir(
                name=entry.name,
                size=size_lookup.get(entry.name, "?"),
                reasons=sorted(reasons_map.get(entry.name, ())),
            )
        )
    return results


def _protect_release_link_venvs(
    releases_root: Path, pointer_files: Iterable[Path], protect
) -> None:
    _assert_not_symlinked(releases_root)
    if releases_root.exists():
        require(releases_root.is_dir(), f"Releases root is not a directory: {releases_root}")
        for link_name in ("current", "previous"):
            target = _read_release_link_target(releases_root / link_name)
            if target is None:
                continue
            manifest_path = releases_root / target / "bundle-manifest.json"
            require(
                manifest_path.exists() or manifest_path.is_symlink(),
                f"Active release releases/{link_name} ({target}) missing bundle-manifest.json",
            )
            raw = json.loads(_read_regular_nofollow(manifest_path))
            require(
                isinstance(raw, dict),
                f"Malformed bundle-manifest.json for releases/{link_name} ({target})",
            )
            lock_sha = str(raw.get("python_lock_sha256", "")).strip().lower()
            require(
                bool(re.fullmatch(r"[0-9a-f]{64}", lock_sha)),
                f"Invalid python_lock_sha256 in {manifest_path}",
            )
            protect(lock_sha[:12], f"lock venv for releases/{link_name} ({target})")
    for pointer in pointer_files:
        _tag, lock_short = _read_release_pointer_metadata(pointer)
        if lock_short is not None:
            protect(lock_short, f"lock venv for release pointer: {pointer.name}")


def classify_venvs(
    venvs_root: Path,
    releases_root: Path,
    reference_roots: Iterable[Path],
    processes: Iterable[tuple[Path, bytes]],
    *,
    options: ReleaseScanOptions | None = None,
) -> list[ClassifiedOptDir]:
    """Classify /opt/epm/venvs/<lock> protecting venvs used by current/previous releases & procs."""
    _assert_not_symlinked(venvs_root)
    if not venvs_root.exists():
        return []
    require(venvs_root.is_dir(), f"Venvs root is not a directory: {venvs_root}")
    opts = options or ReleaseScanOptions()
    reasons_map: dict[str, set[str]] = {}

    def protect(name: str, reason: str) -> None:
        reasons_map.setdefault(name, set()).add(reason)

    _protect_release_link_venvs(releases_root, opts.pointer_files, protect)
    _collect_dir_references(venvs_root, reference_roots, processes, protect)

    size_lookup = opts.sizes or {}
    results: list[ClassifiedOptDir] = []
    for entry in sorted(venvs_root.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_dir():
            protect(entry.name, "not a regular directory")
        elif not re.fullmatch(r"[0-9a-f]{12}", entry.name):
            protect(entry.name, "unexpected venv directory name")
        results.append(
            ClassifiedOptDir(
                name=entry.name,
                size=size_lookup.get(entry.name, "?"),
                reasons=sorted(reasons_map.get(entry.name, ())),
            )
        )
    return results


def _assert_not_symlinked(path: Path) -> None:
    cur = path
    while True:
        require(not cur.is_symlink(), f"Symlink path is not allowed: {cur}")
        if cur.parent == cur:
            break
        cur = cur.parent


def _read_regular_nofollow(path: Path) -> str:
    _assert_not_symlinked(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ValueError(f"Unreadable release pointer {path}: {exc}") from exc
    with os.fdopen(fd, "r", encoding="utf-8") as handle:
        require(stat.S_ISREG(os.fstat(handle.fileno()).st_mode), f"Not a regular file: {path}")
        return handle.read()


def _parse_image_digest(entry: object, field_name: str, path: Path) -> str:
    require(
        isinstance(entry, dict) and isinstance(entry.get("digest"), str),
        f"Invalid {field_name}.digest in release pointer {path}",
    )
    norm = normalize_digest(entry["digest"])
    require(
        bool(re.fullmatch(r"sha256:[0-9a-f]{64}", norm)),
        f"Malformed {field_name}.digest in release pointer {path}: {entry['digest']!r}",
    )
    return norm


def _digests_in_release_json(path: Path) -> set[str]:
    _assert_not_symlinked(path)
    if not path.exists():
        return set()
    try:
        data = json.loads(_read_regular_nofollow(path))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Unreadable release pointer {path}: {exc}") from exc
    require(isinstance(data, dict), f"Release pointer must be a JSON object: {path}")
    digests = {_parse_image_digest(data.get("admin_image"), "admin_image", path)}
    if data.get("operator_image") is not None:
        digests.add(_parse_image_digest(data.get("operator_image"), "operator_image", path))
    return digests


def read_systemd_admin_digests(
    unit_file: Path = IDENTITY_UNIT_FILE,
    dropin_dir: Path = IDENTITY_UNIT_DROPIN_DIR,
) -> set[str]:
    candidates: list[Path] = [unit_file]
    if dropin_dir.is_dir():
        candidates.extend(sorted(dropin_dir.glob("*.conf")))
    found: set[str] = set()
    for path in candidates:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            for match in ENV_ADMIN_SHA_RE.finditer(stripped):
                found.add(f"sha256:{match.group(1).lower()}")
    return found


def read_release_pointer_digests(
    *,
    current_path: Path = CURRENT_RELEASE_FILE,
    previous_path: Path = PREVIOUS_RELEASE_FILE,
    unit_file: Path = IDENTITY_UNIT_FILE,
    dropin_dir: Path = IDENTITY_UNIT_DROPIN_DIR,
    legacy_run_identity: Path = ADMIN_RUN_IDENTITY,
) -> set[str]:
    """Union all active/previous Admin & Operator digests from release pointers and systemd."""
    digests: set[str] = set()
    digests.update(_digests_in_release_json(current_path))
    digests.update(_digests_in_release_json(previous_path))
    digests.update(read_systemd_admin_digests(unit_file, dropin_dir))
    legacy = read_admin_manifest(legacy_run_identity)
    if legacy:
        digests.add(legacy)
    return digests


def read_admin_manifest(path: Path = ADMIN_RUN_IDENTITY) -> str | None:
    if not path.is_file():
        return None
    match = MANIFEST_RE.search(path.read_text(encoding="utf-8", errors="replace"))
    if not match:
        return None
    return f"sha256:{match.group(1)}"


def read_catalog_digests(db_path: Path = ADMIN_SQLITE) -> tuple[set[str], set[str]]:
    """Return (latest_digests, operator_referenced_digests) from admin.sqlite."""
    require(db_path.is_file(), "Missing Admin release catalog")
    latest: set[str] = set()
    referenced: set[str] = set()
    conn = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = conn.execute("""
            WITH pins AS (
                SELECT component,desired_release_id AS id FROM component_deployments
                UNION SELECT component,observed_release_id FROM component_deployments
                WHERE observed_release_id IS NOT NULL
            )
            SELECT r.artifact_digest, r.state='qualified' AND r.qualified_at=(
                SELECT MAX(q.qualified_at) FROM qualified_releases q WHERE q.component=r.component
                AND q.state='qualified' AND q.artifact_kind='oci_image'
            ), p.id IS NOT NULL
            FROM qualified_releases r LEFT JOIN pins p
              ON p.id=r.release_id AND p.component=r.component
            WHERE r.artifact_kind='oci_image'
        """)
        for digest, current, pinned in rows:
            require(bool(re.fullmatch("[0-9a-f]{64}", digest)), "Unknown image digest")
            ids = {normalize_digest(digest)}
            if digest == "7b0e6791a60ddf3faac7d7633e992fcbcb0fd557021aaf001b2f144a7427864e":
                ids.add("sha256:280ed69c7d9f9323ab4af1e0dbc1b423101dec53cca9835f17f4634fd99af1b7")
            if current:
                latest.update(ids)
            if pinned:
                referenced.update(ids)
        require(bool(latest), "No qualified OCI releases")
        require(
            not conn.execute("PRAGMA foreign_key_check(component_deployments)").fetchone(),
            "Unresolved deployment pins",
        )
        return latest, referenced
    finally:
        conn.close()


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return proc.stdout


def query_docker_containers() -> list[ContainerRecord]:
    raw = _run(["docker", "ps", "-a", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}\t{{.Status}}"])
    lines = [line for line in raw.splitlines() if line.strip()]
    if not lines:
        return []
    ids = [line.split("\t", 1)[0] for line in lines]
    inspect_raw = _run(
        [
            "docker",
            "inspect",
            "--format",
            "{{.Id}}\t{{.Name}}\t{{.Image}}\t{{.Config.Image}}\t{{.State.Running}}",
            *ids,
        ]
    )
    status_by_id = {line.split("\t")[0]: line.split("\t")[2] for line in lines}
    records: list[ContainerRecord] = []
    for line in inspect_raw.splitlines():
        if not line.strip():
            continue
        cid, name, image_id, image_ref, running_str = line.split("\t", 4)
        records.append(
            ContainerRecord(
                container_id=cid,
                name=name.lstrip("/"),
                image_id=normalize_digest(image_id),
                image_ref=image_ref,
                status=status_by_id.get(cid, ""),
                running=running_str.strip().lower() == "true",
            )
        )
    return records


def query_docker_images() -> list[ImageRecord]:
    raw = _run(
        [
            "docker",
            "images",
            "--no-trunc",
            "--format",
            "{{.ID}}\t{{.Repository}}\t{{.Tag}}\t{{.Size}}\t{{.CreatedAt}}",
        ]
    )
    records: list[ImageRecord] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        img_id, repo, tag, size, created_at = line.split("\t", 4)
        records.append(
            ImageRecord(
                image_id=normalize_digest(img_id),
                repository=repo,
                tag=tag,
                size=size,
                created_at=created_at,
            )
        )
    return records


def process_references() -> Iterable[tuple[Path, bytes]]:
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return
    for process in proc_root.iterdir():
        if not process.name.isdecimal():
            continue
        for leaf in ("cmdline", "environ", "maps", "cwd", "exe"):
            path = process / leaf
            try:
                data = os.readlink(path).encode() if leaf in {"cwd", "exe"} else path.read_bytes()
                yield path, data
            except FileNotFoundError, ProcessLookupError, PermissionError:
                continue


def query_opt_sizes(opt_root: Path = OPT_ROOT) -> dict[str, str]:
    if not opt_root.is_dir():
        return {}
    entries = [str(p) for p in sorted(opt_root.iterdir(), key=lambda p: p.name)]
    if not entries:
        return {}
    proc = subprocess.run(
        ["du", "-sh", "--", *entries],
        capture_output=True,
        text=True,
        check=False,
    )
    sizes: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == DU_COLUMNS:
            sizes[Path(parts[1]).name] = parts[0].strip()
    return sizes


def host_state(keep_refs: Iterable[str]) -> HostState:
    containers = query_docker_containers()
    images = query_docker_images()
    manifest = read_admin_manifest()
    pointer_digests = read_release_pointer_digests()
    latest_catalog, ref_catalog = read_catalog_digests()
    classified_images = classify_images(
        images,
        containers,
        ImageProtectionContext(
            admin_manifest_digest=manifest,
            release_pointer_digests=tuple(sorted(pointer_digests)),
            catalog_latest_digests=tuple(latest_catalog),
            catalog_referenced_digests=tuple(ref_catalog),
            keep_refs=tuple(keep_refs),
        ),
    )
    procs = list(process_references())
    opt_dirs = (
        classify_opt_dirs(
            OPT_ROOT,
            OPT_REFERENCE_ROOTS,
            procs,
            sizes=query_opt_sizes(OPT_ROOT),
        )
        if OPT_ROOT.is_dir()
        else []
    )
    pointer_files = (CURRENT_RELEASE_FILE, PREVIOUS_RELEASE_FILE)
    release_sizes = (
        query_opt_sizes(RELEASES_ROOT)
        if RELEASES_ROOT.is_dir() and not RELEASES_ROOT.is_symlink()
        else {}
    )
    staged_releases = classify_staged_releases(
        RELEASES_ROOT,
        OPT_REFERENCE_ROOTS,
        procs,
        options=ReleaseScanOptions(sizes=release_sizes, pointer_files=pointer_files),
    )
    venv_sizes = (
        query_opt_sizes(VENVS_ROOT) if VENVS_ROOT.is_dir() and not VENVS_ROOT.is_symlink() else {}
    )
    venvs = classify_venvs(
        VENVS_ROOT,
        RELEASES_ROOT,
        OPT_REFERENCE_ROOTS,
        procs,
        options=ReleaseScanOptions(sizes=venv_sizes, pointer_files=pointer_files),
    )
    return HostState(
        containers=containers,
        images=classified_images,
        opt_dirs=opt_dirs,
        staged_releases=staged_releases,
        venvs=venvs,
    )


def _print_dir_section(title: str, prefix: str, entries: list[ClassifiedOptDir]) -> None:
    if not entries:
        return
    prot = [d for d in entries if d.protected]
    rem = [d for d in entries if not d.protected]
    print(f"\n=== {title} ({len(prot)} protected, {len(rem)} removable) ===")
    for d in prot:
        print(f"  KEEP      {d.size:>6}  {prefix}/{d.name}  -- {'; '.join(d.reasons)}")
    for d in rem:
        print(f"  REMOVABLE {d.size:>6}  {prefix}/{d.name}")


def print_inspect(state: HostState, *, as_json: bool) -> None:
    containers = state.containers
    images = state.images
    opt_dirs = state.opt_dirs

    if as_json:
        payload = {
            "running_containers": [
                {"name": c.name, "image": c.image_ref, "status": c.status}
                for c in containers
                if c.running
            ],
            "stopped_containers": [
                {"name": c.name, "image": c.image_ref, "status": c.status}
                for c in containers
                if not c.running
            ],
            "protected_images": [
                {
                    "ref": ci.record.display_ref,
                    "short_id": ci.record.short_id,
                    "id": ci.record.image_id,
                    "size": ci.record.size,
                    "reasons": ci.reasons,
                }
                for ci in images
                if ci.protected
            ],
            "removable_images": [
                {
                    "ref": ci.record.display_ref,
                    "short_id": ci.record.short_id,
                    "id": ci.record.image_id,
                    "size": ci.record.size,
                    "target": ci.record.remove_target,
                }
                for ci in images
                if not ci.protected
            ],
            "protected_opt_dirs": [
                {"name": d.name, "size": d.size, "reasons": d.reasons}
                for d in opt_dirs
                if d.protected
            ],
            "removable_opt_dirs": [
                {"name": d.name, "size": d.size} for d in opt_dirs if not d.protected
            ],
            "protected_releases": [
                {"name": d.name, "size": d.size, "reasons": d.reasons}
                for d in state.staged_releases
                if d.protected
            ],
            "removable_releases": [
                {"name": d.name, "size": d.size} for d in state.staged_releases if not d.protected
            ],
            "protected_venvs": [
                {"name": d.name, "size": d.size, "reasons": d.reasons}
                for d in state.venvs
                if d.protected
            ],
            "removable_venvs": [
                {"name": d.name, "size": d.size} for d in state.venvs if not d.protected
            ],
        }
        print(json.dumps(payload, indent=2))
        return

    running = [c for c in containers if c.running]
    stopped = [c for c in containers if not c.running]
    print(f"=== CONTAINERS ({len(running)} running, {len(stopped)} stopped) ===")
    for c in running:
        print(f"  KEEP      {c.name}  ({c.image_ref})  [{c.status}]")
    for c in stopped:
        print(f"  STOPPED   {c.name}  ({c.image_ref})  [{c.status}]")

    prot_imgs = [ci for ci in images if ci.protected]
    rem_imgs = [ci for ci in images if not ci.protected]
    print(f"\n=== DOCKER IMAGES ({len(prot_imgs)} protected, {len(rem_imgs)} removable) ===")
    for ci in prot_imgs:
        print(
            f"  KEEP      {ci.record.short_id}  {ci.record.size:>7}  {ci.record.display_ref}"
            f"  -- {'; '.join(ci.reasons)}"
        )
    for ci in rem_imgs:
        print(
            f"  REMOVABLE {ci.record.short_id}  {ci.record.size:>7}  {ci.record.display_ref}"
            f"  ({ci.record.created_at})"
        )

    _print_dir_section("/opt/epm DIRECTORIES", "/opt/epm", opt_dirs)
    _print_dir_section("/opt/epm/releases", "/opt/epm/releases", state.staged_releases)
    _print_dir_section("/opt/epm/venvs", "/opt/epm/venvs", state.venvs)


def action_remove_containers(names: list[str], *, all_stopped: bool) -> None:
    containers = query_docker_containers()
    by_name = {c.name: c for c in containers}
    if all_stopped:
        targets = [c.name for c in containers if not c.running]
    else:
        targets = []
        for name in names:
            require(
                CONTAINER_NAME_RE.fullmatch(name) is not None,
                f"Invalid container name: {name}",
            )
            require(name in by_name, f"Container not found: {name}")
            require(not by_name[name].running, f"Refusing to remove running container: {name}")
            targets.append(name)
    if not targets:
        print("No stopped containers to remove.")
        return
    subprocess.run(["docker", "rm", "--", *targets], check=True)
    print(f"Removed {len(targets)} stopped container(s).")


def action_remove_images(refs: list[str], keep_refs: list[str], *, all_removable: bool) -> None:
    state = host_state(keep_refs)
    classified = state.images
    if all_removable:
        targets = [ci.record.remove_target for ci in classified if not ci.protected]
    else:
        targets = []
        for ref in refs:
            matches = [ci for ci in classified if matches_image_ref(ci.record, ref)]
            require(bool(matches), f"Image not found: {ref}")
            for ci in matches:
                require(
                    not ci.protected,
                    f"Refusing to remove protected image {ci.record.display_ref} "
                    f"({ci.record.short_id}): {'; '.join(ci.reasons)}",
                )
                targets.append(ci.record.remove_target)
    # Deduplicate preserving order
    unique_targets = list(dict.fromkeys(targets))
    if not unique_targets:
        print("No removable Docker images found.")
        return
    removed = 0
    for target in unique_targets:
        proc = subprocess.run(
            ["docker", "image", "rm", "--", target],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            removed += 1
            print(f"Removed image: {target}")
        else:
            print(f"Skipped image {target}: {proc.stderr.strip()}")
    print(f"Removed {removed}/{len(unique_targets)} Docker image(s).")


def action_prune_builder(*, include_all: bool) -> None:
    cmd = ["docker", "builder", "prune", "-f"]
    if include_all:
        cmd.insert(3, "-a")
    subprocess.run(cmd, check=True)


def _assert_no_mount_under(target: Path) -> None:
    mountinfo = Path("/proc/self/mountinfo")
    if not mountinfo.is_file():
        return
    for line in mountinfo.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split()
        if len(parts) < MOUNTINFO_MIN_FIELDS:
            continue
        mount = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), parts[4]))
        require(not mount.is_relative_to(target), f"Refusing mount inside {target}: {mount}")


def _safe_remove_subdirs(root: Path, targets: list[str], label: str) -> None:
    if not targets:
        print(f"No unreferenced {label} to remove.")
        return
    require(shutil.rmtree.avoids_symlink_attacks, "Safe directory removal unavailable.")
    for name in targets:
        target = root / name
        _assert_no_mount_under(target)
        for directory in (root, target):
            info = directory.lstat()
            require(
                stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
                f"Refusing unsafe directory ownership/permissions: {directory}",
            )
        shutil.rmtree(target)
        print(f"Removed unreferenced {label}: {target}")


def action_remove_opt_dirs(names: list[str], *, all_unreferenced: bool) -> None:
    opt_dirs = classify_opt_dirs(
        OPT_ROOT,
        OPT_REFERENCE_ROOTS,
        process_references(),
        sizes=query_opt_sizes(OPT_ROOT),
    )
    by_name = {d.name: d for d in opt_dirs}
    if all_unreferenced:
        targets = [d.name for d in opt_dirs if not d.protected]
    else:
        targets = []
        for name in names:
            require(OPT_NAME_RE.fullmatch(name) is not None, f"Invalid /opt/epm name: {name}")
            require(name in by_name, f"/opt/epm/{name} does not exist.")
            require(
                not by_name[name].protected,
                f"Refusing to remove protected /opt/epm/{name}: {'; '.join(by_name[name].reasons)}",
            )
            targets.append(name)
    _safe_remove_subdirs(OPT_ROOT, targets, "directory")


def action_remove_releases(names: list[str], *, all_unreferenced: bool) -> None:
    releases = classify_staged_releases(
        RELEASES_ROOT,
        OPT_REFERENCE_ROOTS,
        list(process_references()),
        options=ReleaseScanOptions(
            sizes=query_opt_sizes(RELEASES_ROOT),
            pointer_files=(CURRENT_RELEASE_FILE, PREVIOUS_RELEASE_FILE),
        ),
    )
    by_name = {d.name: d for d in releases}
    if all_unreferenced:
        targets = [d.name for d in releases if not d.protected]
    else:
        targets = []
        for name in names:
            require(
                OPT_NAME_RE.fullmatch(name) is not None
                or STAGING_DIR_RE.fullmatch(name) is not None,
                f"Invalid release dir name: {name}",
            )
            require(name in by_name, f"{RELEASES_ROOT}/{name} does not exist.")
            require(
                not by_name[name].protected,
                f"Refusing to remove protected release {name}: {'; '.join(by_name[name].reasons)}",
            )
            targets.append(name)
    _safe_remove_subdirs(RELEASES_ROOT, targets, "release")


def action_remove_venvs(names: list[str], *, all_unreferenced: bool) -> None:
    venvs = classify_venvs(
        VENVS_ROOT,
        RELEASES_ROOT,
        OPT_REFERENCE_ROOTS,
        list(process_references()),
        options=ReleaseScanOptions(
            sizes=query_opt_sizes(VENVS_ROOT),
            pointer_files=(CURRENT_RELEASE_FILE, PREVIOUS_RELEASE_FILE),
        ),
    )
    by_name = {d.name: d for d in venvs}
    if all_unreferenced:
        targets = [d.name for d in venvs if not d.protected]
    else:
        targets = []
        for name in names:
            require(bool(re.fullmatch(r"[0-9a-f]{12}", name)), f"Invalid venv dir name: {name}")
            require(name in by_name, f"{VENVS_ROOT}/{name} does not exist.")
            require(
                not by_name[name].protected,
                f"Refusing to remove protected venv {name}: {'; '.join(by_name[name].reasons)}",
            )
            targets.append(name)
    _safe_remove_subdirs(VENVS_ROOT, targets, "venv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "inspect",
            "remove-containers",
            "remove-images",
            "prune-builder",
            "remove-opt-dirs",
            "remove-releases",
            "remove-venvs",
        ),
    )
    parser.add_argument("--keep", action="append", default=[])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--all-stopped", action="store_true")
    parser.add_argument("--container", action="append", default=[])
    parser.add_argument("--all-removable", action="store_true")
    parser.add_argument("--image", action="append", default=[])
    parser.add_argument("--all", action="store_true", dest="prune_all")
    parser.add_argument("--all-unreferenced", action="store_true")
    parser.add_argument("--dir", action="append", default=[])
    args = parser.parse_args()

    require(os.geteuid() == 0, "Run this helper with sudo on the Pilot 0 host.")

    if args.action == "inspect":
        print_inspect(host_state(args.keep), as_json=args.json)
    elif args.action == "remove-containers":
        action_remove_containers(args.container, all_stopped=args.all_stopped)
    elif args.action == "remove-images":
        action_remove_images(args.image, args.keep, all_removable=args.all_removable)
    elif args.action == "prune-builder":
        action_prune_builder(include_all=args.prune_all)
    elif args.action == "remove-opt-dirs":
        action_remove_opt_dirs(args.dir, all_unreferenced=args.all_unreferenced)
    elif args.action == "remove-releases":
        action_remove_releases(args.dir, all_unreferenced=args.all_unreferenced)
    elif args.action == "remove-venvs":
        action_remove_venvs(args.dir, all_unreferenced=args.all_unreferenced)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Cleanup stopped: {error}") from error
