"""Protected H07 workspace execution and held-only source publication."""

from http import HTTPStatus
from http.client import HTTPConnection
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
from time import time_ns
from uuid import UUID, uuid5

from app.modules.host_agent.application.auth_routes import AuthRouteManifest
from app.modules.host_agent.infrastructure.assignment_host import HeldEvidence
from app.modules.host_agent.infrastructure.assignment_workspace import (
    Assignment,
    AssignmentWorkspace,
    ProvisionPaths,
)
from app.modules.host_agent.infrastructure.auth_registration import (
    SourceRegistration,
    AuthRegistration,
    RegisteredSources,
)
from app.modules.host_agent.infrastructure.stop_registry import StopRegistry
from app.modules.hosted_admin.infrastructure.provision_worker import Disagreement, Uncertain
from app.platform.hosted_contracts.semantic import semantic_hash

DISAGREEMENT_EXIT = 2


@dataclass(frozen=True)
class NativeWorkspace:
    storage: object
    application: Path
    key: str

    def verify_or_initialize(self, a, allocation, create):
        self.storage.verify(allocation)
        roots = [project.directory for project in self.storage.targets.bindings(allocation)]
        roots[1] = roots[1] / "data"
        if not allocation.host_uid or not allocation.host_gid:
            raise Disagreement()
        request = dict(
            target=a.model_dump(),
            roots=list(map(str, roots)),
            application=str(self.application),
            key=self.key,
            create=create,
        )
        result = subprocess.run(
            [sys.executable, "-I", "-m", __name__],
            input=json.dumps(request),
            text=True,
            capture_output=True,
            timeout=120,
            user=allocation.host_uid,
            group=allocation.host_gid,
            extra_groups=[],
            env={"PATH": os.defpath, "TMPDIR": str(roots[2]), "HOME": str(roots[2])},
        )
        if result.returncode == DISAGREEMENT_EXIT:
            raise Disagreement()
        if result.returncode:
            raise Uncertain()
        if result.stdout.strip() == "absent" and not create:
            return False
        if result.stdout.strip() != a.digest:
            raise Disagreement()
        self.storage.verify(allocation)
        return True


def initialize(request):
    target = Assignment.model_validate(request["target"])
    roots = list(map(Path, request["roots"]))
    if any(path.resolve() != path or path.stat().st_uid != os.getuid() for path in roots):
        raise Disagreement()
    if not request["create"] and not any(any(path.iterdir()) for path in roots):
        return "absent"
    roots[0] = roots[0] / "workspace"
    if request["create"]:
        roots[0].mkdir(mode=0o700, exist_ok=True)
    if roots[0].is_symlink():
        raise Disagreement()
    store = AssignmentWorkspace(
        ProvisionPaths(*roots),
        Path(request["application"]),
        request["key"],
        lambda: time_ns() // 1000000,
    )
    store.prepare(target, create=request["create"])
    return target.digest


def registration(a, allocation):
    binding = allocation.binding_id
    return SourceRegistration(
        binding_id=binding,
        resource_generation=allocation.resource_generation,
        manifest_ref="held:" + binding,
        manifest=AuthRouteManifest(
            component_id=a.component_deployment_id,
            artifact_sha256=a.artifact_digest,
            private_endpoint_id=str(uuid5(UUID(binding), "held")),
        ),
        socket_name=binding,
        tls_name=a.workspace_slug + "." + a.domain,
    )


@dataclass(frozen=True)
class HeldPublisher:
    path: Path
    gateway: object
    network: object
    central_principal: tuple[int, int]

    def publish_held(self, a, entry):
        store = StopRegistry(self.path.parent)
        with store.lock("held-publication.lock"):
            current = AuthRegistration.model_validate_json(store.read(self.path.name))
            existing = next((r for r in current.sources if r.binding_id == entry.binding_id), None)
            if existing and existing != entry:
                raise Disagreement()
            if (
                entry.tls_name != f"{a.workspace_slug}.{a.domain}"
                or entry.manifest.artifact_sha256 != a.artifact_digest
            ):
                raise Disagreement()
            sources = self.gateway.auth_endpoints
            updated = AuthRegistration(
                shared=current.shared,
                sources=current.sources if existing else (*current.sources, entry),
            )
            candidate = RegisteredSources(
                sources.inventory,
                self.network,
                updated,
                sources.socket_root,
                central_principal=self.central_principal,
            )
            if not existing:
                store.publish(self.path.name, updated.model_dump_json().encode())
            if AuthRegistration.model_validate_json(store.read(self.path.name)) != updated:
                raise Disagreement()
            self.gateway.auth_endpoints = candidate


class NativeProjection:
    """Publication owner supplies durable projection reload and independently observed health."""

    def __init__(self, gateway, publisher, workspace):
        self.gateway = gateway
        self.publisher = publisher
        self.workspace = workspace

    def publish(self, a, allocation):
        self.publisher.publish_held(a, registration(a, allocation))

    def inspect(self, a, allocation):
        sources = self.gateway.auth_endpoints
        expected = registration(a, allocation)
        actual = sources.entries.get(allocation.binding_id)
        if actual is None:
            return None
        if actual != expected:
            raise Disagreement()
        scope = allocation.binding_id
        row = sources.inventory.auth_target(binding_id=scope)
        if (
            row["desired_state"] != "held"
            or row["public_origin"] != a.public_origin
            or row["workspace_id"] != a.workspace_id
            or row["operator_id"] != a.operator_id
        ):
            raise Disagreement()
        sources.verify_held_source(row, actual, a.access_epoch)
        container = sources.engine.inspect(row["container_ref"])
        if not container or container["State"].get("Health", {}).get("Status") != "healthy":
            raise Uncertain()
        if not self.workspace.verify_or_initialize(a, allocation, False):
            raise Disagreement()
        connection = HTTPConnection("127.0.0.1", self.gateway.settings.port, timeout=3)
        try:
            connection.request(
                "GET",
                "/api/operator/bootstrap",
                headers={"Host": actual.tls_name, "X-Forwarded-Proto": "https"},
            )
            if connection.getresponse().status != HTTPStatus.FORBIDDEN:
                raise Disagreement()
        finally:
            connection.close()
        return HeldEvidence(
            assignment_digest=a.digest,
            manifest_ref=actual.manifest_ref,
            manifest_sha256=semantic_hash(actual.manifest),
            private_health=True,
            source_disabled=True,
            business_denied=True,
            isolated=True,
        )


if __name__ == "__main__":
    try:
        print(initialize(json.load(sys.stdin)))
    except Disagreement, ValueError:
        sys.exit(DISAGREEMENT_EXIT)
