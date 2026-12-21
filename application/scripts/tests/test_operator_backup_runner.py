"""Unit tests for the host-side Pilot 0 Operator verified backup runner."""

from __future__ import annotations

import json
import runpy
import sqlite3
import sys
import subprocess
from types import SimpleNamespace
from pathlib import Path
import fcntl

import pytest

GCP_DIR = Path(__file__).resolve().parents[2] / "deploy" / "hosted-mvp" / "gcp"
RUNNER = runpy.run_path(str(GCP_DIR / "operator_backup_runner.py"))
EXPECTED_UID_A = 100001
EXPECTED_UID_B = 100002


def _create_recovery_db(
    path: Path,
    *,
    protection_state: str = "healthy",
    dirty_since: int | None = None,
    last_error_code: str | None = None,
    consecutive_failures: int = 0,
) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE backup_state ("
            "id INTEGER PRIMARY KEY, protection_state TEXT, dirty_since INTEGER, "
            "last_error_code TEXT, consecutive_failures INTEGER)"
        )
        conn.execute(
            "INSERT INTO backup_state VALUES (1, ?, ?, ?, ?)",
            (protection_state, dirty_since, last_error_code, consecutive_failures),
        )
        conn.commit()
    finally:
        conn.close()


def test_load_targets_joins_registry_with_active_principals(tmp_path: Path) -> None:
    reg = tmp_path / "registry.json"
    reg.write_text(
        json.dumps(
            {
                "operators": {
                    "op-b": {"workspace_id": "op-b", "workspace_slug": "wwjdf", "ip": "10.90.0.3"},
                    "op-a": {"workspace_id": "op-a", "workspace_slug": "demo-a", "ip": "10.90.0.2"},
                    "op-retired": {"workspace_slug": "old", "ip": "10.90.0.4"},
                }
            }
        ),
        encoding="utf-8",
    )
    inv = tmp_path / "inventory.sqlite"
    conn = sqlite3.connect(str(inv))
    try:
        conn.execute(
            "CREATE TABLE operator_principals "
            "(operator_id TEXT, host_uid INTEGER, retired_at INTEGER, "
            "workspace_id TEXT GENERATED ALWAYS AS (operator_id))"
        )
        conn.executemany(
            "INSERT INTO operator_principals VALUES (?, ?, ?)",
            [
                ("op-a", EXPECTED_UID_A, None),
                ("op-b", EXPECTED_UID_B, None),
                ("op-retired", 100003, 1795000000000),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    targets = RUNNER["load_targets"](reg, inv)
    assert [(t.operator_id, t.workspace_slug, t.host_uid) for t in targets] == [
        ("op-a", "demo-a", EXPECTED_UID_A),
        ("op-b", "wwjdf", EXPECTED_UID_B),
    ]
    assert not RUNNER["load_targets"](reg, inv, slug_filter="missing")
    assert not RUNNER["load_targets"](reg, inv, slug_filter="old")
    filtered = RUNNER["load_targets"](reg, inv, slug_filter="demo-a")
    assert [t.operator_id for t in filtered] == ["op-a"]


@pytest.mark.parametrize(
    "row,expected",
    [
        (("healthy", None, None, 0), False),
        (("unchanged", None, None, 0), False),
        (("healthy", 1795740382645, None, 0), True),
        (("overdue", 1795740382645, "backup_proxy_unavailable", 5), True),
        (("unknown", None, None, 0), True),
        (("healthy", None, "backup_proxy_unavailable", 1), True),
    ],
)
def test_needs_backup_skips_clean_and_triggers_dirty_or_degraded(
    tmp_path: Path,
    row: tuple[str, int | None, str | None, int],
    expected: bool,
) -> None:
    state, dirty_since, error_code, failures = row
    db = tmp_path / "recovery.sqlite"
    _create_recovery_db(
        db,
        protection_state=state,
        dirty_since=dirty_since,
        last_error_code=error_code,
        consecutive_failures=failures,
    )
    due, _reason = RUNNER["needs_backup"](db)
    assert due is expected
    forced, forced_reason = RUNNER["needs_backup"](db, force=True)
    assert forced is True
    assert forced_reason == "forced"


def test_systemd_units_separate_nightly_and_interim_jobs() -> None:
    units = RUNNER["systemd_units"]()
    assert set(units) == {
        "epm-operator-backup.service",
        "epm-operator-backup.timer",
        "epm-operator-nightly-backup.service",
        "epm-operator-nightly-backup.timer",
    }
    assert "Type=oneshot" in units["epm-operator-backup.service"]
    assert "epm-backup-proxy.service" in units["epm-operator-backup.service"]
    assert "OnCalendar=*-*-* 08,14,20:00:00 UTC" in units["epm-operator-backup.timer"]
    assert "OnCalendar=*-*-* 02:00:00 UTC" in units["epm-operator-nightly-backup.timer"]
    assert "--nightly" in units["epm-operator-nightly-backup.service"]
    assert "Persistent=true" in units["epm-operator-backup.timer"]


def test_nightly_invocation_uses_pinned_offline_worker_and_restarts_on_failure(
    monkeypatch, tmp_path
):
    run = RUNNER["run_operator_backup"]
    calls = []

    def docker_call(args, **kwargs):
        calls.append(args)
        if args[:2] == ["docker", "run"]:
            raise subprocess.CalledProcessError(1, args)
        return SimpleNamespace(returncode=0, stdout="running|healthy")

    monkeypatch.setitem(run.__globals__, "log_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(subprocess, "run", docker_call)
    monkeypatch.setattr(
        subprocess,
        "check_output",
        lambda args, **_kwargs: "true" if "{{.State.Running}}" in args else "sha256:pinned",
    )
    monkeypatch.setitem(run.__globals__, "NOTICE_DIR", tmp_path)
    monkeypatch.setitem(run.__globals__, "restart_allowed", lambda _: True)
    target = RUNNER["OperatorTarget"]("synthetic", "synthetic", EXPECTED_UID_A)
    with pytest.raises(subprocess.CalledProcessError):
        run(target, nightly=True)

    assert calls[0] == ["docker", "stop", target.container_name]
    job = next(args for args in calls if args[:2] == ["docker", "run"])
    assert job[-5:] == ["sha256:pinned", "-B", "-m", "app.bootstrap.pilot0_backup", "--nightly"]
    assert job[job.index("--network") + 1] == "none"
    assert job[job.index("--user") + 1] == f"{EXPECTED_UID_A}:{EXPECTED_UID_A}"
    assert calls[-2][:3] == ["chown", "-R", "65532:65532"]
    assert calls[-1] == ["docker", "start", target.container_name]


def test_nightly_checks_clean_workspace_while_interim_skips_it(tmp_path, monkeypatch):
    main = RUNNER["main"]
    target = RUNNER["OperatorTarget"]("synthetic", "synthetic", EXPECTED_UID_A)
    database = tmp_path / "recovery.sqlite"
    _create_recovery_db(database)
    needs_backup = RUNNER["needs_backup"]
    calls = []
    for name, value in {
        "LOCK_PATH": tmp_path / "runner.lock",
        "load_targets": lambda **_: [target],
        "needs_backup": lambda _path, **options: needs_backup(database, **options),
        "run_operator_backup": lambda operator, **options: calls.append((operator, options)),
    }.items():
        monkeypatch.setitem(main.__globals__, name, value)
    assert main([]) == 0
    assert calls == []
    assert main(["--nightly", "--dry-run"]) == 0
    assert calls == []
    assert main(["--nightly"]) == 0
    assert calls == [(target, {"nightly": True})]


def test_explicit_request_busy_or_missing_fails(tmp_path, monkeypatch):

    main = RUNNER["main"]
    lock = tmp_path / "lock"
    monkeypatch.setitem(main.__globals__, "LOCK_PATH", lock)
    monkeypatch.setitem(main.__globals__, "load_targets", lambda **_: [])
    args = ["--slug", "missing", "--force"]
    assert main(args) == 1
    with lock.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert main(args) == 1
        assert main([]) == 0


def test_bad_store_does_not_starve_peer(tmp_path, monkeypatch):
    main = RUNNER["main"]
    targets = [
        RUNNER["OperatorTarget"](slug, slug, EXPECTED_UID_A) for slug in ("bad", "missing", "good")
    ]
    (tmp_path / "bad").write_text("corrupt")
    _create_recovery_db(tmp_path / "good", dirty_since=1)
    calls = []
    monkeypatch.setitem(main.__globals__, "LOCK_PATH", tmp_path / "lock")
    monkeypatch.setitem(main.__globals__, "load_targets", lambda **_: targets)
    monkeypatch.setitem(
        main.__globals__,
        "needs_backup",
        lambda path, **kw: RUNNER["needs_backup"](tmp_path / path.parent.name, **kw),
    )
    monkeypatch.setitem(
        main.__globals__,
        "run_operator_backup",
        lambda target, **_: calls.append(target.workspace_slug),
    )
    assert main([]) == 1
    assert calls == ["good"]


@pytest.mark.parametrize("fail", [True, False])
def test_stopped_and_suspended_never_restarted(tmp_path, monkeypatch, fail):
    run = RUNNER["run_operator_backup"]
    target = RUNNER["OperatorTarget"]("op", "demo", EXPECTED_UID_A)
    calls = []

    def docker(args, **_kw):
        calls.append(args)
        if fail and args[:2] == ["docker", "run"]:
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(subprocess, "run", docker)
    monkeypatch.setattr(subprocess, "check_output", lambda *_args, **_kw: "false")
    with pytest.raises(RuntimeError, match="stopped"):
        run(target)
    assert not calls
    allowed = iter([True, False])
    monkeypatch.setitem(run.__globals__, "NOTICE_DIR", tmp_path)
    monkeypatch.setitem(run.__globals__, "restart_allowed", lambda _: next(allowed))
    monkeypatch.setattr(subprocess, "check_output", lambda *_args, **_kw: "true")
    with pytest.raises(RuntimeError, match="suspended"):
        run(target)
    assert ["docker", "start", target.container_name] not in calls


def test_proxy_uid_reserved_and_checked(monkeypatch):
    account = runpy.run_path(str(GCP_DIR / "install_services.py"))["account"]
    users = {}

    def lookup(name):
        if name not in users:
            raise KeyError(name)
        return users[name]

    def create(*args):
        users[args[-1]] = SimpleNamespace(
            pw_uid=int(args[args.index("--uid") + 1]), pw_shell="/usr/sbin/nologin"
        )

    monkeypatch.setattr(account.__globals__["pwd"], "getpwnam", lookup)
    monkeypatch.setitem(account.__globals__, "call", create)
    user = account("epm-backup-proxy")
    assert user.pw_uid == account.__globals__["PROXY_UID"]
    user.pw_uid = 941
    with pytest.raises(ValueError, match="940"):
        account("epm-backup-proxy")


def test_admin_restart_proof_rejects_dirty_expired_or_old_points(tmp_path):
    path = tmp_path / "control"
    with sqlite3.connect(path) as db:
        db.executescript("""
        CREATE TABLE control_backup_state(id,last_point_id,protection_state,dirty_since,
            last_error_code,consecutive_failures);
        CREATE TABLE control_recovery_points(point_id,state,retain_until,verified_at);
        INSERT INTO control_backup_state VALUES(1,'p','healthy',NULL,NULL,0);
        INSERT INTO control_recovery_points VALUES('p','verified',3000000,1);
        """)
    verify = RUNNER["verify_admin_recovery"]
    verify(path, 10)
    with pytest.raises(RuntimeError):
        verify(path, 1000000)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE control_backup_state SET dirty_since=2")
    with pytest.raises(RuntimeError):
        verify(path, 10)


def test_transfer_retry_finishes_disabled_pending_epoch(tmp_path):
    wizard = (Path(__file__).parents[1] / "epm-pilot0-transfer-email.sh").read_text()
    code = (
        wizard.split("NEW_EMAIL='$NEW_EMAIL'", 1)[1].split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    )
    admin = tmp_path / "admin.sqlite"
    access = tmp_path / "access.sqlite"
    code = code.replace("/srv/epm/data/host/h0312-identity/admin.sqlite", str(admin)).replace(
        "/srv/epm/data/control/{op_id}/access.sqlite", str(access)
    )
    with sqlite3.connect(admin) as db:
        db.executescript("""
        CREATE TABLE operators(operator_id,workspace_slug,issuer,invited_email,access_epoch,
            setup_state,email_key,subject,revision,updated_at);
        INSERT INTO operators VALUES('op','demo','google','old@example.com',1,'active',
            'google:old@example.com','subject',1,0);
        CREATE TABLE invitations(operator_id,state,revision);
        CREATE TABLE managed_identity_sessions(operator_id,revoked_at,revision);
        CREATE TRIGGER interrupt BEFORE UPDATE ON operators BEGIN
            SELECT RAISE(ABORT,'interrupted'); END;
        """)
    with sqlite3.connect(access) as db:
        db.executescript("""
        CREATE TABLE access_meta(id,operator_id,email_key,access_epoch,effective_access,
            subject,session_generation,revision);
        INSERT INTO access_meta VALUES(1,'op','google:old@example.com',1,'enabled','sub',1,1);
        CREATE TABLE access_sessions(revoked_at);
        INSERT INTO access_sessions VALUES(NULL);
        """)
    args = [sys.executable, "-c", code, "op", "demo", "new@example.com"]
    assert subprocess.run(args, check=False).returncode != 0
    with sqlite3.connect(access) as db:
        assert db.execute("SELECT effective_access,access_epoch FROM access_meta").fetchone() == (
            "disabled",
            2,
        )
        assert db.execute("SELECT revoked_at FROM access_sessions").fetchone()[0]
    with sqlite3.connect(admin) as db:
        db.execute("DROP TRIGGER interrupt")
    for _ in range(2):
        subprocess.run(args, check=True)
    with sqlite3.connect(admin) as db:
        assert db.execute("SELECT invited_email,access_epoch FROM operators").fetchone() == (
            "new@example.com",
            2,
        )
    with sqlite3.connect(access) as db:
        assert db.execute("SELECT access_epoch,session_generation FROM access_meta").fetchone() == (
            2,
            2,
        )


def test_registry_recovers_interrupted_replica_before_slot_allocation(tmp_path, monkeypatch):
    module = runpy.run_path(str(GCP_DIR / "launch_operator.py"))
    save = module["_save_registry"]
    durable = tmp_path / "registry.json"
    replica = tmp_path / "run" / "registry.json"
    monkeypatch.setitem(save.__globals__, "REG_PATH", durable)
    monkeypatch.setitem(save.__globals__, "RUNTIME_REGISTRY", replica)
    monkeypatch.setattr(module["os"], "fchown", lambda *_args: None)
    save({"operators": {}})
    replace = module["os"].replace

    def interrupt(src, dst):
        if dst == replica:
            raise OSError("interrupted")
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(module["os"], "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            save({"operators": {"first": {"slot": 1}}})
    assert durable.read_bytes() != replica.read_bytes()
    registry, slot = module["_allocate_slot"]("next")
    assert registry["operators"]["first"]["slot"] == 1
    assert slot == registry["operators"]["first"]["slot"] + 1
    assert durable.read_bytes() == replica.read_bytes()


@pytest.mark.parametrize("approve", ["true", "false"])
def test_transfer_decline_or_backup_error_never_mutates(approve, tmp_path):
    wizard = (Path(__file__).parents[1] / "epm-pilot0-transfer-email.sh").read_text()
    script = (
        wizard.split('main "$@"')[0]
        + f"""
WORKSPACE_SLUG=demo
OPERATOR_ID=op
confirm() {{ {approve}; }}
vm_ssh() {{ echo "$1"; return 1; }}
stage_pre_transfer_backup
touch '{tmp_path}/mutation'
"""
    )
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert not (tmp_path / "mutation").exists()
    if approve == "true":
        assert "--slug demo" in result.stdout or "--slug 'demo'" in result.stdout


@pytest.mark.parametrize("failure", ["scp", "existing", "empty", "none"])
def test_private_download_only_publishes_verified_new_file(tmp_path, failure):
    wizard = (Path(__file__).parents[1] / "epm-pilot0-download-db.sh").read_text()
    dest = tmp_path / "copy.sqlite"
    source = tmp_path / "source"
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE sample(value)")
    if failure == "existing":
        dest.write_text("original")
    script = (
        wizard.split('main "$@"')[0]
        + f"""
REMOTE_TMP=demo
REMOTE_DIR=fixture
LOCAL_OUTPUT_PATH='{dest}'
GCP_INSTANCE=local
pause() {{ :; }}
vm_ssh() {{ touch '{tmp_path}/remote-cleaned'; }}
vm_scp_from() {{
 if [[ {failure} == empty ]]; then return 0; fi
 cp '{source}' "$2"
 [[ {failure} != scp ]]
}}
trap cleanup_snapshot EXIT
stage_download_and_cleanup
"""
    )
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert (tmp_path / "remote-cleaned").is_file()
    assert not list(tmp_path.glob("*.partial.*"))
    if failure == "none":
        assert result.returncode == 0, result.stderr
        assert dest.read_bytes() == source.read_bytes()
        assert dest.stat().st_mode & 0o077 == 0
    elif failure == "existing":
        assert dest.read_text() == "original"
        assert result.returncode != 0
    else:
        assert result.returncode != 0 and not dest.exists()


def test_resolve_inventory_db_prefers_proxy_config_then_fallback(tmp_path):
    resolve = RUNNER["resolve_inventory_db"]
    configured = tmp_path / "configured.sqlite"
    configured.write_bytes(b"db")
    fallback = tmp_path / "fallback.sqlite"
    fallback.write_bytes(b"db")
    proxy = tmp_path / "backup-proxy.json"
    proxy.write_text(json.dumps({"inventory": str(configured)}), encoding="utf-8")

    assert resolve(proxy_config=proxy, fallback=fallback) == configured

    proxy.write_text(json.dumps({"deployment_id": "candidate"}), encoding="utf-8")
    assert resolve(proxy_config=proxy, fallback=fallback) == fallback

    explicit = tmp_path / "explicit.sqlite"
    explicit.write_bytes(b"db")
    assert resolve(explicit, proxy_config=proxy, fallback=fallback) == explicit
