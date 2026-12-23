"""Launch a provisioned Pilot 0 Operator container and register it for Central + Caddy/Tunnel."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import fcntl
import tempfile
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

ADMIN_DB = Path("/srv/epm/data/host/h0312-identity/admin.sqlite")
ADMIN_SIGNER = Path("/srv/epm/data/host/h0312-identity/signer")
OP_BASE = Path("/etc/epm/pilot0-operators")
REG_PATH = OP_BASE / "registry.json"
RUNTIME_REGISTRY = Path("/run/epm-operator-sockets/registry.json")
OPERATOR_DEFAULTS_PATH = OP_BASE / "operator-defaults.json"
BASELINE_RELEASE_ID = "00000000-0000-4000-8000-000000000610"
BASELINE_CATALOG_DIGEST = "7b0e6791a60ddf3faac7d7633e992fcbcb0fd557021aaf001b2f144a7427864e"
BASELINE_IMAGE_ID = "sha256:280ed69c7d9f9323ab4af1e0dbc1b423101dec53cca9835f17f4634fd99af1b7"
CENTRAL_UID = 65532
HOST_SERVICES_CONFIG = Path("/etc/epm/host-services.json")
DEFAULT_EXPORT_SPOOL_PATH = Path("/srv/epm/export-spool")
DEFAULT_EXPORT_SPOOL_GID = 945
RESOLVE_ARGC = 3
LAUNCH_ARGC = 2
OPERATOR_ENTRY_CMD = (
    "rm -f /run/epm-identity-sockets/*.sock; "
    "mkdir -m 700 /tmp/epm-identity-sockets; "
    "exec /opt/epm/venv/bin/python -B "
    "-m app.modules.hosted_access.infrastructure.operator_entry "
    "--configuration /control/deployment.json "
    "--tls-key /control/tls.key "
    "--tls-certificate /control/tls.pem"
)


def write_private(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(data)
    os.chown(tmp, CENTRAL_UID, CENTRAL_UID)
    tmp.chmod(mode)
    tmp.replace(path)


def resolve_export_spool_config(
    config_path: Path = HOST_SERVICES_CONFIG,
) -> tuple[Path, int]:
    """Read host-provisioned export spool path and GID from host-services.json."""
    if config_path.is_file():
        data = json.loads(config_path.read_text(encoding="utf-8"))
        spool_path = Path(
            (data.get("layout") or {}).get("export_spool") or str(DEFAULT_EXPORT_SPOOL_PATH)
        )
        spool_gid = data.get("export_spool_gid")
        if isinstance(spool_gid, int) and spool_gid > 0:
            return spool_path, spool_gid
    return DEFAULT_EXPORT_SPOOL_PATH, DEFAULT_EXPORT_SPOOL_GID


@dataclass(frozen=True)
class OperatorContainerSpec:
    ctr_name: str
    net_name: str
    op_ip: str
    op_dir: Path
    operator_id: str
    image_id: str


def build_docker_create_args(
    spec: OperatorContainerSpec,
    *,
    export_spool_path: Path | None = None,
    export_spool_gid: int | None = None,
) -> list[str]:
    spool_path, spool_gid = (
        (export_spool_path, export_spool_gid)
        if export_spool_path is not None and export_spool_gid is not None
        else resolve_export_spool_config()
    )
    return [
        "docker",
        "create",
        "--name",
        spec.ctr_name,
        "--restart",
        "no",
        "--pull",
        "never",
        "--user",
        f"{CENTRAL_UID}:{CENTRAL_UID}",
        "--group-add",
        str(spool_gid),
        "--network",
        spec.net_name,
        "--ip",
        spec.op_ip,
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,noexec,size=32m",
        "--mount",
        f"type=bind,source={spec.op_dir},target=/control,readonly",
        "--mount",
        f"type=bind,source=/srv/epm/data/workspace/{spec.operator_id},target=/data/workspace",
        "--mount",
        f"type=bind,source=/srv/epm/data/control/{spec.operator_id},target=/data/control",
        "--mount",
        f"type=bind,source=/srv/epm/data/scratch/{spec.operator_id},target=/data/scratch",
        "--mount",
        f"type=bind,source={spool_path},target=/srv/epm/export-spool",
        "--mount",
        "type=bind,source=/run/epm-notices,target=/run/epm,readonly",
        "--mount",
        "type=bind,source=/run/epm-central-identity,target=/run/epm-central-identity",
        "--mount",
        f"type=bind,source=/run/epm-operator-sockets/{spec.operator_id},target=/run/epm-identity-sockets",
        "--entrypoint",
        "/bin/sh",
        spec.image_id,
        "-ec",
        OPERATOR_ENTRY_CMD,
    ]


def run(*args: str, check: bool = True) -> str:
    res = subprocess.run(args, capture_output=True, text=True, check=check)
    return res.stdout.strip()


def resolve_image(operator_id: str) -> tuple[str, str]:
    with sqlite3.connect(f"file:{ADMIN_DB}?mode=ro", uri=True) as conn:
        row = conn.execute(
            "SELECT r.release_id, r.artifact_ref, r.artifact_digest "
            "FROM component_deployments cd JOIN qualified_releases r "
            "ON r.release_id = cd.desired_release_id AND r.component = cd.component "
            "WHERE cd.operator_id = ? AND cd.component = 'operator' "
            "AND r.artifact_kind = 'oci_image' AND r.state = 'qualified'",
            (operator_id,),
        ).fetchone()
    if row is None:
        raise SystemExit("No qualified Operator release is assigned.")
    release_id, artifact_ref, digest = row
    expected = f"sha256:{digest}"
    release_ref = f"rel:{release_id}"
    if (release_id, digest) == (BASELINE_RELEASE_ID, BASELINE_CATALOG_DIGEST):
        expected = BASELINE_IMAGE_ID
        release_ref = "rel-pilot0-h0610"
    image_id = run("docker", "image", "inspect", "--format", "{{.Id}}", artifact_ref)
    if image_id != expected:
        raise SystemExit("Local Operator image does not match the assigned release digest.")
    return image_id, release_ref


def _load_operator_and_access(operator_id: str) -> tuple[tuple, tuple, dict]:
    with sqlite3.connect(str(ADMIN_DB)) as conn:
        op = conn.execute(
            "SELECT operator_id, workspace_id, workspace_slug, issuer, support_contact, "
            "access_epoch, revision, subject FROM operators WHERE operator_id = ?",
            (operator_id,),
        ).fetchone()
        meta = conn.execute(
            "SELECT deployment_id, public_base_domain, login_origin FROM control_meta WHERE id = 1"
        ).fetchone()
    if op is None or meta is None:
        raise SystemExit(f"Operator {operator_id} not found in admin.sqlite")
    acc_db = Path(f"/srv/epm/data/control/{operator_id}/access.sqlite")
    with sqlite3.connect(str(acc_db)) as aconn:
        aconn.row_factory = sqlite3.Row
        row_m = dict(aconn.execute("SELECT * FROM access_meta WHERE id = 1").fetchone())
    return op, meta, row_m


def _ensure_operator_materials(op_dir: Path, host: str) -> tuple[str, bytes]:
    signer_path = op_dir / "signer"
    if signer_path.exists():
        op_key = Ed25519PrivateKey.from_private_bytes(signer_path.read_bytes())
    else:
        op_key = Ed25519PrivateKey.generate()
        write_private(signer_path, op_key.private_bytes_raw())
    op_pub_hex = op_key.public_key().public_bytes_raw().hex()

    if (op_dir / "tls.pem").exists() and (op_dir / "tls.key").exists():
        return op_pub_hex, (op_dir / "tls.pem").read_bytes()

    tls_key = Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(tls_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .sign(tls_key, None)
    )
    tls_pem = cert.public_bytes(serialization.Encoding.PEM)
    write_private(op_dir / "tls.pem", tls_pem)
    write_private(
        op_dir / "tls.key",
        tls_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    return op_pub_hex, tls_pem


def _start_container(
    *,
    operator_id: str,
    slug: str,
    slot: int,
    image_id: str,
) -> tuple[str, str]:
    op_dir = OP_BASE / operator_id
    sock_dir = Path(f"/run/epm-operator-sockets/{operator_id}")
    subnet = f"10.248.{slot}.0/30"
    gw_ip = f"10.248.{slot}.1"
    op_ip = f"10.248.{slot}.2"
    net_name = f"epm-op-{slug}"
    ctr_name = f"epm-op-{slug}"

    unit = f"epm-pilot0-operator@{slug}.service"
    if run("systemctl", "is-active", unit, check=False) == "active":
        run("systemctl", "stop", unit)
    run("docker", "rm", "-f", ctr_name, check=False)
    stale_sock = sock_dir / f"{operator_id}.sock"
    if stale_sock.exists():
        stale_sock.unlink()
    inspect_net = subprocess.run(
        ["docker", "network", "inspect", net_name],
        capture_output=True,
        check=False,
    )
    if inspect_net.returncode != 0:
        run(
            "docker",
            "network",
            "create",
            "--internal",
            "--subnet",
            subnet,
            "--gateway",
            gw_ip,
            net_name,
        )

    ctr_id = run(
        *build_docker_create_args(
            OperatorContainerSpec(
                ctr_name=ctr_name,
                net_name=net_name,
                op_ip=op_ip,
                op_dir=op_dir,
                operator_id=operator_id,
                image_id=image_id,
            )
        )
    )
    try:
        run(
            "/opt/epm/python/bin/python3",
            "-B",
            "/opt/epm/pilot0/operator_backup_runner.py",
            "--slug",
            slug,
            "--register-service",
        )
    except BaseException:
        subprocess.run(["docker", "rm", "-f", ctr_name], capture_output=True, check=False)
        raise
    return ctr_name, ctr_id


def _save_registry(registry: dict) -> None:
    RUNTIME_REGISTRY.parent.mkdir(exist_ok=True)
    payload = json.dumps(registry, indent=2) + "\n"
    for path in (REG_PATH, RUNTIME_REGISTRY):
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            out.write(payload.encode())
            os.fchown(out.fileno(), 0, CENTRAL_UID)
            os.fchmod(out.fileno(), 0o640)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def main() -> int:
    REG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with (REG_PATH.parent / ".launch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _launch()


def _allocate_slot(operator_id):
    registry = json.loads(REG_PATH.read_text()) if REG_PATH.exists() else {"operators": {}}
    _save_registry(registry)
    existing = registry["operators"].get(operator_id)
    used_slots = {v["slot"] for v in registry["operators"].values()}
    slot = existing["slot"] if existing else next(i for i in range(1, 250) if i not in used_slots)

    return registry, slot


def _launch() -> int:
    if len(sys.argv) == RESOLVE_ARGC and sys.argv[1] == "--resolve-image":
        image_id, _ = resolve_image(sys.argv[2])
        print(image_id)
        return 0
    if len(sys.argv) != LAUNCH_ARGC:
        raise SystemExit("Usage: launch_operator.py [--resolve-image] <operator_id>")
    operator_id = sys.argv[1]
    image_id, release_ref = resolve_image(operator_id)
    op, meta, row_m = _load_operator_and_access(operator_id)
    _, workspace_id, slug, _issuer, support_contact, access_epoch, op_revision, op_subject = op
    current_image = run(
        "docker",
        "container",
        "inspect",
        "--format",
        "{{.Image}}",
        f"epm-op-{slug}",
        check=False,
    )
    if current_image and current_image != image_id:
        raise SystemExit(
            "Existing Operator image differs from the assignment. Use the rollout runbook."
        )

    registry, slot = _allocate_slot(operator_id)
    deployment_id, base_domain, login_origin = meta
    gw_ip = f"10.248.{slot}.1"
    op_ip = f"10.248.{slot}.2"
    host = f"{slug}.{base_domain}"
    target_origin = f"https://{host}"

    sock_dir = Path(f"/run/epm-operator-sockets/{operator_id}")
    sock_dir.mkdir(parents=True, exist_ok=True)
    os.chown(sock_dir, CENTRAL_UID, CENTRAL_UID)
    sock_dir.chmod(0o700)
    op_dir = OP_BASE / operator_id
    op_dir.mkdir(parents=True, exist_ok=True)
    os.chown(op_dir, CENTRAL_UID, CENTRAL_UID)
    op_dir.chmod(0o700)

    op_pub_hex, tls_pem = _ensure_operator_materials(op_dir, host)
    central_key = Ed25519PrivateKey.from_private_bytes(ADMIN_SIGNER.read_bytes())
    central_pub_hex = central_key.public_key().public_bytes_raw().hex()

    workspace_cfg_path = op_dir / "workspace.json"
    existing_ws_cfg = (
        json.loads(workspace_cfg_path.read_text(encoding="utf-8"))
        if workspace_cfg_path.is_file()
        else {}
    )
    defaults_cfg = (
        json.loads(OPERATOR_DEFAULTS_PATH.read_text(encoding="utf-8"))
        if OPERATOR_DEFAULTS_PATH.is_file()
        else {}
    )
    workspace_cfg = {"localWorkspacePath": "/data/workspace"}
    for key in ("feedbackFormUrl", "inviteRequestUrl"):
        value = existing_ws_cfg.get(key) if key in existing_ws_cfg else defaults_cfg.get(key)
        if value is not None:
            workspace_cfg[key] = value
    write_private(workspace_cfg_path, (json.dumps(workspace_cfg, indent=2) + "\n").encode())
    writer_lock = Path(f"/srv/epm/data/control/{operator_id}/writer.lock")
    if not writer_lock.exists():
        write_private(writer_lock, b"")

    binding = {
        "deployment_id": deployment_id,
        "scope": {"kind": "workspace", "operator_id": operator_id, "workspace_id": workspace_id},
        "binding_id": row_m["binding_id"],
        "resource_generation": int(row_m["resource_generation"]),
        "access_epoch": int(access_epoch),
        "assignment_revision": int(op_revision),
        "registered_origin_id": row_m["binding_id"],
        "target_origin": target_origin,
        "issuer": row_m["issuer"],
        "subject": op_subject or row_m["subject"] or row_m["email_key"],
    }
    deployment = {
        "version": 1,
        "binding": binding,
        "workspace_configuration": "/control/workspace.json",
        "writer_lock": "/data/control/writer.lock",
        "access_database": "/data/control/access.sqlite",
        "signing_key": "/control/signer",
        "signing_key_id": f"op-{slug}-ed25519-v1",
        "central_origin": login_origin,
        "central_key": central_pub_hex,
        "central_key_id": "identity-central-ed25519-v1",
        "central_relay": f"/run/epm-central-identity/{operator_id}.sock",
        "relay_uid": CENTRAL_UID,
        "socket_directory": "/run/epm-identity-sockets",
        "gateway_address": gw_ip,
        "listen_address": op_ip,
        "scratch_directory": "/data/scratch",
        "support_contact": support_contact,
        "recovery_database": "/data/control/recovery.sqlite",
        "backup_proxy_socket": "/run/epm-backup-proxy/backup-proxy.sock",
        "backup_proxy_uid": 940,
        "recovery_status_socket": "/run/epm-central-identity/recovery-status.sock",
        "recovery_status_peer_uid": CENTRAL_UID,
        "maintenance_notice_path": "/run/epm/maintenance-notice.json",
        "release_ref": release_ref,
        "business_schema_revision": "0001_initial_schema",
        "access_schema_revision": "access_0001_initial",
    }
    write_private(op_dir / "deployment.json", json.dumps(deployment, indent=2).encode())

    registry["operators"][operator_id] = {
        "operator_id": operator_id,
        "workspace_id": workspace_id,
        "workspace_slug": slug,
        "host": host,
        "target_origin": target_origin,
        "slot": slot,
        "ip": op_ip,
        "tls_pem": tls_pem.decode(),
        "source_peer": {
            "binding": binding,
            "key_id": f"op-{slug}-ed25519-v1",
            "public_key": op_pub_hex,
        },
    }
    _save_registry(registry)
    Path("/run/epm-notices").mkdir(mode=0o755, exist_ok=True)
    ctr_name, ctr_id = _start_container(
        operator_id=operator_id,
        slug=slug,
        slot=slot,
        image_id=image_id,
    )
    print(json.dumps({"container": ctr_name, "id": ctr_id[:12], "url": target_origin, "ip": op_ip}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
