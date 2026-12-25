"""Build immutable hosted EPM release artifacts (admin/operator images + host bundle + manifest).

Supports two delivery modes:
  1. Artifact Registry push (`--push`): builds linux/amd64 OCI images via `docker buildx build`,
     pushes immutable image digests to GCP Artifact Registry, uploads the pre-merged host bundle
     to an Artifact Registry Generic repository, and emits `release-<tag>.json`.
  2. Local offline archive (`--local-archive`): builds linux/amd64 OCI images locally (`--load`),
     saves them to `images-<tag>.tar`, keeps `epm-host-bundle-<tag>.tar.gz` alongside it, and
     emits `release-<tag>.json` for break-glass/air-gapped qualification.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
APPLICATION_DIR = SCRIPTS_DIR.parent
SERVER_DIR = APPLICATION_DIR / "apps" / "server"
for _entry in (str(SERVER_DIR), str(SCRIPTS_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from app.modules.host_agent.infrastructure.host_bundle import (  # noqa: E402
    HostBundleBuildSpec,
    build_host_bundle,
    verify_host_bundle_archive,
)
from app.modules.host_agent.infrastructure.release_manifest import (  # noqa: E402
    HostBundlePin,
    ImagePin,
    ReleaseManifest,
    TAG_RE,
    _assert_not_symlinked,
    _atomic_write_json,
    load_target_host,
    normalize_sha256_digest,
)
import hosted_package  # noqa: E402

AR_REPO_RE = re.compile(
    r"^(?P<location>[a-z0-9-]+)-docker\.pkg\.dev/(?P<project>[a-z0-9-]+)/(?P<repo>[a-z0-9-]+)$"
)
GENERIC_PACKAGE_NAME = "epm-host-bundle"
DEFAULT_BUNDLE_REPO_SUFFIX = "-bundles"


class ReleaseBuildError(RuntimeError):
    """Raised when building or publishing hosted release artifacts fails."""


@dataclass(frozen=True)
class ArtifactRegistryTarget:
    docker_repo: str
    location: str
    project: str
    generic_repo: str


def parse_artifact_registry_repo(
    docker_repo: str, *, generic_repo_override: str | None = None
) -> ArtifactRegistryTarget:
    match = AR_REPO_RE.fullmatch(docker_repo.strip())
    if not match:
        raise ReleaseBuildError(
            f"Invalid GCP Artifact Registry Docker repository URL: {docker_repo!r}"
        )
    generic_repo = generic_repo_override or (match.group("repo") + DEFAULT_BUNDLE_REPO_SUFFIX)
    return ArtifactRegistryTarget(
        docker_repo=docker_repo.strip(),
        location=match.group("location"),
        project=match.group("project"),
        generic_repo=generic_repo,
    )


def build_docker_buildx_command(
    *,
    context_dir: Path,
    image_tag: str,
    architecture: str,
    push: bool,
    iidfile: Path,
) -> list[str]:
    mode_flag = "--push" if push else "--load"
    return [
        "docker",
        "buildx",
        "build",
        "--platform",
        f"linux/{architecture}",
        "--network=none",
        "--provenance=false",
        "--iidfile",
        str(iidfile),
        mode_flag,
        "-t",
        image_tag,
        str(context_dir),
    ]


def build_generic_upload_command(
    *,
    ar_target: ArtifactRegistryTarget,
    release_tag: str,
    archive_path: Path,
) -> list[str]:
    return [
        "gcloud",
        "artifacts",
        "generic",
        "upload",
        f"--project={ar_target.project}",
        f"--location={ar_target.location}",
        f"--repository={ar_target.generic_repo}",
        f"--package={GENERIC_PACKAGE_NAME}",
        f"--version={release_tag}",
        f"--source={archive_path}",
    ]


def _resolve_git_commit(repo_root: Path) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    commit = proc.stdout.strip().lower()
    if proc.returncode == 0 and re.fullmatch(r"[0-9a-f]{7,40}", commit):
        return commit
    return None


def _run_checked(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ReleaseBuildError(
            f"Command failed (exit {proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}"
        )
    return proc.stdout.strip()


def _resolve_pushed_digest(image_tag: str, iidfile: Path, *, push: bool) -> str:
    if push:
        raw = _run_checked(
            [
                "docker",
                "buildx",
                "imagetools",
                "inspect",
                image_tag,
                "--format",
                "{{json .Manifest.Digest}}",
            ]
        )
        return normalize_sha256_digest(json.loads(raw))
    return normalize_sha256_digest(iidfile.read_text(encoding="utf-8").strip())


@dataclass(frozen=True)
class _ImageBuildRequest:
    component: str
    context_dir: Path
    image_tag: str
    architecture: str
    push: bool
    output_dir: Path


def _build_component_image(req: _ImageBuildRequest) -> ImagePin:
    iidfile = req.output_dir / f".{req.component}.iid"
    iidfile.unlink(missing_ok=True)
    try:
        cmd = build_docker_buildx_command(
            context_dir=req.context_dir,
            image_tag=req.image_tag,
            architecture=req.architecture,
            push=req.push,
            iidfile=iidfile,
        )
        _run_checked(cmd)
        digest = _resolve_pushed_digest(req.image_tag, iidfile, push=req.push)
    finally:
        iidfile.unlink(missing_ok=True)
    if req.push:
        repo = req.image_tag.rsplit(":", 1)[0]
        return ImagePin(ref=f"{repo}@{digest}", digest=digest)
    return ImagePin(ref=req.image_tag, digest=digest)


def _require_safe_output_dir(output_dir: Path) -> Path:
    if sys.platform == "darwin" and (
        str(output_dir) == "/tmp" or str(output_dir).startswith("/tmp/")
    ):
        raise ReleaseBuildError(
            "On macOS, /tmp is a symlink to /private/tmp; "
            f"use /private/tmp/... instead of {output_dir}"
        )
    _assert_not_symlinked(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _assert_not_symlinked(output_dir)
    return output_dir


@dataclass(frozen=True)
class ReleaseBuildOptions:
    release_tag: str
    lock_file: Path
    wheelhouse_dir: Path | None
    output_dir: Path
    target: str | None = None
    registry_repo: str | None = None
    generic_repo: str | None = None
    architecture: str = "amd64"
    push: bool = False
    local_archive: bool = False
    host_bundle_only: bool = False
    git_commit: str | None = None
    application_dir: Path = APPLICATION_DIR


def _resolve_target_and_repo(options: ReleaseBuildOptions) -> tuple[ArtifactRegistryTarget, str]:
    if options.target:
        spec = load_target_host(options.target, options.application_dir / "deploy" / "hosts")
        docker_repo = options.registry_repo or spec.gcp.artifact_registry_repo
        image_prefix = spec.host.image_prefix
    else:
        if not options.registry_repo and not options.host_bundle_only:
            raise ReleaseBuildError("Provide either --target or --registry-repo.")
        docker_repo = options.registry_repo or "us-west1-docker.pkg.dev/epm-local/epm-hosted"
        image_prefix = "epm"
    ar_target = parse_artifact_registry_repo(
        docker_repo, generic_repo_override=options.generic_repo
    )
    return ar_target, image_prefix


def execute_release_build(options: ReleaseBuildOptions) -> Path:
    if not TAG_RE.fullmatch(options.release_tag):
        raise ReleaseBuildError(f"Invalid --release-tag: {options.release_tag!r}")
    if options.push and options.local_archive:
        raise ReleaseBuildError("--push and --local-archive are mutually exclusive.")
    if not options.host_bundle_only and options.wheelhouse_dir is None:
        raise ReleaseBuildError("--wheelhouse is required unless --host-bundle-only is set.")

    out_dir = _require_safe_output_dir(options.output_dir)
    ar_target, image_prefix = _resolve_target_and_repo(options)
    git_commit = options.git_commit or _resolve_git_commit(options.application_dir.parent)

    bundle_path = out_dir / f"{GENERIC_PACKAGE_NAME}-{options.release_tag}.tar.gz"
    built_bundle = build_host_bundle(
        HostBundleBuildSpec(
            application_dir=options.application_dir,
            lock_file=options.lock_file,
            output_archive=bundle_path,
            release_tag=options.release_tag,
            git_commit=git_commit,
        )
    )
    verify_host_bundle_archive(built_bundle.archive_path, expected_sha256=built_bundle.sha256)

    if options.push:
        _run_checked(
            build_generic_upload_command(
                ar_target=ar_target,
                release_tag=options.release_tag,
                archive_path=built_bundle.archive_path,
            )
        )
        bundle_ref = (
            f"ar-generic://{ar_target.location}/{ar_target.project}/"
            f"{ar_target.generic_repo}/{GENERIC_PACKAGE_NAME}/{options.release_tag}/"
            f"{built_bundle.archive_path.name}"
        )
    else:
        bundle_ref = f"local://{built_bundle.archive_path.name}"

    if options.host_bundle_only:
        summary_path = out_dir / f"host-bundle-{options.release_tag}.json"
        _atomic_write_json(
            summary_path,
            {
                "release_tag": options.release_tag,
                "bundle_ref": bundle_ref,
                "bundle_sha256": built_bundle.sha256,
                "python_lock_sha256": built_bundle.manifest.python_lock_sha256,
                "seed_dataset_sha256": built_bundle.manifest.seed_dataset_sha256,
            },
        )
        return summary_path

    assert options.wheelhouse_dir is not None
    contexts_dir = out_dir / "contexts"
    contexts_dir.mkdir(exist_ok=True)
    op_ctx = contexts_dir / "operator"
    admin_ctx = contexts_dir / "admin"
    hosted_package.prepare(
        hosted_package.BuildInput(
            component="operator",
            architecture=options.architecture,
            lock=options.lock_file,
            wheelhouse=options.wheelhouse_dir,
            output=op_ctx,
            identity=False,
        ),
        application=options.application_dir,
    )
    hosted_package.prepare(
        hosted_package.BuildInput(
            component="admin",
            architecture=options.architecture,
            lock=options.lock_file,
            wheelhouse=options.wheelhouse_dir,
            output=admin_ctx,
            identity=True,
        ),
        application=options.application_dir,
    )

    if options.push:
        admin_tag = f"{ar_target.docker_repo}/epm-admin:{options.release_tag}"
        op_tag = f"{ar_target.docker_repo}/epm-operator:{options.release_tag}"
    else:
        admin_tag = f"{image_prefix}-admin:{options.release_tag}"
        op_tag = f"{image_prefix}-operator:{options.release_tag}"

    admin_pin = _build_component_image(
        _ImageBuildRequest(
            component="admin",
            context_dir=admin_ctx,
            image_tag=admin_tag,
            architecture=options.architecture,
            push=options.push,
            output_dir=out_dir,
        )
    )
    operator_pin = _build_component_image(
        _ImageBuildRequest(
            component="operator",
            context_dir=op_ctx,
            image_tag=op_tag,
            architecture=options.architecture,
            push=options.push,
            output_dir=out_dir,
        )
    )

    if options.local_archive:
        images_tar = out_dir / f"images-{options.release_tag}.tar"
        _run_checked(["docker", "save", "-o", str(images_tar), admin_tag, op_tag])

    manifest = ReleaseManifest(
        release_tag=options.release_tag,
        release_ref=f"rel:{options.release_tag}",
        created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        git_commit=git_commit,
        schema_compat="greenfield-v1",
        admin_image=admin_pin,
        operator_image=operator_pin,
        host_bundle=HostBundlePin(
            ref=bundle_ref,
            sha256=built_bundle.sha256,
            python_lock_sha256=built_bundle.manifest.python_lock_sha256,
        ),
        seed_dataset_sha256=built_bundle.manifest.seed_dataset_sha256,
    )
    manifest_path = out_dir / f"release-{options.release_tag}.json"
    _atomic_write_json(manifest_path, manifest.model_dump(mode="json"))
    return manifest_path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-tag", required=True)
    parser.add_argument("--target", default=None, help="Host inventory target (candidate|pilot0)")
    parser.add_argument(
        "--registry-repo", default=None, help="Override Artifact Registry Docker repo"
    )
    parser.add_argument(
        "--generic-repo", default=None, help="Override Artifact Registry Generic repo"
    )
    parser.add_argument("--architecture", choices=("amd64", "arm64"), default="amd64")
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--wheelhouse", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--git-commit", default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--push", action="store_true", help="Push images & host bundle to Artifact Registry"
    )
    mode.add_argument(
        "--local-archive",
        action="store_true",
        help="Build locally and emit offline images-<tag>.tar + host bundle",
    )
    mode.add_argument(
        "--host-bundle-only",
        action="store_true",
        help="Build and verify only epm-host-bundle-<tag>.tar.gz without Docker builds",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    os.umask(0o022)
    args = _build_parser().parse_args(argv)
    out = execute_release_build(
        ReleaseBuildOptions(
            release_tag=args.release_tag,
            lock_file=args.lock,
            wheelhouse_dir=args.wheelhouse,
            output_dir=args.output_dir,
            target=args.target,
            registry_repo=args.registry_repo,
            generic_repo=args.generic_repo,
            architecture=args.architecture,
            push=args.push,
            local_archive=args.local_archive,
            host_bundle_only=args.host_bundle_only,
            git_commit=args.git_commit,
        )
    )
    print(str(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
