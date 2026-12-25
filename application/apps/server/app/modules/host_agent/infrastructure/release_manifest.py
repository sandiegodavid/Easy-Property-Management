"""Declarative host inventory and atomic release pointer contracts for hosted EPM."""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LOGGER = logging.getLogger(__name__)

DEFAULT_CURRENT_RELEASE_PATH = Path("/etc/epm/current-release.json")
DEFAULT_PREVIOUS_RELEASE_PATH = Path("/etc/epm/previous-release.json")
DEFAULT_IDENTITY_UNIT_PATH = Path("/etc/systemd/system/epm-h03-identity.service")
DEFAULT_IDENTITY_DROPIN_DIR = Path("/etc/systemd/system/epm-h03-identity.service.d")
DEFAULT_LEGACY_RUN_IDENTITY_PATH = Path("/opt/epm/h0312/run_identity.py")

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
TAG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
RESERVED_RELEASE_NAMES = frozenset({"current", "previous"})
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._-]{0,127}$")
GCP_IDENT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
ENV_ADMIN_SHA_RE = re.compile(r"EPM_ADMIN_IMAGE_SHA=(?:sha256:)?([0-9a-f]{64})\b", re.IGNORECASE)
LEGACY_MANIFEST_RE = re.compile(r'^MANIFEST\s*=\s*"([0-9a-f]{64})"$', re.MULTILINE)
RELEASE_FILE_MODE = 0o644


class ReleaseManifestError(RuntimeError):
    """Raised when a host target spec or release pointer is missing or invalid."""


def normalize_sha256_digest(value: str) -> str:
    """Validate and normalize a 64-hex SHA-256 digest to 'sha256:<64-hex>'."""
    raw = value.strip().lower()
    hex_part = raw[7:] if raw.startswith("sha256:") else raw
    if not HEX64_RE.fullmatch(hex_part):
        raise ReleaseManifestError(f"Invalid SHA-256 digest: {value!r}")
    return f"sha256:{hex_part}"


def reject_secret_keys(data: object) -> None:
    if isinstance(data, dict):
        for key, value in data.items():
            lowered = str(key).lower()
            if any(
                token in lowered
                for token in ("secret", "password", "private_key", "token", "credential")
            ):
                raise ValueError(f"Secret-like key is forbidden in host/release spec: {key!r}")
            reject_secret_keys(value)
    elif isinstance(data, list):
        for item in data:
            reject_secret_keys(item)


_reject_secret_keys = reject_secret_keys


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GcpHostSpec(_StrictModel):
    project: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]
    zone: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]
    vm: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]
    instance_id: Annotated[str, Field(pattern=r"^[0-9]{10,25}$")]
    artifact_registry_repo: Annotated[str, Field(min_length=1, max_length=256)]
    oauth_audience_project: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]


class HostPathsSpec(_StrictModel):
    data_mount: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    data_disk_uuid: Annotated[str, Field(pattern=r"^[0-9a-f-]{36}$")]
    domain: Annotated[str, Field(pattern=DOMAIN_RE.pattern)]
    image_prefix: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
    profile_ref: Annotated[str, Field(pattern=REF_RE.pattern)]
    auth_dir: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    admin_db: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    admin_recovery_db: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    host_inventory_db: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    onboarding_config: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    local_claim_inbox: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]
    current_release_path: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")] = str(
        DEFAULT_CURRENT_RELEASE_PATH
    )
    previous_release_path: Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")] = str(
        DEFAULT_PREVIOUS_RELEASE_PATH
    )

    @field_validator(
        "data_mount",
        "auth_dir",
        "admin_db",
        "admin_recovery_db",
        "host_inventory_db",
        "onboarding_config",
        "local_claim_inbox",
        "current_release_path",
        "previous_release_path",
    )
    @classmethod
    def _reject_parent_traversal(cls, value: str) -> str:
        if ".." in PurePosixPath(value).parts:
            raise ValueError(f"Parent traversal ('..') is forbidden in host path: {value!r}")
        return value


class HostStorageSpec(_StrictModel):
    r2_recovery_bucket: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]
    r2_evidence_bucket: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]
    r2_endpoint: Annotated[str, Field(pattern=r"^https://[A-Za-z0-9._:/-]+$")]


class HostRolloutSpec(_StrictModel):
    canary_slug: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
    allow_zero_op_redeploy: bool
    require_admin_backup_before_restart: bool
    offer_open_claim_in_browser: bool
    default_sync_services: bool
    retained_releases: Annotated[int, Field(ge=1, le=10)] = 2


class HostComponentsSpec(_StrictModel):
    h03_identity: bool = True
    h07_onboarding: bool = True
    storage_001: bool = False


class TargetHostSpec(_StrictModel):
    schema_version: Literal[1] = 1
    target: Annotated[str, Field(pattern=GCP_IDENT_RE.pattern)]
    label: Annotated[str, Field(min_length=1, max_length=64)]
    environment: Literal["staging", "production"]
    gcp: GcpHostSpec
    host: HostPathsSpec
    storage: HostStorageSpec
    rollout: HostRolloutSpec
    components: HostComponentsSpec


class ImagePin(_StrictModel):
    ref: Annotated[str, Field(min_length=1, max_length=300)]
    digest: Annotated[str, Field(pattern=DIGEST_RE.pattern)]
    manifest_digest: Annotated[str, Field(pattern=DIGEST_RE.pattern)] | None = None


class HostBundlePin(_StrictModel):
    ref: Annotated[str, Field(min_length=1, max_length=300)]
    sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]
    python_lock_sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)]


class ReleaseManifest(_StrictModel):
    schema_version: Literal[1] = 1
    release_tag: Annotated[str, Field(pattern=TAG_RE.pattern)]
    release_ref: Annotated[str, Field(pattern=REF_RE.pattern)]
    created_at: Annotated[str, Field(min_length=10, max_length=64)]
    git_commit: Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")] | None = None
    schema_compat: Annotated[str, Field(pattern=REF_RE.pattern)] = "greenfield-v1"
    admin_image: ImagePin
    operator_image: ImagePin | None = None
    host_bundle: HostBundlePin | None = None
    seed_dataset_sha256: Annotated[str, Field(pattern=HEX64_RE.pattern)] | None = None

    @field_validator("release_tag")
    @classmethod
    def _reject_reserved_tag(cls, value: str) -> str:
        if value in RESERVED_RELEASE_NAMES:
            raise ValueError(f"Reserved release_tag is forbidden: {value!r}")
        return value

    @field_validator("created_at")
    @classmethod
    def _validate_created_at(cls, value: str) -> str:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value

    def pin_identity(self) -> dict[str, object]:
        """Return release content excluding created_at for idempotent comparisons."""
        data = self.model_dump(mode="json")
        data.pop("created_at", None)
        return data


@dataclass(frozen=True)
class ResolvedAdminRelease:
    digest_hex: str
    image_id: str
    release_ref: str
    release_tag: str | None
    source: str


def assert_not_symlinked(path: Path) -> None:
    """Reject symlinks on the target path or any ancestor component (including dangling)."""
    current = path
    while True:
        if current.is_symlink():
            raise ReleaseManifestError(f"Symlink path is not allowed: {current}")
        parent = current.parent
        if parent == current:
            break
        current = parent


_assert_not_symlinked = assert_not_symlinked


def _read_text_nofollow(path: Path) -> str:
    """Read a regular file safely without following symlinks."""
    assert_not_symlinked(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError as exc:
        raise ReleaseManifestError(f"File not found: {path}") from exc
    except OSError as exc:
        raise ReleaseManifestError(f"Cannot safely open {path}: {exc}") from exc
    with os.fdopen(fd, "r", encoding="utf-8") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ReleaseManifestError(f"Not a regular file: {path}")
        return handle.read()


def fsync_directory(directory: Path) -> None:
    assert_not_symlinked(directory)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    dir_fd = os.open(directory, flags)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


_fsync_directory = fsync_directory


def atomic_write_json(
    path: Path, payload: Mapping[str, object], mode: int = RELEASE_FILE_MODE
) -> None:
    assert_not_symlinked(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    assert_not_symlinked(path)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.tmp.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        fsync_directory(path.parent)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


_atomic_write_json = atomic_write_json


def default_hosts_dir() -> Path:
    return Path(__file__).resolve().parents[6] / "deploy" / "hosts"


def load_target_host(target: str, hosts_dir: Path | None = None) -> TargetHostSpec:
    if not GCP_IDENT_RE.fullmatch(target):
        raise ReleaseManifestError(f"Invalid target name: {target!r}")
    root = hosts_dir or default_hosts_dir()
    path = root / f"{target}.json"
    raw = json.loads(_read_text_nofollow(path))
    _reject_secret_keys(raw)
    spec = TargetHostSpec.model_validate(raw)
    if spec.target != target:
        raise ReleaseManifestError(
            f"Target mismatch in {path}: expected {target}, got {spec.target}"
        )
    return spec


def load_release_manifest(path: Path = DEFAULT_CURRENT_RELEASE_PATH) -> ReleaseManifest:
    text = _read_text_nofollow(path)
    try:
        raw = json.loads(text)
        _reject_secret_keys(raw)
        return ReleaseManifest.model_validate(raw)
    except Exception as exc:
        raise ReleaseManifestError(f"Invalid release manifest at {path}: {exc}") from exc


def write_release_manifest(
    manifest: ReleaseManifest,
    *,
    current_path: Path = DEFAULT_CURRENT_RELEASE_PATH,
    previous_path: Path = DEFAULT_PREVIOUS_RELEASE_PATH,
) -> bool:
    """Atomically write current-release.json, preserving the prior release in previous-release.json.

    Compares release pin content excluding created_at so retries are idempotent and never clobber
    previous-release.json. Returns True if the pointer changed, False on no-op.
    """
    _assert_not_symlinked(current_path)
    _assert_not_symlinked(previous_path)
    if current_path.exists():
        prior = load_release_manifest(current_path)
        if prior.pin_identity() == manifest.pin_identity():
            return False
        _atomic_write_json(previous_path, prior.model_dump(mode="json"))
    _atomic_write_json(current_path, manifest.model_dump(mode="json"))
    return True


def resolve_admin_release(
    *,
    current_path: Path = DEFAULT_CURRENT_RELEASE_PATH,
    env: Mapping[str, str] | None = None,
) -> ResolvedAdminRelease:
    """Resolve active Admin image digest and release_ref fail-closed."""
    _assert_not_symlinked(current_path)
    if current_path.exists():
        manifest = load_release_manifest(current_path)
        digest_hex = manifest.admin_image.digest.removeprefix("sha256:")
        return ResolvedAdminRelease(
            digest_hex=digest_hex,
            image_id=manifest.admin_image.digest,
            release_ref=manifest.release_ref,
            release_tag=manifest.release_tag,
            source=str(current_path),
        )
    active_env = os.environ if env is None else env
    raw_sha = active_env.get("EPM_ADMIN_IMAGE_SHA", "").strip()
    if raw_sha:
        normalized = normalize_sha256_digest(raw_sha)
        digest_hex = normalized.removeprefix("sha256:")
        raw_ref = active_env.get("EPM_ADMIN_RELEASE_REF", "").strip()
        if raw_ref:
            if not REF_RE.fullmatch(raw_ref):
                raise ReleaseManifestError(f"Invalid EPM_ADMIN_RELEASE_REF: {raw_ref!r}")
            release_ref = raw_ref
        else:
            release_ref = f"rel:env-{digest_hex[:12]}"
        LOGGER.warning(
            "legacy_env_release_pin_used: %s missing; using EPM_ADMIN_IMAGE_SHA",
            current_path,
        )
        return ResolvedAdminRelease(
            digest_hex=digest_hex,
            image_id=normalized,
            release_ref=release_ref,
            release_tag=None,
            source="env:EPM_ADMIN_IMAGE_SHA",
        )
    raise ReleaseManifestError(
        f"No active Admin release found: {current_path} is absent and EPM_ADMIN_IMAGE_SHA is unset"
    )


def _digests_from_release_file(path: Path) -> set[str]:
    _assert_not_symlinked(path)
    if not path.exists():
        return set()
    manifest = load_release_manifest(path)
    digests = {manifest.admin_image.digest}
    if manifest.operator_image is not None:
        digests.add(manifest.operator_image.digest)
    return digests


def _digests_from_systemd_units(unit_paths: Iterable[Path]) -> set[str]:
    found: set[str] = set()
    for unit_path in unit_paths:
        if not unit_path.is_file():
            continue
        text = unit_path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            for match in ENV_ADMIN_SHA_RE.finditer(stripped):
                found.add(f"sha256:{match.group(1).lower()}")
    return found


def collect_protected_release_digests(
    *,
    current_path: Path = DEFAULT_CURRENT_RELEASE_PATH,
    previous_path: Path = DEFAULT_PREVIOUS_RELEASE_PATH,
    identity_unit_paths: Iterable[Path] = (DEFAULT_IDENTITY_UNIT_PATH,),
    identity_dropin_dir: Path | None = DEFAULT_IDENTITY_DROPIN_DIR,
    legacy_run_identity_path: Path = DEFAULT_LEGACY_RUN_IDENTITY_PATH,
) -> set[str]:
    """Return the union of all active/rollback Admin and Operator image digests."""
    protected: set[str] = set()
    protected.update(_digests_from_release_file(current_path))
    protected.update(_digests_from_release_file(previous_path))
    all_units = list(identity_unit_paths)
    if identity_dropin_dir is not None and identity_dropin_dir.is_dir():
        all_units.extend(sorted(identity_dropin_dir.glob("*.conf")))
    protected.update(_digests_from_systemd_units(all_units))
    if legacy_run_identity_path.is_file():
        text = legacy_run_identity_path.read_text(encoding="utf-8", errors="replace")
        match = LEGACY_MANIFEST_RE.search(text)
        if match:
            protected.add(f"sha256:{match.group(1).lower()}")
    return protected


def render_target_shell_exports(spec: TargetHostSpec) -> str:
    """Render shlex-quoted EPM_HOST_* shell assignments for wizard scripts."""
    audience_url = (
        f"https://console.cloud.google.com/auth/audience?project={spec.gcp.oauth_audience_project}"
    )
    pairs = {
        "EPM_HOST_TARGET": spec.target,
        "EPM_HOST_LABEL": spec.label,
        "EPM_HOST_ENVIRONMENT": spec.environment,
        "EPM_HOST_PROJECT": spec.gcp.project,
        "EPM_HOST_ZONE": spec.gcp.zone,
        "EPM_HOST_VM": spec.gcp.vm,
        "EPM_HOST_INSTANCE_ID": spec.gcp.instance_id,
        "EPM_HOST_ARTIFACT_REPO": spec.gcp.artifact_registry_repo,
        "EPM_HOST_AUDIENCE_URL": audience_url,
        "EPM_HOST_DATA_MOUNT": spec.host.data_mount,
        "EPM_HOST_DISK_UUID": spec.host.data_disk_uuid,
        "EPM_HOST_DOMAIN": spec.host.domain,
        "EPM_HOST_IMAGE_PREFIX": spec.host.image_prefix,
        "EPM_HOST_PROFILE_REF": spec.host.profile_ref,
        "EPM_HOST_AUTH_DIR": spec.host.auth_dir,
        "EPM_HOST_ADMIN_DB": spec.host.admin_db,
        "EPM_HOST_ADMIN_RECOVERY_DB": spec.host.admin_recovery_db,
        "EPM_HOST_INVENTORY_DB": spec.host.host_inventory_db,
        "EPM_HOST_ONBOARDING_CONFIG": spec.host.onboarding_config,
        "EPM_HOST_INBOX_FILE": spec.host.local_claim_inbox,
        "EPM_HOST_CURRENT_RELEASE": spec.host.current_release_path,
        "EPM_HOST_PREVIOUS_RELEASE": spec.host.previous_release_path,
        "EPM_HOST_R2_RECOVERY_BUCKET": spec.storage.r2_recovery_bucket,
        "EPM_HOST_R2_EVIDENCE_BUCKET": spec.storage.r2_evidence_bucket,
        "EPM_HOST_R2_ENDPOINT": spec.storage.r2_endpoint,
        "EPM_HOST_CANARY_SLUG": spec.rollout.canary_slug,
        "EPM_HOST_REQUIRE_ADMIN_BACKUP": str(
            spec.rollout.require_admin_backup_before_restart
        ).lower(),
        "EPM_HOST_OFFER_OPEN_CLAIM": str(spec.rollout.offer_open_claim_in_browser).lower(),
        "EPM_HOST_DEFAULT_SYNC_SERVICES": str(spec.rollout.default_sync_services).lower(),
    }
    return "\n".join(f"{key}={shlex.quote(value)}" for key, value in pairs.items()) + "\n"


def _inspect_live_image_pin(image_ref: str) -> ImagePin:
    raw = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image_ref],
        text=True,
        timeout=20,
    ).strip()
    return ImagePin(ref=image_ref, digest=normalize_sha256_digest(raw))


def _cmd_show_target(args: argparse.Namespace) -> int:
    spec = load_target_host(args.target, Path(args.hosts_dir) if args.hosts_dir else None)
    if args.format == "json":
        print(json.dumps(spec.model_dump(mode="json"), indent=2, sort_keys=True))
    else:
        sys.stdout.write(render_target_shell_exports(spec))
    return 0


def _cmd_write_pointer(args: argparse.Namespace) -> int:
    admin_digest = normalize_sha256_digest(args.admin_digest)
    admin_ref = args.admin_ref or admin_digest
    operator_pin = None
    if args.operator_digest:
        op_digest = normalize_sha256_digest(args.operator_digest)
        operator_pin = ImagePin(ref=args.operator_ref or op_digest, digest=op_digest)
    manifest = ReleaseManifest(
        release_tag=args.release_tag,
        release_ref=args.release_ref or f"rel:{args.release_tag}",
        created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        git_commit=args.git_commit,
        admin_image=ImagePin(ref=admin_ref, digest=admin_digest),
        operator_image=operator_pin,
    )
    changed = write_release_manifest(
        manifest,
        current_path=Path(args.current_path),
        previous_path=Path(args.previous_path),
    )
    print(
        json.dumps(
            {
                "changed": changed,
                "release_tag": manifest.release_tag,
                "admin_digest": admin_digest,
            }
        )
    )
    return 0


def _cmd_seed_from_live(args: argparse.Namespace) -> int:
    admin_pin = _inspect_live_image_pin(args.admin_image)
    operator_pin = _inspect_live_image_pin(args.operator_image) if args.operator_image else None
    manifest = ReleaseManifest(
        release_tag=args.release_tag,
        release_ref=args.release_ref or f"rel:{args.release_tag}",
        created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        admin_image=admin_pin,
        operator_image=operator_pin,
    )
    changed = write_release_manifest(
        manifest,
        current_path=Path(args.current_path),
        previous_path=Path(args.previous_path),
    )
    print(
        json.dumps(
            {
                "changed": changed,
                "current_path": args.current_path,
                "admin_digest": admin_pin.digest,
            }
        )
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="EPM declarative host inventory & release pointer CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    show = sub.add_parser(
        "show-target",
        aliases=["print-target-env"],
        help="Validate and emit host target config",
    )
    show.add_argument("--target", required=True)
    show.add_argument("--hosts-dir", default=None)
    show.add_argument("--format", choices=("shell", "json"), default="shell")
    show.set_defaults(func=_cmd_show_target)

    write = sub.add_parser("write-pointer", help="Atomically write /etc/epm/current-release.json")
    write.add_argument("--release-tag", required=True)
    write.add_argument("--release-ref", default=None)
    write.add_argument("--git-commit", default=None)
    write.add_argument("--admin-digest", required=True)
    write.add_argument("--admin-ref", default=None)
    write.add_argument("--operator-digest", default=None)
    write.add_argument("--operator-ref", default=None)
    write.add_argument("--current-path", default=str(DEFAULT_CURRENT_RELEASE_PATH))
    write.add_argument("--previous-path", default=str(DEFAULT_PREVIOUS_RELEASE_PATH))
    write.set_defaults(func=_cmd_write_pointer)

    seed = sub.add_parser(
        "seed-from-live", help="Seed current-release.json from local Docker image refs"
    )
    seed.add_argument("--release-tag", required=True)
    seed.add_argument("--release-ref", default=None)
    seed.add_argument("--admin-image", required=True)
    seed.add_argument("--operator-image", default=None)
    seed.add_argument("--current-path", default=str(DEFAULT_CURRENT_RELEASE_PATH))
    seed.add_argument("--previous-path", default=str(DEFAULT_PREVIOUS_RELEASE_PATH))
    seed.set_defaults(func=_cmd_seed_from_live)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
