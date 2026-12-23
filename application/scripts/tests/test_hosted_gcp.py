"""Cloud plans and destructive blank-device rejection have no external effects."""

from copy import deepcopy
from contextlib import nullcontext
import base64
import json
import os
from pathlib import Path
import runpy
import stat
import struct
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from app.modules.host_agent.infrastructure.tunnel_credentials import validate_tunnel_credential
from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.host_agent.infrastructure.host_services import (
    BLOB_PROXY_UID,
    EVIDENCE_GC_READER_UID,
    EVIDENCE_GC_UID,
    R2_CRED_ISSUER_UID,
)
from app.modules.host_agent.infrastructure.service_config import ServiceLayout
from app.modules.hosted_admin.infrastructure import project_quota
from app.modules.hosted_admin.infrastructure.project_quota import QuotaUnavailable

ROOT = Path(__file__).resolve().parents[2] / "deploy/hosted-mvp/gcp"
Q_GETINFO = 0x800005
Q_XGETQSTATV = 0x5808


def target():
    return dict(
        project="synthetic-project",
        region="us-west1",
        zone="us-west1-b",
        instance="epm-h02-host",
        network="epm-h02-network",
        subnet="epm-h02-subnet",
        subnet_cidr="10.80.0.0/24",
        repository="epm-h02-candidates",
        service_account="epm-h02-host",
        image="ubuntu-2404-noble-amd64-v20261105",
        tunnel_id="00000000-0000-4000-8000-000000000001",
    )


def test_plan_has_explicit_identity_private_ingress_and_retained_data():
    module = runpy.run_path(str(ROOT / "cloud_plan.py"))
    value = module["Target"](**target())
    commands = module["plan"](value, Path("/private/startup.sh"))
    assert all("--project=synthetic-project" in command for command in commands)
    vm = commands[-1]
    assert "--machine-type=e2-standard-2" in vm
    assert "--boot-disk-size=20GB" in vm
    assert any("device-name=epm-h02-data" in arg and "auto-delete=no" in arg for arg in vm)
    assert not any("family" in arg or "gce-container" in arg for arg in vm)
    assert "--source-ranges=35.235.240.0/20" in commands[3]
    assert "--rules=tcp:22" in commands[3]
    assert "--service-account=epm-h02-host@synthetic-project.iam.gserviceaccount.com" in vm
    assert not any("delete" in command for command in commands)


@pytest.mark.parametrize(
    "change",
    [
        {"instance": "bad;touch file"},
        {"project": "--project=other"},
        {"zone": "us-east1-b"},
        {"subnet_cidr": "10.246.0.0/24"},
        {"subnet_cidr": "0.0.0.0/24"},
        {"machine": "e2-medium"},
    ],
)
def test_wrong_cloud_target_rejects_before_commands(change):
    model = runpy.run_path(str(ROOT / "cloud_plan.py"))["Target"]
    with pytest.raises(ValidationError):
        model(**(target() | change))


def test_only_empty_whole_expected_size_disk_passes_gate():
    module = runpy.run_path(str(ROOT / "guest_disk.py"))
    check = module["require_blank"]
    tree = {"blockdevices": [dict(type="disk", size=module["SIZE"], mountpoints=[None])]}
    check(tree, {"signatures": []})
    for change in [
        dict(type="part"),
        dict(size=1),
        dict(mountpoints=["/"]),
        dict(children=[dict(type="part")]),
    ]:
        changed = deepcopy(tree)
        changed["blockdevices"][0].update(change)
        with pytest.raises(ValueError):
            check(changed, {"signatures": []})
    with pytest.raises(ValueError):
        check(tree, {"signatures": [dict(type="ext4")]})
    with pytest.raises(ValueError):
        check({"blockdevices": []}, {"signatures": []})


def test_rendered_startup_verifies_closed_packages_and_no_moving_install():
    render = runpy.run_path(str(ROOT / "render_startup.py"))["render"]
    pins = [
        dict(
            package=name,
            url="https://download.docker.com/linux/ubuntu/dists/noble/pool/stable/amd64/"
            + name
            + ".deb",
            sha256="a" * 64,
        )
        for name in ("docker-ce", "docker-ce-cli", "containerd.io", "docker-buildx-plugin")
    ]
    script = render("@@PINNED_DOCKER_PACKAGES@@", pins)
    assert script.count("sha256sum -c -") == len(pins)
    assert "apt-mark hold" in script and "apt-get install" in script
    assert "curl |" not in script
    pins[0]["url"] = "https://attacker.invalid/package.deb"
    with pytest.raises(ValueError):
        render("@@PINNED_DOCKER_PACKAGES@@", pins)


def tunnel_document():
    return {
        "AccountTag": "a" * 32,
        "TunnelID": "00000000-0000-4000-8000-000000000001",
        "TunnelSecret": base64.b64encode(b"synthetic".ljust(32, b"x")).decode(),
    }


def test_provider_empty_endpoint_is_removed_without_weakening_runtime_contract():
    canonical = runpy.run_path(str(ROOT / "install_services.py"))["canonical_credential"]
    value = tunnel_document()
    assert json.loads(canonical(json.dumps(value | {"Endpoint": ""}))) == value
    assert json.loads(canonical(json.dumps(value))) == value
    for invalid in (value | {"Endpoint": "https://other.invalid"}, value | {"extra": ""}, []):
        with pytest.raises(HostAgentDenied, match="protected host request"):
            canonical(json.dumps(invalid))


def test_invalid_secret_never_publishes_and_retry_preserves_existing_identity(
    tmp_path, monkeypatch
):
    publish = runpy.run_path(str(ROOT / "install_services.py"))["publish_credential"]

    def private_directory(path, mode):
        path.mkdir(mode=mode, parents=True, exist_ok=True)

    monkeypatch.setitem(publish.__globals__, "directory", private_directory)
    monkeypatch.setitem(
        publish.__globals__,
        "validate_tunnel_credential",
        lambda path, identity: validate_tunnel_credential(path, identity, owner=os.getuid()),
    )
    destination = tmp_path / "secrets/tunnel.json"
    value = tunnel_document()
    with pytest.raises(HostAgentDenied):
        publish(destination, json.dumps(value | {"TunnelSecret": "invalid"}), value["TunnelID"])
    assert not destination.exists()
    assert list(destination.parent.iterdir()) == []
    publish(destination, json.dumps(value | {"Endpoint": ""}), value["TunnelID"])
    original = destination.read_bytes()
    inode = destination.stat().st_ino
    assert stat.S_IMODE(destination.stat().st_mode) == stat.S_IRUSR | stat.S_IWUSR
    assert destination.stat().st_nlink == 1
    with pytest.raises(FileExistsError):
        publish(destination, json.dumps(value), value["TunnelID"])
    assert destination.read_bytes() == original and destination.stat().st_ino == inode


def test_installed_services_serialize_projection_refresh_on_boot():
    render = runpy.run_path(str(ROOT / "install_services.py"))["installation_unit"]
    layout = ServiceLayout(
        inventory="/srv/epm/data/host/inventory/inventory.sqlite",
        application="/opt/epm/app",
        stops="/srv/epm/data/host/stops",
        data="/srv/epm/data",
    )
    tunnel = render("tunnel", layout)
    assert "After=epm-egress.service\n" in tunnel
    assert "After=epm-gateway.service\n" in render("egress", layout)
    for component in ("network", "projection", "gateway", "egress", "tunnel"):
        assert "Requires=srv-epm-data.mount\n" in render(component, layout)
    assert "LoadCredential=tunnel.json:" in tunnel
    assert "ExecStartPre=+" in tunnel and " refresh --config " in tunnel


def test_post_reboot_lock_is_acquired_as_the_retained_operator(monkeypatch, tmp_path):
    verify = runpy.run_path(str(ROOT / "qualify_host.py"))["verify_writer_lock"]
    owner = SimpleNamespace(host_uid=42001, host_gid=42002)
    observed = {}

    def run(arguments, **options):
        observed.update(arguments=arguments, **options)

    monkeypatch.setattr(subprocess, "run", run)
    lock = tmp_path / "writer.lock"
    verify(lock, owner)
    assert observed["user"] == owner.host_uid and observed["group"] == owner.host_gid
    assert observed["extra_groups"] == []
    assert observed["check"] is True
    assert observed["arguments"][-1] == str(lock)


@pytest.fixture
def live_installation(tmp_path, monkeypatch):
    """Retained ready metadata is deliberately not proof of a live mounted disk."""
    install = runpy.run_path(str(ROOT / "install_services.py"))["install"]
    mount = tmp_path / "data"
    mount.mkdir()
    ready = tmp_path / "data.json"
    identity = "00000000-0000-4000-8000-000000000001"
    ready.write_text(json.dumps(dict(phase="ready", uuid=identity)))
    original_path = Path
    monkeypatch.setitem(
        install.__globals__,
        "Path",
        lambda path: ready if str(path) == "/etc/epm/bootstrap/data.json" else original_path(path),
    )
    monkeypatch.setitem(install.__globals__, "ROOT", mount / "host")
    monkeypatch.setitem(
        install.__globals__, "application_root", lambda: Path("/opt/epm/host-agent/lib")
    )
    monkeypatch.setenv("EPM_H02_QUALIFICATION", "1")
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(project_quota.sys, "platform", "linux")
    monkeypatch.setattr(project_quota, "protected_directory", lambda _: nullcontext())
    observed = dict(
        row=dict(
            target=str(mount),
            source="/dev/epm-test",
            fstype="ext4",
            uuid=identity,
            options="rw,prjquota,nodev,nosuid,noexec",
        ),
        features="Filesystem features: project quota\nInode size: 256\n",
        flags=0x30,
        calls=[],
    )
    original_stat = Path.stat

    def device_stat(path, *args, **kwargs):
        if str(path) == "/dev/epm-test":
            return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=mount.stat().st_dev)
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", device_stat)

    def run(arguments, **options):
        observed["calls"].append(arguments[0])
        if arguments[0] == "/usr/bin/findmnt":
            assert options["check"] and str(mount) in arguments
            if observed.get("inspection_error"):
                raise subprocess.CalledProcessError(1, arguments)
            return SimpleNamespace(stdout=json.dumps(dict(filesystems=observed["rows"])))
        assert arguments[0] == "/usr/sbin/tune2fs"
        return SimpleNamespace(stdout=observed["features"])

    def control(device, command, value):
        observed["calls"].append(command)
        if command == Q_XGETQSTATV:
            struct.pack_into("=H", value, 2, observed["flags"])

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(project_quota, "_quota_control", control)
    observed["rows"] = [observed["row"]]
    mutation = Mock(side_effect=AssertionError("First mutation reached"))
    monkeypatch.setitem(install.__globals__, "directory", mutation)
    return SimpleNamespace(
        install=install,
        mount=mount,
        ready=ready,
        original=ready.read_bytes(),
        observed=observed,
        mutation=mutation,
    )


@pytest.mark.parametrize(
    "failure",
    [
        "unmounted",
        "missing_mount",
        "inspection_error",
        "replaced",
        "wrong_type",
        "read_only",
        "missing_prjquota",
        "missing_nodev",
        "missing_nosuid",
        "missing_noexec",
        "quota_off",
        "accounting_off",
        "no_features",
    ],
)
def test_ready_bootstrap_cannot_create_authority_on_wrong_or_unenforced_mount(
    live_installation, failure
):
    fixture = live_installation
    observation = fixture.observed
    if failure == "unmounted":
        observation["row"]["target"] = "/"
    elif failure == "missing_mount":
        observation["rows"] = []
    elif failure == "inspection_error":
        observation["inspection_error"] = True
    elif failure == "replaced":
        observation["row"]["uuid"] = "00000000-0000-4000-8000-000000000002"
    elif failure == "wrong_type":
        observation["row"]["fstype"] = "tmpfs"
    elif failure == "read_only":
        observation["row"]["options"] = observation["row"]["options"].replace("rw", "ro")
    elif failure.startswith("missing_"):
        observation["row"]["options"] = ",".join(
            x
            for x in observation["row"]["options"].split(",")
            if x != failure.removeprefix("missing_")
        )
    elif failure == "quota_off":
        observation["flags"] = 0x10
    elif failure == "accounting_off":
        observation["flags"] = 0x20
    else:
        observation["features"] = "Filesystem features: extent\nInode size: 256\n"
    with pytest.raises((QuotaUnavailable, subprocess.CalledProcessError)):
        fixture.install("synthetic-project", "example.com", tunnel_document()["TunnelID"])
    fixture.mutation.assert_not_called()
    assert list(fixture.mount.iterdir()) == []
    assert fixture.ready.read_bytes() == fixture.original
    assert fixture.observed["calls"][0] == "/usr/bin/findmnt"


def test_installation_proves_live_accounting_and_enforcement_before_first_mutation(
    live_installation,
):
    fixture = live_installation
    with pytest.raises(AssertionError, match="First mutation reached"):
        fixture.install("synthetic-project", "example.com", tunnel_document()["TunnelID"])
    assert fixture.observed["calls"] == [
        "/usr/bin/findmnt",
        "/usr/sbin/tune2fs",
        Q_GETINFO,
        Q_XGETQSTATV,
    ]
    fixture.mutation.assert_called_once_with(fixture.mount / "host", 0o700)


@pytest.fixture
def reboot_continuation(tmp_path, monkeypatch):
    module = runpy.run_path(str(ROOT / "qualify_host.py"))
    after = module["after"]
    boot = tmp_path / "boot"
    boot.mkdir()
    image = boot / "vmlinuz-recorded-kernel"
    image.write_bytes(b"original verified kernel")
    boot_id = tmp_path / "boot-id"
    boot_id.write_text("new-boot")
    root = tmp_path / "lab"
    root.mkdir()
    data = tmp_path / "data"
    physical = data / "qualification/lab"
    locks = []
    owners = [dict(host_uid=42001, host_gid=42001), dict(host_uid=42002, host_gid=42002)]
    for index in range(len(owners)):
        control = physical / "control" / str(index)
        control.mkdir(parents=True)
        lock = control / "writer.lock"
        lock.touch()
        locks.append(lock)
    projects = [
        {
            role: dict(hard_bytes=8192, allocated_bytes=4096)
            for role in ("workspace", "control", "scratch")
        }
        for _ in owners
    ]
    state = dict(
        boot_id="old-boot",
        kernel="recorded-kernel",
        machine="x86_64",
        kernel_sha256=module["sha256"](image.read_bytes()).hexdigest(),
        filesystem_uuid="00000000-0000-4000-8000-000000000001",
        physical_roots=str(physical),
        owners=owners,
        expected_projects=projects,
        lock_inodes=[p.stat().st_ino for p in locks],
    )
    (root / "h02-gcp-before.json").write_text(json.dumps(state))
    monkeypatch.setitem(after.__globals__, "guard", lambda: None)
    original_path = Path

    def path(value):
        if str(value) == "/boot":
            return boot
        if str(value) == "/proc/sys/kernel/random/boot_id":
            return boot_id
        return original_path(value)

    monkeypatch.setitem(after.__globals__, "Path", path)
    monkeypatch.setitem(after.__globals__, "DATA", data)
    monkeypatch.setattr(module["platform"], "release", lambda: state["kernel"])
    monkeypatch.setattr(module["platform"], "machine", lambda: state["machine"])
    call = Mock(return_value=json.dumps(dict(filesystems=[dict(uuid=state["filesystem_uuid"])])))
    monkeypatch.setitem(after.__globals__, "call", call)
    storage = SimpleNamespace(
        verify=lambda owner: projects[owner.host_uid - owners[0]["host_uid"]],
        projects=lambda owner: [
            None,
            SimpleNamespace(
                binding=SimpleNamespace(
                    directory=locks[owner.host_uid - owners[0]["host_uid"]].parent
                )
            ),
        ],
    )
    monkeypatch.setitem(after.__globals__, "PrivateStorage", lambda _: storage)
    monkeypatch.setitem(after.__globals__, "Allocation", SimpleNamespace)
    writer = Mock()
    monkeypatch.setitem(after.__globals__, "verify_writer_lock", writer)
    return SimpleNamespace(
        after=after, state=state, root=root, module=module, image=image, call=call, writer=writer
    )


@pytest.mark.parametrize("changed", ["kernel", "architecture", "image_bytes"])
def test_reboot_proof_rejects_changed_running_platform_with_old_kernel_still_present(
    reboot_continuation, monkeypatch, changed
):
    fixture = reboot_continuation
    if changed == "kernel":
        monkeypatch.setattr(fixture.module["platform"], "release", lambda: "different-kernel")
    elif changed == "architecture":
        monkeypatch.setattr(fixture.module["platform"], "machine", lambda: "aarch64")
    else:
        fixture.image.write_bytes(b"changed running kernel bytes")
    if changed != "image_bytes":
        assert fixture.image.read_bytes() == b"original verified kernel"
    with pytest.raises(ValueError, match="[Kk]ernel|architecture"):
        fixture.after(fixture.root)
    fixture.call.assert_not_called()
    fixture.writer.assert_not_called()
    assert not (fixture.root / "h02-gcp-after.json").exists()


def test_matching_running_kernel_and_architecture_can_complete_retained_reboot_proof(
    reboot_continuation,
):
    fixture = reboot_continuation
    fixture.after(fixture.root)
    result = json.loads((fixture.root / "h02-gcp-after.json").read_text())
    assert result["phase"] == "passed"
    assert result["after_kernel"] == fixture.state["kernel"]
    assert result["after_machine"] == fixture.state["machine"]
    assert result["after_kernel_sha256"] == fixture.state["kernel_sha256"]
    assert fixture.writer.call_count == len(fixture.state["owners"])


def test_isolated_setup_never_fetches_provider_credentials(tmp_path, monkeypatch):
    prepare = runpy.run_path(str(ROOT / "install_services.py"))["prepare_credentials"]
    layout = SimpleNamespace(
        tunnel_secret=tmp_path / "tunnel",
        backup_proxy_secret=tmp_path / "backup",
        backup_proxy_config=tmp_path / "config",
    )
    for name in ("credential", "r2_credential", "install_ops_agent_config"):
        monkeypatch.setitem(prepare.__globals__, name, Mock(side_effect=AssertionError))
    check = Mock(side_effect=HostAgentDenied)
    monkeypatch.setitem(prepare.__globals__, "validate_tunnel_credential", check)
    monkeypatch.delenv("EPM_H05_R2_SECRET", raising=False)
    with pytest.raises(HostAgentDenied):
        prepare(None, layout, "candidate")
    check.side_effect = None
    prepare(None, layout, "candidate")
    check.assert_called_with(layout.tunnel_secret, "candidate")
    for path in (layout.backup_proxy_secret, layout.backup_proxy_config):
        path.touch()
        with pytest.raises(ValueError):
            prepare(None, layout, "candidate")
        path.unlink()
    monkeypatch.setenv("EPM_H05_R2_SECRET", "forbidden")
    with pytest.raises(ValueError):
        prepare(None, layout, "candidate")


def test_isolated_installation_rejects_live_domain_before_mutation(live_installation):
    with pytest.raises(ValueError, match="reserved domain"):
        live_installation.install(None, "example.com", tunnel_document()["TunnelID"])
    live_installation.mutation.assert_not_called()


def test_missing_isolated_credential_leaves_host_uninitialized(live_installation, monkeypatch):
    check = Mock(side_effect=HostAgentDenied)
    monkeypatch.setitem(live_installation.install.__globals__, "validate_tunnel_credential", check)
    monkeypatch.delenv("EPM_H05_R2_SECRET", raising=False)
    with pytest.raises(HostAgentDenied):
        live_installation.install(None, "h07.invalid", tunnel_document()["TunnelID"])
    check.assert_called_once()
    live_installation.mutation.assert_not_called()


def test_installer_registers_fixed_uids_and_provisions_gc_reader_account(monkeypatch):
    mod = runpy.run_path(str(ROOT / "install_services.py"))
    pinned = mod["PINNED_SERVICE_UIDS"]
    assert pinned["epm-r2-cred-issuer"] == R2_CRED_ISSUER_UID
    assert pinned["epm-blob-proxy"] == BLOB_PROXY_UID
    assert pinned["epm-evidence-gc"] == EVIDENCE_GC_UID
    assert pinned["epm-evidence-gc-reader"] == EVIDENCE_GC_READER_UID

    provisioned_accounts: list[str] = []

    def fake_account(name: str):
        provisioned_accounts.append(name)
        uid = pinned.get(name, 950 + len(provisioned_accounts))
        return SimpleNamespace(pw_name=name, pw_uid=uid, pw_shell="/usr/sbin/nologin")

    monkeypatch.setitem(mod["_provision_service_accounts"].__globals__, "account", fake_account)
    bp_id, core_ids = mod["_provision_service_accounts"]()
    assert bp_id.pw_name == "epm-backup-proxy"
    assert [identity.pw_name for identity in core_ids] == ["epm-caddy", "epm-tunnel", "epm-proxy"]
    assert "epm-evidence-gc" in provisioned_accounts
    assert "epm-evidence-gc-reader" in provisioned_accounts


def test_installer_publishes_gc_reader_unit_and_satisfies_requires(tmp_path, monkeypatch):
    mod = runpy.run_path(str(ROOT / "install_services.py"))
    etc_root = tmp_path / "etc"
    systemd_dir = etc_root / "systemd" / "system"
    tmpfiles_dir = etc_root / "tmpfiles.d"
    epm_etc = etc_root / "epm"
    secrets_dir = epm_etc / "secrets"
    for folder in (systemd_dir, tmpfiles_dir, secrets_dir):
        folder.mkdir(parents=True)

    layout = ServiceLayout(
        inventory=str(tmp_path / "data" / "host" / "inventory" / "inventory.sqlite"),
        application="/opt/epm/app",
        stops=str(tmp_path / "data" / "host" / "stops"),
        data=str(tmp_path / "data"),
        r2_cred_issuer_secret=str(secrets_dir / "r2-parent.json"),
        r2_cred_issuer_config=str(epm_etc / "r2-cred-issuer.json"),
        blob_proxy_config=str(epm_etc / "blob-proxy.json"),
        backup_proxy_secret=str(secrets_dir / "r2.json"),
        backup_proxy_config=str(epm_etc / "backup-proxy.json"),
    )
    for cfg in (
        layout.r2_cred_issuer_secret,
        layout.r2_cred_issuer_config,
        layout.blob_proxy_config,
    ):
        Path(cfg).write_text("{}", encoding="utf-8")

    bp_id = SimpleNamespace(pw_name="epm-backup-proxy", pw_uid=940)
    core_ids = [
        SimpleNamespace(pw_name="epm-caddy", pw_uid=951),
        SimpleNamespace(pw_name="epm-tunnel", pw_uid=952),
        SimpleNamespace(pw_name="epm-proxy", pw_uid=953),
    ]
    config = SimpleNamespace(
        layout=layout,
        metadata=SimpleNamespace(deployment_id="11111111-1111-4111-8111-111111111111"),
    )
    real_path = Path
    calls: list[tuple[str, ...]] = []
    publish = mod["publish_units"]
    monkeypatch.setitem(
        publish.__globals__,
        "Path",
        lambda v: (
            etc_root / str(v).removeprefix("/etc/") if str(v).startswith("/etc/") else real_path(v)
        ),
    )
    monkeypatch.setitem(publish.__globals__, "call", lambda *args: calls.append(tuple(args)) or "")
    publish(config, core_ids, bp_id)

    installed_units = {p.name for p in systemd_dir.iterdir()}
    assert {
        "epm-evidence-gc-reader.service",
        "epm-evidence-gc.service",
        "epm-evidence-gc.timer",
    } <= installed_units
    gc_unit_text = (systemd_dir / "epm-evidence-gc.service").read_text(encoding="utf-8")
    for line in gc_unit_text.splitlines():
        if line.startswith("Requires="):
            for req in line.removeprefix("Requires=").split():
                if req != "srv-epm-data.mount":
                    assert req in installed_units, f"Missing required unit {req}"

    tmpfiles_text = (tmpfiles_dir / "epm-host.conf").read_text(encoding="utf-8")
    assert (
        f"d {layout.evidence_gc_reader_runtime} 0750 epm-evidence-gc-reader epm-evidence-gc -"
        in tmpfiles_text
    )
    enable_call = next(c for c in calls if c[:2] == ("systemctl", "enable"))
    assert enable_call.index("epm-evidence-gc-reader.service") < enable_call.index(
        "epm-evidence-gc.timer"
    )
    started_units = [unit for c in calls if c[:2] == ("systemctl", "start") for unit in c[2:]]
    assert "epm-evidence-gc-reader.service" in started_units
    assert "epm-evidence-gc.timer" in started_units
