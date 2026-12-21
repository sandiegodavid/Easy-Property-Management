"""Opt-in, disposable Compose rehearsal. Never targets the default local stack."""

from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
from time import time, sleep
from uuid import UUID, uuid4

from common import DEPLOYMENT_ID, RELEASE_ID
from app.modules.host_agent.tests.provision_smoke import APPLICATION, run, docker
from app.modules.hosted_admin.infrastructure.automation import (
    Deployment,
    Profile,
    Qualification,
    InstalledRelease,
)

LOCAL = APPLICATION / "deploy/hosted-mvp/local-test"


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def prepare(root, project, image):
    pin = run("image", "inspect", image, "--format", "{{.Id}}")
    seed = (APPLICATION / "demo/dataset.json").read_bytes()
    admin_port = _free_loopback_port()
    operator_port = _free_loopback_port()
    while operator_port == admin_port:
        operator_port = _free_loopback_port()
    # Synthetic local qualification fixture. Never reused as hosted evidence.
    qualification = Qualification(
        deployment=Deployment(profile=Profile.LOCAL, deployment_id=DEPLOYMENT_ID),
        host_id=DEPLOYMENT_ID,
        revision=1,
        valid_until=int(time() * 1000) + 900000,
        route_slots=3,
        worker_verified=True,
        recovery_verified=True,
        delivery_verified=True,
        routes_verified=True,
        rollout_verified=True,
        eligible_emails=("oak@example.invalid", "ash@example.invalid"),
        releases=(
            InstalledRelease(
                release_id=RELEASE_ID,
                digest=pin[7:],
                seed_digest=sha256(seed).hexdigest(),
                seed_bytes=len(seed),
            ),
        ),
    )
    path = root / "qualification.json"
    path.write_text(qualification.model_dump_json())
    override = root / "override.yaml"
    override.write_text(f"""services:
  admin:
    container_name: {project}-admin
    ports: !override ["127.0.0.1:{admin_port}:8000"]
    environment:
      EPM_LOCAL_IMAGE_ID: "{pin}"
      EPM_LOCAL_BROWSER_HOST: "localhost:{admin_port}"
    volumes:
      - "{path}:/run/epm/qualification.json:ro"
  operator:
    container_name: {project}-operator
    ports: !override ["127.0.0.1:{operator_port}:8000"]
    environment:
      EPM_LOCAL_BROWSER_HOST: "localhost:{operator_port}"
  provision-controller:
    environment:
      EPM_LOCAL_GATEWAY: {project}-gateway
  provision-gateway:
    container_name: {project}-gateway
    ports: !override ["127.0.0.1::8080"]
""")
    cmd = [
        "docker",
        "compose",
        "-p",
        project,
        "--profile",
        "provisioning",
        "-f",
        str(LOCAL / "compose.yaml"),
        "-f",
        str(override),
    ]
    config = json.loads(subprocess.check_output([*cmd, "config", "--format", "json"]))
    for service in config["services"].values():
        service.pop("build", None)
        service["image"] = pin
    for resource in (*config["volumes"].values(), *config["networks"].values()):
        assert resource["name"].startswith(project + "_")
    routes = root / "routes"
    routes.mkdir()
    for service in config["services"].values():
        for mount in service.get("volumes", []):
            if mount.get("target") == "/routes":
                mount.update(type="bind", source=str(routes))
                mount.pop("volume", None)
    target = root / "compose.json"
    target.write_text(json.dumps(config))
    return ["docker", "compose", "-p", project, "--profile", "provisioning", "-f", str(target)]


def registry(project):
    return json.loads(
        run(
            "exec",
            project + "-admin",
            "/opt/epm/venv/bin/python",
            "-c",
            """
import sqlite3,json
db=sqlite3.connect('file:/data/admin.sqlite?mode=ro',uri=True)
queries=[
"SELECT workspace_id,operator_id,operation_id FROM provisioning_jobs ORDER BY workspace_id",
"SELECT workspace_id,operator_id,setup_state,access_epoch FROM operators ORDER BY workspace_id",
"SELECT operator_id,workspace_id,state FROM capacity_commitments ORDER BY workspace_id",
"SELECT component_deployment_id,desired_release_id FROM component_deployments ORDER BY component_deployment_id",
"SELECT invitation_id,state FROM invitations ORDER BY invitation_id"]
print(json.dumps([db.execute(q).fetchall() for q in queries]))
""",
        )
    )


def restart(project, expected):
    services = [
        project + "-" + name
        for name in (
            "admin",
            "operator",
            "gateway",
            "provision-worker-1",
            "provision-controller-1",
            "local-sender-1",
        )
    ]
    children = ["epm-" + str(UUID(row[0])) for row in expected[0]]
    run("restart", "-t", "3", *services, *children)
    for _ in range(60):
        states = run(
            "inspect",
            "--format",
            "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}",
            *services,
            *children,
        ).splitlines()
        if states == [
            "healthy",
            "healthy",
            "running",
            "running",
            "running",
            "healthy",
            *["running"] * len(children),
        ]:
            break
        sleep(1)
    else:
        raise AssertionError(states)
    assert registry(project) == expected


def test_onboarding(tmp_path):
    project = "h078-" + uuid4().hex[:10]
    cmd = prepare(tmp_path, project, os.environ["EPM_LOCAL_IMAGE_ID"])
    try:
        subprocess.run([*cmd, "up", "--wait", "--wait-timeout", "90"], check=True, timeout=120)
        ports = [
            run("port", project + "-" + service, port).split(":")[-1]
            for service, port in (
                ("admin", "8000/tcp"),
                ("operator", "8000/tcp"),
                ("gateway", "8080/tcp"),
            )
        ]
        subprocess.run(
            ["node", "--input-type=module", "-e", BROWSER, *ports, str(tmp_path), project],
            check=True,
            cwd=APPLICATION,
            timeout=240,
        )
        expected = registry(project)
        assert len(expected[0]) == 2 and len(expected[1]) == 3
        for _ in range(2):
            restart(project, expected)
    finally:
        try:
            rows = registry(project)[0]
        finally:
            subprocess.run([*cmd, "down", "--volumes", "--timeout", "3"], check=True, timeout=60)
        for row in rows:
            retire(*[str(UUID(value)) for value in row])


def retire(workspace, operator, operation):
    """Only delete effects of the disposable registry, including partial creations."""
    engine = docker.LocalDocker(
        Path(
            os.environ.get("DOCKER_HOST", "").removeprefix("unix://")
            or Path.home() / ".docker/run/docker.sock"
        )
    )
    expected = dict(
        project=docker.PROJECT_ID,
        deployment=DEPLOYMENT_ID,
        workspace=workspace,
        operator=operator,
        operation=operation,
    )

    def verify(labels):
        if not expected.items() <= labels.items():
            raise RuntimeError("Refusing unrelated Docker resource")

    child = engine.inspect("epm-" + workspace)
    if child:
        verify(child["Config"]["Labels"])
        run("rm", "-f", child["Id"])
    network = engine.inspect_network("epm-n-" + workspace + "-1")
    if network:
        verify(network["Labels"])
        run("network", "rm", network["Id"])
    for part in docker.PARTS:
        name = f"{docker.PROJECT_ID}-{workspace}-{part}"
        volume = engine._request("GET", "/volumes/" + name, missing=True)
        if volume:
            verify(volume["Labels"])
            run("volume", "rm", name)


BROWSER = r"""
import { chromium } from "playwright";
import fs from "node:fs";
import { execFileSync } from "node:child_process";
const [admin, fixture, gateway, root, project] = process.argv.slice(1);
const browser = await chromium.launch({
  args: ["--host-resolver-rules=MAP *.localhost:18803 127.0.0.1:" + gateway],
});
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  let page = await context.newPage();
  const children = [];
  const demo = await browser.newPage();
  await demo.goto("http://localhost:" + fixture);
  const bootstrap = (p) => p.evaluate(async () => (await fetch("/api/operator/bootstrap")).status);
  if ((await bootstrap(demo)) !== 200) throw Error("Fixture unavailable");
  page.setDefaultTimeout(10000);
  page.on("response", (r) => {
    if (r.status() >= 400) console.log(r.status(), new URL(r.url()).pathname);
  });
  for (const slug of ["oak", "ash"]) {
    await page.goto("http://localhost:" + admin);
    const button = (name) => page.getByRole("button", { name, exact: true });
    await button("Add operator").click();
    await page.getByLabel("Display name").fill(slug);
    await page.getByLabel("Invited email").fill(slug + "@example.invalid");
    await page.getByLabel("Workspace slug").fill(slug);
    await page.getByLabel("Support contact").fill("help@example.invalid");
    if (slug === "ash") await page.getByLabel("Sample portfolio").check();
    await button("Review assignment").click();
    await page.getByLabel("Confirm this local test assignment").check();
    if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth))
      throw Error("Assignment review overflows viewport");
    await button("Create and invite").press("Enter");
    if (slug === "oak") {
      await page.getByRole("heading", {name:"Setup progress"}).waitFor();
      await page.close();
      page = await context.newPage();
      page.setDefaultTimeout(10000);
      await page.goto("http://localhost:" + admin);
      await button("View progress").press("Enter");
    }
    await page.getByText("Open test inbox").click({ timeout: 90000 });
    const popup = page.waitForEvent("popup");
    if (await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))
      throw Error("Admin progress overflows viewport");
    await button("Open invitation").press("Enter");
    const child = await popup;
    await child.getByText("Continue as invited test user").press("Enter");
    await child.waitForURL((u) => u.hostname === slug + ".localhost" && u.pathname === "/home");
    await child.goto(new URL("/tasks?workflow=task.create", child.url()).href);
    const saved = child.waitForResponse(
      (r) => r.request().method() === "PUT" && r.url().includes("/api/operator/recovery/"),
    );
    await child.getByLabel("Title", { exact: true }).fill(slug + " continuity");
    const result = await saved;
    if (!result.ok()) throw Error("Save failed " + result.status());
    const draft = (await result.json()).id;
    children.push({ child, draft, slug });
    console.log("Activated", slug);
  }
  const other = await browser.newContext();
  const cookies = await context.cookies(children[0].child.url());
  if (!cookies.length) throw Error("Missing operator cookie");
  await other.addCookies(cookies.map((c) => ({ ...c, domain: "ash.localhost" })));
  const denied = await (await other.newPage()).goto(
    new URL("/api/operator/bootstrap", children[1].child.url()).href,
  );
  if (![401, 403].includes(denied.status()))
    throw Error("Cross-workspace status " + denied.status());
  await other.close();
  const docker = (...args) =>
    execFileSync("docker", args, { encoding: "utf8", timeout: 30000 }).trim();
  function observe(stopped = "") {
    docker("exec", project+"-admin","/opt/epm/venv/bin/python","-c",`
from local_observation import inspector
from app.platform.sqlite_engine import create_sqlite_engine
from sqlalchemy import text
import sys
from pathlib import Path
engine=create_sqlite_engine(Path("/data/admin.sqlite"))
read=inspector(engine)
with engine.connect() as db:
    rows=db.execute(text("SELECT workspace_slug,operator_id,workspace_id,access_epoch FROM operators")).all()
assert {r[0] for r in rows}=={"demo","oak","ash"}
for slug,op,ws,epoch in rows:
    try:
        value=read(op,ws,epoch)
    except ValueError:
        assert slug==sys.argv[1]
        continue
    assert slug!=sys.argv[1] and value and value.effective_enabled and value.usage_bytes>0
    assert read(op,ws,epoch+1) is None
`,stopped);
  }
  observe();
  const names = children.map(({ slug }) => {
    const name = fs.readFileSync(root + "/routes/" + slug, "utf8");
    if (!/^epm-[a-f0-9-]{36}$/.test(name)) throw Error("Invalid child");
    const network = "epm-n-" + name.slice(4) + "-1";
    const members = Object.values(
      JSON.parse(docker("network", "inspect", network))[0].Containers,
    ).map((x) => x.Name);
    if (!members.includes(name) || !members.includes(project + "-gateway"))
      throw Error("Unrelated network");
    return name;
  });
  const dispatch = [project + "-provision-worker-1", project + "-provision-controller-1"];
  docker("stop", "-t", "3", ...dispatch);
  docker("stop", "-t", "3", names[0]);
  if ((await bootstrap(children[0].child)) === 200 || (await bootstrap(children[1].child)) !== 200)
    throw Error("Isolation failure");
  observe("oak");
  docker("start", names[0]);
  docker("restart", "-t", "3", names[1], project + "-local-sender-1");
  for (const { child, draft, slug } of children) {
    for (let n = 0; n < 40; n++) {
      if ((await bootstrap(child)) === 200) break;
      await child.waitForTimeout(500);
    }
    if ((await bootstrap(child)) !== 200) throw Error("Session lost " + slug);
    await child.goto(new URL("/tasks?workflow=task.create&resume=" + draft, child.url()).href);
    if ((await child.getByLabel("Title", { exact: true }).inputValue()) !== slug + " continuity")
      throw Error("Draft lost");
  }
  if ((await bootstrap(demo)) !== 200) throw Error("Fixture lost");
  observe();
  docker("start", ...dispatch);
} catch (e) {
  console.error(e.name, e.message.split("\n")[0].replace(/https?:[^ ]+/g, "[url]"));
  process.exitCode = 1;
} finally {
  await browser.close();
}
"""
