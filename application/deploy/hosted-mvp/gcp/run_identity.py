"""Supervise the qualification identity runtime with outbound mail held."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from ipaddress import ip_network
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
from threading import Event
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from app.modules.host_agent.application.auth_routes import ADMIN_H07_ROUTES, SharedIdentityManifest
from app.modules.host_agent.infrastructure.auth_registration import (
    AuthRegistration,
    SharedRegistration,
)
from app.modules.host_agent.infrastructure.gateway import CaddyAdmin, GatewaySettings
from app.modules.host_agent.infrastructure.ingress_bootstrap import ProjectionPublisher
from app.modules.host_agent.infrastructure.service_config import ServiceInputs
from app.modules.host_agent.infrastructure.service_runtime import ServiceRuntime, shared_endpoint
from app.modules.host_agent.infrastructure.auth_projection import _route, auth_config
from app.modules.host_agent.infrastructure.host_services import tunnel_config
from app.platform.hosted_contracts.semantic import semantic_hash

try:
    from app.modules.host_agent.infrastructure.release_manifest import (
        DEFAULT_CURRENT_RELEASE_PATH,
        ResolvedAdminRelease,
        resolve_admin_release,
    )
except ModuleNotFoundError:
    DEFAULT_CURRENT_RELEASE_PATH = Path("/etc/epm/current-release.json")

    @dataclass(frozen=True)
    class ResolvedAdminRelease:  # type: ignore[no-redef]
        digest_hex: str
        image_id: str
        release_ref: str
        release_tag: str | None
        source: str

    def _assert_not_symlinked_fallback(path: Path) -> None:
        cur = path
        while True:
            if cur.is_symlink():
                raise RuntimeError(f"Symlink path is not allowed: {cur}")
            if cur.parent == cur:
                break
            cur = cur.parent

    def resolve_admin_release(  # type: ignore[no-redef]
        *, current_path: Path = DEFAULT_CURRENT_RELEASE_PATH, env=None
    ) -> ResolvedAdminRelease:
        hex_re = re.compile(r"^[0-9a-f]{64}$")
        ref_re = re.compile(r"^[A-Za-z0-9][A-Za-z0-9:._-]{0,127}$")
        _assert_not_symlinked_fallback(current_path)
        if current_path.exists():
            fd = os.open(current_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(fd, "r", encoding="utf-8") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    raise RuntimeError(f"Not a regular file: {current_path}")
                data = json.loads(handle.read())
            if not isinstance(data, dict):
                raise RuntimeError(f"Invalid release manifest at {current_path}")
            admin = data.get("admin_image")
            digest = admin.get("digest", "") if isinstance(admin, dict) else ""
            raw_hex = digest.strip().lower().removeprefix("sha256:")
            rel_ref = str(data.get("release_ref") or "").strip()
            if not hex_re.fullmatch(raw_hex) or not ref_re.fullmatch(rel_ref):
                raise RuntimeError(f"Invalid admin_image/release_ref in {current_path}")
            return ResolvedAdminRelease(
                digest_hex=raw_hex,
                image_id=f"sha256:{raw_hex}",
                release_ref=rel_ref,
                release_tag=data.get("release_tag"),
                source=str(current_path),
            )
        active_env = os.environ if env is None else env
        raw_sha = active_env.get("EPM_ADMIN_IMAGE_SHA", "").strip().lower().removeprefix("sha256:")
        if raw_sha:
            if not hex_re.fullmatch(raw_sha):
                raise RuntimeError(f"Invalid EPM_ADMIN_IMAGE_SHA: {raw_sha!r}")
            raw_ref = active_env.get("EPM_ADMIN_RELEASE_REF", "").strip()
            if raw_ref and not ref_re.fullmatch(raw_ref):
                raise RuntimeError(f"Invalid EPM_ADMIN_RELEASE_REF: {raw_ref!r}")
            return ResolvedAdminRelease(
                digest_hex=raw_sha,
                image_id=f"sha256:{raw_sha}",
                release_ref=raw_ref or f"rel:env-{raw_sha[:12]}",
                release_tag=None,
                source="env:EPM_ADMIN_IMAGE_SHA",
            )
        raise RuntimeError(
            f"No active Admin release found: {current_path} is absent "
            "and EPM_ADMIN_IMAGE_SHA is unset"
        )


P = "project-47b72bb7-ba90-42c9-910"
ACCOUNT = os.environ.get("EPM_CENTRAL_ACCOUNT", f"epm-h03-central@{P}.iam.gserviceaccount.com")
HOST = os.environ.get("EPM_HOST_ACCOUNT", "default")
ROOT = Path("/run/epm-h0312-identity")
STORE = Path("/srv/epm/data/host/h0312-identity")
STOP = Event()
EMAIL_PATH = "/auth/email-link"
RELAY = Path("/run/epm-identity-relay")
ACTIVE_CONFIG = Path("/etc/epm/host-services.json")
TUNNEL = Path("/run/epm-projections/tunnel/config.json")
CURRENT_RELEASE_PATH = Path(
    os.environ.get("EPM_CURRENT_RELEASE_PATH", str(DEFAULT_CURRENT_RELEASE_PATH))
)
CENTRAL = 65532


def _active_admin_release() -> ResolvedAdminRelease:
    return resolve_admin_release(current_path=CURRENT_RELEASE_PATH)


SNI = "shared.h03.internal"
PILOT0_REGISTRY = Path("/etc/epm/pilot0-operators/registry.json")
CENTRAL_SOCK_DIR = Path("/run/epm-central-identity")
MINT_MAX_ATTEMPTS = 4
BEARER_MAX_STALE_SECONDS = 540
PRIVATE_DIR_MODE = 0o700
VERIFY_SHARED_ATTEMPTS = 5
SHARED_ENTRY_CMD = (
    "mkdir -m 700 /tmp/epm-identity-sockets; "
    "exec /opt/epm/venv/bin/python -B "
    "-m app.modules.hosted_access.infrastructure.shared_identity_entry "
    "--configuration /control/shared.json --tls-key /control/tls.key "
    "--tls-certificate /control/tls.pem"
)


def pilot0_operators():
    if not PILOT0_REGISTRY.exists():
        return []
    return list(json.loads(PILOT0_REGISTRY.read_text()).get("operators", {}).values())


def run(*args, check=True, **kw):
    result = subprocess.run(args, capture_output=True, check=check, text=True, timeout=40, **kw)
    return result.stdout.strip()


def write(path, data, uid=0, mode=0o600):
    if isinstance(data, dict):
        data = json.dumps(data).encode()
    if isinstance(data, str):
        data = data.encode()
    tmp = path.with_name("." + path.name)
    with tmp.open("xb") as stream:
        stream.write(data)
    os.chown(tmp, uid, uid)
    tmp.chmod(mode)
    tmp.replace(path)


def _central_account(firebase_project: str) -> str:
    if "EPM_CENTRAL_ACCOUNT" in os.environ:
        return os.environ["EPM_CENTRAL_ACCOUNT"]
    if firebase_project != P:
        return f"epm-h07-central@{firebase_project}.iam.gserviceaccount.com"
    return ACCOUNT


def mint(path, *, account: str = ACCOUNT):
    opener = build_opener(ProxyHandler({}))

    def read(url, headers, body=None):
        last_err = None
        for attempt in range(MINT_MAX_ATTEMPTS):
            try:
                with opener.open(Request(url, headers=headers, data=body), timeout=10) as response:
                    return json.load(response)
            except HTTPError as err:
                if err.code not in (429, 500, 502, 503, 504) or attempt == MINT_MAX_ATTEMPTS - 1:
                    raise
                last_err = err
            except (URLError, TimeoutError, OSError) as err:
                if attempt == MINT_MAX_ATTEMPTS - 1:
                    raise
                last_err = err
            delay = 2**attempt
            print(
                f"identitytoolkit refresh transient error ({last_err}); retrying in {delay}s",
                flush=True,
            )
            time.sleep(delay)

    vm_token = read(
        f"http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/{HOST}/token",
        {"Metadata-Flavor": "Google"},
    )["access_token"]
    reply = read(
        f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{account}:generateAccessToken",
        {"Authorization": "Bearer " + vm_token, "Content-Type": "application/json"},
        json.dumps(
            {"scope": ["https://www.googleapis.com/auth/identitytoolkit"], "lifetime": "600s"}
        ).encode(),
    )
    lifetime = datetime.fromisoformat(reply["expireTime"]) - datetime.now(UTC)
    assert timedelta(seconds=450) < lifetime <= timedelta(seconds=605)
    write(path, reply["accessToken"], CENTRAL)
    print("identitytoolkit bearer refreshed (600s)", flush=True)


def public_closed():
    assert json.loads(TUNNEL.read_bytes())["ingress"] == [{"service": "http_status:403"}]


def waiter(path, predicate, attempts=30):
    for _ in range(attempts):
        if predicate():
            return
        time.sleep(1)
    raise RuntimeError(f"{path} not ready")


def seed_source(control, deployment_id, login, app_root, *, image_id: str | None = None):
    image = image_id or _active_admin_release().image_id
    code = """
from pathlib import Path
import sys
from sqlalchemy import text
from app.platform.config import application_root
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
path=Path("/control/admin.sqlite")
root=application_root()
assert str(root)==sys.argv[3], str(root)
initialize_store(HostedStore.ADMIN,path,application_directory=root)
engine=create_sqlite_engine(path)
with immediate_transaction(engine) as conn:
    conn.execute(
        text("INSERT INTO control_meta VALUES (1,:id,'stedana.com',:url,1,1)"),
        {"id": sys.argv[1], "url": sys.argv[2]},
    )
engine.dispose()
path.chmod(0o600)
"""
    run(
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--mount",
        f"type=bind,source={control},target=/control",
        "--entrypoint",
        "/opt/epm/venv/bin/python",
        image,
        "-B",
        "-c",
        code,
        deployment_id,
        login,
        app_root,
    )


def image_inventory(*, image_id: str | None = None):
    image = image_id or _active_admin_release().image_id
    code = """
from pathlib import Path
from hashlib import sha256
import json
import app.modules.hosted_access.infrastructure.shared_identity_entry as entry
from app.platform.config import application_root
base=Path(entry.__file__).resolve().parents[3]
def assets(name):
    root=base/name/"dist"
    entries=[{"path":"/assets/"+p.name,"sha256":sha256(p.read_bytes()).hexdigest()}
             for p in sorted((root/"assets").iterdir()) if p.suffix in {".js",".css"}]
    return root,entries
admin,a=assets("admin_build")
_,c=assets("central_build")
print(json.dumps({"root":str(application_root()),"index":sha256((admin/"index.html").read_bytes()).hexdigest(),"admin":a,"central":c}))
"""
    return json.loads(
        run(
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--entrypoint",
            "/opt/epm/venv/bin/python",
            image,
            "-B",
            "-c",
            code,
        )
    )


def destroy(container, processes, target, previous, network_changed):
    if container:
        run("docker", "rm", "-f", container, check=False)
    for process in reversed(processes):
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    if target:
        run("docker", "network", "rm", target.name, check=False)
    if network_changed:
        ServiceRuntime(previous).run("network")
    shutil.rmtree(RELAY)
    shutil.rmtree(ROOT)
    public_closed()


def gateway_settings(inputs):
    return GatewaySettings(
        Path(inputs.layout.gateway_runtime) / "admin.sock",
        inputs.network.gateway_uid,
        inputs.network.gateway_port,
    )


def hide_email_send(config, shared, origin):
    routes = config["apps"]["http"]["servers"]["gateway"]["routes"]
    excluded = _route(origin, "POST", EMAIL_PATH, shared)
    assert routes.count(excluded) == 1
    routes.remove(excluded)
    assert excluded not in routes
    assert all(
        "X-Epm-Client-Network" not in str(item.get("headers", {}).get("request", {}).get("set", {}))
        for route in routes
        for item in route.get("handle", [])
    )


def activate(runtime, *, domain="stedana.com"):
    settings = gateway_settings(runtime.inputs)
    admin = CaddyAdmin(settings)
    inv = runtime.inventory()
    with inv.exclusive():
        snapshot = inv.ingress_projection()
        assert not snapshot.records and not inv.network_projection().records
        shared, origin = shared_endpoint(runtime.registered_sources(inv), snapshot)
        assert shared is not None
        app_cfg = auth_config(snapshot, settings, shared=shared, login_origin=origin)
        tunnel_cfg = tunnel_config(snapshot, runtime.inputs.tunnel, shared=shared.manifest)
    assert tunnel_cfg["ingress"][-1] == {"service": "http_status:403"}
    if origin != f"https://login.{domain}" or {
        row["hostname"] for row in tunnel_cfg["ingress"][:-1]
    } != {f"admin.{domain}", f"login.{domain}"}:
        raise ValueError("Unexpected identity origins")
    for op in pilot0_operators():
        gw = f"10.248.{op['slot']}.1"
        ip = op["ip"]
        host = op["host"]
        pem = op["tls_pem"]
        caddy_uid = str(pwd.getpwnam("epm-caddy").pw_uid)
        # Allow epm-caddy <-> operator container port 8000 in inet epm_h02
        run(
            "nft",
            "insert",
            "rule",
            "inet",
            "epm_h02",
            "output",
            "meta",
            "skuid",
            caddy_uid,
            "ip",
            "saddr",
            gw,
            "ip",
            "daddr",
            ip,
            "tcp",
            "dport",
            "8000",
            "accept",
            check=False,
        )
        run(
            "nft",
            "insert",
            "rule",
            "inet",
            "epm_h02",
            "input",
            "ct",
            "state",
            "established",
            "ip",
            "saddr",
            ip,
            "ip",
            "daddr",
            gw,
            "tcp",
            "sport",
            "8000",
            "accept",
            check=False,
        )
        op_route = {
            "match": [{"host": [host]}],
            "handle": [
                {
                    "handler": "reverse_proxy",
                    "upstreams": [{"dial": f"{ip}:8000"}],
                    "headers": {
                        "request": {
                            "set": {"Host": [host], "X-Forwarded-Proto": ["https"]},
                            "delete": [
                                "Forwarded",
                                "X-Forwarded-For",
                                "X-Forwarded-Host",
                                "Cf-Connecting-Ip",
                            ],
                        },
                        "response": {
                            "set": {
                                "Strict-Transport-Security": [
                                    "max-age=31536000; includeSubDomains"
                                ],
                                "Permissions-Policy": [
                                    "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
                                ],
                                "X-Content-Type-Options": ["nosniff"],
                            }
                        },
                    },
                    "transport": {
                        "protocol": "http",
                        "tls": {
                            "root_ca_pool": [
                                "".join(
                                    line.strip()
                                    for line in pem.splitlines()
                                    if not line.startswith("---")
                                )
                            ],
                            "server_name": host,
                        },
                    },
                }
            ],
            "terminal": True,
        }
        app_cfg["apps"]["http"]["servers"]["gateway"]["routes"].insert(0, op_route)
        tunnel_cfg["ingress"].insert(-1, {"hostname": host, "service": "http://127.0.0.1:8080"})

    hide_email_send(app_cfg, shared, origin)

    assert not STOP.is_set()
    projection_dir = ROOT / "tunnel"
    projection_dir.mkdir(mode=0o700, exist_ok=True)
    tunnel_gid = pwd.getpwnam("epm-tunnel").pw_gid
    os.chown(projection_dir, 0, tunnel_gid)
    projection_dir.chmod(0o750)
    admin.load(app_cfg)
    ProjectionPublisher(projection_dir, reader_gid=tunnel_gid).publish(tunnel_cfg)
    run("systemctl", "restart", "epm-tunnel.service")
    run("systemctl", "is-active", "epm-tunnel.service")
    print("shared routes active; email send route omitted", flush=True)


def refresh_while_running(runtime, processes, container, control, *, account: str = ACCOUNT):
    last_refresh = time.monotonic()
    last_success = last_refresh
    interval = 15
    while not STOP.wait(3):
        assert all(process.poll() is None for process in processes)
        assert runtime.engine.inspect(container)["State"]["Running"] is True
        if time.monotonic() - last_refresh >= interval:
            try:
                prior = (control / "bearer").stat().st_ino
                mint(control / "bearer", account=account)
                assert (control / "bearer").stat().st_ino != prior
                print("automatic credential rotation verified", flush=True)
                last_refresh = time.monotonic()
                last_success = last_refresh
                interval = 240
            except Exception as err:
                if time.monotonic() - last_success >= BEARER_MAX_STALE_SECONDS:
                    raise
                print(
                    f"identitytoolkit refresh failed ({err}); keeping active bearer, retry in 15s",
                    flush=True,
                )
                last_refresh = time.monotonic()
                interval = 15


def _stage_candidate_onboarding(stage: Path, control: Path, admin_cfg: dict[str, object]) -> None:
    for extra, key in (
        ("qualification.json", "qualification_file"),
        ("sender-public", "sender_public_key_file"),
    ):
        staged = stage / extra
        if staged.is_file():
            write(control / extra, staged.read_bytes(), CENTRAL)
            admin_cfg[key] = f"/control/{extra}"
    if "qualification_file" in admin_cfg:
        central_host = (
            json.loads((stage / "setup.json").read_bytes())["origins"]["central"]
            .removeprefix("https://")
            .removeprefix("login.")
        )
        if central_host != "stedana.com":
            admin_cfg["public_base_domain"] = central_host


@dataclass(frozen=True)
class _ControlDirContext:
    stage: Path
    control: Path
    deployment: str
    assets: dict[str, object]
    target: object


def _prepare_control_dir(ctx: _ControlDirContext, admin_release: ResolvedAdminRelease):
    stage, control, deployment, assets, target = (
        ctx.stage,
        ctx.control,
        ctx.deployment,
        ctx.assets,
        ctx.target,
    )
    setup_data = json.loads((stage / "setup.json").read_bytes())
    origins = setup_data["origins"]
    firebase_project = setup_data["realm"]["project_id"]
    account = _central_account(firebase_project)
    control.mkdir(mode=PRIVATE_DIR_MODE)
    os.chown(control, CENTRAL, CENTRAL)
    for name in ("setup.json", "provider.json"):
        write(control / name, (stage / name).read_bytes(), CENTRAL)
    write(
        control / "admin-recovery-authority.json",
        Path("/etc/epm/admin-recovery-authority.json").read_bytes(),
        CENTRAL,
    )
    mount = run("findmnt", "-n", "-M", "/srv/epm/data", "-o", "TARGET")
    assert mount == "/srv/epm/data"
    STORE.mkdir(mode=PRIVATE_DIR_MODE, exist_ok=True)
    os.chown(STORE, CENTRAL, CENTRAL)
    assert STORE.resolve(strict=True) == STORE and STORE.stat().st_mode & 0o777 == PRIVATE_DIR_MODE
    if not (STORE / "admin.sqlite").exists():
        seed_source(
            STORE,
            deployment,
            origins["central"],
            assets["root"],
            image_id=admin_release.image_id,
        )
    for name, material in (
        ("signer", Ed25519PrivateKey.generate().private_bytes_raw()),
        ("mail-key", os.urandom(32)),
        ("writer.lock", b""),
    ):
        if not (STORE / name).exists():
            write(STORE / name, material, CENTRAL)
    for sub in ("store", "admin-recovery", "admin-control", "admin-scratch", "backup-proxy"):
        (control / sub).mkdir(mode=PRIVATE_DIR_MODE)
        os.chown(control / sub, CENTRAL, CENTRAL)
    tls = Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SNI)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(tls.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(SNI)]), critical=False)
        .sign(tls, None)
    )
    trust = cert.public_bytes(serialization.Encoding.PEM)
    for filename, data in {
        "tls.pem": trust,
        "tls.key": tls.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    }.items():
        write(control / filename, data, CENTRAL)
    mint(control / "bearer", account=account)
    admin_cfg: dict[str, object] = {
        "database": "/control/store/admin.sqlite",
        "writer_lock": "/control/store/writer.lock",
        "setup": "/control/setup.json",
        "provider_configuration": "/control/provider.json",
        "bearer_file": "/control/bearer",
        "mail_key_file": "/control/store/mail-key",
        "application_directory": assets["root"],
        "deployment_id": deployment,
        "support_contact": "dctech92130@gmail.com",
        "admin_recovery_database": "/control/admin-recovery/admin-recovery.sqlite",
        "bootstrap_authority": "/control/admin-recovery-authority.json",
        "control_root": "/control/admin-control",
        "scratch_root": "/control/admin-scratch",
        "backup_proxy_socket": "/control/backup-proxy/backup-proxy.sock",
        "backup_proxy_uid": 940,
        "release_ref": admin_release.release_ref,
    }
    _stage_candidate_onboarding(stage, control, admin_cfg)
    write(control / "admin.json", admin_cfg, CENTRAL)
    write(
        control / "registry.json",
        {"sources": [op["source_peer"] for op in pilot0_operators()]},
        CENTRAL,
    )
    write(
        control / "shared.json",
        {
            "admin_configuration": "/control/admin.json",
            "signing_key": "/control/store/signer",
            "signing_key_id": "identity-central-ed25519-v1",
            "source_registry": "/control/registry.json",
            "host_relay_socket": "/run/epm-identity-relay/relay.sock",
            "host_relay_uid": CENTRAL,
            "socket_directory": "/run/epm-central-identity",
            "gateway_address": target.gateway4,
            "listen_address": target.address4,
            "provider_proxy": f"http://{target.gateway4}:{target.proxy_port}",
        },
        CENTRAL,
    )
    return trust, origins, firebase_project, account


def _start_identity_proxy(proxy_user, target, firebase_project):
    proxy_dir = ROOT / "proxy"
    proxy_dir.mkdir(mode=PRIVATE_DIR_MODE)
    os.chown(proxy_dir, proxy_user.pw_uid, proxy_user.pw_gid)
    write(
        proxy_dir / "config.json",
        {
            "address": target.gateway4,
            "central_address": target.address4,
            "port": target.proxy_port,
            "firebase_project": firebase_project,
        },
        proxy_user.pw_uid,
    )
    return subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-m",
            "app.modules.host_agent.infrastructure.identity_egress",
            "--configuration",
            str(proxy_dir / "config.json"),
        ],
        user=proxy_user.pw_uid,
        group=proxy_user.pw_gid,
        extra_groups=[],
    )


def _sync_admin_incarnation():
    inc_dir = Path("/srv/epm/data/host/admin-control/admin-incarnation-1")
    inc_dir.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    os.chown(inc_dir, CENTRAL, CENTRAL)
    inv_tmp = inc_dir / "host_inventory.sqlite.tmp"
    inv_path = next(
        (
            p
            for p in (
                Path("/srv/epm/data/host/h07-onboarding/inventory.sqlite"),
                Path("/srv/epm/data/host/backup-proxy/inventory.sqlite"),
                Path("/srv/epm/data/host/inventory/inventory.sqlite"),
            )
            if p.is_file()
        ),
        Path("/srv/epm/data/host/inventory/inventory.sqlite"),
    )
    inv_src = sqlite3.connect(f"file:{inv_path}?mode=ro", uri=True)
    try:
        inv_dst = sqlite3.connect(inv_tmp)
        try:
            inv_src.backup(inv_dst)
            inv_dst.commit()
        finally:
            inv_dst.close()
    finally:
        inv_src.close()
    os.chown(inv_tmp, CENTRAL, CENTRAL)
    os.chmod(inv_tmp, 0o600)
    os.replace(inv_tmp, inc_dir / "host_inventory.sqlite")
    if not (inc_dir / "admin.sqlite").exists():
        (inc_dir / "admin.sqlite").touch(mode=0o600)
        os.chown(inc_dir / "admin.sqlite", CENTRAL, CENTRAL)


def _verify_shared_registration(runtime, registration, target, inputs):
    detail = r"""
import sys
import app.modules.host_agent.infrastructure.shared_identity_probe as probe
raw, address = sys.stdin.buffer.read().rsplit(b"\n", 1)
original = probe.read
def observe(address, registration, origin, path, media_types, **kw):
    try:
        response = original(address, registration, origin, path, media_types, **kw)
        print("passed", origin, path, flush=True)
        return response
    except Exception as error:
        print("failed", origin, path, type(error).__name__, str(error), flush=True)
        raise
probe.read = observe
probe.verify(address.decode(), probe.SharedRegistration.model_validate_json(raw))
"""
    for index in range(VERIFY_SHARED_ATTEMPTS):
        try:
            runtime.run("verify-shared")
            return
        except Exception:
            if index == VERIFY_SHARED_ATTEMPTS - 1:
                diag = subprocess.run(
                    [sys.executable, "-B", "-c", detail],
                    input=(registration.model_dump_json() + "\n" + target.address4).encode(),
                    user=inputs.network.gateway_uid,
                    extra_groups=[],
                    capture_output=True,
                    check=False,
                    timeout=20,
                )
                print(diag.stdout.decode(), flush=True)
                raise
            time.sleep(2)


def _build_runtime_inputs():
    previous = ServiceInputs.model_validate_json(ACTIVE_CONFIG.read_bytes())
    assert previous.auth_registration is None and previous.network.shared_identity is None
    assert pwd.getpwnam("epm-proxy").pw_uid in previous.network.uids
    if run("id", "-u", "epm-h03-proxy", check=False) == "":
        run(
            "useradd",
            "--system",
            "--no-create-home",
            "--shell",
            "/usr/sbin/nologin",
            "epm-h03-proxy",
        )
    proxy_user = pwd.getpwnam("epm-h03-proxy")
    endpoint = str(uuid4())
    config = previous.model_dump(mode="json")
    config["network"]["shared_identity"] = {
        "endpoint_id": endpoint,
        "ipv4": "10.247.250.0/30",
        "ipv6": "fd47:6570:7100::/64",
        "proxy_uid": proxy_user.pw_uid,
        "proxy_port": 18081,
    }
    assert not any(
        ip_network(row["dst"], strict=False).overlaps(ip_network("10.247.250.0/30"))
        for row in json.loads(run("ip", "-j", "-4", "route"))
        if row["dst"] != "default"
    )
    config["identity_relay"] = {"central_uid": CENTRAL, "central_gid": CENTRAL}
    config["auth_registration"] = str(ROOT / "host" / "registration.json")
    config["layout"]["config"] = str(ROOT / "host" / "services.json")
    inputs = ServiceInputs.model_validate_json(json.dumps(config))
    return previous, inputs, proxy_user, endpoint


def _start_shared_container(control, target, *, image_id: str):
    _sync_admin_incarnation()
    admin_db_mount = (
        "type=bind,source=/srv/epm/data/host/h0312-identity/admin.sqlite,"
        "target=/control/admin-control/admin-incarnation-1/admin.sqlite,readonly"
    )
    return run(
        "docker",
        "run",
        "-d",
        "--pull",
        "never",
        "--no-healthcheck",
        "--user",
        f"{CENTRAL}:{CENTRAL}",
        "--network",
        target.name,
        "--ip",
        target.address4,
        "--ip6",
        target.address6,
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,noexec,size=32m",
        "--mount",
        f"type=bind,source={control},target=/control,readonly",
        "--mount",
        f"type=bind,source={STORE},target=/control/store",
        "--mount",
        f"type=bind,source={RELAY},target={RELAY},readonly",
        "--mount",
        "type=bind,source=/srv/epm/data/host/admin-recovery,target=/control/admin-recovery",
        "--mount",
        "type=bind,source=/srv/epm/data/host/admin-control,target=/control/admin-control",
        "--mount",
        admin_db_mount,
        "--mount",
        "type=bind,source=/srv/epm/data/host/admin-scratch,target=/control/admin-scratch",
        "--mount",
        "type=bind,source=/run/epm-backup-proxy,target=/control/backup-proxy",
        "--mount",
        "type=bind,source=/run/epm-central-identity,target=/run/epm-central-identity",
        "--entrypoint",
        "/bin/sh",
        image_id,
        "-ec",
        SHARED_ENTRY_CMD,
    )


def _init_runtime_dirs():
    ROOT.mkdir(mode=PRIVATE_DIR_MODE)
    ROOT.chmod(0o711)
    (ROOT / "host").mkdir(mode=PRIVATE_DIR_MODE)
    RELAY.mkdir(mode=PRIVATE_DIR_MODE)
    for sock in CENTRAL_SOCK_DIR.glob("*.sock"):
        sock.unlink(missing_ok=True)
    os.chown(RELAY, 0, CENTRAL)
    RELAY.chmod(0o750)


def _start_relay(proxy, runtime, container):
    os.chown(RELAY, CENTRAL, CENTRAL)
    RELAY.chmod(0o750)
    relay = subprocess.Popen(
        [sys.executable, "-B", "/opt/epm/pilot0/pilot0_relay.py"],
        user=CENTRAL,
        group=CENTRAL,
        extra_groups=[],
    )
    waiter(
        "protected relay",
        lambda: (RELAY / "relay.sock").is_socket() or relay.poll() is not None,
    )
    assert (RELAY / "relay.sock").is_socket() and proxy.poll() is None
    assert runtime.engine.inspect(container)["State"]["Running"], run(
        "docker", "logs", "--tail", "5", container
    )
    return relay


def qualify(stage, *, private_only):
    public_closed()
    assert not ROOT.exists() and not RELAY.exists()
    previous, inputs, proxy_user, endpoint = _build_runtime_inputs()
    runtime = ServiceRuntime(inputs)
    target = inputs.network.shared_identity.bridge()
    _init_runtime_dirs()
    target_to_remove = None
    container = None
    network_changed = False
    publication_attempted = False
    processes = []
    try:
        admin_release = _active_admin_release()
        assets = image_inventory(image_id=admin_release.image_id)
        control = ROOT / "control"
        trust, origins, firebase_project, account = _prepare_control_dir(
            _ControlDirContext(stage, control, inputs.metadata.deployment_id, assets, target),
            admin_release,
        )
        assert runtime.engine.inspect_network(target.name) is None
        target_to_remove = target
        network_changed = True
        runtime.run("network")
        proxy = _start_identity_proxy(proxy_user, target, firebase_project)
        processes.append(proxy)
        manifest = SharedIdentityManifest(
            component_id=str(uuid4()),
            artifact_sha256=admin_release.digest_hex,
            private_endpoint_id=endpoint,
            central_origin=origins["central"],
            admin_origin=origins["admin"],
            owning_login_origin=origins["central"],
            route_policy="separate_exact_host_method_allowlists_v4",
            admin_routes=ADMIN_H07_ROUTES,
        )
        container = _start_shared_container(control, target, image_id=admin_release.image_id)
        actual = runtime.engine.inspect(container)
        registration = SharedRegistration(
            manifest=manifest,
            manifest_sha256=semantic_hash(manifest),
            container_id=container,
            image_config_sha256=actual["Image"].removeprefix("sha256:"),
            runtime_uid=CENTRAL,
            runtime_gid=CENTRAL,
            admin_database=STORE / "admin.sqlite",
            firebase_project=firebase_project,
            tls_name=SNI,
            trust_pem=trust.decode(),
            admin_index_sha256=assets["index"],
            admin_assets=tuple(assets["admin"]),
            central_assets=tuple(assets["central"]),
        )
        write(
            ROOT / "host" / "registration.json",
            AuthRegistration(sources=(), shared=registration).model_dump_json(),
        )
        write(ROOT / "host" / "services.json", inputs.model_dump_json())
        processes.append(_start_relay(proxy, runtime, container))
        _verify_shared_registration(runtime, registration, target, inputs)
        print("private shared registration verified", flush=True)
        if not private_only:
            publication_attempted = True
            activate(runtime, domain=origins["central"].removeprefix("https://login."))
        else:
            public_closed()
            print("public deny-only projection retained", flush=True)
        refresh_while_running(runtime, processes, container, control, account=account)
    finally:
        try:
            if publication_attempted:
                inv = ServiceRuntime(previous).inventory()
                config, _ = ServiceRuntime(previous).ingress_projection(
                    inv, inv.ingress_projection(), gateway_settings(previous)
                )
                CaddyAdmin(gateway_settings(previous)).load(config)
        finally:
            destroy(container, processes, target_to_remove, previous, network_changed)
            if publication_attempted:
                run("systemctl", "--no-block", "try-restart", "epm-tunnel.service", check=False)


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    qualify(Path(sys.argv[1]), private_only=sys.argv[2:] == ["--private-only"])
