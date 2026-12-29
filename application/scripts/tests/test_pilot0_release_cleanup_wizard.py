"""Tests for Pilot 0 release cleanup wizard and Python classification helper."""

from __future__ import annotations

import json
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys

from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import pilot0_release_cleanup as cleanup  # noqa: E402

WIZARD = SCRIPTS / "epm-pilot0-release-cleanup.sh"
ROLLOUT_WIZARD = SCRIPTS / "epm-pilot0-rollout.sh"


def wizard_functions() -> str:
    return WIZARD.read_text(encoding="utf-8").rsplit('\nmain "$@"', 1)[0]


def run_shell(body: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", wizard_functions() + "\n" + body],
        capture_output=True,
        text=True,
        check=False,
    )


def test_syntax_help_library_match_and_noninteractive_guard() -> None:
    subprocess.run(["bash", "-n", str(WIZARD)], check=True)

    # Shared wizard library above STAGES marker must stay identical to existing wizards.
    assert (
        WIZARD.read_text(encoding="utf-8").split("# STAGES:")[0]
        == ROLLOUT_WIZARD.read_text(encoding="utf-8").split("# STAGES:")[0]
    )

    for flag in ("--help", "-h"):
        res = subprocess.run(
            ["bash", str(WIZARD), flag], capture_output=True, text=True, check=False
        )
        assert res.returncode == 0
        assert "Usage:" in res.stdout
        assert "cleanup" in res.stdout
        assert "inspect" in res.stdout

    non_tty = subprocess.run(["bash", str(WIZARD)], capture_output=True, text=True, check=False)
    assert non_tty.returncode != 0
    assert "Stopped:" in non_tty.stderr

    too_many = subprocess.run(
        ["bash", str(WIZARD), "cleanup", "extra"], capture_output=True, text=True, check=False
    )
    assert too_many.returncode != 0
    assert "Too many arguments" in too_many.stderr


@pytest.mark.parametrize(
    "value,ok",
    [
        ("epm-pilot0-operator:pilot0-20261126-canary", True),
        ("sha256:" + "a" * 64, True),
        ("bbbbc05c88fc", True),
        ("", False),
        ("has space", False),
        ("bad;rm -rf /", False),
        ("line1\nline2", False),
    ],
)
def test_valid_image_ref(value: str, ok: bool) -> None:
    res = run_shell(f"valid_image_ref {shlex.quote(value)}")
    assert (res.returncode == 0) is ok


@pytest.mark.parametrize(
    "value,ok",
    [
        ("epm-op-demo-a-before-draft-void-fix", True),
        ("nervous_noyce", True),
        ("bad;id", False),
        ("../escape", False),
    ],
)
def test_valid_container_and_opt_dir_names(value: str, ok: bool) -> None:
    assert (run_shell(f"valid_container_name {shlex.quote(value)}").returncode == 0) is ok
    assert (run_shell(f"valid_opt_dir_name {shlex.quote(value)}").returncode == 0) is ok


def test_parse_space_list_is_bash32_compatible_and_does_not_glob(tmp_path: Path) -> None:
    (tmp_path / "should-not-match").write_text("x", encoding="utf-8")
    res = run_shell(
        f"cd {shlex.quote(str(tmp_path))} && parse_space_list 'alpha beta' && "
        'printf "%s\\n" "${PARSED_ITEMS[@]}"'
    )
    assert res.returncode == 0
    assert res.stdout.splitlines() == ["alpha", "beta"]


def test_classify_images_protects_live_manifest_catalog_python_keep_and_stopped() -> None:
    live_op_id = "sha256:" + "1" * 64
    admin_id = "sha256:" + "2" * 64
    catalog_id = "sha256:" + "3" * 64
    python_id = "sha256:" + "4" * 64
    rollback_id = "sha256:" + "5" * 64
    stopped_pinned_id = "sha256:" + "6" * 64
    old_unused_id = "sha256:" + "7" * 64

    images = [
        cleanup.ImageRecord(
            live_op_id, "epm-pilot0-operator", "pilot0-20261126-canary", "290MB", "today"
        ),
        cleanup.ImageRecord(
            admin_id, "epm-pilot0-admin", "pilot0-20261125-si", "285MB", "yesterday"
        ),
        cleanup.ImageRecord(
            catalog_id, "epm-pilot0-operator", "pilot0-20261125-tasks", "290MB", "yesterday"
        ),
        cleanup.ImageRecord(python_id, "python", "<none>", "183MB", "2 weeks ago"),
        cleanup.ImageRecord(
            rollback_id, "epm-pilot0-operator", "pilot0-20261125-ui", "290MB", "2 days ago"
        ),
        cleanup.ImageRecord(stopped_pinned_id, "epm-h02-capacity", "old", "288MB", "12 days ago"),
        cleanup.ImageRecord(old_unused_id, "epm-h04-sizing", "old", "298MB", "3 days ago"),
    ]
    containers = [
        cleanup.ContainerRecord(
            "c1",
            "epm-op-demo-a",
            live_op_id,
            "epm-pilot0-operator:pilot0-20261126-canary",
            "Up 2h",
            True,
        ),
        cleanup.ContainerRecord(
            "c2",
            "epm-old-stopped",
            stopped_pinned_id,
            "epm-h02-capacity:old",
            "Exited (0)",
            False,
        ),
    ]

    classified = cleanup.classify_images(
        images,
        containers,
        cleanup.ImageProtectionContext(
            admin_manifest_digest=admin_id,
            catalog_latest_digests=(catalog_id,),
            keep_refs=("epm-pilot0-operator:pilot0-20261125-ui",),
        ),
    )
    by_id = {ci.record.image_id: ci for ci in classified}

    assert by_id[live_op_id].protected
    assert any("running container: epm-op-demo-a" in r for r in by_id[live_op_id].reasons)

    assert by_id[admin_id].protected
    assert any("MANIFEST" in r for r in by_id[admin_id].reasons)

    assert by_id[catalog_id].protected
    assert any("qualified_releases" in r for r in by_id[catalog_id].reasons)

    assert by_id[python_id].protected
    assert any("offline build base image" in r for r in by_id[python_id].reasons)

    assert by_id[rollback_id].protected
    assert any("explicit rollback retention" in r for r in by_id[rollback_id].reasons)

    assert by_id[stopped_pinned_id].protected
    assert any("stopped container: epm-old-stopped" in r for r in by_id[stopped_pinned_id].reasons)

    assert not by_id[old_unused_id].protected
    assert by_id[old_unused_id].record.remove_target == "epm-h04-sizing:old"


def test_classify_images_rejects_unknown_keep_ref() -> None:
    img = cleanup.ImageRecord("sha256:" + "a" * 64, "epm-pilot0-operator", "tag1", "290MB", "today")
    with pytest.raises(ValueError, match="Retained rollback image not found"):
        cleanup.classify_images(
            [img],
            [],
            cleanup.ImageProtectionContext(keep_refs=("epm-pilot0-operator:does-not-exist",)),
        )


def test_classify_opt_dirs_protects_core_systemd_symlink_and_process_refs(tmp_path: Path) -> None:
    opt = tmp_path / "opt-epm"
    opt.mkdir()
    for name in (
        "python",
        "agent-bundle",
        "host-agent-active",
        "systemd-referenced",
        "proc-referenced",
        "qual-source-1",
    ):
        (opt / name).mkdir()
    (opt / "host-agent").symlink_to(opt / "host-agent-active")

    ref_root = tmp_path / "systemd"
    ref_root.mkdir()
    (ref_root / "epm-demo.service").write_text(
        f"ExecStart={opt}/systemd-referenced/bin/run\n", encoding="utf-8"
    )

    processes = [(Path("/proc/1234/cmdline"), f"{opt}/proc-referenced/bin/python".encode())]
    classified = cleanup.classify_opt_dirs(
        opt,
        [ref_root],
        processes,
        sizes={"qual-source-1": "6.5M"},
    )
    by_name = {d.name: d for d in classified}

    assert by_name["python"].protected
    assert by_name["agent-bundle"].protected
    assert by_name["host-agent"].protected
    assert by_name["host-agent-active"].protected
    assert by_name["systemd-referenced"].protected
    assert by_name["proc-referenced"].protected

    assert not by_name["qual-source-1"].protected
    assert by_name["qual-source-1"].size == "6.5M"


def test_read_admin_manifest_and_catalog_digests(tmp_path: Path) -> None:
    hex_manifest = "ab" * 32
    run_id = tmp_path / "run_identity.py"
    run_id.write_text(f'MANIFEST = "{hex_manifest}"\n', encoding="utf-8")
    assert cleanup.read_admin_manifest(run_id) == f"sha256:{hex_manifest}"

    db_path = tmp_path / "admin.sqlite"

    initialize_store(
        HostedStore.ADMIN, db_path, application_directory=Path(__file__).resolve().parents[2]
    )
    conn = sqlite3.connect(db_path)
    old_digest = "sha256:" + "1" * 64
    latest_digest = "sha256:" + "2" * 64
    deployment = "00000000-0000-4000-8000-000000000003"
    conn.execute(
        "INSERT INTO control_meta VALUES (1,?,'example.org','https://login.example.org',1,1)",
        (deployment,),
    )
    for idx, digest in enumerate([old_digest, latest_digest], 1):
        conn.execute(
            "INSERT INTO qualified_releases (release_id,component,artifact_kind,"
            "artifact_digest,artifact_ref,compatibility_manifest_ref,"
            "compatibility_manifest_sha256,qualification_ref,state,qualified_at,"
            "revision,admin_schema_revision,admin_recovery_schema_revision) "
            "VALUES (?,'admin','oci_image',?,'image:one','manifest:one',?,"
            "'proof:one','qualified',?,1,'admin:1','recovery:1')",
            (f"00000000-0000-4000-8000-{idx:012}", digest[7:], "a" * 64, idx),
        )
    conn.execute(
        "INSERT INTO component_deployments (component_deployment_id,deployment_id,"
        "component,scope_kind,desired_release_id,state,revision) "
        "VALUES (?,?,'admin','deployment',?,'pending',1)",
        (deployment, deployment, "00000000-0000-4000-8000-000000000001"),
    )
    conn.commit()
    conn.close()

    latest, referenced = cleanup.read_catalog_digests(db_path)
    assert latest == {latest_digest}
    assert referenced == {old_digest}


def test_cleanup_has_no_shared_staging_deletion():
    assert "remove-tmp" not in wizard_functions()
    assert "epm-*" not in wizard_functions()
    assert not hasattr(cleanup, "action_remove_tmp")


def test_read_release_pointer_digests_protects_current_previous_systemd_and_h07_dirs(
    tmp_path: Path,
) -> None:
    cur_admin = "1" * 64
    cur_op = "2" * 64
    prev_admin = "3" * 64
    systemd_sha = "4" * 64
    dropin_sha = "5" * 64

    current = tmp_path / "current-release.json"
    previous = tmp_path / "previous-release.json"
    unit = tmp_path / "epm-h03-identity.service"
    dropin_dir = tmp_path / "epm-h03-identity.service.d"
    dropin_dir.mkdir()

    current.write_text(
        f'{{"admin_image":{{"digest":"sha256:{cur_admin}"}},"operator_image":{{"digest":"sha256:{cur_op}"}}}}',
        encoding="utf-8",
    )
    previous.write_text(
        f'{{"admin_image":{{"digest":"sha256:{prev_admin}"}}}}',
        encoding="utf-8",
    )
    unit.write_text(f'Environment="EPM_ADMIN_IMAGE_SHA={systemd_sha}"\n', encoding="utf-8")
    (dropin_dir / "99-pin.conf").write_text(
        f'Environment="EPM_ADMIN_IMAGE_SHA={dropin_sha}"\n', encoding="utf-8"
    )

    digests = cleanup.read_release_pointer_digests(
        current_path=current,
        previous_path=previous,
        unit_file=unit,
        dropin_dir=dropin_dir,
        legacy_run_identity=tmp_path / "missing.py",
    )
    assert digests == {
        f"sha256:{cur_admin}",
        f"sha256:{cur_op}",
        f"sha256:{prev_admin}",
        f"sha256:{systemd_sha}",
        f"sha256:{dropin_sha}",
    }

    # Verify h07-onboarding, host-agent-onboarding, releases, venvs are core protected.
    opt = tmp_path / "opt-epm"
    opt.mkdir()
    for name in ("h07-onboarding", "host-agent-onboarding", "releases", "venvs", "old-staging"):
        (opt / name).mkdir()
    classified = cleanup.classify_opt_dirs(opt, [], [])
    by_name = {d.name: d for d in classified}
    for protected_name in ("h07-onboarding", "host-agent-onboarding", "releases", "venvs"):
        assert by_name[protected_name].protected
    assert not by_name["old-staging"].protected


def test_read_release_pointer_digests_fails_closed_on_symlinks_and_malformed_json(
    tmp_path: Path,
) -> None:
    # Symlinked pointer file
    real = tmp_path / "real.json"
    real.write_text('{"admin_image":{"digest":"sha256:' + "1" * 64 + '"}}', encoding="utf-8")
    link = tmp_path / "current-release.json"
    link.symlink_to(real)
    with pytest.raises(ValueError, match="Symlink"):
        cleanup.read_release_pointer_digests(
            current_path=link,
            previous_path=tmp_path / "missing-prev.json",
            unit_file=tmp_path / "missing.service",
            dropin_dir=tmp_path / "missing.d",
            legacy_run_identity=tmp_path / "missing.py",
        )

    # Non-dict JSON
    arr = tmp_path / "array.json"
    arr.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        cleanup.read_release_pointer_digests(
            current_path=arr,
            previous_path=tmp_path / "missing-prev.json",
            unit_file=tmp_path / "missing.service",
            dropin_dir=tmp_path / "missing.d",
            legacy_run_identity=tmp_path / "missing.py",
        )

    # Missing admin_image
    no_admin = tmp_path / "no-admin.json"
    no_admin.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="admin_image"):
        cleanup.read_release_pointer_digests(
            current_path=no_admin,
            previous_path=tmp_path / "missing-prev.json",
            unit_file=tmp_path / "missing.service",
            dropin_dir=tmp_path / "missing.d",
            legacy_run_identity=tmp_path / "missing.py",
        )

    # Malformed operator_image digest
    bad_op = tmp_path / "bad-op.json"
    bad_op.write_text(
        '{"admin_image":{"digest":"sha256:'
        + "1" * 64
        + '"},"operator_image":{"digest":"sha256:short"}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="operator_image"):
        cleanup.read_release_pointer_digests(
            current_path=bad_op,
            previous_path=tmp_path / "missing-prev.json",
            unit_file=tmp_path / "missing.service",
            dropin_dir=tmp_path / "missing.d",
            legacy_run_identity=tmp_path / "missing.py",
        )

    # Case-insensitive systemd env + comment skipping
    unit = tmp_path / "epm-h03-identity.service"
    unit.write_text(
        f'# Environment="EPM_ADMIN_IMAGE_SHA={"9" * 64}"\n'
        f'Environment="EPM_ADMIN_IMAGE_SHA={"A" * 64}"\n',
        encoding="utf-8",
    )
    found = cleanup.read_systemd_admin_digests(unit, tmp_path / "missing.d")
    assert found == {f"sha256:{'a' * 64}"}


def test_classify_staged_releases_and_venvs_protects_current_previous_and_live_procs(
    tmp_path: Path,
) -> None:
    releases = tmp_path / "releases"
    venvs = tmp_path / "venvs"
    releases.mkdir()
    venvs.mkdir()

    lock_cur = "1" * 64
    lock_prev = "2" * 64
    lock_old = "3" * 64
    for tag, lock in (
        ("pilot0-20261224-r1", lock_old),
        ("pilot0-20261225-r1", lock_prev),
        ("pilot0-20261226-r1", lock_cur),
    ):
        d = releases / tag
        d.mkdir()
        (d / "bundle-manifest.json").write_text(
            f'{{"python_lock_sha256": "{lock}"}}', encoding="utf-8"
        )
    (releases / ".staging-orphan").mkdir()
    (releases / "current").symlink_to("pilot0-20261226-r1")
    (releases / "previous").symlink_to("pilot0-20261225-r1")

    for short in (lock_cur[:12], lock_prev[:12], lock_old[:12]):
        (venvs / short).mkdir()

    rel_classified = {d.name: d for d in cleanup.classify_staged_releases(releases, [], [])}
    assert rel_classified["pilot0-20261226-r1"].protected
    assert rel_classified["pilot0-20261225-r1"].protected
    assert not rel_classified["pilot0-20261224-r1"].protected
    assert not rel_classified[".staging-orphan"].protected

    venv_classified = {d.name: d for d in cleanup.classify_venvs(venvs, releases, [], [])}
    assert venv_classified[lock_cur[:12]].protected
    assert venv_classified[lock_prev[:12]].protected
    assert not venv_classified[lock_old[:12]].protected

    # Running process referencing old venv protects it
    procs = [(Path("/proc/42/exe"), f"{venvs}/{lock_old[:12]}/bin/python".encode())]
    venv_with_proc = {d.name: d for d in cleanup.classify_venvs(venvs, releases, [], procs)}
    assert venv_with_proc[lock_old[:12]].protected

    # Pointer file protects both its release_tag and lock venv before symlink swap
    pointer = tmp_path / "current-release.json"
    pointer.write_text(
        '{"release_tag": "pilot0-20261224-r1", '
        f'"host_bundle": {{"python_lock_sha256": "{lock_old}"}}}}',
        encoding="utf-8",
    )
    opts = cleanup.ReleaseScanOptions(pointer_files=(pointer,))
    rel_with_ptr = {
        d.name: d for d in cleanup.classify_staged_releases(releases, [], [], options=opts)
    }
    assert rel_with_ptr["pilot0-20261224-r1"].protected
    venv_with_ptr = {
        d.name: d for d in cleanup.classify_venvs(venvs, releases, [], [], options=opts)
    }
    assert venv_with_ptr[lock_old[:12]].protected

    # Non-symlink file at releases/current fails closed
    bad_releases = tmp_path / "bad-releases"
    bad_releases.mkdir()
    (bad_releases / "current").write_text("not-a-symlink", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected symlink"):
        cleanup.classify_staged_releases(bad_releases, [], [])


def _seed_release_and_venv_tree(tmp_path: Path) -> tuple[Path, Path, str, str]:
    releases = tmp_path / "releases"
    venvs = tmp_path / "venvs"
    releases.mkdir()
    venvs.mkdir()
    lock_cur = "a" * 64
    lock_old = "b" * 64
    for tag, lock in (("pilot0-20261226-r1", lock_cur), ("pilot0-20261224-r1", lock_old)):
        d = releases / tag
        d.mkdir()
        (d / "bundle-manifest.json").write_text(
            f'{{"python_lock_sha256": "{lock}"}}', encoding="utf-8"
        )
    (releases / ".staging-pilot0-20261227-r1-xyz").mkdir()
    (releases / ".staging-orphan-old").mkdir()
    (releases / "current").symlink_to("pilot0-20261226-r1")
    for short in (lock_cur[:12], lock_old[:12]):
        (venvs / short).mkdir()
    return releases, venvs, lock_cur, lock_old


def test_cleanup_staging_process_protection_and_fail_closed_checks(tmp_path: Path) -> None:
    releases, venvs, _lock_cur, _lock_old = _seed_release_and_venv_tree(tmp_path)
    active_staging = releases / ".staging-pilot0-20261227-r1-xyz"
    orphan_staging = releases / ".staging-orphan-old"

    procs = [
        (Path("/proc/100/cmdline"), f"python {active_staging}/gcp/run_identity.py".encode()),
        (Path("/proc/101/environ"), f"PYTHONPATH={releases}/pilot0-20261224-r1\x00".encode()),
    ]
    rel_map = {d.name: d for d in cleanup.classify_staged_releases(releases, [], procs)}
    assert rel_map[active_staging.name].protected
    assert rel_map["pilot0-20261224-r1"].protected
    assert not rel_map[orphan_staging.name].protected

    rel_link = tmp_path / "releases-link"
    rel_link.symlink_to(releases)
    with pytest.raises(ValueError, match="Symlink"):
        cleanup.classify_venvs(venvs, rel_link, [], [])

    bad_rel = tmp_path / "bad-rel"
    bad_rel.mkdir()
    (bad_rel / "pilot0-20261226-r1").mkdir()
    (bad_rel / "current").symlink_to("pilot0-20261226-r1")
    with pytest.raises(ValueError, match="missing bundle-manifest.json"):
        cleanup.classify_venvs(venvs, bad_rel, [], [])
    (bad_rel / "pilot0-20261226-r1" / "bundle-manifest.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed bundle-manifest.json"):
        cleanup.classify_venvs(venvs, bad_rel, [], [])

    bad_ptr = tmp_path / "bad-pointer.json"
    bad_ptr.write_text('{"release_tag": "current"}', encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid release_tag"):
        cleanup.classify_staged_releases(
            releases, [], [], options=cleanup.ReleaseScanOptions(pointer_files=(bad_ptr,))
        )


def test_cleanup_inspect_json_and_remove_releases_and_venvs_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    releases, venvs, lock_cur, lock_old = _seed_release_and_venv_tree(tmp_path)
    orphan_staging = releases / ".staging-orphan-old"

    state = cleanup.HostState(
        containers=[],
        images=[],
        opt_dirs=[],
        staged_releases=cleanup.classify_staged_releases(releases, [], []),
        venvs=cleanup.classify_venvs(venvs, releases, [], []),
    )
    cleanup.print_inspect(state, as_json=True)
    rendered = json.loads(capsys.readouterr().out)
    assert [r["name"] for r in rendered["protected_releases"]] == ["pilot0-20261226-r1"]
    assert "pilot0-20261224-r1" in [r["name"] for r in rendered["removable_releases"]]
    assert [v["name"] for v in rendered["protected_venvs"]] == [lock_cur[:12]]
    assert [v["name"] for v in rendered["removable_venvs"]] == [lock_old[:12]]

    monkeypatch.setattr(cleanup, "RELEASES_ROOT", releases)
    monkeypatch.setattr(cleanup, "VENVS_ROOT", venvs)
    monkeypatch.setattr(cleanup, "OPT_REFERENCE_ROOTS", ())
    monkeypatch.setattr(cleanup, "CURRENT_RELEASE_FILE", tmp_path / "missing-cur.json")
    monkeypatch.setattr(cleanup, "PREVIOUS_RELEASE_FILE", tmp_path / "missing-prev.json")
    monkeypatch.setattr(cleanup, "process_references", lambda: [])
    monkeypatch.setattr(cleanup, "query_opt_sizes", lambda _root: {})
    monkeypatch.setattr(cleanup, "_safe_remove_subdirs", _remove_subdirs_without_root_uid)

    with pytest.raises(ValueError, match="Refusing to remove protected release"):
        cleanup.action_remove_releases(["pilot0-20261226-r1"], all_unreferenced=False)
    with pytest.raises(ValueError, match="Refusing to remove protected venv"):
        cleanup.action_remove_venvs([lock_cur[:12]], all_unreferenced=False)

    cleanup.action_remove_releases([], all_unreferenced=True)
    assert not (releases / "pilot0-20261224-r1").exists()
    assert not orphan_staging.exists()
    assert (releases / "pilot0-20261226-r1").is_dir()

    cleanup.action_remove_venvs([], all_unreferenced=True)
    assert not (venvs / lock_old[:12]).exists()
    assert (venvs / lock_cur[:12]).is_dir()


def _remove_subdirs_without_root_uid(root: Path, targets: list[str], label: str) -> None:
    del label
    for name in targets:
        shutil.rmtree(root / name)
