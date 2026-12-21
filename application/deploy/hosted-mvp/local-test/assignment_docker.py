"""Docker Desktop-only implementation of pre-claim effects."""

from app.modules.host_agent.infrastructure.assignment_recovery import Point
import os
from http import HTTPStatus

from time import monotonic, sleep
from common import LOCAL_HOST_SUFFIX, PROJECT_ID
from held_gateway import SOCKET, ROOT, GENERATION
from app.modules.host_agent.infrastructure.docker_engine import DockerEngine, UnixConnection
from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement, Uncertain

PARTS = ("workspace", "control", "scratch", "recovery")
COMMAND = ["/opt/epm/venv/bin/python", "/opt/epm/local-test/held_operator.py"]
LIMITS = {
    "Memory": 268435456,
    "NanoCpus": 500000000,
    "PidsLimit": 64,
    "ShmSize": 16777216,
    "ReadonlyRootfs": True,
    "CapDrop": ["ALL"],
    "SecurityOpt": ["no-new-privileges:true"],
}
GATEWAY = os.environ.get("EPM_LOCAL_GATEWAY", "epm-local-provision-gateway")


def labels(a):
    return dict(
        project=PROJECT_ID,
        deployment=a.deployment_id,
        operator=a.operator_id,
        workspace=a.workspace_id,
        operation=a.operation_id,
        assignment=a.digest,
    )


def mounts(a):
    return [
        dict(Type="volume", Source=f"{PROJECT_ID}-{a.workspace_id}-{part}", Target="/" + part)
        for part in PARTS
    ]


def network(a):
    return "epm-n-" + a.workspace_id + "-1"


def validate(actual, a):
    config = actual["Config"]
    host = actual["HostConfig"]
    volumes = {
        (m["Name"], m["Destination"]) for m in actual["Mounts"] if m["Type"] == "volume" and m["RW"]
    }
    if (
        actual["Image"] != "sha256:" + a.artifact_digest
        or config["User"] != "65532:65532"
        or config["Cmd"] != COMMAND
        or config.get("Entrypoint")
        or host["Privileged"]
        or host.get("PortBindings")
        or host.get("CapAdd")
        or host.get("Binds")
        or any(host[k] != v for k, v in LIMITS.items())
        or len(actual["Mounts"]) != len(PARTS)
        or volumes != {(m["Source"], m["Target"]) for m in mounts(a)}
        or set(actual["NetworkSettings"]["Networks"]) != {network(a)}
        or any(config["Labels"].get(k) != v for k, v in labels(a).items())
        or "EPM_ASSIGNMENT=" + a.model_dump_json() not in config["Env"]
    ):
        raise Disagreement()


class LocalDocker(DockerEngine):
    def storage(self, a, create):
        image = "sha256:" + a.artifact_digest
        if self._request("GET", "/images/" + image + "/json")["Id"] != image:
            raise Disagreement()
        complete = True
        for mount in mounts(a):
            name = mount["Source"]
            item = self._request("GET", "/volumes/" + name, missing=True)
            if not item and create:
                self._request(
                    "POST", "/volumes/create", dict(Name=name, Labels=labels(a), Driver="local")
                )
                item = self._request("GET", "/volumes/" + name)
            if not item:
                complete = False
            elif (
                item["Name"] != name
                or item["Labels"] != labels(a)
                or item["Driver"] != "local"
                or item.get("Options")
            ):
                raise Disagreement()
        net = self.inspect_network(network(a))
        if not net and create:
            self._request(
                "POST",
                "/networks/create",
                dict(Name=network(a), Labels=labels(a), Internal=True, Driver="bridge"),
            )
            net = self.inspect_network(network(a))
        if net and (
            net["Labels"] != labels(a)
            or not net["Internal"]
            or net["Driver"] != "bridge"
            or any(
                c["Name"] not in {GATEWAY, "epm-" + a.workspace_id}
                for c in (net.get("Containers") or {}).values()
            )
        ):
            raise Disagreement()
        return bool(net and complete)

    def start_assignment(self, a, create):
        name = "epm-" + a.workspace_id
        actual = self.inspect(name)
        if not actual and create:
            spec = dict(
                Image="sha256:" + a.artifact_digest,
                Labels=labels(a),
                User="65532:65532",
                Cmd=COMMAND,
                Env=[
                    "EPM_ASSIGNMENT=" + a.model_dump_json(),
                    "EPM_LOCAL_AUTO_LOGIN=0",
                    "EPM_LOCAL_SEED_DEMO=0",
                    "EPM_LOCAL_TEST_CONTROLS=0",
                ],
                HostConfig=LIMITS
                | dict(
                    LogConfig=dict(Type="json-file", Config={"max-size": "4m", "max-file": "4"}),
                    NetworkMode=network(a),
                    Mounts=mounts(a),
                    Tmpfs={"/tmp": "rw,noexec,nosuid,size=32m"},
                ),
            )
            self._request("POST", "/containers/create?name=" + name, spec)
            actual = self.inspect(name)
        if not actual:
            return False
        validate(actual, a)
        if actual["State"]["Status"] == "created":
            if not create:
                return False
            self.start(actual["Id"])
        elif not actual["State"]["Running"]:
            raise Uncertain()
        return True

    def attach(self, a, create):
        gateway = self._request("GET", "/containers/" + GATEWAY + "/json")
        if (
            gateway["Image"] != "sha256:" + a.artifact_digest
            or gateway["Config"]["Labels"].get("epm.gateway") != a.deployment_id
        ):
            raise Disagreement()
        path = ROOT / a.workspace_slug
        if path.is_symlink() or (path.exists() and path.read_text() != "epm-" + a.workspace_id):
            raise Disagreement()
        if network(a) not in gateway["NetworkSettings"]["Networks"]:
            if not create:
                return False
            self._request(
                "POST", "/networks/" + network(a) + "/connect", dict(Container=gateway["Id"])
            )
        if not path.exists():
            if not create:
                return False
            with path.open("x") as file:
                file.write("epm-" + a.workspace_id)
        if path.read_text() != "epm-" + a.workspace_id:
            raise Disagreement()
        return True

    def mark_verified(self, a, generation):
        if GENERATION.read_text() != generation:
            raise Uncertain()
        marker = ROOT / (".verified-" + a.workspace_slug)
        if marker.is_symlink():
            raise Disagreement()
        marker.write_text(generation + ":epm-" + a.workspace_id)

    def restore_route(self, a):
        generation = GENERATION.read_text()
        if not self.storage(a, False) or not self.start_assignment(a, False):
            raise Disagreement()
        self.attach(a, True)
        if not self.attach(a, False):
            raise Uncertain()
        conn = UnixConnection(SOCKET)
        try:
            conn.request(
                "GET", "/identity", headers={"Host": f"{a.workspace_slug}.{LOCAL_HOST_SUFFIX}"}
            )
            response = conn.getresponse()
            if response.status != HTTPStatus.OK or response.read(65) != a.digest.encode():
                raise Uncertain()
        finally:
            conn.close()

        self.mark_verified(a, generation)

    def probe(self, a):
        deadline = monotonic() + 35
        while monotonic() < deadline:
            conn = UnixConnection(SOCKET)
            try:
                conn.request(
                    "GET", "/", headers={"Host": f"{a.workspace_slug}.{LOCAL_HOST_SUFFIX}"}
                )
                response = conn.getresponse()
                if response.status == HTTPStatus.OK:
                    if response.read(65) != a.digest.encode():
                        raise Disagreement()
                    return
            finally:
                conn.close()
            sleep(1)
        raise Uncertain()

    def observe(self, a, stage, create):
        if not self.storage(a, create and stage == "prepare"):
            if stage != "prepare":
                raise Disagreement()
            return False
        if stage == "prepare":
            return True
        if not self.start_assignment(a, create and stage == "initialize"):
            return False
        generation = GENERATION.read_text()
        if not self.attach(a, create):
            if stage == "verify":
                # A replacement gateway may still be restoring the private network.
                raise Uncertain()
            return False
        self.probe(a)
        self.mark_verified(a, generation)
        return True

    def recovery_point(self, a, create):

        conn = UnixConnection(SOCKET)
        try:
            conn.request(
                "GET",
                "/capture" if create else "/inspect",
                headers={"Host": f"{a.workspace_slug}.{LOCAL_HOST_SUFFIX}"},
            )
            response = conn.getresponse()
            if response.status == HTTPStatus.NO_CONTENT and not create:
                return None
            if response.status != HTTPStatus.OK:
                raise Uncertain()
            return Point.model_validate_json(response.read(1024))
        finally:
            conn.close()
