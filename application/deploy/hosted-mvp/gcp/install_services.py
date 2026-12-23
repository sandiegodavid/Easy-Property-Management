"""Protected empty-host service installation; no operators, admissions or application starts."""

import argparse
import base64
from dataclasses import dataclass
import grp
import json
import os
from pathlib import Path
import pwd
import runpy
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import Request, urlopen
from uuid import uuid4

from sqlalchemy import create_engine
from app.modules.host_agent.infrastructure.backup_proxy import load_r2_credentials
from app.modules.host_agent.infrastructure.host_services import service_unit, TunnelSettings
from app.modules.host_agent.infrastructure.network_policy import NetworkSettings
from app.modules.host_agent.infrastructure.schema_store import HostMetadata, bind_host
from app.modules.host_agent.infrastructure.service_config import ServiceInputs, ServiceLayout
from app.modules.host_agent.infrastructure.tunnel_credentials import validate_tunnel_credential
from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.host_agent.application.build_inputs import PrincipalRange
from app.modules.hosted_admin.infrastructure.project_quota import verify_project_filesystem
from app.modules.hosted_admin.infrastructure.storage_alerts import write_deployment_id_file
from app.modules.workspace.infrastructure.portable_export import provision_shared_export_spool
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore

ROOT = Path("/srv/epm/data/host")


def call(*args):
    return subprocess.run(
        [str(a) for a in args], check=True, capture_output=True, text=True, timeout=120
    ).stdout.strip()


def directory(path, mode, uid=0, gid=0):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if path.resolve(strict=True) != path:
        raise ValueError("Canonical protected directories are required")
    os.chown(path, uid, gid)
    path.chmod(mode)
    return path


PROXY_UID = 940
R2_CRED_ISSUER_UID = 941
BLOB_PROXY_UID = 942
EVIDENCE_GC_UID = 943
EVIDENCE_GC_READER_UID = 944
EXPORT_SPOOL_GROUP = "epm-export-spool"
EXPORT_SPOOL_GID = 945
PINNED_SERVICE_UIDS = {
    "epm-backup-proxy": PROXY_UID,
    "epm-r2-cred-issuer": R2_CRED_ISSUER_UID,
    "epm-blob-proxy": BLOB_PROXY_UID,
    "epm-evidence-gc": EVIDENCE_GC_UID,
    "epm-evidence-gc-reader": EVIDENCE_GC_READER_UID,
}
STORAGE_SERVICE_ACCOUNTS = (
    "epm-r2-cred-issuer",
    "epm-blob-proxy",
    "epm-evidence-gc",
    "epm-evidence-gc-reader",
)


def export_spool_group():
    try:
        group = grp.getgrnam(EXPORT_SPOOL_GROUP)
    except KeyError:
        call("groupadd", "--system", "--gid", str(EXPORT_SPOOL_GID), EXPORT_SPOOL_GROUP)
        group = grp.getgrnam(EXPORT_SPOOL_GROUP)
    if group.gr_gid != EXPORT_SPOOL_GID:
        raise ValueError(f"Export spool group requires GID {EXPORT_SPOOL_GID}")
    return group


@dataclass(frozen=True)
class HostServiceInputsSpec:
    layout: ServiceLayout
    metadata: HostMetadata
    domain: str
    tunnel_id: str
    service_uids: tuple[int, ...]
    export_spool_gid: int = EXPORT_SPOOL_GID


def build_service_inputs(spec: HostServiceInputsSpec) -> ServiceInputs:
    return ServiceInputs(
        layout=spec.layout,
        metadata=spec.metadata,
        uids=PrincipalRange(first=100000, last=165535),
        gids=PrincipalRange(first=100000, last=165535),
        projects=PrincipalRange(first=1001, last=65535),
        public_domain=spec.domain,
        network=NetworkSettings("10.246.0.0/16", "fd47:6570:7000::/48", 1001, *spec.service_uids),
        tunnel=TunnelSettings(tunnel_id=spec.tunnel_id),
        export_spool_gid=spec.export_spool_gid,
    )


def account(name):
    pinned_uid = PINNED_SERVICE_UIDS.get(name)
    try:
        value = pwd.getpwnam(name)
    except KeyError:
        uid = ["--uid", str(pinned_uid)] if pinned_uid is not None else []
        call("useradd", "--system", *uid, "--no-create-home", "--shell", "/usr/sbin/nologin", name)
        value = pwd.getpwnam(name)
    if pinned_uid is not None and value.pw_uid != pinned_uid:
        raise ValueError(f"{name} requires UID {pinned_uid}")
    if value.pw_uid == 0 or value.pw_shell != "/usr/sbin/nologin":
        raise ValueError("A separate non-login host service principal is required")
    return value


def canonical_credential(data):
    # cloudflared's generated document includes an empty Endpoint. Do not pass
    # provider-only fields or an alternate endpoint into the protected runtime.
    try:
        value = json.loads(data)
        if isinstance(value, dict) and value.get("Endpoint") == "":
            value.pop("Endpoint")
        if not isinstance(value, dict) or set(value) != {"AccountTag", "TunnelSecret", "TunnelID"}:
            raise ValueError
        return json.dumps(value, sort_keys=True).encode()
    except Exception:
        raise HostAgentDenied() from None


def publish_credential(destination, data, tunnel_id):
    directory(destination.parent, 0o700)
    # Validate in a private staging directory before the final name exists. A
    # failed fetch/validation must not poison a later setup retry.
    with TemporaryDirectory(prefix=".tunnel-", dir=destination.parent) as temporary:
        staged = Path(temporary) / "credential.json"
        with staged.open("xb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(canonical_credential(data))
            output.flush()
            os.fsync(output.fileno())
        validate_tunnel_credential(staged, tunnel_id)
        # Publish without overwriting an existing protected credential.
        os.link(staged, destination, follow_symlinks=False)
        staged.unlink()
    descriptor = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def credential(project, tunnel_id):
    # The host account can access only this exact secret. Token/secret never enter
    # command strings, unit environments, logs, metadata or return values.
    request = Request(
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
        headers={"Metadata-Flavor": "Google"},
    )
    with urlopen(request, timeout=10) as response:
        token = json.loads(response.read(65536))["access_token"]
    url = f"https://secretmanager.googleapis.com/v1/projects/{project}/secrets/epm-tunnel-{tunnel_id}/versions/1:access"
    request = Request(url, headers={"Authorization": "Bearer " + token})
    with urlopen(request, timeout=10) as response:
        data = base64.b64decode(json.loads(response.read(65536))["payload"]["data"], validate=True)
    destination = Path("/etc/epm/secrets/tunnel.json")
    publish_credential(destination, data, tunnel_id)
    validate_tunnel_credential(destination, tunnel_id)


def r2_credential(project, *, secret_name="epm-h05-r2-credentials"):
    """Fetch scoped R2 credentials from GCP Secret Manager into root-only protected storage."""
    request = Request(
        "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
        headers={"Metadata-Flavor": "Google"},
    )
    with urlopen(request, timeout=10) as response:
        token = json.loads(response.read(65536))["access_token"]
    url = (
        f"https://secretmanager.googleapis.com/v1/projects/{project}"
        f"/secrets/{secret_name}/versions/latest:access"
    )
    request = Request(url, headers={"Authorization": "Bearer " + token})
    with urlopen(request, timeout=10) as response:
        data = base64.b64decode(json.loads(response.read(65536))["payload"]["data"], validate=True)
    destination = Path("/etc/epm/secrets/r2.json")
    directory(destination.parent, 0o700)
    with TemporaryDirectory(prefix=".r2-", dir=destination.parent) as temporary:
        staged = Path(temporary) / "r2.json"
        with staged.open("xb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        load_r2_credentials(staged)
        os.replace(staged, destination)
    return destination


def prepare_credentials(project, layout, tunnel_id):
    if project is None:
        if os.environ.get("EPM_H05_R2_SECRET") or any(
            os.path.lexists(path)
            for path in (layout.backup_proxy_secret, layout.backup_proxy_config)
        ):
            raise ValueError("Isolated qualification forbids backup credentials and configuration")
        validate_tunnel_credential(Path(layout.tunnel_secret), tunnel_id)
        return
    if not Path(layout.tunnel_secret).exists():
        credential(project, tunnel_id)
    validate_tunnel_credential(Path(layout.tunnel_secret), tunnel_id)
    if not Path(layout.backup_proxy_secret).exists() and os.environ.get("EPM_H05_R2_SECRET"):
        r2_credential(project, secret_name=os.environ["EPM_H05_R2_SECRET"])
    if Path("/etc/google-cloud-ops-agent").is_dir():
        ops_yaml = runpy.run_path(str(Path(__file__).resolve().with_name("cloud_plan.py")))[
            "ops_agent_config"
        ]()
        install_ops_agent_config(ops_yaml)


def _provision_service_accounts():
    backup_proxy_identity = account("epm-backup-proxy")
    for storage_svc in STORAGE_SERVICE_ACCOUNTS:
        account(storage_svc)
    identities = [account(name) for name in ("epm-caddy", "epm-tunnel", "epm-proxy")]
    return backup_proxy_identity, identities


def install(project, domain, tunnel_id):
    if os.geteuid() != 0 or os.environ.get("EPM_H02_QUALIFICATION") != "1":
        raise ValueError("Explicit protected qualification setup is required")
    disk = json.loads(Path("/etc/epm/bootstrap/data.json").read_text())
    if disk["phase"] != "ready":
        raise ValueError("Retained data disk is not ready")
    verify_project_filesystem(
        ROOT.parent,
        disk["uuid"],
        required_options={"rw", "prjquota", "nodev", "nosuid", "noexec"},
    )
    if project is None and (domain != "h07.invalid" or ROOT.exists()):
        raise ValueError("Isolated qualification requires a fresh host and the reserved domain")
    layout = ServiceLayout(
        inventory=str(ROOT / "inventory/inventory.sqlite"),
        application=str(application_root()),
        stops=str(ROOT / "stops"),
        data="/srv/epm/data",
    )
    if project is None:
        prepare_credentials(project, layout, tunnel_id)
    directory(ROOT, 0o700)
    metadata_path = ROOT / "metadata.json"
    if metadata_path.exists():
        metadata = HostMetadata.model_validate_json(metadata_path.read_text())
        if metadata.filesystem_identity != "gcp-data:" + disk["uuid"]:
            raise ValueError("Original host filesystem identity changed")
    else:
        metadata = HostMetadata(
            host_id=str(uuid4()),
            deployment_id=str(uuid4()),
            filesystem_identity="gcp-data:" + disk["uuid"],
            agent_contract_version="host-agent-v1",
            created_at=time.time_ns() // 1000000,
        )
        with metadata_path.open("x") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(metadata.model_dump_json())
    inventory = Path(layout.inventory)
    directory(inventory.parent, 0o700)
    initialize_store(
        HostedStore.HOST_INVENTORY, inventory, application_directory=application_root()
    )
    engine = create_engine(f"sqlite:///{inventory}")
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            bind_host(connection, metadata, application_directory=application_root())
            connection.commit()
    finally:
        engine.dispose()
    directory(Path(layout.stops), 0o700)
    spool_group = export_spool_group()
    provision_shared_export_spool(Path(layout.export_spool), gid=spool_group.gr_gid)
    backup_proxy_identity, identities = _provision_service_accounts()
    config = build_service_inputs(
        HostServiceInputsSpec(
            layout=layout,
            metadata=metadata,
            domain=domain,
            tunnel_id=tunnel_id,
            service_uids=tuple(i.pw_uid for i in identities),
            export_spool_gid=spool_group.gr_gid,
        )
    )
    directory("/etc/epm", 0o700)
    path = Path(layout.config)
    if path.exists() and path.read_text() != config.model_dump_json():
        raise ValueError("Protected service config changed; explicit review is required")
    path.write_text(config.model_dump_json())
    path.chmod(0o600)
    if project is not None:
        prepare_credentials(project, layout, tunnel_id)
    publish_units(config, identities, backup_proxy_identity)


def installation_unit(component, layout):
    # Egress and Tunnel both refresh the same exclusively locked inventory before
    # startup. Order them on boot instead of depending on a failed-start retry.
    ordering = "After=epm-egress.service\n" if component == "tunnel" else ""
    unit = service_unit(component, layout).replace(
        "[Unit]\n",
        "[Unit]\nRequires=srv-epm-data.mount\nAfter=srv-epm-data.mount\n" + ordering,
    )
    if component == "gateway":
        unit += (
            "\n[Service]\nEnvironment=XDG_DATA_HOME="
            + layout.gateway_runtime
            + "\nEnvironment=XDG_CONFIG_HOME="
            + layout.gateway_runtime
            + "\n"
        )
    return unit


def publish_units(config, identities, backup_proxy_identity):
    layout = config.layout
    tmpfiles = ["d /run/epm-notices 0755 root root -", "d /run/epm-projections 0755 root root -"]
    for name, identity in zip(("caddy", "tunnel", "proxy"), identities, strict=True):
        runtime = {
            "caddy": layout.gateway_runtime,
            "tunnel": layout.tunnel_runtime,
            "proxy": layout.proxy_runtime,
        }[name]
        projection = {
            "caddy": layout.gateway_projection,
            "tunnel": layout.tunnel_projection,
            "proxy": layout.proxy_projection,
        }[name]
        tmpfiles.extend(
            [
                f"d {runtime} 0700 {identity.pw_name} {identity.pw_name} -",
                f"d {projection} 0750 root {identity.pw_name} -",
            ]
        )
    bp_name = backup_proxy_identity.pw_name
    tmpfiles.extend(
        [
            f"d {layout.backup_proxy_runtime} 0711 {bp_name} {bp_name} -",
            f"d {layout.backup_proxy_projection} 0750 root {bp_name} -",
            f"d {layout.r2_cred_issuer_runtime} 0755 epm-r2-cred-issuer epm-r2-cred-issuer -",
            f"d {layout.blob_proxy_runtime} 0711 epm-blob-proxy epm-blob-proxy -",
            f"d {layout.blob_proxy_state} 2770 epm-blob-proxy epm-blob-proxy -",
            f"d {layout.blob_proxy_metrics} 0750 epm-blob-proxy epm-blob-proxy -",
            f"d {layout.evidence_gc_reader_runtime} 0750 epm-evidence-gc-reader epm-evidence-gc -",
            f"d {layout.storage_alerts_runtime} 0755 epm-blob-proxy epm-blob-proxy -",
        ]
    )
    Path("/etc/tmpfiles.d/epm-host.conf").write_text("\n".join(tmpfiles) + "\n")
    call("systemd-tmpfiles", "--create", "/etc/tmpfiles.d/epm-host.conf")
    write_deployment_id_file(Path("/etc/epm/deployment-id"), config.metadata.deployment_id)
    for component, name in {
        "network": "network-policy",
        "projection": "ingress-projection",
        "gateway": "gateway",
        "tunnel": "tunnel",
        "egress": "egress",
        "backup_proxy": "backup-proxy",
        "r2_cred_issuer": "r2-cred-issuer",
        "blob_proxy": "blob-proxy",
        "evidence_gc_reader": "evidence-gc-reader",
        "evidence_gc": "evidence-gc",
        "storage_alerts": "storage-alerts",
    }.items():
        Path(f"/etc/systemd/system/epm-{name}.service").write_text(
            installation_unit(component, layout)
        )
    Path("/etc/systemd/system/epm-evidence-gc.timer").write_text(
        service_unit("evidence_gc_timer", layout)
    )
    Path("/etc/systemd/system/epm-storage-alerts.timer").write_text(
        service_unit("storage_alerts_timer", layout)
    )
    runner = (
        layout.installation + "/bin/python -B -m app.modules.host_agent.infrastructure.supervisor"
    )
    guardian_exec = (
        f"{runner} --registry {layout.stops} --config {layout.config} "
        "--profile /etc/epm/runtime-profile.json"
    )
    guardian = f"""[Unit]
Description=EPM single containment-only runtime guardian
Requires=docker.service srv-epm-data.mount
After=docker.service srv-epm-data.mount epm-network-policy.service
[Service]
Type=simple
User=root
UMask=0077
ExecStart={guardian_exec}
ExecStopPost={runner} --registry {layout.stops} --contain-all
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths={layout.stops} {Path(layout.inventory).parent}
PrivateTmp=yes
LimitCORE=0
TasksMax=32
MemoryMax=256M
[Install]
WantedBy=multi-user.target
"""
    Path("/etc/systemd/system/epm-host-guardian.service").write_text(guardian)
    call("systemctl", "daemon-reload")
    enabled_units = [
        "epm-gateway.service",
        "epm-tunnel.service",
        "epm-egress.service",
    ]
    if Path("/etc/epm/runtime-profile.json").exists():
        enabled_units.append("epm-host-guardian.service")
    if Path(layout.backup_proxy_secret).exists() and Path(layout.backup_proxy_config).exists():
        enabled_units.append("epm-backup-proxy.service")
    if Path(layout.r2_cred_issuer_secret).exists() and Path(layout.r2_cred_issuer_config).exists():
        enabled_units.append("epm-r2-cred-issuer.service")
        if Path(layout.blob_proxy_config).exists():
            enabled_units.append("epm-blob-proxy.service")
        enabled_units.append("epm-evidence-gc-reader.service")
        enabled_units.append("epm-evidence-gc.timer")
        enabled_units.append("epm-storage-alerts.timer")
    call("systemctl", "enable", *enabled_units)
    call("systemctl", "start", "epm-network-policy.service", "epm-ingress-projection.service")
    for name in enabled_units:
        call("systemctl", "start", name)
    print("Protected empty inventory and closed services installed; admission unavailable.")


def install_ops_agent_config(
    config_yaml: str,
    *,
    destination: Path = Path("/etc/google-cloud-ops-agent/config.yaml"),
    restart: bool = True,
) -> Path:
    """Write root-owned GCP Ops Agent YAML configuration (0644) atomically."""
    if "logging:" not in config_yaml or "metrics:" not in config_yaml:
        raise ValueError("Ops Agent configuration must declare logging and metrics pipelines.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(".yaml.tmp")
    tmp.write_text(config_yaml, encoding="utf-8")
    tmp.chmod(0o644)
    tmp.replace(destination)
    if restart and destination == Path("/etc/google-cloud-ops-agent/config.yaml"):
        subprocess.run(
            ["systemctl", "try-restart", "google-cloud-ops-agent.service"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--project")
    mode.add_argument(
        "--isolated", action="store_true", help="Only use a pre-staged tunnel on an empty candidate"
    )
    parser.add_argument("--domain", required=True)
    parser.add_argument("--tunnel-id", required=True)
    args = parser.parse_args()
    install(args.project, args.domain, args.tunnel_id)
