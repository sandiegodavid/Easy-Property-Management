"""Unit tests for the host-side Pilot 0 Operator verified backup runner."""

from __future__ import annotations

import json
import runpy
import sqlite3
import subprocess
from types import SimpleNamespace
from pathlib import Path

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
                    "op-b": {"workspace_slug": "wwjdf", "ip": "10.90.0.3"},
                    "op-a": {"workspace_slug": "demo-a", "ip": "10.90.0.2"},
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
            "(operator_id TEXT, host_uid INTEGER, retired_at INTEGER)"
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


def test_nightly_invocation_uses_pinned_offline_worker_and_restarts_on_failure(monkeypatch):
    run = RUNNER["run_operator_backup"]
    calls = []

    def docker_call(args, **kwargs):
        calls.append(args)
        if args[:2] == ["docker", "run"]:
            raise subprocess.CalledProcessError(1, args)
        return SimpleNamespace(returncode=0, stdout="running|healthy")

    monkeypatch.setitem(run.__globals__, "log_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(subprocess, "run", docker_call)
    monkeypatch.setattr(subprocess, "check_output", lambda *_args, **_kwargs: "sha256:pinned")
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
