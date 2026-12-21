import json
from types import SimpleNamespace
from pathlib import Path
import runpy
import sqlite3

import pytest

probe = runpy.run_path(str(Path(__file__).resolve().parents[1] / "h07_preflight.py"))


def test_snapshot_read_only(tmp_path):
    path = tmp_path / "db"
    with pytest.raises(sqlite3.OperationalError):
        with probe["snapshot"](tmp_path / "absent"):
            pytest.fail()
    assert not (tmp_path / "absent").exists()
    path.touch()
    with probe["snapshot"](path) as db, pytest.raises(sqlite3.OperationalError, match="readonly"):
        db.execute("CREATE TABLE unexpected (id INTEGER)")


@pytest.mark.parametrize(
    "flag",
    [
        "identity",
        "services",
        "routes",
        "capacity",
        "control",
        "unmatched",
        "unresolved",
        "release_drift",
        "source",
        "backup",
        "sockets",
        "empty",
    ],
)
def test_blockers(flag):
    operator = dict(source=True, sockets=True, backup=dict(current=True))
    report = dict(
        identity=True,
        services=True,
        routes=True,
        capacity=dict(current=True),
        control=dict(current=True),
        unmatched=0,
        unresolved=0,
        release_drift=0,
        operators=[operator],
    )
    assert probe["passed"](report)
    if flag == "empty":
        report["operators"] = []
    elif flag in ("control", "capacity", "backup"):
        (operator if flag == "backup" else report)[flag]["current"] = False
    else:
        owner = operator if flag in operator else report
        owner[flag] = not owner[flag]
    assert not probe["passed"](report)


def test_recovery_unchanged_requires_recent_observation_and_matching_source():
    now = probe["MAX_AGE"] * 2
    point = dict(
        workspace_id="a",
        protection_state="unchanged",
        captured_at=1,
        verified_at=2,
        retain_until=now + 100,
        last_checked_at=now - 1,
        stored_bytes=1,
        manifest_sha256="a" * 64,
        state="verified",
        consecutive_failures=0,
        dirty_since=None,
    )
    for k in ("business_revision", "files_generation", "source_generation"):
        point[k] = point["protected_" + k] = 1

    class Query:
        def execute(self, query):
            return self

        def fetchone(self):
            return point

    def current():
        return probe["recovery"](Query(), now, "a")["current"]

    assert current()
    for key, value in [
        ("workspace_id", "b"),
        ("protected_business_revision", 2),
        ("last_checked_at", now - probe["MAX_AGE"]),
        ("dirty_since", now),
        ("retain_until", now),
        ("state", "failed"),
        ("manifest_sha256", ""),
    ]:
        old = point[key]
        point[key] = value
        assert not current()
        point[key] = old


def test_control_recovery_unchanged_and_null_columns():
    now = probe["MAX_AGE"] * 2
    point = dict(
        protection_state="unchanged",
        captured_at=1,
        verified_at=2,
        retain_until=now + 100,
        last_checked_at=now - 1,
        stored_bytes=1,
        manifest_sha256="a" * 64,
        state="verified",
        consecutive_failures=0,
        dirty_since=None,
    )

    class Query:
        def execute(self, query):
            return self

        def fetchone(self):
            return point

    assert probe["recovery"](Query(), now, workspace=None)["current"]
    for key in ("manifest_sha256", "verified_at", "captured_at", "retain_until", "stored_bytes"):
        old = point[key]
        point[key] = None
        assert not probe["recovery"](Query(), now, workspace=None)["current"]
        point[key] = old


@pytest.mark.parametrize(
    "age,cpu,expected",
    [(1, 2000, True), (300000, 2000, False), (-1, 2000, False), (1, 4000, False)],
)
def test_capacity_rejects_stale_future_and_oversized_observations(monkeypatch, age, cpu, expected):

    class Query:
        def execute(self, query):
            return self

        def fetchone(self):
            return dict(
                total_json=json.dumps(dict(cpu_millicores=cpu)),
                observed_at=1000000 - age,
                maximum_observation_age_ms=300000,
                complete=1,
            )

    fn = probe["capacity"]
    monkeypatch.setitem(
        fn.__globals__,
        "os",
        SimpleNamespace(
            cpu_count=lambda: 2,
            statvfs=lambda path: SimpleNamespace(f_bavail=1, f_frsize=1, f_favail=1),
        ),
    )
    monkeypatch.setitem(fn.__globals__, "DATA", SimpleNamespace(is_mount=lambda: True))
    monkeypatch.setitem(
        fn.__globals__,
        "Path",
        lambda path: SimpleNamespace(read_text=lambda: "MemAvailable: 100 kB"),
    )
    assert fn(Query(), 1000000)["current"] is expected


def test_unavailable_evidence_does_not_expose_error_detail(monkeypatch, capsys):
    def unavailable(now):
        raise ValueError("sensitive record")

    main = probe["main"]
    monkeypatch.setitem(main.__globals__, "collect", unavailable)
    unavailable_exit = 2
    assert main() == unavailable_exit
    output = capsys.readouterr().out
    assert "unavailable" in output and "sensitive record" not in output
