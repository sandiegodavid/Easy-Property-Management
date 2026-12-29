"""Exercise Pilot 0 GCP rollout wizard guards without running cloud, build, or Docker commands."""

from __future__ import annotations

import io
import json
import shlex
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
WIZARD = SCRIPTS / "epm-pilot0-rollout.sh"
CLEANUP_WIZARD = SCRIPTS / "epm-pilot0-release-cleanup.sh"

SAMPLE_OP_HEX = "a" * 64
SAMPLE_ADMIN_HEX = "b" * 64
SAMPLE_OP_ID = f"sha256:{SAMPLE_OP_HEX}"
SAMPLE_ADMIN_ID = f"sha256:{SAMPLE_ADMIN_HEX}"
PRIVATE_FILE_MODE = 0o600


def wizard_functions() -> str:
    return WIZARD.read_text(encoding="utf-8").rsplit('\nmain "$@"', 1)[0]


def run_shell(body: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", wizard_functions() + "\n" + body],
        capture_output=True,
        text=True,
        check=False,
    )


def make_contexts_archive(
    path: Path,
    extra: dict[str, bytes] | None = None,
    omit: set[str] | None = None,
) -> None:
    omit = omit or set()
    entries: dict[str, bytes] = {
        "operator/Dockerfile": b"FROM scratch\n",
        "operator/dependencies.lock": b"lock\n",
        "operator/resources/hosted-candidate.json": b"{}\n",
        "admin/Dockerfile": b"FROM scratch\n",
        "admin/dependencies.lock": b"lock\n",
        "admin/resources/hosted-candidate.json": b"{}\n",
    }
    for key in omit:
        entries.pop(key, None)
    if extra:
        entries.update(extra)
    with tarfile.open(path, "w:gz") as archive:
        for name, data in entries.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))


def test_syntax_help_and_noninteractive_guard() -> None:
    subprocess.run(["bash", "-n", str(WIZARD)], check=True)
    for flag in ("--help", "-h"):
        help_res = subprocess.run(
            ["bash", str(WIZARD), flag], capture_output=True, text=True, check=False
        )
        assert help_res.returncode == 0
        assert "Usage:" in help_res.stdout
        assert "rollout" in help_res.stdout
        assert "rollback" in help_res.stdout

    non_interactive = subprocess.run(
        ["bash", str(WIZARD)], capture_output=True, text=True, check=False
    )
    assert non_interactive.returncode != 0
    assert "Stopped:" in non_interactive.stderr

    too_many = subprocess.run(
        ["bash", str(WIZARD), "rollout", "extra"], capture_output=True, text=True, check=False
    )
    assert too_many.returncode != 0
    assert "Too many arguments" in too_many.stderr


def test_wizard_library_matches_existing_wizards() -> None:
    pilot0_lib = WIZARD.read_text(encoding="utf-8").split("# STAGES:")[0]
    cleanup_lib = CLEANUP_WIZARD.read_text(encoding="utf-8").split("# STAGES:")[0]
    assert pilot0_lib == cleanup_lib


@pytest.mark.parametrize(
    "tag",
    ["pilot0-20261126-ui", "pilot0-20261125-tasks", "pilot0-20261126-v1.2_rc1"],
)
def test_valid_release_tags_accepted(tag: str) -> None:
    assert run_shell(f"valid_release_tag {shlex.quote(tag)}").returncode == 0


@pytest.mark.parametrize(
    "tag",
    [
        "release-20261126-01",
        "pilot0-2026112-ui",
        "PILOT0-20261126-ui",
        "pilot0-20261126-",
        "pilot0-20261126-ui;touch /tmp/bad",
        "../pilot0-20261126-ui",
    ],
)
def test_invalid_release_tags_rejected(tag: str) -> None:
    assert run_shell(f"valid_release_tag {shlex.quote(tag)}").returncode != 0


@pytest.mark.parametrize(
    "slug_list,expected_ok",
    [
        ("ALL", True),
        ("demo-a", True),
        ("demo-a,demo-c,wwjdf", True),
        ("", False),
        ("demo-a,../bad", False),
        ("demo-a,bad slug", False),
    ],
)
def test_slug_list_validation(slug_list: str, expected_ok: bool) -> None:
    res = run_shell(f"valid_slug_list {shlex.quote(slug_list)}")
    assert (res.returncode == 0) == expected_ok


@pytest.mark.parametrize(
    "path,expected_ok",
    [
        ("/private/tmp/epm-build", True),
        ("/private/tmp/epm-contexts.tar.gz", True),
        ("/tmp/epm-build", False),
        ("/tmp", False),
        ("", False),
    ],
)
def test_macos_private_tmp_guard(path: str, expected_ok: bool) -> None:
    res = run_shell(f"require_private_tmp_path {shlex.quote(path)}")
    assert (res.returncode == 0) == expected_ok


def test_verify_contexts_archive_accepts_clean_archive(tmp_path: Path) -> None:
    archive = tmp_path / "epm-contexts.tar.gz"
    make_contexts_archive(archive)
    res = run_shell(
        f"python_path={shlex.quote(sys.executable)}\n"
        f"verify_contexts_archive {shlex.quote(str(archive))}"
    )
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize(
    "extra,omit",
    [
        ({"operator/._Dockerfile": b"appledouble"}, set()),
        ({"admin/.DS_Store": b"finder"}, set()),
        ({"operator/__pycache__/x.pyc": b"pyc"}, set()),
        ({"../escape": b"bad"}, set()),
        ({}, {"admin/Dockerfile"}),
        ({}, {"operator/resources/hosted-candidate.json"}),
    ],
)
def test_verify_contexts_archive_rejects_bad_or_incomplete_tarballs(
    tmp_path: Path, extra: dict[str, bytes], omit: set[str]
) -> None:
    archive = tmp_path / "epm-contexts.tar.gz"
    make_contexts_archive(archive, extra=extra, omit=omit)
    res = run_shell(
        f"python_path={shlex.quote(sys.executable)}\n"
        f"verify_contexts_archive {shlex.quote(str(archive))}"
    )
    assert res.returncode != 0


def test_verify_contexts_archive_rejects_symlinks(tmp_path: Path) -> None:
    archive = tmp_path / "epm-contexts.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        link = tarfile.TarInfo("operator/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        tf.addfile(link)
    res = run_shell(
        f"python_path={shlex.quote(sys.executable)}\n"
        f"verify_contexts_archive {shlex.quote(str(archive))}"
    )
    assert res.returncode != 0


def test_vm_ssh_and_scp_always_tunnel_through_iap() -> None:
    res = run_shell(
        "EPM_PROJECT=proj-1\nEPM_ZONE=us-west1-b\nEPM_INSTANCE=epm-h02-host\n"
        'gcloud() { printf "GCLOUD:%s\\n" "$*"; }\n'
        "vm_ssh --command='echo hi'\n"
        "vm_scp_to /private/tmp/a.tgz /tmp/a.tgz"
    )
    assert res.returncode == 0, res.stderr
    lines = res.stdout.splitlines()
    assert lines[0] == (
        "GCLOUD:compute ssh epm-h02-host --project=proj-1 --zone=us-west1-b "
        "--tunnel-through-iap --command=echo hi"
    )
    assert lines[1] == (
        "GCLOUD:compute scp /private/tmp/a.tgz epm-h02-host:/tmp/a.tgz "
        "--project=proj-1 --zone=us-west1-b --tunnel-through-iap"
    )


def test_build_remote_images_uses_offline_amd64_flags_and_records_digests(tmp_path: Path) -> None:
    env_file = tmp_path / "rollout.env"
    res = run_shell(
        f"ENV_FILE={shlex.quote(str(env_file))}\n"
        "EPM_INSTANCE=epm-h02-host\n"
        "EPM_RELEASE_TAG=pilot0-20261126-ui\n"
        "vm_ssh() {\n"
        '  printf "CMD:%s\\n" "$*"\n'
        f'  printf "EPM_IMG_OPERATOR=%s\\n" {shlex.quote(SAMPLE_OP_ID)}\n'
        f'  printf "EPM_IMG_ADMIN=%s\\n" {shlex.quote(SAMPLE_ADMIN_ID)}\n'
        "}\n"
        "REMOTE_STAGE=/tmp/epm-rollout.abcdefghij\nbuild_remote_images"
    )
    assert res.returncode == 0, res.stderr
    assert "--platform linux/amd64 --network=none --provenance=false" in res.stdout
    assert "epm-pilot0-operator:pilot0-20261126-ui" in res.stdout
    assert "epm-pilot0-admin:pilot0-20261126-ui" in res.stdout
    env_text = env_file.read_text(encoding="utf-8")
    assert f"EPM_OPERATOR_IMAGE_ID={SAMPLE_OP_ID}" in env_text
    assert f"EPM_ADMIN_IMAGE_ID={SAMPLE_ADMIN_ID}" in env_text


def test_build_remote_images_fails_if_digests_missing(tmp_path: Path) -> None:
    env_file = tmp_path / "rollout.env"
    res = run_shell(
        f"ENV_FILE={shlex.quote(str(env_file))}\n"
        "EPM_INSTANCE=epm-h02-host\n"
        "EPM_RELEASE_TAG=pilot0-20261126-ui\n"
        'vm_ssh() { echo "no ids printed"; }\n'
        "REMOTE_STAGE=/tmp/epm-rollout.abcdefghij\nbuild_remote_images"
    )
    assert res.returncode != 0
    assert "Failed to capture Operator image ID" in res.stderr


def test_recreate_operator_containers_never_passes_health_cmd() -> None:
    res = run_shell(
        'vm_python() { printf "ARGS:%s\\n" "$*"; cat; }\n'
        f"recreate_operator_containers {shlex.quote(SAMPLE_OP_ID)} demo-a"
    )
    assert res.returncode == 0, res.stderr
    assert f"ARGS:{SAMPLE_OP_ID} demo-a" in res.stdout
    # The docker run argument list must never pass --health-cmd (only comment mentions it).
    code_lines = [line for line in res.stdout.splitlines() if not line.lstrip().startswith("#")]
    assert not any("--health-cmd" in line for line in code_lines)
    assert "'--pull', 'never'" in res.stdout or '"--pull", "never"' in res.stdout
    assert "import grp, json, os, subprocess, sys, time" in res.stdout
    assert "/srv/epm/export-spool" in res.stdout
    assert "/etc/epm/host-services.json" in res.stdout
    assert "--group-add" in res.stdout
    # Export spool resolution & existence check must happen BEFORE docker rm destroys live container
    assert res.stdout.index("spool_path.is_dir()") < res.stdout.index('"docker", "rm"')
    assert "http://127.0.0.1:8081/health/ready" in res.stdout
    assert "degradedModules" in res.stdout


def test_rollout_never_resets_and_requires_verified_capture_before_removal():
    script = (Path(__file__).parents[1] / "epm-pilot0-rollout.sh").read_text()
    assert "reinit_operator_workspace" not in script
    assert script.index("operator_backup_runner.py") < script.index('"docker", "rm"')
    assert script.index("--verify-admin") < script.index('"systemctl", "restart"')


def test_smoke_gate_requires_storage_state_for_https_and_halts_on_failure(tmp_path: Path) -> None:
    app_dir = tmp_path / "application"
    app_dir.mkdir()
    missing = run_shell(
        f"application={shlex.quote(str(app_dir))}\n"
        'run_canary_smoke_gate "https://demo-a.epmdemo.xyz" ""'
    )
    assert missing.returncode != 0
    assert "EPM_SMOKE_STORAGE_STATE" in missing.stderr

    state_file = tmp_path / "state.json"
    state_file.write_text('{"cookies":[]}\n', encoding="utf-8")
    failing = run_shell(
        f"application={shlex.quote(str(app_dir))}\n"
        "npm() { return 1; }\n"
        f'run_canary_smoke_gate "https://demo-a.epmdemo.xyz" {shlex.quote(str(state_file))}'
    )
    assert failing.returncode != 0
    assert "HALT rollout" in failing.stdout
    assert "Canary smoke suite (SMOKE-01..SMOKE-05) failed." in failing.stderr


def test_smoke_gate_passes_env_vars_for_live_and_local(tmp_path: Path) -> None:
    app_dir = tmp_path / "application"
    app_dir.mkdir()
    state_file = tmp_path / "state.json"
    state_file.write_text('{"cookies":[]}\n', encoding="utf-8")

    live = run_shell(
        f"application={shlex.quote(str(app_dir))}\n"
        'npm() { printf "BASE=%s STATE=%s ARGS=%s\\n" '
        '"$EPM_SMOKE_BASE_URL" "${EPM_SMOKE_STORAGE_STATE:-}" "$*"; }\n'
        f'run_canary_smoke_gate "https://demo-a.epmdemo.xyz" {shlex.quote(str(state_file))}'
    )
    assert live.returncode == 0, live.stderr
    assert f"BASE=https://demo-a.epmdemo.xyz STATE={state_file} ARGS=run test:smoke" in live.stdout

    local = run_shell(
        f"application={shlex.quote(str(app_dir))}\n"
        'npm() { printf "BASE=%s STATE=%s ARGS=%s\\n" '
        '"$EPM_SMOKE_BASE_URL" "${EPM_SMOKE_STORAGE_STATE:-}" "$*"; }\n'
        'run_canary_smoke_gate "http://localhost:18802" ""'
    )
    assert local.returncode == 0, local.stderr
    assert "BASE=http://localhost:18802 STATE= ARGS=run test:smoke" in local.stdout


def test_roll_admin_service_validates_target_and_checks_all_ten_services() -> None:
    bad = run_shell("roll_admin_service not-a-valid-target")
    assert bad.returncode != 0
    assert "Invalid Admin target" in bad.stderr

    ok = run_shell(
        'vm_python() { printf "ARGS:%s\\n" "$*"; cat; }\n'
        "EPM_RELEASE_TAG=pilot0-20261225-r1\n"
        "roll_admin_service epm-pilot0-admin:pilot0-20261225-r1 "
        "epm-pilot0-operator:pilot0-20261225-r1"
    )
    assert ok.returncode == 0, ok.stderr
    for svc in (
        "epm-h03-identity.service",
        "epm-gateway.service",
        "epm-tunnel.service",
        "epm-backup-proxy.service",
        "epm-host-guardian.service",
        "epm-h07-capacity.service",
        "epm-h07-controller.service",
        "epm-h07-worker.service",
        "epm-h07-test-sender.service",
        "google-cloud-ops-agent.service",
    ):
        assert svc in ok.stdout
    assert "epm-pilot0-operator:pilot0-20261225-r1" in ok.stdout
    assert "atomic_write_json(current_path, new_payload)" in ok.stdout
    assert "/etc/epm/current-release.json" in ok.stdout
    assert "/etc/epm/previous-release.json" in ok.stdout
    assert "identitytoolkit bearer refreshed (600s)" in ok.stdout


def test_load_pilot0_host_defaults_loads_valid_and_fails_closed(tmp_path: Path) -> None:
    app_dir = SCRIPTS.parent
    ok = run_shell(
        f"load_pilot0_host_defaults {shlex.quote(str(app_dir / 'deploy/hosts/pilot0.json'))} "
        f"{shlex.quote(sys.executable)}\n"
        'printf "%s|%s|%s\\n" "$DEFAULT_INSTANCE" "$DEFAULT_DOMAIN" "$DEFAULT_CANARY_SLUG"'
    )
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.strip() == "epm-h02-host|stedana.com|demo-a"

    missing = run_shell(
        f"load_pilot0_host_defaults {shlex.quote(str(tmp_path / 'missing.json'))} "
        f"{shlex.quote(sys.executable)}"
    )
    assert missing.returncode != 0
    assert "Missing or symlinked host inventory" in missing.stderr

    link = tmp_path / "pilot0.json"
    link.symlink_to(app_dir / "deploy/hosts/pilot0.json")
    symlinked = run_shell(
        f"load_pilot0_host_defaults {shlex.quote(str(link))} {shlex.quote(sys.executable)}"
    )
    assert symlinked.returncode != 0


def test_roll_admin_inline_python_updates_operator_pin_and_preserves_previous_on_retry(
    tmp_path: Path,
) -> None:
    # Extract inline Python from roll_admin_service and execute against tmp_path paths.
    captured = run_shell(
        "vm_python() { cat; }\n"
        "EPM_RELEASE_TAG=pilot0-20261225-r1\n"
        "roll_admin_service epm-pilot0-admin:pilot0-20261225-r1 "
        "epm-pilot0-operator:pilot0-20261225-r1"
    )
    assert captured.returncode == 0
    raw_py = captured.stdout.split("import datetime", 1)[1]
    script_body = "import datetime" + raw_py

    etc_epm = tmp_path / "etc-epm"
    etc_epm.mkdir()
    systemd_dir = tmp_path / "systemd"
    (systemd_dir / "epm-h03-identity.service.d").mkdir(parents=True)
    current = etc_epm / "current-release.json"
    previous = etc_epm / "previous-release.json"

    old_admin = "1" * 64
    old_op = "2" * 64
    new_admin = "3" * 64
    new_op = "4" * 64
    current.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "release_tag": "pilot0-20261224-r1",
                "release_ref": "rel:pilot0-20261224-r1",
                "created_at": "2026-12-24T00:00:00Z",
                "schema_compat": "greenfield-v1",
                "admin_image": {"ref": "epm-pilot0-admin:old", "digest": f"sha256:{old_admin}"},
                "operator_image": {"ref": "epm-pilot0-operator:old", "digest": f"sha256:{old_op}"},
            }
        ),
        encoding="utf-8",
    )

    patched = (
        script_body.replace("/etc/epm/current-release.json", str(current))
        .replace("/etc/epm/previous-release.json", str(previous))
        .replace(
            "/etc/systemd/system/epm-h03-identity.service",
            str(systemd_dir / "epm-h03-identity.service"),
        )
        .replace("time.sleep(20)", "pass")
    )

    harness = (
        "import subprocess, sys\n"
        "def fake_check_output(cmd, **kw):\n"
        "    if cmd[:3] == ['docker', 'image', 'inspect']:\n"
        f"        return 'sha256:{new_admin}\\n' if 'admin' in cmd[-1] else 'sha256:{new_op}\\n'\n"
        "    if cmd[:2] == ['docker', 'ps']:\n"
        f"        return 'epm-admin {new_admin[:12]} Up\\n'\n"
        "    if cmd[0] == 'journalctl':\n"
        "        return 'identitytoolkit bearer refreshed (600s)\\n'\n"
        "    return ''\n"
        "def fake_run(cmd, **kw):\n"
        "    return subprocess.CompletedProcess(cmd, 0, stdout='active\\n', stderr='')\n"
        "subprocess.check_output = fake_check_output\n"
        "subprocess.run = fake_run\n" + patched
    )

    args = [
        sys.executable,
        "-c",
        harness,
        "epm-pilot0-admin:pilot0-20261225-r1",
        "false",
        "pilot0-20261225-r1",
        "epm-pilot0-operator:pilot0-20261225-r1",
        "epm-h03-identity.service",
    ]
    run1 = subprocess.run(args, capture_output=True, text=True, check=False)
    assert run1.returncode == 0, run1.stderr
    cur_data = json.loads(current.read_text(encoding="utf-8"))
    prev_data = json.loads(previous.read_text(encoding="utf-8"))
    assert cur_data["admin_image"]["digest"] == f"sha256:{new_admin}"
    assert cur_data["operator_image"]["digest"] == f"sha256:{new_op}"
    assert prev_data["admin_image"]["digest"] == f"sha256:{old_admin}"
    assert prev_data["operator_image"]["digest"] == f"sha256:{old_op}"

    # Retry identical release -> previous-release.json MUST still hold old_admin/old_op!
    run2 = subprocess.run(args, capture_output=True, text=True, check=False)
    assert run2.returncode == 0, run2.stderr
    assert "Unchanged" in run2.stdout
    assert (
        json.loads(previous.read_text(encoding="utf-8"))["admin_image"]["digest"]
        == f"sha256:{old_admin}"
    )


def test_capture_pre_rollout_snapshot_uses_systemd_dropin_last_wins_precedence(
    tmp_path: Path,
) -> None:
    snap_path = tmp_path / "snap.json"
    run_shell(
        "vm_python() { cat; }\n"
        f"python_path={shlex.quote(sys.executable)}\n"
        f"ENV_FILE={shlex.quote(str(tmp_path / 'rollout.env'))}\n"
        f"capture_pre_rollout_snapshot {shlex.quote(str(snap_path))} || true"
    )
    raw_py = snap_path.read_text(encoding="utf-8")
    assert "import json, re, subprocess" in raw_py

    reg_path = tmp_path / "registry.json"
    reg_path.write_text('{"operators": {}}', encoding="utf-8")
    unit = tmp_path / "epm-h03-identity.service"
    dropin_dir = tmp_path / "epm-h03-identity.service.d"
    dropin_dir.mkdir()
    base_sha = "1" * 64
    override_sha = "2" * 64
    unit.write_text(f'Environment="EPM_ADMIN_IMAGE_SHA={base_sha}"\n', encoding="utf-8")
    (dropin_dir / "99-override.conf").write_text(
        f'Environment="EPM_ADMIN_IMAGE_SHA={override_sha.upper()}"\n'
        f'# Environment="EPM_ADMIN_IMAGE_SHA={"9" * 64}"\n',
        encoding="utf-8",
    )

    patched = (
        raw_py.replace("/etc/epm/pilot0-operators/registry.json", str(reg_path))
        .replace("/etc/epm/current-release.json", str(tmp_path / "missing-current.json"))
        .replace("/etc/systemd/system/epm-h03-identity.service", str(unit))
        .replace("/opt/epm/h0312/run_identity.py", str(tmp_path / "missing-run.py"))
    )
    proc = subprocess.run(
        [sys.executable, "-c", patched], capture_output=True, text=True, check=True
    )
    snap = json.loads(proc.stdout)
    assert snap["admin_manifest"] == override_sha


def test_snapshot_capture_and_operator_listing(tmp_path: Path) -> None:
    snapshot = tmp_path / "snap.json"
    env_file = tmp_path / "rollout.env"
    payload = {
        "admin_manifest": SAMPLE_ADMIN_HEX,
        "operators": {
            "op-2": {
                "operator_id": "op-2",
                "workspace_slug": "wwjdf",
                "ip": "10.90.0.3",
                "container": "epm-op-wwjdf",
                "image_id": SAMPLE_OP_ID,
                "image_ref": "epm-pilot0-operator:pilot0-20261125-tasks",
                "status": "running",
            },
            "op-1": {
                "operator_id": "op-1",
                "workspace_slug": "demo-a",
                "ip": "10.90.0.2",
                "container": "epm-op-demo-a",
                "image_id": SAMPLE_OP_ID,
                "image_ref": "epm-pilot0-operator:pilot0-20261125-tasks",
                "status": "running",
            },
        },
    }
    res = run_shell(
        f"ENV_FILE={shlex.quote(str(env_file))}\n"
        f"python_path={shlex.quote(sys.executable)}\n"
        f"vm_python() {{ printf '%s\\n' {shlex.quote(json.dumps(payload))}; }}\n"
        f"capture_pre_rollout_snapshot {shlex.quote(str(snapshot))}\n"
        'printf "LIST:\\n"\n'
        f"list_snapshot_operators {shlex.quote(str(snapshot))}"
    )
    assert res.returncode == 0, res.stderr
    assert stat.S_IMODE(snapshot.stat().st_mode) == PRIVATE_FILE_MODE
    rows = res.stdout.split("LIST:\n", 1)[1].strip().splitlines()
    assert rows == [
        f"op-1\tdemo-a\t{SAMPLE_OP_ID}",
        f"op-2\twwjdf\t{SAMPLE_OP_ID}",
    ]


def test_cleanup_build_artifacts_respects_confirmations_and_keeps_bundle_cache(
    tmp_path: Path,
) -> None:
    build_dir = tmp_path / "epm-build"
    build_dir.mkdir()
    archive = tmp_path / "epm-contexts.tar.gz"
    archive.write_text("archive", encoding="utf-8")
    bundle = tmp_path / "epm-agent-bundle"
    bundle.mkdir()

    res = run_shell(
        f"BUILD_DIR={shlex.quote(str(build_dir))}\n"
        f"CONTEXTS_ARCHIVE={shlex.quote(str(archive))}\n"
        f"AGENT_BUNDLE_DIR={shlex.quote(str(bundle))}\n"
        "EPM_INSTANCE=epm-h02-host\n"
        "confirm() { return 0; }\n"
        'vm_ssh() { printf "SSH:%s\\n" "$*"; }\n'
        "cleanup_build_artifacts"
    )
    assert res.returncode == 0, res.stderr
    assert "SSH:" not in res.stdout
    assert not build_dir.exists()
    assert not archive.exists()
    assert bundle.exists()
