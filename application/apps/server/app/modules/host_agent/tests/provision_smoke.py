"""Opt-in Docker Desktop test. Uses only a random loopback port and disposable resources."""

from hashlib import sha256
import http.client
import json
import time
from http import HTTPStatus
import os
from pathlib import Path
import subprocess
from uuid import uuid4

import pytest
from sqlalchemy import text

import assignment_docker as docker
from app.modules.host_agent.infrastructure.assignment_controller import Controller
from app.modules.host_agent.infrastructure.assignment_workspace import Assignment
from app.modules.host_agent.tests.test_assignment_host import Adapter, host_inventory
from app.modules.hosted_admin.infrastructure.automation import Profile, InstalledRelease
from app.modules.hosted_admin.infrastructure.provision_worker import Host, Worker
from app.modules.hosted_admin.tests.test_admin_control import (
    APPLICATION,
    DEPLOYMENT_ID,
    env as env,
    _automatic,
    _authorize,
    _draft,
)


def run(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()


class Probe:
    """Reach the private socket from inside the Linux VM on Docker Desktop."""

    def __init__(self, path):
        self.path = path

    def request(self, method, path, headers, body=None):
        self.body = body
        self.route = path
        self.host = headers["Host"]

    def getresponse(self):
        data = run(
            "exec",
            docker.GATEWAY,
            "/opt/epm/venv/bin/python",
            "-c",
            """from app.modules.host_agent.infrastructure.docker_engine import UnixConnection
import sys
c=UnixConnection("/probe/gateway.sock")
c.request("POST" if sys.argv[3] else "GET",sys.argv[2],body=sys.argv[3] or None,headers={"Host":sys.argv[1]})
r=c.getresponse()
print(r.status,r.read().decode()[:1024] or "-")""",
            self.host,
            self.route,
            self.body or "",
        )
        status, self.result = data.split(" ", 1)
        self.status = int(status)
        return self

    def read(self, n):
        return self.result.encode()

    def close(self):
        pass


def get(port, slug, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(
            "GET",
            "/api/operator/bootstrap",
            headers={"Host": slug + ".localhost:18803"} | ({"Origin": origin} if origin else {}),
        )
        return conn.getresponse().status
    finally:
        conn.close()


def cleanup(engine, a):
    c = engine.inspect("epm-" + a.workspace_id)
    if c and c["Config"]["Labels"].get("assignment") == a.digest:
        run("rm", "-f", c["Id"])
    net = engine.inspect_network(docker.network(a))
    if net and net["Labels"] == docker.labels(a):
        run("network", "rm", net["Id"])
    for mount in docker.mounts(a):
        v = engine._request("GET", "/volumes/" + mount["Source"], missing=True)
        if v and v["Labels"] == docker.labels(a):
            run("volume", "rm", mount["Source"])


def admit(env, image):
    admission = _automatic(env, Profile.LOCAL)
    release = str(uuid4())
    seed = (APPLICATION / "demo/dataset.json").read_bytes()
    with env["engine"].begin() as db:
        db.execute(
            text("""INSERT INTO qualified_releases (release_id,component,artifact_kind,artifact_digest,
            artifact_ref,compatibility_manifest_ref,compatibility_manifest_sha256,
            business_schema_revision,access_schema_revision,recovery_schema_revision,
            qualification_ref,state,qualified_at,revision)
            SELECT :id,component,artifact_kind,:digest,:ref,compatibility_manifest_ref,
            compatibility_manifest_sha256,business_schema_revision,access_schema_revision,
            recovery_schema_revision,qualification_ref,state,qualified_at,revision
            FROM qualified_releases WHERE state='qualified' LIMIT 1"""),
            dict(id=release, digest=image[7:], ref="isolated-test"),
        )
    pin = InstalledRelease(
        release_id=release,
        digest=image[7:],
        seed_digest=sha256(seed).hexdigest(),
        seed_bytes=len(seed),
    )
    admission.qualification = admission.qualification.model_copy(
        update=dict(route_slots=3, releases=(pin,))
    )
    for slug, mode in (("oak", "empty"), ("ash", "synthetic")):
        draft = _draft(slug) | dict(
            initialData=mode, releaseId=release, supportContact=slug + "@example.invalid"
        )
        admission.create(_authorize(admission, draft))
    return Host(admission.scope, DEPLOYMENT_ID)


@pytest.mark.parametrize("env", ["epm.local"], indirect=True)
def test_local_pair(env, tmp_path, monkeypatch):
    from app.modules.hosted_admin.infrastructure.provision_worker import OWNED

    image = run("image", "inspect", os.environ["EPM_LOCAL_IMAGE_ID"], "--format", "{{.Id}}")
    host = admit(env, image)
    engine = docker.LocalDocker(Path.home() / ".docker/run/docker.sock")
    inventory, _ = host_inventory(tmp_path)
    controller = Controller(env["engine"], inventory, engine, host, env["clock"])
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from local_protection import LocalProtection
    from common import now_ms

    controller.clock = now_ms
    controller.recovery = LocalProtection(controller, tmp_path)
    key = X25519PrivateKey.generate()
    worker = Worker(
        env["engine"],
        host,
        Adapter(controller),
        now_ms,
        sender_key=key.public_key(),
    )
    with env["engine"].connect() as db:
        targets = [
            Assignment.from_registry(row, "epm.local")
            for row in db.execute(text(OWNED), host.params()).mappings()
        ]
    assert len(targets) == 2
    monkeypatch.setattr(docker, "GATEWAY", "epm-h74-test-" + uuid4().hex[:8])
    monkeypatch.setattr(docker, "UnixConnection", Probe)
    root = tmp_path / "routes"
    root.mkdir()
    monkeypatch.setattr(docker, "ROOT", root)
    fixture = tmp_path / "claim"
    fixture.mkdir()
    (fixture / "channel").mkdir()
    import provision_controller as pc

    probe_dir = tmp_path / "probe"
    probe_dir.mkdir()
    monkeypatch.setattr(pc, "GENERATION", probe_dir / "generation")
    monkeypatch.setattr(pc, "READY", root / ".gateway-ready")
    monkeypatch.setattr(docker, "GENERATION", pc.GENERATION)
    args = (
        "run",
        "-d",
        "--name",
        docker.GATEWAY,
        "--label",
        "epm.gateway=" + DEPLOYMENT_ID,
        "--read-only",
        "-v",
        str(probe_dir) + ":/probe",
        "--tmpfs",
        "/assigned-status:uid=65532,gid=65532",
        "-v",
        str(fixture / "channel") + ":/mail-channel:ro",
        "-v",
        str(fixture) + ":/fixture",
        "-v",
        str(root) + ":/routes:ro",
        "-p",
        "127.0.0.1::8080",
        image,
        "/opt/epm/venv/bin/python",
        "/opt/epm/local-test/held_gateway.py",
    )
    gateway = run(*args)
    try:
        wait_gateway(pc, controller)
        port = int(run("port", gateway, "8080/tcp").split(":")[-1])
        from threading import Event

        interrupted = {}
        replaced = False
        for _ in range(10):
            job = worker.claim()
            assert job
            if job.effect.stage == "initialize":
                target = controller.authorize(job.effect)
                # Drop the controller after creation, before network and route publication.
                assert engine.start_assignment(target, True)
                assert not (root / target.workspace_slug).exists()
                name = "epm-" + target.workspace_id
                interrupted[name] = engine.inspect(name)["Id"]
                controller = Controller(
                    env["engine"],
                    inventory,
                    docker.LocalDocker(Path.home() / ".docker/run/docker.sock"),
                    host,
                    now_ms,
                )
                controller.recovery = LocalProtection(controller, tmp_path)
                worker.adapter = Adapter(controller)
                assert worker.adapter.inspect(job.effect) is None
            if job.effect.stage == "protect" and not replaced:
                target = controller.authorize(job.effect)
                run("rm", "-f", gateway)
                pc.GENERATION.unlink()
                gateway = run(*args)
                wait_gateway(pc, controller)
                port = int(run("port", gateway, "8080/tcp").split(":")[-1])
                assert engine.attach(target, False)
                assert get(port, target.workspace_slug) == HTTPStatus.FORBIDDEN
                replaced = True
            assert worker.publish(job, worker._run(job, Event()))
        assert replaced
        assert len(interrupted) == len(targets)
        for name, identifier in interrupted.items():
            assert engine.inspect(name)["Id"] == identifier
        with env["engine"].connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT count(*) FROM provisioning_jobs WHERE stage='ready' AND state='succeeded'"
                    )
                )
                == 2
            )
            assert (
                db.scalar(text("SELECT count(*) FROM invitation_outbox WHERE state='pending'")) == 2
            )
        import local_mail
        from app.modules.hosted_recovery.infrastructure.r2_store import LocalDirectoryObjectStore

        monkeypatch.setattr(local_mail, "UnixConnection", Probe)
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        sender = local_mail.Sender(
            env["engine"],
            local_mail.Inbox(inbox),
            local_mail.LocalCheckpoint(env["engine"], tmp_path),
            local_mail.Journal(LocalDirectoryObjectStore(tmp_path / "journal"), DEPLOYMENT_ID),
            local_mail.Policy(key, now_ms, 2),
        )
        assert sender.once() and sender.once() and not sender.once()
        assert len(list(inbox.iterdir())) == 2
        for a in targets:
            assert engine.observe(a, "verify", False)
            assert get(port, a.workspace_slug) == HTTPStatus.FORBIDDEN
            count = run(
                "exec",
                "epm-" + a.workspace_id,
                "/opt/epm/venv/bin/python",
                "-c",
                """import sqlite3
db=sqlite3.connect('file:/workspace/workspace/database/property-management.sqlite?mode=ro',uri=True)
print(db.execute('select count(*) from properties').fetchone()[0])""",
            )
            assert (int(count) > 0) == bool(a.seed_digest)
        verify_activated_pair(sender, targets, fixture, port, monkeypatch)
        verify_sender_restart(fixture, port)
        stopped = next(a for a in targets if a.workspace_slug == "ash")
        run("stop", "-t", "1", "epm-" + stopped.workspace_id)
        run("rm", "-f", gateway)
        pc.GENERATION.unlink()
        gateway = run(*args)
        from app.platform.sqlite_engine import create_sqlite_engine

        controller.registry = create_sqlite_engine(fixture / "admin.sqlite")
        wait_gateway(pc, controller)
        port = int(run("port", gateway, "8080/tcp").split(":")[-1])
        check_settings(port, fixture, healthy_only=True)
        assert get(port, "ash") == HTTPStatus.FORBIDDEN
        run("start", "epm-" + stopped.workspace_id)

        for _ in range(30):
            pc.reconcile_gateway(controller)
            if (root / ".verified-ash").read_text().startswith(pc.GENERATION.read_text()):
                break
            time.sleep(0.5)
        check_settings(port, fixture)
        for a in targets:
            assert (
                engine.inspect("epm-" + a.workspace_id)["Id"]
                == interrupted["epm-" + a.workspace_id]
            )
            run("restart", "-t", "1", "epm-" + a.workspace_id)
        check_settings(port, fixture)
        with controller.registry.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM invitation_outbox")) == 2
            assert (
                db.scalar(text("SELECT count(*) FROM provisioning_jobs WHERE state='succeeded'"))
                == 2
            )
        controller.registry.dispose()
        assert get(port, "unknown") == HTTPStatus.NOT_FOUND
        assert get(port, "ash", "http://oak.localhost:18803") == HTTPStatus.FORBIDDEN
    finally:
        if (fixture / "sender-id").exists():
            run("rm", "-f", (fixture / "sender-id").read_text())
        run("rm", "-f", gateway)
        for a in targets:
            cleanup(engine, a)


def verify_activated_pair(sender, targets, fixture, port, monkeypatch):
    import sqlite3
    import shutil
    from contextlib import closing
    import local_mail
    from app.modules.hosted_admin.infrastructure.invitation_delivery import latest

    with sender.engine.connect() as db, closing(sqlite3.connect(fixture / "admin.sqlite")) as copy:
        db.connection.driver_connection.backup(copy)
        rows = [latest(db, a.operation_id) for a in targets]
    shutil.copytree(sender.provider.root, fixture / "inbox")
    shutil.copytree(fixture.parent / "journal", fixture / "journal")
    (fixture / "key").write_bytes(sender.key.private_bytes_raw())
    monkeypatch.setattr(local_mail, "INBOX", fixture / "inbox")
    start_mail(fixture)
    links = [local_mail.issue_link(row, sender.clock())["url"] for row in rows]
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            BROWSER,
            str(port),
            str(fixture.parent / "browser.json"),
        ],
        input=json.dumps(links),
        text=True,
        check=True,
        timeout=75,
        cwd=APPLICATION,
    )
    with closing(sqlite3.connect(fixture / "admin.sqlite")) as db:
        assert (
            db.execute("SELECT count(*) FROM operators WHERE setup_state='active'").fetchone()[0]
            == 2
        )


def start_mail(fixture):
    compose = APPLICATION / "deploy/hosted-mvp/local-test/compose.yaml"
    service = json.loads(
        run(
            "compose", "-f", str(compose), "--profile", "provisioning", "config", "--format", "json"
        )
    )["services"]["local-sender"]
    assert service["restart"] == "unless-stopped"
    # Use the fixture deployment ID and trigger a process exit, not a Docker stop.
    script = """
import common, os, runpy, sys, threading, time
from pathlib import Path
common.DEPLOYMENT_ID=sys.argv.pop()
def crash():
    while not Path('/data/crash').exists():
        time.sleep(.05)
    Path('/data/crash').unlink()
    os._exit(42)
threading.Thread(target=crash,daemon=True).start()
while Path('/data/hold').exists():
    time.sleep(.05)
runpy.run_path('/opt/epm/local-test/local_mail.py',run_name='__main__')
"""
    sender_id = run(
        "run",
        "-d",
        "--network",
        "none",
        "--restart",
        service["restart"],
        "--health-cmd",
        " ".join(service["healthcheck"]["test"][1:]),
        "--health-interval",
        "1s",
        "-v",
        str(fixture) + ":/data",
        "-v",
        str(fixture) + ":/mail",
        "-v",
        str(fixture / "channel") + ":/mail-channel",
        "-v",
        str(fixture / "key") + ":/sender/private:ro",
        "-v",
        str(fixture / "inbox") + ":/inbox",
        "-v",
        str(fixture.parent / "probe") + ":/probe:ro",
        os.environ["EPM_LOCAL_IMAGE_ID"],
        "/opt/epm/venv/bin/python",
        "-c",
        script,
        DEPLOYMENT_ID,
    )
    (fixture / "sender-id").write_text(sender_id)
    wait_sender(sender_id, "healthy")


def wait_sender(sender_id, expected):
    for _ in range(50):
        if run("inspect", "--format", "{{.State.Health.Status}}", sender_id) == expected:
            return
        time.sleep(0.3)
    raise TimeoutError("Sender health did not reach " + expected)


def verify_sender_restart(fixture, port):
    sender_id = (fixture / "sender-id").read_text()
    (fixture / "hold").touch()
    (fixture / "crash").touch()
    wait_sender(sender_id, "unhealthy")
    assert run("inspect", "--format", "{{.RestartCount}}", sender_id) == "1"
    for slug in ("oak", "ash"):
        assert get(port, slug) == HTTPStatus.SERVICE_UNAVAILABLE
    (fixture / "hold").unlink()
    wait_sender(sender_id, "healthy")
    check_settings(port, fixture)


def wait_gateway(pc, controller):
    import time

    for _ in range(100):
        if pc.GENERATION.exists() and (pc.GENERATION.parent / "gateway.sock").exists():
            pc.reconcile_gateway(controller)
            if pc.READY.exists() and pc.READY.read_text() == pc.GENERATION.read_text():
                port = int(run("port", docker.GATEWAY, "8080/tcp").split(":")[-1])
                try:
                    if get(port, "unknown") == HTTPStatus.NOT_FOUND:
                        return
                except OSError:
                    pass
        time.sleep(0.1)
    raise TimeoutError


def check_settings(port, fixture, *, healthy_only=False):
    subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            BROWSER,
            str(port),
            str(fixture.parent / "browser.json"),
        ],
        input="[]",
        env=os.environ | {"HEALTHY_ONLY": "1" if healthy_only else "0"},
        text=True,
        check=True,
        timeout=60,
        cwd=APPLICATION,
    )


BROWSER = r"""
import {chromium} from 'playwright';
import fs from 'node:fs';
const browser=await chromium.launch({args:['--host-resolver-rules=MAP *.localhost:18803 127.0.0.1:'+process.argv[1]]});
try{
const saved=process.argv[2];
const resume=fs.existsSync(saved);
const page=await browser.newPage(resume?{storageState:saved}:{});
page.setDefaultTimeout(15000);
page.on('response',r=>{if(r.status()>=400) console.log(r.status(),r.request().method(),new URL(r.url()).pathname)});
for (const url of resume?["http://oak.localhost:18803/home","http://ash.localhost:18803/home"]:JSON.parse(fs.readFileSync(0,'utf8'))){
 if(process.env.HEALTHY_ONLY==="1" && url.includes("ash.localhost"))continue;
 if(resume){
   for(let i=0;i<40;i++){
     try{if((await page.goto(url)).ok())break;}catch{}
     await page.waitForTimeout(500);
   }
 }else{
 await page.goto(url);
 await page.getByText("Use a different test account").click();
 await page.getByText("Switch account").click();
 await page.waitForURL(u=>u.origin===new URL(url).origin && u.pathname==="/home");
 }
 const settings=await page.evaluate(async()=>{const r=await fetch('/api/hosted/settings');if(r.ok && (await r.json()).support_contact!==location.hostname.split('.')[0]+'@example.invalid')throw Error('Wrong contact');return r.status;});
 if(settings!==200) throw Error('Settings returned '+settings);
 const status=await page.evaluate(async()=> (await fetch('/api/operator/bootstrap')).status);
 if(status!==200) throw Error('Bootstrap returned '+status);
}
if(!resume)await page.context().storageState({path:saved});
}catch(error){console.error(error.name, error.message.split("\n")[0]);process.exitCode=1}finally{await browser.close()}
"""
