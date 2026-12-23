"""Hosted GCP H07 onboarding helpers (without live transactional email).

Supports bootstrap, capacity publishing, controller, worker, and local-inbox delivery.
Never sends real email. Works on isolated candidate VMs (epm-h07-candidate) and
Pilot 0 hosts (epm-h02-host) when configured with host-specific JSON settings.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import logging
import os
import pwd
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from threading import Event

import candidate_protection as protection
from app.modules.host_agent.application.capacity import (
    CandidateCapacityProfile,
    CapacitySnapshot,
    Commitment,
    OperatorBudget,
    Resources,
)
from app.modules.host_agent.application.dispatch import (
    HostAgentDenied,
    HostAgentUnavailable,
)
from app.modules.host_agent.infrastructure.assignment_controller import Controller
from app.modules.host_agent.infrastructure.assignment_workspace import (
    Assignment,
    AssignmentWorkspace,
)
from app.modules.host_agent.infrastructure.gateway import CaddyAdmin, GatewaySettings
from app.modules.host_agent.infrastructure.manual_provision import ProvisionPaths
from app.modules.host_agent.infrastructure.schema_store import HostMetadata, bind_host
from app.modules.host_agent.infrastructure.service_config import ServiceInputs
from app.modules.hosted_admin.infrastructure.admin_recovery import kms_ref_to_db_ref
from app.modules.hosted_admin.infrastructure.automation import (
    Deployment,
    InstalledRelease,
    Profile,
    ProtectionProof,
    Qualification,
)
from app.modules.hosted_admin.infrastructure.capacity_store import (
    R2_SQLITE_V1_PROFILE_REF,
    bootstrap_r2_sqlite_v1_capacity_profile,
    r2_sqlite_v1_tree_limits,
    record_capacity_snapshot,
    register_capacity_profile,
)
from app.modules.hosted_admin.infrastructure.invitation_delivery import latest, mail_query
from app.modules.hosted_admin.infrastructure.mail_protection import covers
from app.modules.hosted_admin.infrastructure.mail_provider import unseal
from app.modules.hosted_admin.infrastructure.provision_channel import Channel, handle
from app.modules.hosted_admin.infrastructure.provision_service import open_worker, supervise
from app.modules.hosted_admin.infrastructure.provision_worker import ASSIGNMENTS, Host, Retryable
from app.modules.workspace.infrastructure.hosted_recovery import manifest_ref_for_point
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError

MIB = 1024 * 1024
CENTRAL_UID = 65532
PROFILE_REF = R2_SQLITE_V1_PROFILE_REF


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
    profile_ref: str = PROFILE_REF
    route_slots: int = 4
    canary_operator_id: str | None = None
    canary_workspace_id: str | None = None
    admin_recovery_db: Path = Path("/srv/epm/data/host/admin-recovery/admin-recovery.sqlite")
    admin_recovery_authority: Path = Path("/etc/epm/admin-recovery-authority.json")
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
            custom_domain=None if self.domain == "stedana.com" else self.domain,
        )

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> CandidateOnboardingConfig:
        def _path(key: str, default: str) -> Path:
            value = raw.get(key)
            return Path(str(value)) if value is not None else Path(default)

        return cls(
            deployment_id=str(raw["deployment_id"]),
            host_id=str(raw["host_id"]),
            domain=str(raw["domain"]),
            release_id=str(raw["release_id"]),
            release_digest=str(raw["release_digest"]),
            eligible_emails=tuple(str(e) for e in raw["eligible_emails"]),  # type: ignore[union-attr]
            admin_db=Path(str(raw["admin_db"])),
            auth_dir=Path(str(raw["auth_dir"])),
            inventory_db=_path("inventory_db", "/srv/epm/data/host/inventory/inventory.sqlite"),
            application_dir=Path(str(raw["application_dir"])),
            backup_proxy_config=Path(str(raw["backup_proxy_config"])),
            controller_socket=Path(str(raw["controller_socket"])),
            inbox_file=Path(str(raw["inbox_file"])),
            data_root=_path("data_root", "/srv/epm/data"),
            filesystem_identity=str(
                raw.get("filesystem_identity", "acf1e7e8-3cde-4855-aab2-acd5a2ef684e")
            ),
            profile_ref=str(raw.get("profile_ref", PROFILE_REF)),
            route_slots=int(raw.get("route_slots", 4)),  # type: ignore[arg-type]
            canary_operator_id=(
                str(raw["canary_operator_id"]) if raw.get("canary_operator_id") else None
            ),
            canary_workspace_id=(
                str(raw["canary_workspace_id"]) if raw.get("canary_workspace_id") else None
            ),
            admin_recovery_db=_path(
                "admin_recovery_db", "/srv/epm/data/host/admin-recovery/admin-recovery.sqlite"
            ),
            admin_recovery_authority=_path(
                "admin_recovery_authority", "/etc/epm/admin-recovery-authority.json"
            ),
            host_inventory_db=_path(
                "host_inventory_db", "/srv/epm/data/host/inventory/inventory.sqlite"
            ),
            pilot0_registry=_path("pilot0_registry", "/etc/epm/pilot0-operators/registry.json"),
            central_registry=_path(
                "central_registry", "/run/epm-h0312-identity/control/registry.json"
            ),
            host_python=str(raw.get("host_python", "/opt/epm/host-agent-onboarding/bin/python")),
            launch_script=str(raw.get("launch_script", "/opt/epm/pilot0/launch_operator.py")),
            backup_runner=str(
                raw.get("backup_runner", "/opt/epm/pilot0/operator_backup_runner.py")
            ),
        )


def now_ms() -> int:
    return int(time.time() * 1000)


def free_budget() -> OperatorBudget:
    return OperatorBudget(
        trees=r2_sqlite_v1_tree_limits(),
        memory_bytes=768 * MIB,
        cpu_millicores=500,
        pids=64,
        shared_memory_bytes=16 * MIB,
        log_bytes=4 * MIB,
        log_files=4,
        boot_metadata_bytes=4 * MIB,
        boot_metadata_inodes=256,
    )


def capacity_profile(profile_ref: str = PROFILE_REF) -> CandidateCapacityProfile:
    return CandidateCapacityProfile(
        reference=profile_ref,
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
    profile_ref: str = PROFILE_REF,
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
        profile_ref=profile_ref,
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


def _register_profile_for_bootstrap(
    db, config: CandidateOnboardingConfig, budget: OperatorBudget, clock
) -> None:
    prof = capacity_profile(profile_ref=config.profile_ref)
    if prof.reference == R2_SQLITE_V1_PROFILE_REF:
        bootstrap_r2_sqlite_v1_capacity_profile(db, profile=prof, created_at=clock(), budget=budget)
        return
    if not db.scalar(
        text("SELECT 1 FROM capacity_profiles WHERE profile_ref=:ref AND profile_revision=:rev"),
        {"ref": prof.reference, "rev": prof.revision},
    ):
        register_capacity_profile(db, prof, budget, created_at=clock())


def _ensure_canary_commitment(
    engine, config: CandidateOnboardingConfig, budget: OperatorBudget, clock
) -> None:
    if not (config.canary_operator_id and config.canary_workspace_id):
        return
    expected_reserved = budget.reservation().model_dump_json()
    with immediate_transaction(engine) as db:
        existing_reserved = db.scalar(
            text(
                "SELECT reserved_json FROM capacity_commitments "
                "WHERE operator_id=:op AND workspace_id=:ws"
            ),
            {"op": config.canary_operator_id, "ws": config.canary_workspace_id},
        )
        if existing_reserved is not None:
            if existing_reserved != expected_reserved:
                raise ValueError(
                    "Existing capacity commitment differs from active r2-sqlite-v1 budget."
                )
            return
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
                "reserved": expected_reserved,
                "observed": Resources().model_dump_json(),
                "now": clock(),
            },
        )


def _verify_schema_tree_alignment(configured_app_dir: Path) -> None:
    """Fail fast if configured schema-lib migrations diverge from the venv application_root."""
    runtime_root = application_root().resolve()
    configured_root = configured_app_dir.resolve()
    if runtime_root == configured_root:
        return
    for rel in (
        "database/hosted_ddl.py",
        "database/sqlite-migrations/versions/0001_initial_schema.py",
    ):
        cfg_file = configured_root / rel
        rt_file = runtime_root / rel
        if not cfg_file.is_file() or not rt_file.is_file():
            continue
        if (
            hashlib.sha256(cfg_file.read_bytes()).digest()
            != hashlib.sha256(rt_file.read_bytes()).digest()
        ):
            raise ValueError(
                f"Schema tree mismatch between {configured_root / rel} and {runtime_root / rel}. "
                "Sync the onboarding venv database/ directory before bootstrapping."
            )


def bootstrap_candidate(config: CandidateOnboardingConfig, *, clock=now_ms) -> int:
    _verify_schema_tree_alignment(config.application_dir)
    config.auth_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    priv_path = config.auth_dir / "sender-private"
    pub_path = config.auth_dir / "sender-public"
    if not priv_path.exists():
        key = X25519PrivateKey.generate()
        priv_path.write_bytes(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
        priv_path.chmod(0o600)
        pub_path.write_bytes(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        pub_path.chmod(0o600)

    seed_path = config.application_dir / "demo/dataset.json"
    seed_digest: str | None = None
    seed_bytes: int | None = None
    if seed_path.is_file():
        seed_raw = seed_path.read_bytes()
        seed_digest = hashlib.sha256(seed_raw).hexdigest()
        seed_bytes = len(seed_raw)

    qual = Qualification(
        deployment=config.deployment(),
        host_id=config.host_id,
        valid_until=clock() + 7 * 86_400_000,
        revision=1,
        releases=(
            InstalledRelease(
                release_id=config.release_id,
                digest=config.release_digest,
                seed_digest=seed_digest,
                seed_bytes=seed_bytes,
            ),
        ),
        eligible_emails=config.eligible_emails,
        route_slots=config.route_slots,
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
        _ensure_canary_commitment(engine, config, budget, clock)

        with immediate_transaction(engine) as db:
            _register_profile_for_bootstrap(db, config, budget, clock)

        rev = publish_snapshot(
            engine, data_path=config.data_root, profile_ref=config.profile_ref, clock=clock
        )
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
    _ensure_admin_recovery_store(config, clock=clock)
    return rev


def _ensure_admin_recovery_store(config: CandidateOnboardingConfig, *, clock=now_ms) -> None:
    """Idempotently initialize admin-recovery.sqlite metadata when host config is present."""
    if not (config.backup_proxy_config.is_file() and config.admin_recovery_authority.is_file()):
        return
    bp = json.loads(config.backup_proxy_config.read_text(encoding="utf-8"))
    control_keys = bp.get("control_key_refs") or []
    if not control_keys:
        return

    config.admin_recovery_db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not config.admin_recovery_db.exists():
        initialize_store(
            HostedStore.ADMIN_RECOVERY,
            config.admin_recovery_db,
            application_directory=config.application_dir,
        )
    auth_raw = config.admin_recovery_authority.read_bytes()
    dep_id = json.loads(auth_raw)["deployment_id"]
    aref = "authority:" + hashlib.sha256(auth_raw).hexdigest()[:16]
    now = clock()
    rec_engine = create_sqlite_engine(config.admin_recovery_db)
    try:
        with immediate_transaction(rec_engine) as db:
            if not db.scalar(text("SELECT 1 FROM admin_recovery_meta WHERE id=1")):
                db.execute(
                    text(
                        "INSERT INTO admin_recovery_meta ("
                        "id, deployment_id, incarnation_id, recovery_authority_ref, "
                        "source_generation, active_admin_resource_ref, encryption_key_ref, "
                        "namespace_prefix, created_at, revision"
                        ") VALUES ("
                        "1, :dep, :inc, :aref, 1, 'admin-incarnation-1', :kref, :prefix, :now, 1)"
                    ),
                    {
                        "dep": dep_id,
                        "inc": str(uuid4()),
                        "aref": aref,
                        "kref": kms_ref_to_db_ref(control_keys[0]),
                        "prefix": f"deployments/{dep_id}/control/",
                        "now": now,
                    },
                )
            if not db.scalar(text("SELECT 1 FROM control_backup_state WHERE id=1")):
                db.execute(
                    text(
                        "INSERT INTO control_backup_state ("
                        "id, last_point_id, protected_admin_snapshot_ref, "
                        "protected_inventory_manifest_ref, protected_config_revision, "
                        "protected_source_generation, protection_state, last_checked_at, "
                        "last_attempt_at, dirty_since, consecutive_failures, "
                        "last_error_code, revision"
                        ") VALUES ("
                        "1, NULL, NULL, NULL, NULL, NULL, 'unknown', :now, NULL, NULL, 0, NULL, 1)"
                    ),
                    {"now": now},
                )
    finally:
        rec_engine.dispose()
    if os.geteuid() == 0:
        os.chown(config.admin_recovery_db, CENTRAL_UID, CENTRAL_UID)


def _publish(inbox_file, row, token):
    items = json.loads(inbox_file.read_bytes()) if inbox_file.exists() else []
    url = f"{row.origin}/auth/start#invitation={row.invitation}&token={token}"
    for item in items:
        if item["invitation_id"] == row.invitation:
            if item["claim_url"] != url:
                raise ValueError("Invitation mismatch")
            return
    items.append(
        dict(
            invitation_id=row.invitation,
            operation_id=row.operation_id,
            operator_id=row.operator,
            workspace_slug=row.slug,
            email=row.email,
            claim_url=url,
            expires_at_utc=datetime.fromtimestamp(row.expires / 1000, UTC).isoformat(),
            recorded_at_utc=datetime.now(UTC).isoformat(),
        )
    )
    inbox_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = inbox_file.with_suffix(".tmp")
    with os.fdopen(
        os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w"
    ) as out:
        json.dump(items, out, indent=2)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(inbox_file)
    fd = os.open(inbox_file.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _pending(row, now):
    return (
        row
        and row.eligible
        and row.lifecycle == "pending_delivery"
        and row.state == "pending"
        and row.expires > now
    )


def process_test_inbox_once(
    engine, priv: X25519PrivateKey, inbox_file: Path, *, deployment, prepare
) -> int:
    # The sealed pending generation is the durable work item. Retrying preparation
    # reconciles the running revision before exposing the same link exactly once.
    with engine.connect() as db:
        rows = (
            db.execute(
                text(
                    mail_query(deployment.domain)
                    + """
            WHERE b.state='pending' AND i.state='pending_delivery'
            AND j.deployment_id=:dep AND j.profile=:profile ORDER BY b.rowid"""
                ),
                dict(dep=deployment.deployment_id, profile=deployment.profile),
            )
            .mappings()
            .all()
        )
    delivered = 0
    for row in rows:
        if not _pending(row, now_ms()):
            continue
        try:
            token = unseal(priv, row)
            point = prepare(row)
            if not point:
                continue
            with immediate_transaction(engine) as db:
                live = latest(db, row.operation_id, deployment)
                now = now_ms()
                if (
                    not _pending(live, now)
                    or live.invitation != row.invitation
                    or live.rev != row.rev
                    or live.sealed_payload != row.sealed_payload
                    or live.origin != row.origin
                ):
                    continue
                _publish(inbox_file, live, token)
                db.execute(
                    text("""UPDATE invitation_outbox SET state='delivered', provider_id=:pid,
                    reserved_at=:now,checkpoint_ref=:point,sealed_payload=NULL,revision=revision+1
                    WHERE invitation_id=:id"""),
                    dict(
                        pid=f"test-inbox:{row.invitation}", point=point, now=now, id=row.invitation
                    ),
                )
                db.execute(
                    text(
                        "UPDATE invitations SET state='sent', revision=revision+1 "
                        "WHERE invitation_id=:id"
                    ),
                    dict(id=row.invitation),
                )
            delivered += 1
        except Exception as exc:
            logging.warning("Candidate invitation deferred (%s)", type(exc).__name__)
    return delivered


def _routes_match(op):
    inputs = ServiceInputs.model_validate_json(Path("/etc/epm/host-services.json").read_bytes())
    settings = GatewaySettings(
        Path(inputs.layout.gateway_runtime) / "admin.sock",
        inputs.network.gateway_uid,
        inputs.network.gateway_port,
    )
    routes = CaddyAdmin(settings).inspect()["apps"]["http"]["servers"]["gateway"]["routes"]
    host = op["host"]
    matches = [route for route in routes if route.get("match") == [{"host": [host]}]]
    if len(matches) != 1 or not matches[0].get("terminal"):
        return False
    handlers = matches[0]["handle"]
    ingress = json.loads(Path("/run/epm-h0312-identity/tunnel/config.json").read_bytes())["ingress"]
    return (
        len(handlers) == 1
        and handlers[0]["handler"] == "reverse_proxy"
        and handlers[0]["upstreams"] == [{"dial": op["ip"] + ":8000"}]
        and handlers[0]["transport"]["tls"]["server_name"] == host
        and [r for r in ingress if r.get("hostname") == host]
        == [{"hostname": host, "service": "http://127.0.0.1:8080"}]
    )


def _healthy(container):
    result = subprocess.run(
        [
            "docker",
            "exec",
            container,
            "/opt/epm/venv/bin/python",
            "-I",
            "-c",
            "import http.client,json,sys; "
            "c=http.client.HTTPConnection('127.0.0.1',8081,timeout=2); "
            "c.request('GET','/health/ready'); r=c.getresponse(); "
            "sys.exit(0 if r.status==200 and json.load(r)['status']=='ready' else 1)",
        ],
        capture_output=True,
        timeout=5,
        check=False,
    )
    return result.returncode == 0


def _probe(host, public):
    if not public and os.geteuid() == 0:
        try:
            tunnel_user = pwd.getpwnam("epm-tunnel")
        except KeyError:
            tunnel_user = None
        if tunnel_user is not None:
            script = (
                "import http.client, sys; "
                "host = sys.argv[1]; "
                "hdrs = {'Host': host, 'X-Forwarded-Proto': 'https'}; "
                "c = http.client.HTTPConnection('127.0.0.1', 8080, timeout=5); "
                "c.request('GET', '/api/properties', headers=hdrs); "
                "r = c.getresponse(); r.read(); "
                "assert r.status == 401; "
                "c.request('GET', '/', headers={**hdrs, 'Accept': 'text/html'}); "
                "r = c.getresponse(); r.read(); "
                "assert r.status == 307 and "
                "r.getheader('Location') in ('/home', f'https://{host}/home')"
            )
            res = subprocess.run(
                [sys.executable, "-B", "-c", script, host],
                user=tunnel_user.pw_uid,
                group=tunnel_user.pw_gid,
                extra_groups=[],
                capture_output=True,
                timeout=10,
                check=False,
            )
            return res.returncode == 0
    connection = (
        HTTPSConnection(host, timeout=5) if public else HTTPConnection("127.0.0.1", 8080, timeout=5)
    )
    with closing(connection):
        connection.request(
            "GET", "/api/properties", headers={"Host": host, "X-Forwarded-Proto": "https"}
        )
        response = connection.getresponse()
        if response.status != HTTPStatus.UNAUTHORIZED:
            return False
        response.read()
        connection.request(
            "GET",
            "/",
            headers={"Host": host, "X-Forwarded-Proto": "https", "Accept": "text/html"},
        )
        response = connection.getresponse()
        return response.status == HTTPStatus.TEMPORARY_REDIRECT and response.getheader(
            "Location"
        ) in (
            "/home",
            f"https://{host}/home",
        )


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
            [
                "docker",
                "inspect",
                "--type",
                "container",
                "-f",
                "{{.State.Running}}",
                f"epm-op-{slug}",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode and ("No such object" in res.stderr or "No such container" in res.stderr):
            return False
        if res.returncode or res.stdout.strip() != "true":
            raise Retryable()
        return True

    def _refresh_routes(self) -> None:
        if not self.config.pilot0_registry.exists():
            raise Retryable()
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
        script_dir = str(Path(__file__).resolve().parent)
        subprocess.run(
            [
                self.config.host_python,
                "-B",
                "-c",
                "import sys; from pathlib import Path; "
                "sys.path.insert(0, sys.argv[2]); "
                "import run_identity as r; "
                "from app.modules.host_agent.infrastructure.service_config import ServiceInputs; "
                "from app.modules.host_agent.infrastructure.service_runtime import ServiceRuntime; "
                "rt = ServiceRuntime(ServiceInputs.model_validate_json("
                "Path('/run/epm-h0312-identity/host/services.json').read_bytes())); "
                "rt.run('network'); "
                "r.activate(rt,domain=sys.argv[1])",
                self.config.domain,
                script_dir,
            ],
            check=True,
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

    def _source(self, a, revision):
        cfg = self.config
        op = json.loads(cfg.pilot0_registry.read_bytes())["operators"][a.operator_id]
        peer = op["source_peer"]
        binding = peer["binding"]
        host = f"{a.workspace_slug}.{cfg.domain}"
        deployment = json.loads(
            (cfg.pilot0_registry.parent / a.operator_id / "deployment.json").read_bytes()
        )
        with closing(sqlite3.connect(cfg.admin_db.as_uri() + "?mode=ro", uri=True)) as db:
            live = db.execute(
                "SELECT revision FROM operators WHERE operator_id=? AND workspace_id=? "
                "AND subject IS NULL AND access_epoch=? AND desired_access='enabled'",
                (a.operator_id, a.workspace_id, a.access_epoch),
            ).fetchone()
        access = self.paths_for(a.operator_id).control_root / "access.sqlite"
        with closing(sqlite3.connect(access.as_uri() + "?mode=ro", uri=True)) as db:
            source = db.execute(
                """SELECT binding_id,resource_generation FROM access_meta WHERE deployment_id=?
                AND operator_id=? AND workspace_id=? AND effective_access='disabled'
                AND subject IS NULL AND access_epoch=? AND email_key=? AND issuer=?""",
                (
                    a.deployment_id,
                    a.operator_id,
                    a.workspace_id,
                    a.access_epoch,
                    a.email_key,
                    a.issuer,
                ),
            ).fetchone()
        if not (
            live
            and source
            and (revision is None or live[0] == revision)
            and (
                op["operator_id"],
                op["workspace_id"],
                op["workspace_slug"],
                op["host"],
                op["target_origin"],
            )
            == (a.operator_id, a.workspace_id, a.workspace_slug, host, a.public_origin)
            and binding["scope"]
            == dict(kind="workspace", operator_id=a.operator_id, workspace_id=a.workspace_id)
            and binding["deployment_id"] == cfg.deployment_id == a.deployment_id
            and binding["target_origin"] == a.public_origin
            and binding["issuer"] == a.issuer
            and binding["subject"] == a.email_key
            and binding["registered_origin_id"] == source[0]
            and binding["assignment_revision"] == live[0]
            and binding["access_epoch"] == a.access_epoch
            and (binding["binding_id"], binding["resource_generation"]) == source
            and deployment["binding"] == binding
            and deployment["release_ref"] == "rel:" + a.release_id
        ):
            return False
        state = json.loads(
            subprocess.check_output(
                ["docker", "inspect", "--type", "container", "epm-op-" + a.workspace_slug],
                timeout=5,
            )
        )[0]
        return (
            state["State"]["Running"]
            and state["State"]["Health"]["Status"] == "healthy"
            and state["Image"] == "sha256:" + a.artifact_digest
            and any(
                m["Destination"] == "/data/control" and m["Source"] == str(access.parent)
                for m in state["Mounts"]
            )
            and any(
                m["Destination"] == "/data/workspace"
                and m["Source"] == str(self.paths_for(a.operator_id).workspace_root.parent)
                for m in state["Mounts"]
            )
            and state["NetworkSettings"]["Networks"]["epm-op-" + a.workspace_slug]["IPAddress"]
            == op["ip"]
            == deployment["listen_address"]
            and any(
                m["Destination"] == "/control"
                and m["Source"] == str(cfg.pilot0_registry.parent / a.operator_id)
                and not m["RW"]
                for m in state["Mounts"]
            )
        )

    def _ready(self, a, revision):
        try:
            if not self._source(a, revision):
                return False
            op = json.loads(self.config.pilot0_registry.read_bytes())["operators"][a.operator_id]
            peer = op["source_peer"]
            peers = json.loads(self.config.central_registry.read_bytes())["sources"]
            host = f"{a.workspace_slug}.{self.config.domain}"
            return (
                peers.count(peer) == 1
                and _routes_match(op)
                and _healthy("epm-op-" + a.workspace_slug)
                and _probe(host, False)
            )
        except (
            OSError,
            ValueError,
            KeyError,
            sqlite3.Error,
            subprocess.SubprocessError,
            HTTPException,
            HostAgentUnavailable,
            HostAgentDenied,
        ):
            return False

    def _launch(self, a):
        subprocess.run(
            [self.config.host_python, "-B", self.config.launch_script, a.operator_id],
            check=True,
            timeout=90,
        )

    def _observe_verify(self, assignment, create, revision=None):
        if self._ready(assignment, revision):
            return True
        if not create:
            return False
        if not self._container_running(assignment.workspace_slug):
            self._ensure_host_principal(assignment)
            self._launch(assignment)
        try:
            self._refresh_routes()
        except subprocess.SubprocessError as exc:
            raise Retryable() from exc
        for _ in range(20):
            if self._ready(assignment, revision):
                return True
            time.sleep(2)
        raise Retryable()

    def prepare_delivery(self, engine, row):
        cfg = self.config
        with engine.connect() as db:
            record = (
                db.execute(
                    text(ASSIGNMENTS + " AND j.operation_id=:op AND j.state='succeeded'"),
                    dict(profile=Profile.HOSTED, deployment=cfg.deployment_id, op=row.operation_id),
                )
                .mappings()
                .one()
            )
            a = Assignment.from_registry(record, cfg.domain)
        recovered = None
        if not self._source(a, row.rev):
            if getattr(cfg, "data_root", None):
                with protection.operator_service(cfg, a, now_ms) as svc:
                    recovered = protection.operator_point(svc, a, False) if svc else None
            if not recovered:
                recovered = protection.backup(cfg, a, now_ms)
            with engine.connect() as db:
                current = latest(db, row.operation_id, cfg.deployment())
                if not _pending(current, now_ms()) or current.invitation != row.invitation:
                    raise Retryable()
            self._launch(a)
        self._observe_verify(a, True, row.rev)
        if not recovered:
            with protection.operator_service(cfg, a, now_ms) as svc:
                recovered = protection.operator_point(svc, a, False) if svc else None
        if not recovered:
            recovered = protection.backup(cfg, a, now_ms)
        with engine.connect() as db:
            if not db.scalar(
                text("""SELECT 1 FROM workspace_recovery_status
                WHERE operator_id=:op AND workspace_id=:ws AND source_epoch=:epoch
                AND latest_point_ref=:point AND captured_at=:captured
                AND protection_state IN ('healthy','unchanged') AND dirty_since IS NULL"""),
                dict(
                    op=a.operator_id,
                    ws=a.workspace_id,
                    epoch=a.access_epoch,
                    point=manifest_ref_for_point(recovered.point),
                    captured=recovered.captured,
                ),
            ):
                raise Retryable()
        with protection.control_service(cfg, now_ms, create=True) as control:
            point = control.ensure_verified_control_point(
                row.invitation, lambda admin, _: covers(admin, row, hosted_domain=cfg.domain)
            )
            if not point:
                raise Retryable()
        if not self._ready(a, row.rev):
            raise Retryable()
        return point["point_id"]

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
        try:
            return protection.verify_points(self.config, assignment, create, guard, now_ms)
        except (
            OSError,
            sqlite3.Error,
            SQLAlchemyError,
            subprocess.SubprocessError,
            ValueError,
        ) as exc:
            if create:
                raise Retryable() from exc
            return None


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
    cfg = CandidateOnboardingConfig.from_dict(raw)
    if args.command == "bootstrap":
        print(f"Bootstrapped hosted onboarding (snapshot rev={bootstrap_candidate(cfg)})")
    elif args.command == "capacity":
        stop = Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        engine = create_sqlite_engine(cfg.admin_db)
        while not stop.is_set():
            publish_snapshot(engine, data_path=cfg.data_root, profile_ref=cfg.profile_ref)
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

        while not stop.is_set():
            if not process_test_inbox_once(
                engine,
                priv,
                cfg.inbox_file,
                deployment=cfg.deployment(),
                prepare=lambda row: runtime.prepare_delivery(engine, row),
            ):
                stop.wait(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
