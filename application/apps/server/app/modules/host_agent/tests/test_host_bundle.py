"""Focused tests for deterministic pre-merged host bundle packaging and verification (PR 2)."""

from __future__ import annotations

import gzip
import io
import json
import tarfile
from pathlib import Path

import pytest

from app.modules.host_agent.infrastructure.host_bundle import (
    ALL_HOSTED_STORES,
    HostBundleBuildSpec,
    HostBundleError,
    build_host_bundle,
    verify_host_bundle_archive,
)
from app.modules.host_agent.infrastructure.release_manifest import ReleaseManifestError

APP_ROOT = Path(__file__).resolve().parents[6]


def _write_lock(tmp_path: Path) -> Path:
    lock = tmp_path / "dependencies.lock"
    lock.write_text("fastapi==0.115.0\n", encoding="utf-8")
    return lock


def test_build_and_verify_real_host_bundle_is_deterministic_and_complete(tmp_path: Path) -> None:
    lock = _write_lock(tmp_path)
    out1 = tmp_path / "bundle-1.tar.gz"
    out2 = tmp_path / "bundle-2.tar.gz"

    b1 = build_host_bundle(
        HostBundleBuildSpec(
            application_dir=APP_ROOT,
            lock_file=lock,
            output_archive=out1,
            release_tag="pilot0-20261225-r1",
            git_commit="aac9195f",
        )
    )
    b2 = build_host_bundle(
        HostBundleBuildSpec(
            application_dir=APP_ROOT,
            lock_file=lock,
            output_archive=out2,
            release_tag="pilot0-20261225-r1",
            git_commit="aac9195f",
        )
    )

    # Reproducible build: identical bytes and SHA-256 across invocations
    assert b1.sha256 == b2.sha256
    assert out1.read_bytes() == out2.read_bytes()

    verified = verify_host_bundle_archive(out1, expected_sha256=b1.sha256)
    assert verified == b1.manifest
    assert verified.included_stores == ALL_HOSTED_STORES

    paths = {entry.path for entry in verified.files}
    assert "alembic.ini" in paths
    assert "database/hosted_ddl.py" in paths
    assert "database/sqlite-migrations/env.py" in paths
    assert "database/admin-migrations/env.py" in paths
    assert "database/admin-recovery-migrations/env.py" in paths
    assert "database/host-inventory-migrations/env.py" in paths
    assert "database/hosted-access-migrations/env.py" in paths
    assert "database/recovery-migrations/env.py" in paths
    assert "gcp/run_identity.py" in paths
    assert "gcp/candidate_onboarding.py" in paths
    assert "gcp/launch_operator.py" in paths
    assert "gcp/operator_backup_runner.py" in paths
    assert "demo/dataset.json" in paths
    assert "demo/seed.py" in paths
    assert "dependencies.lock" in paths
    assert "app/modules/host_agent/infrastructure/release_manifest.py" in paths
    assert "app/modules/host_agent/infrastructure/host_bundle.py" in paths
    # Tests and caches must never be packaged
    assert not any("/tests/" in p or "__pycache__" in p for p in paths)


def test_verify_host_bundle_rejects_wrong_sha_tampered_file_and_extra_entries(
    tmp_path: Path,
) -> None:
    lock = _write_lock(tmp_path)
    out = tmp_path / "bundle.tar.gz"
    build_host_bundle(
        HostBundleBuildSpec(
            application_dir=APP_ROOT,
            lock_file=lock,
            output_archive=out,
            release_tag="pilot0-20261225-r1",
        )
    )

    with pytest.raises(HostBundleError, match="SHA-256 mismatch"):
        verify_host_bundle_archive(out, expected_sha256="0" * 64)

    # Extract members and tamper with one file
    members: dict[str, bytes] = {}
    with tarfile.open(out, "r:gz") as tf:
        for m in tf.getmembers():
            if m.isreg():
                extracted = tf.extractfile(m)
                assert extracted is not None
                members[m.name] = extracted.read()

    def write_custom(path: Path, custom_members: dict[str, bytes]) -> None:
        with tarfile.open(path, "w:gz") as tf:
            for name, data in custom_members.items():
                info = tarfile.TarInfo(name=name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))

    tampered_file = tmp_path / "tampered.tar.gz"
    bad_members = dict(members)
    bad_members["demo/seed.py"] = b"# modified\n"
    write_custom(tampered_file, bad_members)
    with pytest.raises(HostBundleError, match="Checksum or size mismatch"):
        verify_host_bundle_archive(tampered_file)

    extra_file = tmp_path / "extra.tar.gz"
    extra_members = dict(members)
    extra_members["gcp/unlisted.py"] = b"x = 1\n"
    write_custom(extra_file, extra_members)
    with pytest.raises(HostBundleError, match="inventory mismatch"):
        verify_host_bundle_archive(extra_file)

    # Reject symlink tar entry
    symlink_tar = tmp_path / "symlink.tar.gz"
    with tarfile.open(symlink_tar, "w:gz") as tf:
        link = tarfile.TarInfo(name="gcp/evil")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        tf.addfile(link)
    with pytest.raises(HostBundleError, match="non-regular tar entry"):
        verify_host_bundle_archive(symlink_tar)

    # Reject AppleDouble and traversal paths
    apple_tar = tmp_path / "apple.tar.gz"
    write_custom(apple_tar, {"gcp/._run_identity.py": b"junk"})
    with pytest.raises(HostBundleError, match="Invalid host bundle archive"):
        verify_host_bundle_archive(apple_tar)

    traversal_tar = tmp_path / "traversal.tar.gz"
    write_custom(traversal_tar, {"../escape.txt": b"junk"})
    with pytest.raises(HostBundleError, match="Invalid host bundle archive"):
        verify_host_bundle_archive(traversal_tar)

    # Reject symlinked archive path itself
    link_archive = tmp_path / "link.tar.gz"
    link_archive.symlink_to(out)
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        verify_host_bundle_archive(link_archive)


def test_build_host_bundle_rejects_bad_tag_and_private_key_material(tmp_path: Path) -> None:
    lock = _write_lock(tmp_path)
    with pytest.raises(HostBundleError, match="Invalid release_tag"):
        build_host_bundle(
            HostBundleBuildSpec(
                application_dir=APP_ROOT,
                lock_file=lock,
                output_archive=tmp_path / "bad.tar.gz",
                release_tag="BAD TAG!",
            )
        )

    # Reject private key material inside a tar archive during verification
    key_tar = tmp_path / "key.tar.gz"
    with gzip.open(key_tar, "wb") as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            payload = b"-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n"
            info = tarfile.TarInfo(name="gcp/leak.py")
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
    with pytest.raises(HostBundleError, match="Private key material"):
        verify_host_bundle_archive(key_tar)


def test_bundle_manifest_requires_all_six_stores() -> None:
    with pytest.raises(ValueError, match="all 6 stores"):
        from app.modules.host_agent.infrastructure.host_bundle import BundleManifest

        BundleManifest.model_validate_json(
            json.dumps(
                {
                    "schema_version": 1,
                    "release_tag": "pilot0-20261225-r1",
                    "created_at": "2026-12-25T16:00:00Z",
                    "python_lock_sha256": "a" * 64,
                    "seed_dataset_sha256": "b" * 64,
                    "included_stores": ["admin", "business"],
                    "files": [],
                }
            )
        )
