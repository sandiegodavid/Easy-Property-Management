"""Focused tests for atomic versioned host-release staging, activation, rollback, and units (PR 3)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.host_agent.infrastructure import release_staging
from app.modules.host_agent.infrastructure.host_bundle import (
    HostBundleBuildSpec,
    HostBundleError,
    build_host_bundle,
)
from app.modules.host_agent.infrastructure.host_services import (
    ONBOARDING_SERVICE_ROLES,
    identity_service_unit,
    onboarding_service_unit,
)
from app.modules.host_agent.infrastructure.release_manifest import ReleaseManifestError
from app.modules.host_agent.infrastructure.release_staging import (
    ReleaseStagingError,
    activate_staged_release,
    main,
    prune_staged_releases,
    rollback_staged_release,
    stage_host_bundle,
    venv_dir_for_lock,
    verify_staged_release_dir,
)

APP_ROOT = Path(__file__).resolve().parents[6]


def _build_bundle(
    tmp_path: Path, tag: str, lock_text: str = "fastapi==0.115.0\n"
) -> tuple[Path, str]:
    lock = tmp_path / f"{tag}.lock"
    lock.write_text(lock_text, encoding="utf-8")
    archive = tmp_path / f"epm-host-bundle-{tag}.tar.gz"
    built = build_host_bundle(
        HostBundleBuildSpec(
            application_dir=APP_ROOT,
            lock_file=lock,
            output_archive=archive,
            release_tag=tag,
            git_commit="41c4db8c",
        )
    )
    return archive, built.sha256


def test_stage_activate_retry_rollback_and_prune_lifecycle(tmp_path: Path) -> None:
    releases_root = tmp_path / "releases"
    venvs_root = tmp_path / "venvs"

    archive1, sha1 = _build_bundle(tmp_path, "pilot0-20261224-r1", "fastapi==0.115.0\n")
    archive2, sha2 = _build_bundle(tmp_path, "pilot0-20261225-r1", "fastapi==0.116.0\n")
    archive3, sha3 = _build_bundle(tmp_path, "pilot0-20261226-r1", "fastapi==0.116.0\n")

    # Stage r1 -> verify modes & idempotent re-stage
    s1 = stage_host_bundle(
        archive1,
        releases_root=releases_root,
        venvs_root=venvs_root,
        expected_sha256=sha1,
        expected_release_tag="pilot0-20261224-r1",
    )
    assert s1.already_staged is False
    assert (s1.release_dir / "gcp" / "run_identity.py").is_file()
    assert (
        stat.S_IMODE((s1.release_dir / "gcp" / "candidate_onboarding.py").stat().st_mode) == 0o755
    )
    assert stat.S_IMODE((s1.release_dir / "gcp" / "run_identity.py").stat().st_mode) == 0o644
    assert s1.venv_dir == venv_dir_for_lock(s1.manifest.python_lock_sha256, venvs_root=venvs_root)

    s1_retry = stage_host_bundle(
        archive1,
        releases_root=releases_root,
        venvs_root=venvs_root,
        expected_sha256=sha1,
    )
    assert s1_retry.already_staged is True

    # Activate r1 -> current -> r1, no previous yet
    act1 = activate_staged_release("pilot0-20261224-r1", releases_root=releases_root)
    assert act1.changed is True
    assert act1.previous_tag is None
    assert os.readlink(releases_root / "current") == "pilot0-20261224-r1"
    assert not (releases_root / "previous").is_symlink()

    # Stage and activate r2 -> current -> r2, previous -> r1
    stage_host_bundle(
        archive2, releases_root=releases_root, venvs_root=venvs_root, expected_sha256=sha2
    )
    act2 = activate_staged_release("pilot0-20261225-r1", releases_root=releases_root)
    assert act2.changed is True
    assert act2.previous_tag == "pilot0-20261224-r1"
    assert os.readlink(releases_root / "current") == "pilot0-20261225-r1"
    assert os.readlink(releases_root / "previous") == "pilot0-20261224-r1"

    # Re-activating r2 is an idempotent no-op and MUST preserve previous -> r1
    act2_retry = activate_staged_release("pilot0-20261225-r1", releases_root=releases_root)
    assert act2_retry.changed is False
    assert os.readlink(releases_root / "previous") == "pilot0-20261224-r1"

    # Stage & activate r3 -> current -> r3, previous -> r2; r1 is now unreferenced
    stage_host_bundle(
        archive3, releases_root=releases_root, venvs_root=venvs_root, expected_sha256=sha3
    )
    activate_staged_release("pilot0-20261226-r1", releases_root=releases_root)
    assert os.readlink(releases_root / "current") == "pilot0-20261226-r1"
    assert os.readlink(releases_root / "previous") == "pilot0-20261225-r1"

    # Orphan .staging-* dir created by an interrupted run
    orphan = releases_root / ".staging-crashed-1234"
    orphan.mkdir()

    # Quoted & delimited running process referencing r1 & current protects r1 without polluting tags
    proc_bytes = [
        f'PYTHONPATH="{releases_root}/pilot0-20261224-r1";{releases_root}/current/gcp/run_identity.py'.encode()
    ]
    dry = prune_staged_releases(
        releases_root=releases_root, running_process_data=proc_bytes, apply=False
    )
    assert "pilot0-20261224-r1" in dry.protected_tags
    assert "current" not in dry.protected_tags
    assert "previous" not in dry.protected_tags
    assert dry.removed_tags == ()
    assert dry.removed_staging_dirs == (".staging-crashed-1234",)
    assert orphan.exists()  # dry run must not delete

    # Once process exits, apply=True removes r1 & orphan while protecting current (r3) and previous (r2)
    pruned = prune_staged_releases(releases_root=releases_root, apply=True)
    assert pruned.removed_tags == ("pilot0-20261224-r1",)
    assert pruned.removed_staging_dirs == (".staging-crashed-1234",)
    assert not (releases_root / "pilot0-20261224-r1").exists()
    assert not orphan.exists()
    assert (releases_root / "pilot0-20261225-r1").is_dir()
    assert (releases_root / "pilot0-20261226-r1").is_dir()

    # Rollback flips current back to r2 and previous to r3
    rb = rollback_staged_release(releases_root=releases_root)
    assert rb.changed is True
    assert rb.release_tag == "pilot0-20261225-r1"
    assert os.readlink(releases_root / "current") == "pilot0-20261225-r1"
    assert os.readlink(releases_root / "previous") == "pilot0-20261226-r1"


def test_stage_and_activate_fail_closed_on_checksum_drift_tampering_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    releases_root = tmp_path / "releases"
    venvs_root = tmp_path / "venvs"
    archive, sha = _build_bundle(tmp_path, "pilot0-20261225-r1")

    # Reserved tag names ("current", "previous") rejected in builder and staging
    lock = tmp_path / "reserved.lock"
    lock.write_text("fastapi==0.115.0\n", encoding="utf-8")
    for reserved in ("current", "previous"):
        with pytest.raises(HostBundleError, match="Invalid release_tag"):
            build_host_bundle(
                HostBundleBuildSpec(
                    application_dir=APP_ROOT,
                    lock_file=lock,
                    output_archive=tmp_path / f"{reserved}.tar.gz",
                    release_tag=reserved,
                )
            )
        with pytest.raises(ReleaseStagingError, match="Invalid or reserved"):
            activate_staged_release(reserved, releases_root=releases_root)

    # Wrong expected SHA aborts before touching releases_root or creating any dir
    with pytest.raises(HostBundleError, match="SHA-256 mismatch"):
        stage_host_bundle(
            archive,
            releases_root=releases_root,
            venvs_root=venvs_root,
            expected_sha256="0" * 64,
        )
    assert not releases_root.exists()

    # Wrong expected tag aborts fail-closed
    with pytest.raises(ReleaseStagingError, match="does not match expected"):
        stage_host_bundle(
            archive,
            releases_root=releases_root,
            venvs_root=venvs_root,
            expected_sha256=sha,
            expected_release_tag="pilot0-other-tag",
        )

    # Stage cleanly, then test tampered file, tampered dir mode, and rogue empty dir
    staged = stage_host_bundle(
        archive, releases_root=releases_root, venvs_root=venvs_root, expected_sha256=sha
    )
    rogue_dir = staged.release_dir / "rogue-empty"
    rogue_dir.mkdir(mode=0o755)
    with pytest.raises(ReleaseStagingError, match="directory drift"):
        verify_staged_release_dir(staged.release_dir)
    rogue_dir.rmdir()

    (staged.release_dir / "gcp").chmod(0o775)
    with pytest.raises(ReleaseStagingError, match="directory mode mismatch"):
        verify_staged_release_dir(staged.release_dir)
    (staged.release_dir / "gcp").chmod(0o755)

    (staged.release_dir / "gcp" / "run_identity.py").write_text("# tampered\n", encoding="utf-8")
    with pytest.raises(ReleaseStagingError, match="checksum/size mismatch"):
        verify_staged_release_dir(staged.release_dir)
    with pytest.raises(ReleaseStagingError, match="checksum/size mismatch"):
        activate_staged_release("pilot0-20261225-r1", releases_root=releases_root)
    assert not (releases_root / "current").exists()

    # Symlinked releases_root rejected
    link_root = tmp_path / "releases-link"
    link_root.symlink_to(releases_root)
    with pytest.raises(ReleaseManifestError, match="Symlink"):
        stage_host_bundle(archive, releases_root=link_root, venvs_root=venvs_root)

    # Unsafe and self-referential symlink targets rejected
    clean_root = tmp_path / "clean-releases"
    stage_host_bundle(archive, releases_root=clean_root, venvs_root=venvs_root, expected_sha256=sha)
    (clean_root / "current").symlink_to("../etc")
    with pytest.raises(ReleaseStagingError, match="Unsafe or non-canonical"):
        rollback_staged_release(releases_root=clean_root, target_tag="pilot0-20261225-r1")
    (clean_root / "current").unlink()
    (clean_root / "current").symlink_to("current")
    with pytest.raises(ReleaseStagingError, match="Unsafe or non-canonical"):
        activate_staged_release("pilot0-20261225-r1", releases_root=clean_root)
    (clean_root / "current").unlink()
    (clean_root / "previous").symlink_to("/etc/passwd")
    with pytest.raises(ReleaseStagingError, match="Unsafe or non-canonical"):
        rollback_staged_release(releases_root=clean_root)

    # Failed extraction leaves zero orphan .staging-* directories (via monkeypatch, no type:ignore)
    fail_root = tmp_path / "fail-releases"

    def _boom(*_args, **_kwargs):
        raise ReleaseStagingError("checksum/size mismatch simulated")

    monkeypatch.setattr(release_staging, "_verify_file_on_disk", _boom)
    with pytest.raises(ReleaseStagingError, match="checksum/size mismatch simulated"):
        stage_host_bundle(
            archive, releases_root=fail_root, venvs_root=venvs_root, expected_sha256=sha
        )
    assert list(fail_root.iterdir()) == []


def test_stage_under_umask_077_and_live_pythonpath_application_root(tmp_path: Path) -> None:
    releases_root = tmp_path / "opt" / "epm" / "releases"
    venvs_root = tmp_path / "opt" / "epm" / "venvs"
    archive, sha = _build_bundle(tmp_path, "pilot0-20261225-r1")

    old_umask = os.umask(0o077)
    try:
        staged = stage_host_bundle(
            archive, releases_root=releases_root, venvs_root=venvs_root, expected_sha256=sha
        )
    finally:
        os.umask(old_umask)

    # Newly created parent dirs and releases_root must be 0755 regardless of umask 077
    assert stat.S_IMODE(releases_root.stat().st_mode) == 0o755
    assert stat.S_IMODE(releases_root.parent.stat().st_mode) == 0o755
    assert stat.S_IMODE(staged.release_dir.stat().st_mode) == 0o755

    activate_staged_release("pilot0-20261225-r1", releases_root=releases_root)

    # Live subprocess with PYTHONPATH=<releases>/current resolves canonical application_root()
    # and passes schema_resources.resource_config() for all 5 hosted stores.
    probe = (
        "import json\n"
        "from app.platform.config import application_root\n"
        "from app.platform.schema_resources import HostedStore, resource_config\n"
        "root = application_root()\n"
        "stores = [s.value for s in HostedStore if resource_config(s, application_directory=root)]\n"
        "print(json.dumps({'root': str(root), 'stores': stores}))\n"
    )
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(releases_root / "current")}
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert Path(payload["root"]) == staged.release_dir.resolve()
    assert len(payload["stores"]) == 5


def test_activate_restores_previous_on_swap_failure_and_rollback_rejects_noop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    releases_root = tmp_path / "releases"
    venvs_root = tmp_path / "venvs"
    a1, s1 = _build_bundle(tmp_path, "pilot0-20261224-r1")
    a2, s2 = _build_bundle(tmp_path, "pilot0-20261225-r1")
    a3, s3 = _build_bundle(tmp_path, "pilot0-20261226-r1")
    for arch, digest in ((a1, s1), (a2, s2), (a3, s3)):
        stage_host_bundle(
            arch, releases_root=releases_root, venvs_root=venvs_root, expected_sha256=digest
        )
    activate_staged_release("pilot0-20261224-r1", releases_root=releases_root)
    activate_staged_release("pilot0-20261225-r1", releases_root=releases_root)
    assert os.readlink(releases_root / "current") == "pilot0-20261225-r1"
    assert os.readlink(releases_root / "previous") == "pilot0-20261224-r1"

    # Simulate failure when swapping current -> r3: previous must be restored to r1!
    orig_replace = release_staging._atomic_replace_symlink

    def _fail_on_current(root: Path, link_name: str, target_tag: str) -> Path:
        if link_name == "current":
            raise OSError("simulated ENOSPC on current swap")
        return orig_replace(root, link_name, target_tag)

    monkeypatch.setattr(release_staging, "_atomic_replace_symlink", _fail_on_current)
    with pytest.raises(OSError, match="simulated ENOSPC"):
        activate_staged_release("pilot0-20261226-r1", releases_root=releases_root)
    assert os.readlink(releases_root / "current") == "pilot0-20261225-r1"
    assert os.readlink(releases_root / "previous") == "pilot0-20261224-r1"

    # If previous == current, rollback without --to must fail closed rather than no-op
    monkeypatch.setattr(release_staging, "_atomic_replace_symlink", orig_replace)
    orig_replace(releases_root, "previous", "pilot0-20261225-r1")
    with pytest.raises(ReleaseStagingError, match="both point to"):
        rollback_staged_release(releases_root=releases_root)


def test_cli_stage_activate_and_rollback(tmp_path: Path, capsys) -> None:
    releases_root = tmp_path / "releases"
    venvs_root = tmp_path / "venvs"
    a1, sha1 = _build_bundle(tmp_path, "pilot0-20261224-r1")
    a2, sha2 = _build_bundle(tmp_path, "pilot0-20261225-r1")

    for archive, digest, tag in (
        (a1, sha1, "pilot0-20261224-r1"),
        (a2, sha2, "pilot0-20261225-r1"),
    ):
        assert (
            main(
                [
                    "stage",
                    "--archive",
                    str(archive),
                    "--expected-sha256",
                    digest,
                    "--releases-root",
                    str(releases_root),
                    "--venvs-root",
                    str(venvs_root),
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["release_tag"] == tag
        assert main(["activate", "--release-tag", tag, "--releases-root", str(releases_root)]) == 0
        assert json.loads(capsys.readouterr().out)["changed"] is True

    assert main(["rollback", "--releases-root", str(releases_root)]) == 0
    rb_out = json.loads(capsys.readouterr().out)
    assert rb_out["release_tag"] == "pilot0-20261224-r1"


def test_systemd_unit_templates_reference_releases_current() -> None:
    id_unit = identity_service_unit()
    assert 'Environment="PYTHONPATH=/opt/epm/releases/current"' in id_unit
    assert (
        "ExecStart=/opt/epm/host-agent/bin/python -B /opt/epm/releases/current/gcp/run_identity.py /etc/epm/auth"
        in id_unit
    )
    assert "Restart=no" in id_unit

    # Checked-in unit file matches template and stale 95-source-inspector drop-in is retired
    gcp_dir = APP_ROOT / "deploy" / "hosted-mvp" / "gcp"
    checked_in = (gcp_dir / "epm-h03-identity.service").read_text(encoding="utf-8")
    assert checked_in == id_unit
    assert not (gcp_dir / "epm-h03-identity.service.d" / "95-source-inspector.conf").exists()

    for role in ONBOARDING_SERVICE_ROLES:
        unit = onboarding_service_unit(role)
        assert 'Environment="PYTHONPATH=/opt/epm/releases/current"' in unit
        assert (
            f"/opt/epm/releases/current/gcp/candidate_onboarding.py --config /etc/epm/onboarding.json {role}"
            in unit
        )

    with pytest.raises(HostAgentDenied):
        onboarding_service_unit("arbitrary-role")
    with pytest.raises(HostAgentDenied):
        identity_service_unit(releases_current="/opt/epm/releases/current\nExecStart=/bin/sh")
    with pytest.raises(HostAgentDenied):
        onboarding_service_unit("worker", onboarding_config="../etc/shadow")
