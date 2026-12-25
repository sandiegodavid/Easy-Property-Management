"""Focused tests for build_hosted_release.py (epm-ctl PR 2)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
APP_ROOT = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_hosted_release as bhr  # noqa: E402
from app.modules.host_agent.infrastructure.release_manifest import (  # noqa: E402
    ReleaseManifestError,
    load_release_manifest,
)

ADMIN_DIGEST = "sha256:" + "a" * 64
OP_DIGEST = "sha256:" + "b" * 64


def _make_lock_and_wheelhouse(tmp_path: Path) -> tuple[Path, Path]:
    lock = tmp_path / "dependencies.lock"
    lock.write_text("fastapi==0.115.0\n", encoding="utf-8")
    wh = tmp_path / "wheelhouse"
    wh.mkdir()
    return lock, wh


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
        iidfile=tmp_path / "iid",
    )
    assert "--platform" in build_cmd
    assert "linux/amd64" in build_cmd
    assert "--network=none" in build_cmd
    assert "--provenance=false" in build_cmd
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


def test_execute_release_build_host_bundle_only_emits_verified_bundle(tmp_path: Path) -> None:
    lock, _ = _make_lock_and_wheelhouse(tmp_path)
    out_dir = tmp_path / "out"
    summary_path = bhr.execute_release_build(
        bhr.ReleaseBuildOptions(
            release_tag="pilot0-20261225-r1",
            lock_file=lock,
            wheelhouse_dir=None,
            output_dir=out_dir,
            target="pilot0",
            host_bundle_only=True,
            git_commit="aac9195f",
            application_dir=APP_ROOT,
        )
    )
    assert summary_path.is_file()
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["release_tag"] == "pilot0-20261225-r1"
    assert summary["bundle_ref"] == "local://epm-host-bundle-pilot0-20261225-r1.tar.gz"
    assert (out_dir / "epm-host-bundle-pilot0-20261225-r1.tar.gz").is_file()


def test_execute_release_build_push_mode_emits_valid_release_manifest(
    tmp_path: Path, monkeypatch
) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)
    out_dir = tmp_path / "push-out"
    commands: list[list[str]] = []

    def fake_prepare(cfg, *, application):
        cfg.output.mkdir(parents=True, exist_ok=True)
        (cfg.output / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        commands.append(list(cmd))
        if cmd[:3] == ["docker", "buildx", "build"]:
            iid_idx = cmd.index("--iidfile") + 1
            digest = ADMIN_DIGEST if "epm-admin" in cmd[-2] else OP_DIGEST
            Path(cmd[iid_idx]).write_text(digest, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:3] == ["docker", "buildx", "imagetools"]:
            digest = ADMIN_DIGEST if "epm-admin" in cmd[4] else OP_DIGEST
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(digest), stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(bhr.hosted_package, "prepare", fake_prepare)
    monkeypatch.setattr(subprocess, "run", fake_run)

    manifest_path = bhr.execute_release_build(
        bhr.ReleaseBuildOptions(
            release_tag="pilot0-20261225-r1",
            lock_file=lock,
            wheelhouse_dir=wh,
            output_dir=out_dir,
            target="pilot0",
            push=True,
            git_commit="aac9195f",
            application_dir=APP_ROOT,
        )
    )

    manifest = load_release_manifest(manifest_path)
    assert manifest.release_tag == "pilot0-20261225-r1"
    assert manifest.release_ref == "rel:pilot0-20261225-r1"
    assert manifest.admin_image.digest == ADMIN_DIGEST
    assert manifest.admin_image.ref.endswith(f"/epm-admin@{ADMIN_DIGEST}")
    assert manifest.operator_image is not None
    assert manifest.operator_image.digest == OP_DIGEST
    assert manifest.operator_image.ref.endswith(f"/epm-operator@{OP_DIGEST}")
    assert manifest.host_bundle is not None
    assert manifest.host_bundle.ref.startswith(
        "ar-generic://us-west1/project-47b72bb7-ba90-42c9-910/epm-hosted-bundles/epm-host-bundle/"
    )
    assert any(cmd[:4] == ["gcloud", "artifacts", "generic", "upload"] for cmd in commands)


def test_execute_release_build_local_archive_mode_saves_images_tar(
    tmp_path: Path, monkeypatch
) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)
    out_dir = tmp_path / "local-out"
    commands: list[list[str]] = []

    def fake_prepare(cfg, *, application):
        cfg.output.mkdir(parents=True, exist_ok=True)
        (cfg.output / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")

    def fake_run(cmd, **kwargs):
        commands.append(list(cmd))
        if cmd[:3] == ["docker", "buildx", "build"]:
            iid_idx = cmd.index("--iidfile") + 1
            digest = ADMIN_DIGEST if "admin:" in cmd[-2] else OP_DIGEST
            Path(cmd[iid_idx]).write_text(digest, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:2] == ["docker", "save"]:
            Path(cmd[3]).write_bytes(b"tar-bytes")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(bhr.hosted_package, "prepare", fake_prepare)
    monkeypatch.setattr(subprocess, "run", fake_run)

    manifest_path = bhr.execute_release_build(
        bhr.ReleaseBuildOptions(
            release_tag="h07-20261225-r1",
            lock_file=lock,
            wheelhouse_dir=wh,
            output_dir=out_dir,
            target="candidate",
            local_archive=True,
            git_commit="aac9195f",
            application_dir=APP_ROOT,
        )
    )
    manifest = load_release_manifest(manifest_path)
    assert manifest.admin_image.ref == "epm-h07-admin:h07-20261225-r1"
    assert manifest.operator_image is not None
    assert manifest.operator_image.ref == "epm-h07-operator:h07-20261225-r1"
    assert manifest.host_bundle is not None
    assert manifest.host_bundle.ref == "local://epm-host-bundle-h07-20261225-r1.tar.gz"
    assert (out_dir / "images-h07-20261225-r1.tar").is_file()
    assert not any(cmd[0] == "gcloud" for cmd in commands)


def test_execute_release_build_rejects_bad_flags_and_symlinks(tmp_path: Path) -> None:
    lock, wh = _make_lock_and_wheelhouse(tmp_path)
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "link-out"
    link_dir.symlink_to(real_dir)

    with pytest.raises(ReleaseManifestError, match="Symlink"):
        bhr.execute_release_build(
            bhr.ReleaseBuildOptions(
                release_tag="pilot0-20261225-r1",
                lock_file=lock,
                wheelhouse_dir=wh,
                output_dir=link_dir,
                target="pilot0",
                host_bundle_only=True,
                application_dir=APP_ROOT,
            )
        )

    with pytest.raises(bhr.ReleaseBuildError, match="mutually exclusive"):
        bhr.execute_release_build(
            bhr.ReleaseBuildOptions(
                release_tag="pilot0-20261225-r1",
                lock_file=lock,
                wheelhouse_dir=wh,
                output_dir=tmp_path / "ok",
                target="pilot0",
                push=True,
                local_archive=True,
                application_dir=APP_ROOT,
            )
        )
