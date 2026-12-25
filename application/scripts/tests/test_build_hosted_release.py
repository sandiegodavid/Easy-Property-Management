"""Focused tests for build_hosted_release.py and CI workflow invariants (epm-ctl PR 2)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1]
APP_ROOT = SCRIPTS.parent
REPO_ROOT = APP_ROOT.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_hosted_release as bhr  # noqa: E402
import pilot0_release_cleanup as cleanup  # noqa: E402
from app.modules.host_agent.infrastructure.release_manifest import (  # noqa: E402
    ReleaseManifestError,
    load_release_manifest,
    resolve_admin_release,
)

ADMIN_CONFIG_ID = "sha256:" + "a" * 64
ADMIN_MANIFEST_DIGEST = "sha256:" + "1" * 64
OP_CONFIG_ID = "sha256:" + "b" * 64
OP_MANIFEST_DIGEST = "sha256:" + "2" * 64
EXPECTED_IMAGE_BUILDS = 2
ARGPARSE_EXIT_CODE = 2
REMOTE_BUNDLE_NAME = "epm-host-bundle:pilot0-20261225-r1:epm-host-bundle-pilot0-20261225-r1.tar.gz"


def _make_lock_and_wheelhouse(tmp_path: Path) -> tuple[Path, Path]:
    lock = tmp_path / "dependencies.lock"
    lock.write_text("fastapi==0.115.0\n", encoding="utf-8")
    wh = tmp_path / "wheelhouse"
    wh.mkdir()
    return lock, wh


def _write_fake_buildx_metadata(cmd: list[str], *, push: bool) -> None:
    meta_idx = cmd.index("--metadata-file") + 1
    is_admin = "admin" in cmd[-2]
    payload: dict[str, str] = {
        "containerimage.config.digest": ADMIN_CONFIG_ID if is_admin else OP_CONFIG_ID,
    }
    if push:
        payload["containerimage.digest"] = ADMIN_MANIFEST_DIGEST if is_admin else OP_MANIFEST_DIGEST
    Path(cmd[meta_idx]).write_text(json.dumps(payload), encoding="utf-8")


def test_parse_artifact_registry_repo_and_command_builders(tmp_path: Path) -> None:
    ar = bhr.parse_artifact_registry_repo(
        "us-west1-docker.pkg.dev/project-47b72bb7-ba90-42c9-910/epm-hosted"
    )
    assert ar.location == "us-west1"
    assert ar.project == "project-47b72bb7-ba90-42c9-910"
    assert ar.generic_repo == "epm-hosted-bundles"

    build_cmd = bhr.build_docker_buildx_command(
        context_dir=tmp_path / "ctx",
        image_tag="us-west1-docker.pkg.dev/p/r/epm-admin:r1",
        architecture="amd64",
        push=True,
        metadata_file=tmp_path / "meta.json",
    )
    assert "--platform" in build_cmd
    assert "linux/amd64" in build_cmd
    assert "--network=none" in build_cmd
    assert "--provenance=false" in build_cmd
    assert "--metadata-file" in build_cmd
    assert "--push" in build_cmd

    upload_cmd = bhr.build_generic_upload_command(
        ar_target=ar,
        release_tag="pilot0-20261225-r1",
        archive_path=tmp_path / "epm-host-bundle-pilot0-20261225-r1.tar.gz",
    )
    assert upload_cmd[:4] == ["gcloud", "artifacts", "generic", "upload"]
    assert "--repository=epm-hosted-bundles" in upload_cmd
    assert "--package=epm-host-bundle" in upload_cmd
    assert "--version=pilot0-20261225-r1" in upload_cmd

    with pytest.raises(bhr.ReleaseBuildError, match="Invalid GCP Artifact Registry"):
        bhr.parse_artifact_registry_repo("docker.io/user/repo")

    with pytest.raises(bhr.ReleaseBuildError, match="Invalid Artifact Registry Generic"):
        bhr.parse_artifact_registry_repo(
            "us-west1-docker.pkg.dev/project-1/epm-hosted",
            generic_repo_override="../evil/repo",
        )


def test_execute_release_build_push_metadata_ordering_idempotency_and_downstream_compat(
    tmp_path: Path, monkeypatch
) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)
    out_dir = tmp_path / "push-out"
    commands: list[list[str]] = []
    remote_files_payload = "[]"

    def fake_prepare(cfg, *, application):
        cfg.output.mkdir(parents=True, exist_ok=True)
        (cfg.output / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        commands.append(list(cmd))
        if cmd[:3] == ["docker", "buildx", "build"]:
            _write_fake_buildx_metadata(cmd, push=True)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:4] == ["gcloud", "artifacts", "files", "list"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=remote_files_payload, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(bhr.hosted_package, "prepare", fake_prepare)
    monkeypatch.setattr(subprocess, "run", fake_run)

    opts = bhr.ReleaseBuildOptions(
        release_tag="pilot0-20261225-r1",
        lock_file=lock,
        wheelhouse_dir=wh,
        output_dir=out_dir,
        target="pilot0",
        push=True,
        git_commit="aac9195f",
        application_dir=APP_ROOT,
    )
    manifest_path = bhr.execute_release_build(opts)

    # Verify Generic upload happens AFTER BOTH Docker builds/pushes
    build_indices = [i for i, c in enumerate(commands) if c[:3] == ["docker", "buildx", "build"]]
    upload_indices = [
        i for i, c in enumerate(commands) if c[:4] == ["gcloud", "artifacts", "generic", "upload"]
    ]
    assert len(build_indices) == EXPECTED_IMAGE_BUILDS
    assert len(upload_indices) == 1
    assert upload_indices[0] > max(build_indices)
    # No mutable-tag imagetools inspect TOCTOU call
    assert not any(c[:3] == ["docker", "buildx", "imagetools"] for c in commands)

    # Verify ImagePin.digest is Docker Image Config ID while ref uses immutable manifest digest
    manifest = load_release_manifest(manifest_path)
    assert manifest.admin_image.digest == ADMIN_CONFIG_ID
    assert manifest.admin_image.manifest_digest == ADMIN_MANIFEST_DIGEST
    assert manifest.admin_image.ref.endswith(f"/epm-admin@{ADMIN_MANIFEST_DIGEST}")
    assert manifest.operator_image is not None
    assert manifest.operator_image.digest == OP_CONFIG_ID
    assert manifest.operator_image.manifest_digest == OP_MANIFEST_DIGEST
    assert manifest.operator_image.ref.endswith(f"/epm-operator@{OP_MANIFEST_DIGEST}")

    # Verify compatibility with resolve_admin_release() and pilot0_release_cleanup.py
    resolved = resolve_admin_release(current_path=manifest_path, env={})
    assert resolved.image_id == ADMIN_CONFIG_ID
    protected = cleanup.read_release_pointer_digests(
        current_path=manifest_path,
        previous_path=tmp_path / "missing-prev.json",
        unit_file=tmp_path / "missing.service",
        dropin_dir=tmp_path / "missing.d",
        legacy_run_identity=tmp_path / "missing.py",
    )
    assert ADMIN_CONFIG_ID in protected
    assert OP_CONFIG_ID in protected

    # Retry in SAME --output-dir when remote bundle already matches SHA-256 -> idempotent reuse
    assert manifest.host_bundle is not None
    remote_files_payload = json.dumps(
        [
            {
                "name": REMOTE_BUNDLE_NAME,
                "hashes": [{"type": "SHA256", "value": manifest.host_bundle.sha256}],
            }
        ]
    )
    commands.clear()
    bhr.execute_release_build(opts)
    assert not any(c[:4] == ["gcloud", "artifacts", "generic", "upload"] for c in commands)

    # Retry when remote bundle exists with DIFFERENT SHA-256 -> fail closed
    remote_files_payload = json.dumps(
        [
            {
                "name": REMOTE_BUNDLE_NAME,
                "hashes": [{"type": "SHA256", "value": "f" * 64}],
            }
        ]
    )
    with pytest.raises(bhr.ReleaseBuildError, match="SHA-256 mismatch"):
        bhr.execute_release_build(opts)


def test_push_does_not_upload_generic_bundle_when_image_build_fails(
    tmp_path: Path, monkeypatch
) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)
    out_dir = tmp_path / "fail-out"
    commands: list[list[str]] = []

    def fake_prepare(cfg, *, application):
        cfg.output.mkdir(parents=True, exist_ok=True)
        (cfg.output / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        commands.append(list(cmd))
        if cmd[:3] == ["docker", "buildx", "build"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="stdout diag", stderr="stderr diag")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(bhr.hosted_package, "prepare", fake_prepare)
    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(bhr.ReleaseBuildError, match="stdout diag"):
        bhr.execute_release_build(
            bhr.ReleaseBuildOptions(
                release_tag="pilot0-20261225-r1",
                lock_file=lock,
                wheelhouse_dir=wh,
                output_dir=out_dir,
                target="pilot0",
                push=True,
                application_dir=APP_ROOT,
            )
        )
    assert not any(c[0] == "gcloud" for c in commands)


def test_execute_release_build_local_archive_is_retryable_and_saves_images_tar_atomically(
    tmp_path: Path, monkeypatch
) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)
    out_dir = tmp_path / "local-out"

    def fake_prepare(cfg, *, application):
        assert not cfg.output.exists()
        cfg.output.mkdir(parents=True, exist_ok=False)
        (cfg.output / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        if cmd[:3] == ["docker", "buildx", "build"]:
            _write_fake_buildx_metadata(cmd, push=False)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:2] == ["docker", "save"]:
            Path(cmd[3]).write_bytes(b"tar-bytes")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(bhr.hosted_package, "prepare", fake_prepare)
    monkeypatch.setattr(subprocess, "run", fake_run)

    opts = bhr.ReleaseBuildOptions(
        release_tag="h07-20261225-r1",
        lock_file=lock,
        wheelhouse_dir=wh,
        output_dir=out_dir,
        target="candidate",
        local_archive=True,
        git_commit="aac9195f",
        application_dir=APP_ROOT,
    )
    manifest_path = bhr.execute_release_build(opts)
    # Re-running in the exact same output_dir must succeed cleanly with zero leftover .contexts-*
    bhr.execute_release_build(opts)

    manifest = load_release_manifest(manifest_path)
    assert manifest.admin_image.ref == "epm-h07-admin:h07-20261225-r1"
    assert manifest.admin_image.digest == ADMIN_CONFIG_ID
    assert manifest.admin_image.manifest_digest is None
    assert (out_dir / "images-h07-20261225-r1.tar").is_file()
    assert not any(p.name.startswith(".contexts-") for p in out_dir.iterdir())


def test_cli_main_validation_and_error_paths(tmp_path: Path, monkeypatch) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)

    # Missing required mode flag -> argparse exit 2
    with pytest.raises(SystemExit) as exc:
        bhr.main(
            [
                "--release-tag",
                "pilot0-20261225-r1",
                "--target",
                "pilot0",
                "--lock",
                str(lock),
                "--wheelhouse",
                str(wh),
                "--output-dir",
                str(tmp_path / "out"),
            ]
        )
    assert exc.value.code == ARGPARSE_EXIT_CODE

    # Missing --wheelhouse on --local-archive
    with pytest.raises(bhr.ReleaseBuildError, match="--wheelhouse is required"):
        bhr.main(
            [
                "--release-tag",
                "pilot0-20261225-r1",
                "--target",
                "pilot0",
                "--lock",
                str(lock),
                "--output-dir",
                str(tmp_path / "out"),
                "--local-archive",
            ]
        )

    # macOS /tmp guard
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(bhr.ReleaseBuildError, match="/private/tmp"):
        bhr._require_safe_output_dir(Path("/tmp/epm-test"))

    # Symlinked output dir rejected
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "link"
    link_dir.symlink_to(real_dir)
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        bhr.main(
            [
                "--release-tag",
                "pilot0-20261225-r1",
                "--target",
                "pilot0",
                "--lock",
                str(lock),
                "--output-dir",
                str(link_dir),
                "--host-bundle-only",
            ]
        )


def test_ci_workflow_pins_actions_scopes_permissions_and_avoids_run_injection() -> None:
    wf_path = REPO_ROOT / ".github" / "workflows" / "build-hosted-release.yml"
    data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))

    # Top-level permissions must be empty; id-token: write only on build-and-push job
    assert data["permissions"] == {}
    assert "id-token" not in (data["jobs"]["build-local-archive"].get("permissions") or {})
    assert data["jobs"]["build-and-push"]["permissions"].get("id-token") == "write"

    sha_pin_re = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")
    for job_name, job in data["jobs"].items():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses:
                assert sha_pin_re.fullmatch(uses), f"Unpinned action in {job_name}: {uses}"
                if uses.startswith("actions/checkout@"):
                    assert step.get("with", {}).get("persist-credentials") is False
            run_block = step.get("run", "")
            assert "${{ inputs." not in run_block, f"Untrusted inputs interpolation in {job_name}"

    # Verify offline build uploads images-<tag>.tar, uses resolve_lock.py, --seed, and primes uv
    wf_text = wf_path.read_text(encoding="utf-8")
    assert "resolve_lock.py" in wf_text
    assert "uv venv --seed" in wf_text
    assert "build-constraints.txt" in wf_text
    assert "images-${{ inputs.release_tag }}.tar" in wf_text
    assert "us-west1-docker.pkg.dev" not in wf_text
