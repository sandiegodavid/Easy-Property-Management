"""Protected host service candidates. Rendering never installs services or grants access."""

from typing import Annotated

from pydantic import Field

from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.host_agent.application.ingress import IngressProjection
from app.platform.hosted_contracts.values import CanonicalId, Contract

R2_CRED_ISSUER_UID = 941
BLOB_PROXY_UID = 942
EVIDENCE_GC_UID = 943
EVIDENCE_GC_READER_UID = 944


class TunnelSettings(Contract):
    tunnel_id: CanonicalId
    gateway_port: Annotated[int, Field(strict=True, ge=1024, le=65535)] = 8080


def tunnel_config(projection: IngressProjection, settings: TunnelSettings, *, shared=None):
    # JSON is valid YAML for cloudflared. No wildcard route or origin Host override;
    # the request's original Host and HTTPS context reach Caddy unchanged.
    origins = [row.public_origin for row in projection.records]
    if shared is not None:
        origins.extend((shared.central_origin, shared.admin_origin))
    return {
        "tunnel": settings.tunnel_id,
        "credentials-file": "/run/credentials/epm-tunnel.service/tunnel.json",
        "no-autoupdate": True,
        "ingress": [
            {
                "hostname": origin.removeprefix("https://"),
                "service": f"http://127.0.0.1:{settings.gateway_port}",
            }
            for origin in origins
        ]
        + [{"service": "http_status:403"}],
    }


def service_unit(component, layout=None):
    from app.modules.host_agent.infrastructure.service_config import ServiceLayout

    if layout is None:
        layout = ServiceLayout(
            inventory="/var/lib/epm/inventory/inventory.sqlite",
            application="/opt/epm/app",
            stops="/var/lib/epm/stops",
            data="/var/lib/epm/data",
        )
    if component not in {
        "gateway",
        "tunnel",
        "egress",
        "network",
        "projection",
        "backup_proxy",
        "r2_cred_issuer",
        "blob_proxy",
        "evidence_gc_reader",
        "evidence_gc",
        "evidence_gc_timer",
        "storage_alerts",
        "storage_alerts_timer",
    }:
        raise HostAgentDenied()
    python = layout.installation + "/bin/python"
    runner = python + " -B -m app.modules.host_agent.infrastructure.service_runtime"
    config = " --config " + layout.config
    storage_renderers = {
        "r2_cred_issuer": lambda: _r2_cred_issuer_unit(layout, python, runner, config),
        "blob_proxy": lambda: _blob_proxy_unit(layout, python, runner, config),
        "evidence_gc_reader": lambda: _evidence_gc_reader_unit(layout, python),
        "evidence_gc": lambda: _evidence_gc_unit(layout, python),
        "evidence_gc_timer": _evidence_gc_timer_unit,
        "storage_alerts": lambda: _storage_alerts_unit(layout, python),
        "storage_alerts_timer": _storage_alerts_timer_unit,
    }
    if component in storage_renderers:
        return storage_renderers[component]()
    containment = (
        python
        + " -B -m app.modules.host_agent.infrastructure.supervisor --registry "
        + layout.stops
        + " --contain-all"
    )
    if component == "backup_proxy":
        command = (
            python
            + " -B -m app.modules.host_agent.infrastructure.backup_proxy --inventory "
            + layout.backup_proxy_projection
            + "/inventory.sqlite"
        )
        return f"""[Unit]
Description=EPM private off-host backup proxy
After=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type=simple
User=epm-backup-proxy
Group=epm-backup-proxy
RuntimeDirectory=epm-backup-proxy
RuntimeDirectoryMode=0711
ExecStartPre=+{runner} backup-proxy-projection{config}
ExecStart={command}
LoadCredential=r2.json:{layout.backup_proxy_secret}
LoadCredential=backup-proxy.json:{layout.backup_proxy_config}
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ProcSubset=pid
ProtectProc=invisible
ReadWritePaths={layout.backup_proxy_runtime}
ReadOnlyPaths={layout.backup_proxy_projection}
InaccessiblePaths={layout.data}/workspace {layout.data}/control {layout.data}/scratch {layout.stops} -/run/docker.sock {path_parent(layout.tunnel_secret)} {layout.gateway_runtime} {layout.tunnel_runtime} {layout.proxy_runtime} -/run/credentials/epm-tunnel.service
LimitNOFILE=1024
TasksMax=64
MemoryMax=256M
CPUQuota=100%
TimeoutStartSec=30
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
"""
    if component in {"network", "projection"}:
        action = "network" if component == "network" else "refresh"
        prepare = "ExecStartPre=/usr/sbin/modprobe br_netfilter\n" if component == "network" else ""
        ordering = (
            "Requires=epm-network-policy.service\nAfter=epm-network-policy.service\n"
            if component == "projection"
            else ""
        )
        return f"""[Unit]
Description=EPM protected ingress {component}
{ordering}
Before=epm-gateway.service epm-tunnel.service

[Service]
Type=oneshot
User=root
{prepare}ExecStart={runner} {action}{config}
ExecStopPost={containment}
RemainAfterExit=yes
TimeoutStartSec=30
TimeoutStopSec=30
"""
    if component == "gateway":
        user = "epm-caddy"
        command = layout.tools + "/caddy run --config " + layout.gateway_projection + "/config.json"
        runtime = layout.gateway_runtime
        credential = ""
        extra_hidden = "-/run/credentials/epm-tunnel.service " + layout.tunnel_runtime
    elif component == "tunnel":
        user = "epm-tunnel"
        command = (
            layout.tools
            + "/cloudflared tunnel --config "
            + layout.tunnel_projection
            + "/config.json --no-autoupdate run"
        )
        runtime = layout.tunnel_runtime
        credential = "LoadCredential=tunnel.json:" + layout.tunnel_secret + "\n"
        extra_hidden = layout.gateway_runtime
    else:
        user = "epm-proxy"
        command = (
            python
            + " -B -m app.modules.host_agent.infrastructure.egress_proxy --policy "
            + layout.proxy_projection
            + "/config.json"
        )
        runtime = layout.proxy_runtime
        credential = ""
        extra_hidden = (
            layout.gateway_runtime
            + " "
            + layout.tunnel_runtime
            + " -/run/credentials/epm-tunnel.service"
        )
    service_type = "notify" if component == "gateway" else "simple"
    return f"""[Unit]
Description=EPM private {component}
Requires=epm-network-policy.service epm-ingress-projection.service
After=network-online.target epm-network-policy.service epm-ingress-projection.service
{"After=epm-gateway.service" if component in {"egress", "tunnel"} else ""}
BindsTo=epm-network-policy.service
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type={service_type}
User={user}
Group={user}
ExecStartPre=+{runner} refresh{config}
ExecStart={command}
ExecStopPost=+{containment}
{credential}Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ProcSubset=pid
ProtectProc=invisible
ReadWritePaths={runtime}
InaccessiblePaths={layout.data} {path_parent(layout.inventory)} {layout.stops} -/run/docker.sock {path_parent(layout.tunnel_secret)} {extra_hidden}
LimitNOFILE=1024
TasksMax=64
MemoryMax=256M
CPUQuota=100%
TimeoutStartSec=30
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
"""


def _r2_cred_issuer_unit(layout, python, runner, config):
    command = (
        python
        + " -B -m app.modules.host_agent.infrastructure.r2_cred_issuer --config "
        + layout.r2_cred_issuer_config
        + " --inventory "
        + layout.backup_proxy_projection
        + "/inventory.sqlite"
    )
    return f"""[Unit]
Description=EPM isolated R2 temporary credential & Worker token issuer
After=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type=simple
User=epm-r2-cred-issuer
Group=epm-r2-cred-issuer
SupplementaryGroups=epm-backup-proxy
RuntimeDirectory=epm-r2-cred-issuer
RuntimeDirectoryMode=0711
ExecStartPre=+{runner} backup-proxy-projection{config}
ExecStart={command}
LoadCredential=r2-parent.json:{layout.r2_cred_issuer_secret}
LoadCredential=worker-signing.key:{layout.r2_worker_signing_key}
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ProcSubset=pid
ProtectProc=invisible
ReadWritePaths={layout.r2_cred_issuer_runtime}
ReadOnlyPaths={layout.backup_proxy_projection} {layout.r2_cred_issuer_config}
InaccessiblePaths={layout.data}/workspace {layout.data}/control {layout.data}/scratch {layout.stops} -/run/docker.sock {path_parent(layout.tunnel_secret)} {layout.gateway_runtime} {layout.tunnel_runtime} {layout.proxy_runtime} -/run/credentials/epm-tunnel.service
LimitNOFILE=512
TasksMax=32
MemoryMax=128M
CPUQuota=50%
TimeoutStartSec=30
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
"""


def _blob_proxy_unit(layout, python, runner, config):
    command = (
        python
        + " -B -m app.modules.host_agent.infrastructure.blob_proxy --config "
        + layout.blob_proxy_config
        + " --inventory "
        + layout.backup_proxy_projection
        + "/inventory.sqlite --cred-issuer-socket "
        + layout.r2_cred_issuer_runtime
        + "/r2-cred-issuer.sock --reservations-db "
        + layout.blob_proxy_state
        + "/blob-reservations.sqlite --metrics-db "
        + layout.blob_proxy_metrics
        + "/transfer-metrics.sqlite --policy-file "
        + layout.blob_proxy_policy
    )
    return f"""[Unit]
Description=EPM private operator evidence blob & KMS proxy
Requires=epm-r2-cred-issuer.service
After=network-online.target epm-r2-cred-issuer.service
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type=simple
User=epm-blob-proxy
Group=epm-blob-proxy
SupplementaryGroups=epm-backup-proxy
RuntimeDirectory=epm-blob-proxy
RuntimeDirectoryMode=0711
ExecStartPre=+{runner} backup-proxy-projection{config}
ExecStart={command}
Restart=on-failure
RestartSec=5
UMask=0007
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ProcSubset=pid
ProtectProc=invisible
ReadWritePaths={layout.blob_proxy_runtime} {layout.blob_proxy_state} {layout.blob_proxy_metrics}
ReadOnlyPaths={layout.backup_proxy_projection} {layout.r2_cred_issuer_runtime} {layout.blob_proxy_policy} {layout.blob_proxy_config}
InaccessiblePaths={layout.data}/workspace {layout.data}/control {layout.data}/scratch {layout.stops} -/run/docker.sock -{path_parent(layout.r2_cred_issuer_secret)} -{path_parent(layout.tunnel_secret)} -{layout.gateway_runtime} -{layout.tunnel_runtime} -{layout.proxy_runtime} -/run/credentials/epm-r2-cred-issuer.service -/run/credentials/epm-tunnel.service
LimitNOFILE=1024
TasksMax=64
MemoryMax=256M
CPUQuota=100%
TimeoutStartSec=30
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
"""


def _evidence_gc_reader_unit(layout, python):
    command = (
        python
        + " -B -m app.modules.host_agent.infrastructure.evidence_gc_reader --socket "
        + layout.evidence_gc_reader_runtime
        + "/evidence-gc-reader.sock --inventory "
        + layout.backup_proxy_projection
        + "/inventory.sqlite --data-root "
        + layout.data
        + " --recovery-public-key /etc/epm/recovery-summary.pub --gc-uid "
        + str(EVIDENCE_GC_UID)
    )
    return f"""[Unit]
Description=EPM narrowly scoped read-only inventory reader for fenced evidence GC
After=local-fs.target
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type=simple
User=epm-evidence-gc-reader
Group=epm-evidence-gc
SupplementaryGroups=epm-backup-proxy
RuntimeDirectory=epm-evidence-gc-reader
RuntimeDirectoryMode=0750
ExecStart={command}
Restart=on-failure
RestartSec=5
UMask=0007
NoNewPrivileges=yes
CapabilityBoundingSet=CAP_DAC_READ_SEARCH
AmbientCapabilities=CAP_DAC_READ_SEARCH
PrivateNetwork=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX
ProcSubset=pid
ProtectProc=invisible
ReadWritePaths={layout.evidence_gc_reader_runtime}
ReadOnlyPaths={layout.backup_proxy_projection} {layout.data}/workspace {layout.data}/control /etc/epm/recovery-summary.pub
InaccessiblePaths={layout.data}/scratch {layout.stops} -/run/docker.sock -{path_parent(layout.r2_cred_issuer_secret)} -{path_parent(layout.tunnel_secret)} -{layout.gateway_runtime} -{layout.tunnel_runtime} -{layout.proxy_runtime} -{layout.r2_cred_issuer_runtime} -{layout.blob_proxy_runtime} -/run/credentials/epm-r2-cred-issuer.service -/run/credentials/epm-tunnel.service
LimitNOFILE=256
TasksMax=16
MemoryMax=128M
CPUQuota=25%
TimeoutStartSec=30
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
"""


def _evidence_gc_unit(layout, python):
    command = (
        python
        + " -B -m app.modules.host_agent.infrastructure.evidence_gc --inventory "
        + layout.backup_proxy_projection
        + "/inventory.sqlite --cred-issuer-socket "
        + layout.r2_cred_issuer_runtime
        + "/r2-cred-issuer.sock --cred-issuer-uid "
        + str(R2_CRED_ISSUER_UID)
        + " --inventory-reader-socket "
        + layout.evidence_gc_reader_runtime
        + "/evidence-gc-reader.sock --inventory-reader-uid "
        + str(EVIDENCE_GC_READER_UID)
        + " --reservations-db "
        + layout.blob_proxy_state
        + "/blob-reservations.sqlite --data-root "
        + layout.data
    )
    return f"""[Unit]
Description=EPM fenced R2 evidence orphan garbage collector
Requires=epm-r2-cred-issuer.service epm-evidence-gc-reader.service
After=network-online.target epm-r2-cred-issuer.service epm-evidence-gc-reader.service

[Service]
Type=oneshot
User=epm-evidence-gc
Group=epm-evidence-gc
SupplementaryGroups=epm-backup-proxy epm-blob-proxy
ExecStart={command}
LoadCredential=blob-proxy-policy.json:{layout.blob_proxy_policy}
UMask=0007
NoNewPrivileges=yes
CapabilityBoundingSet=
AmbientCapabilities=
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
ProcSubset=pid
ProtectProc=invisible
ReadWritePaths={layout.blob_proxy_state}
ReadOnlyPaths={layout.backup_proxy_projection} {layout.r2_cred_issuer_runtime} {layout.evidence_gc_reader_runtime}
InaccessiblePaths={layout.data}/workspace {layout.data}/control {layout.data}/scratch {layout.stops} -/run/docker.sock -{path_parent(layout.r2_cred_issuer_secret)} -{path_parent(layout.tunnel_secret)} -{layout.gateway_runtime} -{layout.tunnel_runtime} -{layout.proxy_runtime} -/run/credentials/epm-r2-cred-issuer.service -/run/credentials/epm-tunnel.service
LimitNOFILE=512
TasksMax=32
MemoryMax=256M
CPUQuota=50%
TimeoutStartSec=300
"""


def _evidence_gc_timer_unit():
    return """[Unit]
Description=Daily schedule for EPM fenced R2 evidence orphan garbage collector

[Timer]
OnCalendar=daily
RandomizedDelaySec=15m
Persistent=true
Unit=epm-evidence-gc.service

[Install]
WantedBy=timers.target
"""


def _storage_alerts_unit(layout, python):
    collector = (
        python
        + " -B -m app.modules.hosted_admin.infrastructure.storage_alert_collectors"
        + " --inventory "
        + layout.inventory
        + " --data-root "
        + layout.data
        + " --metrics-dir "
        + layout.blob_proxy_metrics
        + " --billing-config /etc/epm/billing-collector.json"
        + f" --owner-uid {BLOB_PROXY_UID} --owner-gid {BLOB_PROXY_UID}"
    )
    command = (
        python
        + " -B -m app.modules.hosted_admin.infrastructure.storage_alerts"
        + " --admin-db "
        + layout.data
        + "/host/admin.sqlite"
        + " --metrics-db "
        + layout.blob_proxy_metrics
        + "/transfer-metrics.sqlite --operator-usage "
        + layout.blob_proxy_metrics
        + "/operator-r2-usage.json --billing-spend "
        + layout.blob_proxy_metrics
        + "/gross-billing.json --badge-output "
        + layout.storage_alerts_runtime
        + "/storage-budget-alerts.json"
        + " --state-file "
        + layout.blob_proxy_metrics
        + "/storage-alert-state.json --notify-log "
        + layout.blob_proxy_metrics
        + "/storage-alert-notifications.jsonl --policy-file "
        + layout.blob_proxy_policy
    )
    return f"""[Unit]
Description=EPM hourly R2 fair-use and combined cloud budget alert evaluator
After=network-online.target

[Service]
Type=oneshot
User=epm-blob-proxy
Group=epm-blob-proxy
LoadCredential=deployment-id:/etc/epm/deployment-id
ExecStartPre=+{collector}
ExecStart={command}
UMask=0022
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths={layout.blob_proxy_metrics} {layout.storage_alerts_runtime}
ReadOnlyPaths={layout.blob_proxy_policy} {layout.data}/host
"""


def _storage_alerts_timer_unit():
    return """[Unit]
Description=Hourly schedule for EPM R2 fair-use and combined cloud budget alerts

[Timer]
OnCalendar=hourly
RandomizedDelaySec=5m
Persistent=true
Unit=epm-storage-alerts.service

[Install]
WantedBy=timers.target
"""


def _require_safe_unit_path(value: str) -> str:
    from pathlib import PurePosixPath
    import re

    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or re.fullmatch(r"/[A-Za-z0-9._/-]+", value) is None
        or ".." in PurePosixPath(value).parts
        or str(PurePosixPath(value)) != value
    ):
        raise HostAgentDenied()
    return value


def identity_service_unit(
    *,
    python_bin: str = "/opt/epm/host-agent/bin/python",
    releases_current: str = "/opt/epm/releases/current",
    auth_dir: str = "/etc/epm/h0312",
) -> str:
    """Render epm-h03-identity.service pointing at the atomic /opt/epm/releases/current symlink."""
    python_bin = _require_safe_unit_path(python_bin)
    releases_current = _require_safe_unit_path(releases_current)
    auth_dir = _require_safe_unit_path(auth_dir)
    return f"""[Unit]
Description=EPM protected identity qualification with email held
Requires=srv-epm-data.mount docker.service epm-gateway.service epm-egress.service
Wants=epm-tunnel.service
After=srv-epm-data.mount docker.service epm-gateway.service epm-egress.service epm-tunnel.service
BindsTo=epm-gateway.service epm-network-policy.service

[Service]
Type=simple
User=root
UMask=0077
Environment="PYTHONPATH={releases_current}"
ExecStart={python_bin} -B {releases_current}/gcp/run_identity.py {auth_dir}
KillMode=mixed
TimeoutStopSec=65
Restart=no
LimitCORE=0

[Install]
WantedBy=multi-user.target
"""


ONBOARDING_SERVICE_ROLES = ("capacity", "controller", "worker", "test-sender")


def onboarding_service_unit(
    role: str,
    *,
    python_bin: str = "/opt/epm/host-agent-onboarding/bin/python",
    releases_current: str = "/opt/epm/releases/current",
    onboarding_config: str = "/etc/epm/onboarding.json",
) -> str:
    """Render an H07 onboarding systemd unit pointing at /opt/epm/releases/current."""
    if role not in ONBOARDING_SERVICE_ROLES:
        raise HostAgentDenied()
    python_bin = _require_safe_unit_path(python_bin)
    releases_current = _require_safe_unit_path(releases_current)
    onboarding_config = _require_safe_unit_path(onboarding_config)
    return f"""[Unit]
Description=EPM hosted onboarding ({role})
Requires=srv-epm-data.mount
After=srv-epm-data.mount network-online.target

[Service]
Type=simple
User=root
UMask=0077
Environment="PYTHONPATH={releases_current}"
ExecStart={python_bin} -B {releases_current}/gcp/candidate_onboarding.py --config {onboarding_config} {role}
Restart=on-failure
RestartSec=3
LimitCORE=0

[Install]
WantedBy=multi-user.target
"""


def path_parent(value):
    from pathlib import Path

    return str(Path(value).parent)
