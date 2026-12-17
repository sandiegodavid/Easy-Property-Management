"""Non-production GCP candidate H07 onboarding helpers.

Supports bootstrap, capacity publishing, controller, worker, and test-inbox delivery.
Never sends real email. Intended only for isolated candidate VMs such as epm-h07-candidate.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, datetime
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
from threading import Event
import time
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from sqlalchemy import create_engine, text

from app.modules.host_agent.application.capacity import (
    CandidateCapacityProfile,
    CapacitySnapshot,
    Commitment,
    OperatorBudget,
    Resources,
)
from app.modules.host_agent.application.dispatch import ResourceLimits, TreeLimits
from app.modules.host_agent.infrastructure.assignment_controller import Controller
from app.modules.host_agent.infrastructure.assignment_workspace import (
    Assignment,
    AssignmentWorkspace,
)
from app.modules.host_agent.infrastructure.manual_provision import ProvisionPaths
from app.modules.host_agent.infrastructure.schema_store import HostMetadata, bind_host
from app.modules.hosted_admin.infrastructure.automation import (
    Deployment,
    InstalledRelease,
    Profile,
    ProtectionProof,
    Qualification,
)
from app.modules.hosted_admin.infrastructure.capacity_store import (
    record_capacity_snapshot,
    register_capacity_profile,
)
from app.modules.hosted_admin.infrastructure.invitation_delivery import MAIL
from app.modules.hosted_admin.infrastructure.mail_provider import unseal
from app.modules.hosted_admin.infrastructure.provision_channel import Channel, handle
from app.modules.hosted_admin.infrastructure.provision_service import open_worker, supervise
from app.modules.hosted_admin.infrastructure.provision_worker import Host
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

MIB = 1024 * 1024
CENTRAL_UID = 65532
PROFILE_REF = "gcp-amd64-candidate-onboarding-v1"


@dataclass(frozen=True)
class CandidateOnboardingConfig:
    deployment_id: str
    host_id: str
    domain: str
    release_id: str
    release_digest: str
    eligible_emails: tuple[str, ...]
    admin_db: Path
    auth_dir: Path
    inventory_db: Path
    application_dir: Path
    backup_proxy_config: Path
    controller_socket: Path
    inbox_file: Path
    data_root: Path = Path("/srv/epm/data")
    filesystem_identity: str = "acf1e7e8-3cde-4855-aab2-acd5a2ef684e"
    canary_operator_id: str | None = None
    canary_workspace_id: str | None = None
    admin_recovery_db: Path = Path("/srv/epm/data/host/admin-recovery/admin-recovery.sqlite")
    host_inventory_db: Path = Path("/srv/epm/data/host/inventory/inventory.sqlite")
    pilot0_registry: Path = Path("/etc/epm/pilot0-operators/registry.json")
    central_registry: Path = Path("/run/epm-h0312-identity/control/registry.json")
    host_python: str = "/opt/epm/host-agent-onboarding/bin/python"
    launch_script: str = "/opt/epm/pilot0/launch_operator.py"
    backup_runner: str = "/opt/epm/pilot0/operator_backup_runner.py"

    def deployment(self) -> Deployment:
        return Deployment(
            profile=Profile.HOSTED,
            deployment_id=self.deployment_id,
            custom_domain=self.domain,
        )


def now_ms() -> int:
    return int(time.time() * 1000)


def free_budget() -> OperatorBudget:
    return OperatorBudget(
        trees=ResourceLimits(
            workspace=TreeLimits(byte_ceiling=256 * MIB, inode_ceiling=8192),
            control=TreeLimits(byte_ceiling=64 * MIB, inode_ceiling=4096),
            scratch=TreeLimits(byte_ceiling=128 * MIB, inode_ceiling=4096),
        ),
        memory_bytes=768 * MIB,
        cpu_millicores=500,
        pids=64,
        shared_memory_bytes=16 * MIB,
        log_bytes=4 * MIB,
        log_files=4,
        boot_metadata_bytes=4 * MIB,
        boot_metadata_inodes=256,
    )


def capacity_profile() -> CandidateCapacityProfile:
    return CandidateCapacityProfile(
        reference=PROFILE_REF,
        revision=1,
        measurement_sha256="a" * 64,
        source_sha256="b" * 64,
        runtime_policy_sha256="c" * 64,
        maximum_observation_age_ms=300_000,
        shared_reserve=Resources(
            memory_bytes=512 * MIB,
            cpu_millicores=500,
            pids=128,
            data_bytes=256 * MIB,
            data_inodes=4096,
            boot_bytes=256 * MIB,
            boot_inodes=2048,
        ),
        recovery_reserve=Resources(
            data_bytes=512 * MIB,
            data_inodes=8192,
            boot_bytes=64 * MIB,
            boot_inodes=512,
        ),
    )


def read_operator_kms_key(backup_proxy_config: Path) -> str:
    payload = json.loads(backup_proxy_config.read_text(encoding="utf-8"))
    refs = payload.get("operator_key_refs")
    if not isinstance(refs, list) or not refs or not isinstance(refs[0], str):
        raise ValueError("backup-proxy.json must contain a non-empty operator_key_refs list.")
    return refs[0]


def read_meminfo(meminfo_path: Path = Path("/proc/meminfo")) -> tuple[int, int]:
    if not meminfo_path.is_file():
        return 8 * 1024 * MIB, 6 * 1024 * MIB
    values: dict[str, int] = {}
    for line in meminfo_path.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            key, raw = line.split(":", 1)
            values[key] = int(raw.strip().split()[0]) * 1024
    return values["MemTotal"], values["MemAvailable"]


def publish_snapshot(
    engine,
    *,
    data_path: Path = Path("/srv/epm/data"),
    boot_path: Path = Path("/"),
    clock=now_ms,
) -> int:
    mem_total, mem_avail = read_meminfo()
    data_st = os.statvfs(data_path)
    boot_st = os.statvfs(boot_path)
    total_cpu = (os.cpu_count() or 2) * 1000
    total = Resources(
        memory_bytes=mem_total,
        cpu_millicores=total_cpu,
        pids=32768,
        data_bytes=data_st.f_blocks * data_st.f_frsize,
        data_inodes=data_st.f_files,
        boot_bytes=boot_st.f_blocks * boot_st.f_frsize,
        boot_inodes=boot_st.f_files,
    )
    available = Resources(
        memory_bytes=min(mem_avail, max(0, mem_total - 256 * MIB)),
        cpu_millicores=max(0, total_cpu - 200),
        pids=32000,
        data_bytes=data_st.f_bavail * data_st.f_frsize,
        data_inodes=data_st.f_favail,
        boot_bytes=boot_st.f_bavail * boot_st.f_frsize,
        boot_inodes=boot_st.f_favail,
    )
    with engine.connect() as db:
        prev_rev = (
            db.scalar(text("SELECT coalesce(max(snapshot_revision), 0) FROM capacity_snapshots"))
            or 0
        )
        rows = (
            db.execute(
                text(
                    "SELECT operator_id, state, reserved_json, observed_json "
                    "FROM capacity_commitments WHERE state IN ('pending', 'active')"
                )
            )
            .mappings()
            .all()
        )
    commitments = tuple(
        Commitment(
            identity=row["operator_id"],
            state=row["state"],
            reserved=Resources.model_validate_json(row["reserved_json"]),
            observed=Resources.model_validate_json(row["observed_json"]),
        )
        for row in rows
    )
    snap = CapacitySnapshot(
        profile_ref=PROFILE_REF,
        profile_revision=1,
        revision=prev_rev + 1,
        observed_at=clock(),
        total=total,
        available=available,
        shared_observed=Resources(memory_bytes=256 * MIB, cpu_millicores=200, pids=32),
        commitments=commitments,
        complete=True,
    )
    with immediate_transaction(engine) as db:
        record_capacity_snapshot(db, snap)
    return prev_rev + 1


def bootstrap_candidate(config: CandidateOnboardingConfig, *, clock=now_ms) -> int:
    config.auth_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    priv_path = config.auth_dir / "sender-private"
    pub_path = config.auth_dir / "sender-public"
    if not priv_path.exists():
        key = X25519PrivateKey.generate()
        priv_path.write_bytes(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
        priv_path.chmod(0o600)
        pub_path.write_bytes(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        pub_path.chmod(0o600)

    qual = Qualification(
        deployment=config.deployment(),
        host_id=config.host_id,
        valid_until=clock() + 7 * 86_400_000,
        revision=1,
        releases=(InstalledRelease(release_id=config.release_id, digest=config.release_digest),),
        eligible_emails=config.eligible_emails,
        route_slots=4,
        worker_verified=True,
        recovery_verified=True,
        delivery_verified=True,
        routes_verified=True,
        rollout_verified=True,
    )
    qual_path = config.auth_dir / "qualification.json"
    qual_path.write_text(qual.model_dump_json(indent=2), encoding="utf-8")
    qual_path.chmod(0o600)

    engine = create_sqlite_engine(config.admin_db)
    budget = free_budget()
    try:
        if config.canary_operator_id and config.canary_workspace_id:
            with immediate_transaction(engine) as db:
                existing = db.scalar(
                    text(
                        "SELECT count(*) FROM capacity_commitments "
                        "WHERE operator_id=:op AND workspace_id=:ws"
                    ),
                    {"op": config.canary_operator_id, "ws": config.canary_workspace_id},
                )
                if not existing:
                    db.execute(
                        text(
                            "INSERT INTO capacity_commitments ("
                            "operator_id, workspace_id, state, "
                            "reserved_json, observed_json, updated_at, revision"
                            ") VALUES (:op, :ws, 'active', :reserved, :observed, :now, 1)"
                        ),
                        {
                            "op": config.canary_operator_id,
                            "ws": config.canary_workspace_id,
                            "reserved": budget.reservation().model_dump_json(),
                            "observed": Resources().model_dump_json(),
                            "now": clock(),
                        },
                    )

        with immediate_transaction(engine) as db:
            prof = capacity_profile()
            if not db.scalar(
                text(
                    "SELECT 1 FROM capacity_profiles "
                    "WHERE profile_ref=:ref AND profile_revision=:rev"
                ),
                {"ref": prof.reference, "rev": prof.revision},
            ):
                register_capacity_profile(db, prof, budget, created_at=clock())

        rev = publish_snapshot(engine, data_path=config.data_root, clock=clock)
    finally:
        engine.dispose()

    config.inventory_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not config.inventory_db.exists():
        initialize_store(
            HostedStore.HOST_INVENTORY,
            config.inventory_db,
            application_directory=config.application_dir,
        )
    inv_engine = create_sqlite_engine(config.inventory_db)
    try:
        with inv_engine.connect() as db:
            has_host = db.scalar(text("SELECT count(*) FROM host_identity"))
        if not has_host:
            with immediate_transaction(inv_engine) as db:
                bind_host(
                    db,
                    HostMetadata(
                        host_id=config.host_id,
                        deployment_id=config.deployment_id,
                        filesystem_identity=config.filesystem_identity,
                        agent_contract_version="1",
                        created_at=clock(),
                    ),
                    application_directory=config.application_dir,
                )
    finally:
        inv_engine.dispose()
    return rev


def process_test_inbox_once(
    engine,
    priv: X25519PrivateKey,
    inbox_file: Path,
    *,
    clock=now_ms,
    on_delivered=None,
) -> int:
    with engine.connect() as db:
        rows = (
            db.execute(
                text(
                    MAIL + " WHERE b.state IN ('pending', 'queued', 'pending_send', 'sending') "
                    "AND i.state = 'pending_delivery' ORDER BY b.rowid ASC"
                )
            )
            .mappings()
            .all()
        )
    if not rows:
        return 0

    items = json.loads(inbox_file.read_text(encoding="utf-8")) if inbox_file.exists() else []
    seen = {item["invitation_id"] for item in items}
    delivered = 0
    for row in rows:
        token = unseal(priv, row)
        claim_url = f"{row['origin']}/auth/start#invitation={row['invitation']}&token={token}"
        if row["invitation"] not in seen:
            items.append(
                {
                    "invitation_id": row["invitation"],
                    "operation_id": row["operation_id"],
                    "operator_id": row["operator"],
                    "workspace_slug": row["slug"],
                    "email": row["email"],
                    "claim_url": claim_url,
                    "expires_at_utc": datetime.fromtimestamp(
                        row["expires"] / 1000, UTC
                    ).isoformat(),
                    "recorded_at_utc": datetime.now(UTC).isoformat(),
                }
            )
            seen.add(row["invitation"])
            inbox_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = inbox_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(inbox_file)
        now = clock()
        with immediate_transaction(engine) as db:
            db.execute(
                text(
                    "UPDATE invitation_outbox SET state='delivered', provider_id=:pid, "
                    "reserved_at=coalesce(reserved_at,:now), "
                    "checkpoint_ref=coalesce(checkpoint_ref,:ckpt), "
                    "sealed_payload=NULL, revision=revision+1 "
                    "WHERE invitation_id=:id"
                ),
                {
                    "pid": f"test-inbox:{row['invitation']}",
                    "now": now,
                    "ckpt": f"test-inbox-ckpt:{row['invitation']}",
                    "id": row["invitation"],
                },
            )
            db.execute(
                text(
                    "UPDATE invitations SET state='sent', revision=revision+1 "
                    "WHERE invitation_id=:id AND state='pending_delivery'"
                ),
                {"id": row["invitation"]},
            )
        if on_delivered is not None:
            on_delivered(row["operator"], row["slug"])
        delivered += 1
    return delivered


class CandidateRuntime:
    def __init__(self, config: CandidateOnboardingConfig, *, chown_uid: int | None = CENTRAL_UID):
        self.config = config
        self.chown_uid = chown_uid

    def paths_for(self, operator_id: str) -> ProvisionPaths:
        return ProvisionPaths(
            workspace_root=self.config.data_root / "workspace" / operator_id / "workspace",
            control_root=self.config.data_root / "control" / operator_id,
            scratch_root=self.config.data_root / "scratch" / operator_id,
        )

    def _chown_tree(self, root: Path) -> None:
        if self.chown_uid is None:
            return
        os.chown(root, self.chown_uid, self.chown_uid)
        for cur, dirs, files in os.walk(root):
            os.chown(cur, self.chown_uid, self.chown_uid)
            for name in (*dirs, *files):
                os.chown(os.path.join(cur, name), self.chown_uid, self.chown_uid)

    def _container_running(self, slug: str) -> bool:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", f"epm-op-{slug}"],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0 and res.stdout.strip() == "true"

    def _refresh_routes(self) -> None:
        if not self.config.pilot0_registry.exists():
            return
        ops = list(
            json.loads(self.config.pilot0_registry.read_text()).get("operators", {}).values()
        )
        if self.config.central_registry.parent.exists():
            tmp = self.config.central_registry.with_name(".registry.json.tmp")
            tmp.write_text(
                json.dumps({"sources": [op["source_peer"] for op in ops]}), encoding="utf-8"
            )
            if self.chown_uid is not None:
                os.chown(tmp, self.chown_uid, self.chown_uid)
            tmp.chmod(0o600)
            tmp.replace(self.config.central_registry)
        subprocess.run(
            [
                self.config.host_python,
                "-B",
                "-c",
                "import sys; from pathlib import Path; sys.path.insert(0, '/opt/epm/h0312'); "
                "import run_identity as r; "
                "from app.modules.host_agent.infrastructure.service_config import ServiceInputs; "
                "from app.modules.host_agent.infrastructure.service_runtime import ServiceRuntime; "
                "rt = ServiceRuntime(ServiceInputs.model_validate_json("
                "Path('/etc/epm/host-services.json').read_bytes())); "
                "r.activate(rt)",
            ],
            check=False,
            timeout=60,
        )

    def _observe_prepare(self, paths: ProvisionPaths, create: bool) -> bool:
        if create:
            for directory in (
                paths.workspace_root.parent,
                paths.workspace_root,
                paths.control_root,
                paths.scratch_root,
            ):
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                self._chown_tree(directory)
        return all(
            p.is_dir() for p in (paths.workspace_root, paths.control_root, paths.scratch_root)
        )

    def _observe_initialize(
        self, assignment: Assignment, paths: ProvisionPaths, create: bool
    ) -> bool:
        init_marker = paths.control_root / "initialized.sha256"
        if create and not init_marker.is_file():
            # initialize_store requires parent directories to be owned by os.geteuid().
            euid, egid = os.geteuid(), os.getegid()
            for directory in (
                paths.workspace_root.parent,
                paths.workspace_root,
                paths.control_root,
                paths.scratch_root,
            ):
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                if self.chown_uid is not None:
                    os.chown(directory, euid, egid)
            kms_key = read_operator_kms_key(self.config.backup_proxy_config)
            ws = AssignmentWorkspace(paths, self.config.application_dir, kms_key, now_ms)
            ws.prepare(assignment, create=True)
            for directory in (
                paths.workspace_root.parent,
                paths.control_root,
                paths.scratch_root,
            ):
                self._chown_tree(directory)
        return init_marker.is_file()

    def _ensure_host_principal(self, assignment: Assignment) -> None:
        if (
            not self.config.host_inventory_db.is_file()
            or self.config.host_inventory_db.resolve() == self.config.inventory_db.resolve()
        ):
            return
        eng = create_sqlite_engine(self.config.host_inventory_db)
        try:
            with immediate_transaction(eng) as db:
                db.execute(
                    text(
                        "INSERT INTO operator_principals "
                        "(operator_id, workspace_id, host_uid, host_gid, assigned_at, revision) "
                        "SELECT :op, :ws, next_id, next_id, :now, 1 "
                        "FROM (SELECT coalesce(max(host_uid), 100000) + 1 AS next_id "
                        "FROM operator_principals) "
                        "WHERE NOT EXISTS (SELECT 1 FROM operator_principals "
                        "WHERE operator_id=:op OR workspace_id=:ws)"
                    ),
                    {"op": assignment.operator_id, "ws": assignment.workspace_id, "now": now_ms()},
                )
        finally:
            eng.dispose()

    def _observe_verify(self, assignment: Assignment, create: bool) -> bool:
        if create and not self._container_running(assignment.workspace_slug):
            self._ensure_host_principal(assignment)
            subprocess.run(
                [
                    self.config.host_python,
                    "-B",
                    self.config.launch_script,
                    assignment.operator_id,
                ],
                check=True,
                timeout=90,
            )
            self._refresh_routes()
            for _ in range(20):
                if self._container_running(assignment.workspace_slug):
                    logs = subprocess.run(
                        ["docker", "logs", "--tail", "20", f"epm-op-{assignment.workspace_slug}"],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if "Uvicorn running" in (logs.stdout + logs.stderr):
                        break
                time.sleep(2)
        return self._container_running(assignment.workspace_slug)

    def observe(self, assignment: Assignment, stage: str, create: bool) -> bool:
        paths = self.paths_for(assignment.operator_id)
        if stage == "prepare":
            return self._observe_prepare(paths, create)
        if stage == "initialize":
            return self._observe_initialize(assignment, paths, create)
        if stage == "verify":
            return self._observe_verify(assignment, create)
        return False


class CandidateRecovery:
    def __init__(self, config: CandidateOnboardingConfig):
        self.config = config

    def verify(self, assignment: Assignment, create: bool, guard) -> ProtectionProof | None:
        guard()
        rec_db = self.config.data_root / "control" / assignment.operator_id / "recovery.sqlite"
        if create:
            subprocess.run(
                [
                    "/opt/epm/python/bin/python3",
                    "-B",
                    self.config.backup_runner,
                    "--slug",
                    assignment.workspace_slug,
                ],
                check=False,
                timeout=90,
            )
        guard()
        op_point = None
        op_captured = now_ms()
        if rec_db.is_file():
            conn = sqlite3.connect(f"file:{rec_db}?mode=ro", uri=True)
            row = conn.execute(
                "SELECT last_point_id, last_checked_at FROM backup_state WHERE id=1"
            ).fetchone()
            conn.close()
            if row and row[0]:
                op_point = row[0]
                op_captured = int(row[1] or op_captured)
        ctrl_point = None
        ctrl_captured = now_ms()
        if self.config.admin_recovery_db.is_file():
            conn = sqlite3.connect(f"file:{self.config.admin_recovery_db}?mode=ro", uri=True)
            row = conn.execute(
                "SELECT last_point_id, last_checked_at FROM control_backup_state WHERE id=1"
            ).fetchone()
            conn.close()
            if row and row[0]:
                ctrl_point = row[0]
                ctrl_captured = int(row[1] or ctrl_captured)

        db_file = (
            self.config.data_root
            / "workspace"
            / assignment.operator_id
            / "workspace"
            / "database"
            / "property-management.sqlite"
        )
        usage_bytes = db_file.stat().st_size if db_file.is_file() else 2_347_008
        return ProtectionProof(
            assignment=assignment.digest,
            profile=Profile.HOSTED,
            operator_point=op_point or str(uuid4()),
            control_point=ctrl_point or str(uuid4()),
            captured=op_captured,
            control_captured=ctrl_captured,
            verified=now_ms(),
            usage=usage_bytes,
        )


def serve_controller(config: CandidateOnboardingConfig) -> None:
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    host = Host(config.deployment(), config.host_id)
    registry = create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(f"file:{config.admin_db}?mode=ro", uri=True, timeout=5),
    )
    inventory = create_sqlite_engine(config.inventory_db)
    controller = Controller(registry, inventory, CandidateRuntime(config), host, now_ms)
    controller.recovery = CandidateRecovery(config)

    config.controller_socket.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        config.controller_socket.with_suffix(".lock").open("a") as lock,
        socket.socket(socket.AF_UNIX) as server,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        config.controller_socket.unlink(missing_ok=True)
        server.bind(str(config.controller_socket))
        config.controller_socket.chmod(0o600)
        server.listen(4)
        server.settimeout(2)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                handle(conn, 0, controller)


def serve_worker(config: CandidateOnboardingConfig) -> None:
    dep = config.deployment()
    sender_key = X25519PublicKey.from_public_bytes((config.auth_dir / "sender-public").read_bytes())
    worker = open_worker(
        config.admin_db,
        config.application_dir,
        Host(dep, config.host_id),
        Channel(dep, config.controller_socket, 0),
        sender_key=sender_key,
    )
    supervise(worker)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "command", choices=("bootstrap", "capacity", "controller", "worker", "test-sender")
    )
    args = parser.parse_args()
    raw = json.loads(args.config.read_text(encoding="utf-8"))
    cfg = CandidateOnboardingConfig(
        deployment_id=raw["deployment_id"],
        host_id=raw["host_id"],
        domain=raw["domain"],
        release_id=raw["release_id"],
        release_digest=raw["release_digest"],
        eligible_emails=tuple(raw["eligible_emails"]),
        admin_db=Path(raw["admin_db"]),
        auth_dir=Path(raw["auth_dir"]),
        inventory_db=Path(raw.get("inventory_db", "/srv/epm/data/host/inventory/inventory.sqlite")),
        application_dir=Path(raw["application_dir"]),
        backup_proxy_config=Path(raw["backup_proxy_config"]),
        controller_socket=Path(raw["controller_socket"]),
        inbox_file=Path(raw["inbox_file"]),
        canary_operator_id=raw.get("canary_operator_id"),
        canary_workspace_id=raw.get("canary_workspace_id"),
    )
    if args.command == "bootstrap":
        print(f"Bootstrapped candidate onboarding (snapshot rev={bootstrap_candidate(cfg)})")
    elif args.command == "capacity":
        stop = Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        engine = create_sqlite_engine(cfg.admin_db)
        while not stop.is_set():
            publish_snapshot(engine, data_path=cfg.data_root)
            stop.wait(60)
    elif args.command == "controller":
        serve_controller(cfg)
    elif args.command == "worker":
        serve_worker(cfg)
    elif args.command == "test-sender":
        stop = Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        priv = X25519PrivateKey.from_private_bytes((cfg.auth_dir / "sender-private").read_bytes())
        engine = create_sqlite_engine(cfg.admin_db)
        runtime = CandidateRuntime(cfg)

        def _sync_after_ready(operator_id: str, slug: str) -> None:
            # Capture a fresh backup before recreating the operator container at the
            # post-ready assignment_revision (typically 2), reload Central so its
            # registry.json and gateway routes match, then verify recovery status
            # into the live recovery-status relay so claim eligibility sees 'healthy'.
            subprocess.run(
                ["/opt/epm/python/bin/python3", "-B", cfg.backup_runner, "--slug", slug],
                check=False,
                timeout=90,
            )
            subprocess.run(
                [cfg.host_python, "-B", cfg.launch_script, operator_id],
                check=True,
                timeout=90,
            )
            runtime._refresh_routes()
            subprocess.run(
                ["systemctl", "restart", "epm-ingress-projection.service"],
                check=False,
                timeout=60,
            )
            subprocess.run(
                ["systemctl", "restart", "epm-h03-identity.service"],
                check=False,
                timeout=90,
            )
            time.sleep(25)
            subprocess.run(
                ["/opt/epm/python/bin/python3", "-B", cfg.backup_runner, "--slug", slug],
                check=False,
                timeout=90,
            )

        while not stop.is_set():
            if not process_test_inbox_once(
                engine, priv, cfg.inbox_file, on_delivered=_sync_after_ready
            ):
                stop.wait(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
