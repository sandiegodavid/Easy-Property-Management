"""Focused tests for deterministic pre-merged host bundle packaging and verification (PR 2)."""

from __future__ import annotations

import gzip
import io
import json
import shutil
import tarfile
from pathlib import Path

import pytest

from app.modules.host_agent.infrastructure.host_bundle import (
    ALL_HOSTED_STORES,
    EXECUTABLE_GCP_FILES,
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


def _extract_tar_members(archive_path: Path) -> dict[str, tuple[bytes, int]]:
    members: dict[str, tuple[bytes, int]] = {}
    with tarfile.open(archive_path, "r:gz") as tf:
        for m in tf.getmembers():
            if m.isreg():
                extracted = tf.extractfile(m)
                assert extracted is not None
                members[m.name] = (extracted.read(), m.mode)
    return members


def _write_custom_tar(path: Path, custom_members: dict[str, tuple[bytes, int]]) -> None:
    with tarfile.open(path, "w:gz") as tf:
        for name, (data, mode) in custom_members.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))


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

    assert b1.sha256 == b2.sha256
    assert out1.read_bytes() == out2.read_bytes()

    verified = verify_host_bundle_archive(out1, expected_sha256=b1.sha256)
    assert verified == b1.manifest
    assert verified.included_stores == ALL_HOSTED_STORES

    by_path = {entry.path: entry for entry in verified.files}
    assert "alembic.ini" in by_path
    assert "database/hosted_ddl.py" in by_path
    assert "database/sqlite-migrations/env.py" in by_path
    assert "database/admin-migrations/env.py" in by_path
    assert "database/admin-recovery-migrations/env.py" in by_path
    assert "database/host-inventory-migrations/env.py" in by_path
    assert "database/hosted-access-migrations/env.py" in by_path
    assert "database/recovery-migrations/env.py" in by_path
    assert "gcp/run_identity.py" in by_path
    assert "gcp/candidate_onboarding.py" in by_path
    assert "gcp/launch_operator.py" in by_path
    assert "gcp/operator_backup_runner.py" in by_path
    assert "demo/dataset.json" in by_path
    assert "demo/seed.py" in by_path
    assert "dependencies.lock" in by_path
    assert "app/modules/host_agent/infrastructure/release_manifest.py" in by_path
    assert "app/modules/host_agent/infrastructure/host_bundle.py" in by_path
    assert not any("/tests/" in p or "__pycache__" in p for p in by_path)

    # Verify 0755 vs 0644 mode preservation in both manifest and tar archive
    members = _extract_tar_members(out1)
    for exec_name in EXECUTABLE_GCP_FILES:
        assert by_path[f"gcp/{exec_name}"].mode == "0755"
        assert members[f"gcp/{exec_name}"][1] == 0o755
    assert by_path["gcp/run_identity.py"].mode == "0644"
    assert members["gcp/run_identity.py"][1] == 0o644


def test_verify_host_bundle_rejects_tampered_extra_bad_sha_and_lock_dataset_mismatch(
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

    members = _extract_tar_members(out)

    tampered_file = tmp_path / "tampered.tar.gz"
    bad_members = dict(members)
    bad_members["demo/seed.py"] = (b"# modified\n", 0o644)
    _write_custom_tar(tampered_file, bad_members)
    with pytest.raises(HostBundleError, match="Checksum or size mismatch"):
        verify_host_bundle_archive(tampered_file)

    extra_file = tmp_path / "extra.tar.gz"
    extra_members = dict(members)
    extra_members["gcp/unlisted.py"] = (b"x = 1\n", 0o644)
    _write_custom_tar(extra_file, extra_members)
    with pytest.raises(HostBundleError, match="inventory mismatch"):
        verify_host_bundle_archive(extra_file)

    # Manifest python_lock_sha256 mismatch even when file entry matches
    bad_lock_manifest = json.loads(members["bundle-manifest.json"][0].decode("utf-8"))
    bad_lock_manifest["python_lock_sha256"] = "0" * 64
    lock_mismatch_members = dict(members)
    lock_mismatch_members["bundle-manifest.json"] = (
        json.dumps(bad_lock_manifest).encode("utf-8"),
        0o644,
    )
    lock_mismatch_tar = tmp_path / "lock-mismatch.tar.gz"
    _write_custom_tar(lock_mismatch_tar, lock_mismatch_members)
    with pytest.raises(HostBundleError, match="python_lock_sha256"):
        verify_host_bundle_archive(lock_mismatch_tar)

    # Manifest seed_dataset_sha256 mismatch
    bad_ds_manifest = json.loads(members["bundle-manifest.json"][0].decode("utf-8"))
    bad_ds_manifest["seed_dataset_sha256"] = "0" * 64
    ds_mismatch_members = dict(members)
    ds_mismatch_members["bundle-manifest.json"] = (
        json.dumps(bad_ds_manifest).encode("utf-8"),
        0o644,
    )
    ds_mismatch_tar = tmp_path / "ds-mismatch.tar.gz"
    _write_custom_tar(ds_mismatch_tar, ds_mismatch_members)
    with pytest.raises(HostBundleError, match="seed_dataset_sha256"):
        verify_host_bundle_archive(ds_mismatch_tar)

    # Reject symlinked archive path itself
    link_archive = tmp_path / "link.tar.gz"
    link_archive.symlink_to(out)
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        verify_host_bundle_archive(link_archive)


def test_verify_host_bundle_rejects_symlinks_hardlinks_fifos_duplicates_and_bad_modes(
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
    members = _extract_tar_members(out)

    # Symlink entry
    symlink_tar = tmp_path / "symlink.tar.gz"
    with tarfile.open(symlink_tar, "w:gz") as tf:
        link = tarfile.TarInfo(name="gcp/evil")
        link.type = tarfile.SYMTYPE
        link.mode = 0o644
        link.linkname = "/etc/passwd"
        tf.addfile(link)
    with pytest.raises(HostBundleError, match="non-regular tar entry"):
        verify_host_bundle_archive(symlink_tar)

    # Hardlink entry
    hardlink_tar = tmp_path / "hardlink.tar.gz"
    with tarfile.open(hardlink_tar, "w:gz") as tf:
        hlink = tarfile.TarInfo(name="gcp/hard")
        hlink.type = tarfile.LNKTYPE
        hlink.mode = 0o644
        hlink.linkname = "gcp/run_identity.py"
        tf.addfile(hlink)
    with pytest.raises(HostBundleError, match="non-regular tar entry"):
        verify_host_bundle_archive(hardlink_tar)

    # FIFO special entry
    fifo_tar = tmp_path / "fifo.tar.gz"
    with tarfile.open(fifo_tar, "w:gz") as tf:
        fifo = tarfile.TarInfo(name="gcp/pipe")
        fifo.type = tarfile.FIFOTYPE
        fifo.mode = 0o644
        tf.addfile(fifo)
    with pytest.raises(HostBundleError, match="non-regular tar entry"):
        verify_host_bundle_archive(fifo_tar)

    # Duplicate member names in tar
    dup_tar = tmp_path / "dup.tar.gz"
    with tarfile.open(dup_tar, "w:gz") as tf:
        for _ in range(2):
            info = tarfile.TarInfo(name="gcp/run_identity.py")
            info.size = 4
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(b"pass"))
    with pytest.raises(HostBundleError, match="Duplicate archive entry"):
        verify_host_bundle_archive(dup_tar)

    # Unsafe tar modes: setuid, world-writable, stripped +x on executable script
    for bad_mode, expected_err in (
        (0o4755, "Special permission bits"),
        (0o666, "Group/world writable"),
        (0o644, "Mode mismatch"),
    ):
        mode_members = dict(members)
        data, _ = mode_members["gcp/candidate_onboarding.py"]
        mode_members["gcp/candidate_onboarding.py"] = (data, bad_mode)
        mode_tar = tmp_path / f"mode-{oct(bad_mode)}.tar.gz"
        _write_custom_tar(mode_tar, mode_members)
        with pytest.raises(HostBundleError, match=expected_err):
            verify_host_bundle_archive(mode_tar)

    # Hidden files (.env / AppleDouble) and traversal paths
    for bad_name in ("gcp/._run_identity.py", ".env", "../escape.txt"):
        bad_tar = tmp_path / "badname.tar.gz"
        _write_custom_tar(bad_tar, {bad_name: (b"junk", 0o644)})
        with pytest.raises(HostBundleError, match="Invalid host bundle archive"):
            verify_host_bundle_archive(bad_tar)


def test_verify_host_bundle_enforces_total_byte_and_member_count_caps(tmp_path: Path) -> None:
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

    # Decompression bomb / total byte cap
    with pytest.raises(HostBundleError, match="exceeds"):
        verify_host_bundle_archive(out, max_total_bytes=1024 * 1024)

    # Member count cap
    with pytest.raises(HostBundleError, match="member count exceeds"):
        verify_host_bundle_archive(out, max_members=10)


def test_verify_host_bundle_rejects_missing_required_inventory_entries(tmp_path: Path) -> None:
    # Archive declares all 6 included_stores but omits app/, database/, gcp/, demo/seed.py
    lock_bytes = b"fastapi==0.115.0\n"
    ds_bytes = b"{}\n"
    from hashlib import sha256

    manifest_payload = {
        "schema_version": 1,
        "release_tag": "pilot0-20261225-r1",
        "created_at": "2026-12-25T16:00:00Z",
        "python_lock_sha256": sha256(lock_bytes).hexdigest(),
        "seed_dataset_sha256": sha256(ds_bytes).hexdigest(),
        "included_stores": list(ALL_HOSTED_STORES),
        "files": [
            {
                "path": "demo/dataset.json",
                "sha256": sha256(ds_bytes).hexdigest(),
                "size_bytes": len(ds_bytes),
                "mode": "0644",
            },
            {
                "path": "dependencies.lock",
                "sha256": sha256(lock_bytes).hexdigest(),
                "size_bytes": len(lock_bytes),
                "mode": "0644",
            },
        ],
    }
    truncated_tar = tmp_path / "truncated.tar.gz"
    _write_custom_tar(
        truncated_tar,
        {
            "demo/dataset.json": (ds_bytes, 0o644),
            "dependencies.lock": (lock_bytes, 0o644),
            "bundle-manifest.json": (json.dumps(manifest_payload).encode("utf-8"), 0o644),
        },
    )
    with pytest.raises(HostBundleError, match="missing required files"):
        verify_host_bundle_archive(truncated_tar)


def test_build_host_bundle_rejects_bad_tag_source_symlinks_output_symlinks_and_private_keys(
    tmp_path: Path,
) -> None:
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

    # Symlinked output path rejected
    real_out = tmp_path / "real.tar.gz"
    link_out = tmp_path / "link.tar.gz"
    link_out.symlink_to(real_out)
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        build_host_bundle(
            HostBundleBuildSpec(
                application_dir=APP_ROOT,
                lock_file=lock,
                output_archive=link_out,
                release_tag="pilot0-20261225-r1",
            )
        )

    # Symlink inside source app/ tree rejected during build
    fake_app = tmp_path / "fake-app"
    (fake_app / "apps" / "server" / "app").mkdir(parents=True)
    (fake_app / "apps" / "server" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (fake_app / "apps" / "server" / "app" / "evil.py").symlink_to(lock)
    with pytest.raises(HostBundleError, match="Symlink forbidden"):
        build_host_bundle(
            HostBundleBuildSpec(
                application_dir=fake_app,
                lock_file=lock,
                output_archive=tmp_path / "sym-src.tar.gz",
                release_tag="pilot0-20261225-r1",
            )
        )

    # Private key inside lock file rejected during build (uniform audit across all collected files)
    key_lock = tmp_path / "key.lock"
    key_lock.write_text("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n")
    with pytest.raises(HostBundleError, match="Private key material"):
        build_host_bundle(
            HostBundleBuildSpec(
                application_dir=APP_ROOT,
                lock_file=key_lock,
                output_archive=tmp_path / "key-build.tar.gz",
                release_tag="pilot0-20261225-r1",
            )
        )

    # Private key inside archive rejected during verification
    key_tar = tmp_path / "key.tar.gz"
    with gzip.open(key_tar, "wb") as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            payload = b"-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n"
            info = tarfile.TarInfo(name="gcp/leak.py")
            info.size = len(payload)
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(payload))
    with pytest.raises(HostBundleError, match="Private key material"):
        verify_host_bundle_archive(key_tar)

    # Clean up fake_app
    shutil.rmtree(fake_app, ignore_errors=True)
