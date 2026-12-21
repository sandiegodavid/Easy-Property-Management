"""Read-only Pilot 0 host checks. No admission, backup, provider or service commands."""

from contextlib import closing, contextmanager
from http.client import HTTPConnection
from http import HTTPStatus
import socket
import json
import os
import re
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
from time import time
from uuid import UUID

DATA = Path("/srv/epm/data")
CONTROL = Path("/run/epm-h0312-identity/control")
CONFIG = Path("/etc/epm/pilot0-operators")
PROJECT = "project-47b72bb7-ba90-42c9-910"
PRIVATE_MODE = 0o600
MAX_AGE = 28 * 3600 * 1000
ORIGINS = dict(
    central="https://login.stedana.com",
    admin="https://admin.stedana.com",
    google_callback="https://login.stedana.com/__/auth/handler",
    email_callback="https://login.stedana.com/auth/email/continue",
)


@contextmanager
def snapshot(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db


def read(path):
    return json.loads(path.read_text())


def recovery(db, now, workspace=None):
    prefix = "" if workspace else "control_"
    extra = (
        ", b.protected_business_revision, b.protected_files_generation, "
        "b.protected_source_generation, r.workspace_id, r.business_revision, "
        "r.files_generation, r.source_generation"
        if workspace
        else ""
    )
    row = db.execute(
        f"""SELECT b.protection_state, b.last_checked_at, b.consecutive_failures, b.dirty_since,
            r.captured_at, r.verified_at, r.retain_until, r.stored_bytes,
            r.manifest_sha256, r.state{extra}
        FROM {prefix}backup_state b
        JOIN {prefix}recovery_points r ON r.point_id=b.last_point_id WHERE b.id=1"""
    ).fetchone()
    if not row:
        return {"current": False}
    unchanged = row["protection_state"] == "unchanged"
    checked = row["last_checked_at"] if unchanged else row["captured_at"]
    matches = not workspace or (
        row["workspace_id"] == workspace
        and all(
            row["protected_" + key] == row[key]
            for key in ("business_revision", "files_generation", "source_generation")
        )
    )
    sha = row["manifest_sha256"]
    captured_at = row["captured_at"]
    verified_at = row["verified_at"]
    retain_until = row["retain_until"]
    stored_bytes = row["stored_bytes"]
    current = bool(
        matches
        and (unchanged or row["protection_state"] == "healthy")
        and not row["consecutive_failures"]
        and row["dirty_since"] is None
        and row["state"] == "verified"
        and isinstance(stored_bytes, int)
        and stored_bytes > 0
        and isinstance(sha, str)
        and re.fullmatch("[0-9a-f]{64}", sha)
        and isinstance(captured_at, int)
        and isinstance(verified_at, int)
        and isinstance(retain_until, int)
        and captured_at <= verified_at <= now < retain_until
        and isinstance(checked, int)
        and captured_at <= checked <= now
        and now - checked < MAX_AGE
    )
    return dict(
        current=current,
        captured_ms=row["captured_at"],
        checked_ms=checked,
        expires_ms=row["retain_until"],
    )


def capacity(db, now):
    row = db.execute("""SELECT * FROM capacity_snapshots JOIN capacity_profiles
      USING(profile_ref,profile_revision) WHERE id=1""").fetchone()
    if not row:
        return dict(current=False)
    cpu = os.cpu_count() * 1000
    published = json.loads(row["total_json"])["cpu_millicores"]
    fresh = 0 <= now - row["observed_at"] < row["maximum_observation_age_ms"]
    memory = {
        line.split(":")[0]: int(line.split()[1]) * 1024
        for line in Path("/proc/meminfo").read_text().splitlines()
        if line.startswith(("MemAvailable:", "MemTotal:"))
    }
    disk = os.statvfs(DATA)
    return dict(
        data_available=disk.f_bavail * disk.f_frsize,
        data_inodes=disk.f_favail,
        memory=memory,
        distinct_mount=DATA.is_mount(),
        current=bool(DATA.is_mount() and row["complete"] and fresh and 0 < published <= cpu),
        measured_ms=row["observed_at"],
        published_mcpu=published,
        host_mcpu=cpu,
    )


def identity():
    setup = read(CONTROL / "setup.json")
    provider = read(CONTROL / "provider.json")
    realm = setup["realm"]
    return (
        realm["project_id"] == realm["audience"] == PROJECT
        and realm["tenant_id"] is None
        and realm["issuer"] == "https://securetoken.google.com/" + PROJECT
        and provider["google_enabled"] is True
        and setup["origins"] == provider["origins"] == ORIGINS
    )


def socket_matches(path, uid):
    info = path.lstat()
    return (
        stat.S_ISSOCK(info.st_mode)
        and info.st_uid == uid
        and stat.S_IMODE(info.st_mode) == PRIVATE_MODE
    )


def inspect_source(row, now, *, route=None, shared=None, sources=None):
    operator = str(UUID(row["operator_id"]))
    workspace = row["workspace_id"]
    base = DATA / "control" / operator
    recovery_path = base / "recovery.sqlite"
    if recovery_path.is_file():
        with snapshot(recovery_path) as db:
            point = recovery(db, now, workspace)
    else:
        point = {"current": False}
    if route is None:
        route = read(CONFIG / "registry.json")["operators"]
    entries = [v for v in route.values() if v["operator_id"] == operator]
    deployment_path = CONFIG / operator / "deployment.json"
    access_path = base / "access.sqlite"
    if len(entries) != 1 or not deployment_path.is_file() or not access_path.is_file():
        return dict(source=False, sockets=False, backup=point)
    entry = entries[0]
    peer = entry["source_peer"]
    if shared is None:
        shared = read(CONTROL / "shared.json")
    if sources is None:
        sources = read(CONTROL / "registry.json")["sources"]
    deployment = read(deployment_path)
    binding = peer["binding"]
    with snapshot(access_path) as db:
        source = db.execute("SELECT * FROM access_meta WHERE id=1").fetchone()
    matched = (
        peer in sources
        and binding == deployment["binding"]
        and entry["workspace_id"] == workspace
        and entry["host"] == row["workspace_slug"] + ".stedana.com"
        and binding["target_origin"] == entry["target_origin"] == "https://" + entry["host"]
        and binding["scope"]["operator_id"] == operator == source["operator_id"]
        and binding["scope"]["workspace_id"] == workspace == source["workspace_id"]
        and binding["access_epoch"] == row["access_epoch"] == source["access_epoch"]
        and binding["subject"] == source["subject"] == row["subject"]
        and bool(row["subject"])
        and all(
            binding[k] == source[k]
            for k in ("issuer", "binding_id", "resource_generation", "deployment_id")
        )
        and row["desired_access"] == source["effective_access"] == "enabled"
    )
    sockets = socket_matches(
        Path("/run/epm-identity-relay/relay.sock"), shared["host_relay_uid"]
    ) and socket_matches(
        Path("/run/epm-operator-sockets") / operator / (operator + ".sock"), deployment["relay_uid"]
    )
    return dict(source=matched, sockets=sockets, backup=point)


class CaddyStatus(HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(3)
        self.sock.connect("/run/epm-caddy/admin.sock")


def registered_routes(rows):
    tunnel = read(CONTROL.parent / "tunnel/config.json")
    ingress = {entry.get("hostname") for entry in tunnel["ingress"]}
    with closing(CaddyStatus("localhost")) as client:
        client.request("GET", "/config/")
        response = client.getresponse()
        if response.status != HTTPStatus.OK:
            return False
        config = json.load(response)
    hosts = set()

    def collect_hosts(value):
        if isinstance(value, list):
            for item in value:
                collect_hosts(item)
        if isinstance(value, dict):
            if isinstance(value.get("host"), list):
                hosts.update(value["host"])
            for item in value.values():
                collect_hosts(item)

    collect_hosts(config)
    expected = {"login.stedana.com", "admin.stedana.com"}
    expected.update(row["workspace_slug"] + ".stedana.com" for row in rows)
    return expected <= ingress and expected <= hosts


def collect(now):
    route = read(CONFIG / "registry.json")["operators"]
    shared = read(CONTROL / "shared.json")
    sources = read(CONTROL / "registry.json")["sources"]
    with snapshot(DATA / "host/h0312-identity/admin.sqlite") as db:
        rows = db.execute("SELECT * FROM operators WHERE retired_at IS NULL").fetchall()
        origins = db.execute(
            "SELECT public_base_domain,login_origin FROM control_meta WHERE id=1"
        ).fetchone()
        registered = tuple(origins) == ("stedana.com", ORIGINS["central"]) and len(rows) == len(
            route
        ) == len(sources)
        resources = capacity(db, now)
        pending = db.execute("""SELECT count(*) FROM operators o LEFT JOIN capacity_commitments c
            USING(operator_id,workspace_id) WHERE o.retired_at IS NULL AND
            (c.state IS NULL OR c.state!='active' OR o.setup_state!='active')""").fetchone()[0]
        unresolved = db.execute(
            "SELECT count(*) FROM operations WHERE kind='provision' AND state!='succeeded'"
        ).fetchone()[0]
        drift = db.execute("""SELECT count(*) FROM operators o WHERE o.retired_at IS NULL
          AND NOT EXISTS (
          SELECT 1 FROM component_deployments d WHERE d.operator_id=o.operator_id
          AND d.workspace_id=o.workspace_id AND component='operator'
          AND state='applied' AND desired_release_id=observed_release_id)""").fetchone()[0]
    with snapshot(DATA / "host/admin-recovery/admin-recovery.sqlite") as db:
        admin = recovery(db, now)
    services = subprocess.run(
        [
            "systemctl",
            "is-active",
            "epm-gateway",
            "epm-h03-identity",
            "epm-tunnel",
            "epm-backup-proxy",
            "epm-operator-backup.timer",
        ],
        check=False,
        timeout=10,
        capture_output=True,
        text=True,
    )
    return dict(
        observed_ms=now,
        capacity=resources,
        control=admin,
        identity=identity() and registered,
        routes=registered_routes(rows),
        services=services.stdout.splitlines() == ["active"] * 5,
        unmatched=pending,
        unresolved=unresolved,
        release_drift=drift,
        operators=[
            inspect_source(row, now, route=route, shared=shared, sources=sources) for row in rows
        ],
    )


def passed(report):
    return bool(
        report["operators"]
        and report["capacity"]["current"]
        and report["control"]["current"]
        and report["identity"]
        and report["services"]
        and report["routes"]
        and not any(report[k] for k in ("unmatched", "unresolved", "release_drift"))
        and all(
            item["source"] and item["sockets"] and item["backup"]["current"]
            for item in report["operators"]
        )
    )


def main():
    try:
        report = collect(int(time() * 1000))
        ok = passed(report)
    except Exception as exc:
        print(json.dumps({"host_checks": "unavailable", "error": type(exc).__name__}))
        return 2
    print(json.dumps(dict(host_checks="pass" if ok else "blocked", evidence=report)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
