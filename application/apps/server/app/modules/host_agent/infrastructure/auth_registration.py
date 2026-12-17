"""Protected registrations resolved against the current inventory and running source."""

import stat
from dataclasses import dataclass
from pathlib import Path
from time import time_ns
from typing import Literal

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import Field

from app.modules.host_agent.application.auth_routes import AuthRouteManifest, WorkspaceRouteManifest
from app.modules.host_agent.application.dispatch import HostAgentDenied
from app.modules.host_agent.infrastructure.auth_projection import VerifiedAuthEndpoint
from app.modules.host_agent.infrastructure.network_policy import bridge
from app.modules.host_agent.infrastructure.operator_networks import OperatorNetworks
from app.modules.host_agent.infrastructure.shared_identity_registration import (
    SharedIdentityRegistration,
    SharedRegistration,
)
from app.modules.host_agent.infrastructure.tunnel_credentials import protected_bytes
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import CanonicalId, Contract, Reference, Revision


class WorkspacePin(Contract):
    """Only the protected registration can opt an exact held endpoint into workspace routing."""

    manifest: WorkspaceRouteManifest
    operator_id: CanonicalId
    workspace_id: CanonicalId
    access_epoch: Revision
    auth_operation_id: CanonicalId
    key_id: Reference
    public_key_hex: str = Field(pattern=r"^[0-9a-f]{64}$")
    summary_path: str = Field(min_length=1, max_length=512)


class SourceRegistration(Contract):
    workspace: WorkspacePin | None = None
    manifest_ref: Reference
    manifest: AuthRouteManifest
    binding_id: CanonicalId
    resource_generation: Revision
    socket_name: CanonicalId
    tls_name: str
    port: Literal[8000] = 8000


class AuthRegistration(Contract):
    sources: tuple[SourceRegistration, ...] = Field(max_length=128)
    shared: SharedRegistration | None = None


@dataclass(frozen=True)
class SourceSocket:
    path: Path
    uid: int


@dataclass(frozen=True)
class SourceNetwork:
    engine: object
    firewall: object
    settings: object


class RegisteredSources:
    def __init__(
        self,
        inventory,
        network: SourceNetwork,
        registrations,
        socket_root,
        *,
        central_principal=None,
    ):
        engine, firewall, settings = network.engine, network.firewall, network.settings
        self.inventory, self.engine, self.firewall = inventory, engine, firewall
        self.settings, self.socket_root = settings, socket_root
        if (
            registrations.shared is not None
            and (registrations.shared.runtime_uid, registrations.shared.runtime_gid)
            != central_principal
        ):
            raise HostAgentDenied()
        self.shared = (
            SharedIdentityRegistration(inventory, engine, firewall, settings, registrations.shared)
            if registrations.shared is not None
            else None
        )
        self.entries = {item.binding_id: item for item in registrations.sources}
        self.manifests = {item.manifest_ref: item.manifest for item in registrations.sources}
        if len(self.entries) != len(registrations.sources) or len(self.manifests) != len(
            self.entries
        ):
            raise HostAgentDenied()
        if len({row.socket_name for row in registrations.sources}) != len(self.entries):
            raise HostAgentDenied()
        if len({row.manifest.private_endpoint_id for row in registrations.sources}) != len(
            self.entries
        ):
            raise HostAgentDenied()

    @classmethod
    def load(cls, inventory, network: SourceNetwork, path, socket_root, *, central_principal=None):
        registrations = AuthRegistration.model_validate_json(protected_bytes(path, limit=131072))
        return cls(
            inventory,
            network,
            registrations,
            socket_root,
            central_principal=central_principal,
        )

    def resolve_shared(self):
        return self.shared.resolve() if self.shared is not None else (None, None)

    def resolve_held(self, evidence):
        row = self.inventory.auth_target(binding_id=evidence.binding_id)
        registration, target = self._running(row, evidence.access_epoch)
        if (
            registration.manifest_ref != evidence.auth_manifest_ref
            or evidence.resource_generation != registration.resource_generation
            or semantic_hash(registration.manifest) != evidence.auth_manifest_sha256
        ):
            raise HostAgentDenied()
        return VerifiedAuthEndpoint(
            registration.manifest, target.address4, registration.port, registration.tls_name
        )

    def resolve_eligible(self, evidence):
        row = self.inventory.auth_target(binding_id=evidence.binding_id)
        if row["desired_state"] != "eligible":
            raise HostAgentDenied()
        return self._workspace_endpoint(row, evidence)

    def _workspace_endpoint(self, row, evidence):
        registration, target = self._running(row, evidence.access_epoch)
        pin = registration.workspace
        if (
            pin is None
            or row["operator_id"] != pin.operator_id
            or row["workspace_id"] != pin.workspace_id
            or row["auth_route_state"] != "ready"
            or row["auth_access_epoch"] != pin.access_epoch
            or evidence.access_epoch != pin.access_epoch
            or row["auth_operation_id"] != pin.auth_operation_id
            or evidence.source_identity_proof_ref != f"auth-op:{pin.auth_operation_id}"
            or evidence.resource_generation != registration.resource_generation
            or row["auth_manifest_sha256"] != semantic_hash(registration.manifest)
            or evidence.workspace_manifest_sha256 != row["auth_manifest_sha256"]
            or row["auth_manifest_ref"] != registration.manifest_ref
            or registration.manifest_ref != f"manifest:{evidence.verified_recovery_point_id}"
            or evidence.resource_readiness_proof_ref != registration.manifest_ref
            or pin.manifest.recovery_proof_ref != registration.manifest_ref
            or not _same_endpoint(registration.manifest, pin.manifest)
        ):
            raise HostAgentDenied()
        _verify_workspace_protection(pin, time_ns() // 1_000_000)
        # Keep the held manifest pinned in inventory. Only this verified projection
        # can substitute the independently registered workspace policy.
        return VerifiedAuthEndpoint(
            pin.manifest, target.address4, registration.port, registration.tls_name
        )

    def verify_eligible(self, command):
        """Check the same protected authority before reservation and before apply."""
        from app.modules.host_agent.application.auth_routes import WorkspaceRouteObservation

        row = self.inventory.auth_target(binding_id=command.effect.binding_id)
        scope = command.effect.parent.scope
        if (
            row["desired_state"] not in {"held", "eligible"}
            or row["operator_id"] != scope.operator_id
            or row["workspace_id"] != scope.workspace_id
            or row["resource_generation"] != command.effect.resource_generation
            or row["access_epoch"] != command.access_epoch
        ):
            return False
        try:
            reference = command.payload.resource_readiness_proof_ref
            evidence = WorkspaceRouteObservation(
                binding_id=command.effect.binding_id,
                resource_generation=command.effect.resource_generation,
                access_epoch=command.access_epoch,
                workspace_route_state="ready",
                workspace_manifest_sha256=row["auth_manifest_sha256"],
                source_identity_proof_ref=command.payload.source_identity_proof_ref,
                resource_readiness_proof_ref=reference,
                verified_recovery_point_id=reference.removeprefix("manifest:"),
                observed_at=row["auth_verified_at"],
            )
            self._workspace_endpoint(row, evidence)
        except HostAgentDenied, ValueError:
            return False
        return True

    def resolve_identity_source(self, deployment, scope, epoch):
        if deployment != self.inventory.identity.deployment_id:
            raise HostAgentDenied()
        row = self.inventory.auth_target(operator_id=scope.operator_id)
        if row["workspace_id"] != scope.workspace_id:
            raise HostAgentDenied()
        registration, _ = self._running(row, epoch)
        if row["auth_route_state"] != "ready" or (
            row["auth_manifest_ref"] != registration.manifest_ref
            or row["auth_manifest_sha256"] != semantic_hash(registration.manifest)
        ):
            raise HostAgentDenied()
        return self._source_socket(row, registration)

    def resolve_identity_control(self, deployment, scope, epoch, *, original):
        if deployment != self.inventory.identity.deployment_id:
            raise HostAgentDenied()
        row = self.inventory.auth_target(operator_id=scope.operator_id)
        if row["workspace_id"] != scope.workspace_id or (original and epoch > row["access_epoch"]):
            raise HostAgentDenied()
        registration, _ = self._running(
            row,
            row["access_epoch"] if original else epoch,
            allow_blocked=True,
        )
        return self._source_socket(row, registration)

    def verify_held_source(self, row, registration, access_epoch):
        self._running(row, access_epoch)
        return self._source_socket(row, registration)

    def _source_socket(self, row, registration):
        path = self.socket_root / (registration.socket_name + ".sock")
        try:
            if path.resolve(strict=True) != path:
                raise HostAgentDenied()
            info = path.lstat()
        except OSError:
            raise HostAgentDenied() from None
        if (
            not stat.S_ISSOCK(info.st_mode)
            or info.st_uid != row["host_uid"]
            or info.st_mode & 0o007
        ):
            raise HostAgentDenied()
        return SourceSocket(path, row["host_uid"])

    def _running(self, row, epoch, *, allow_blocked=False):
        registration = self.entries.get(row["binding_id"])
        if (
            registration is None
            or registration.resource_generation != row["resource_generation"]
            or row["access_epoch"] != epoch
            or (row["desired_state"] == "blocked" and not allow_blocked)
            or row["state"] != "running"
            or row["container_ref"] is None
            or row["image_digest"] != registration.manifest.artifact_sha256
        ):
            raise HostAgentDenied()
        targets = {
            item.binding_id: bridge(item, self.settings)
            for item in self.inventory.network_projection().records
        }
        target = targets.get(row["binding_id"])
        if target is None:
            raise HostAgentDenied()
        self.firewall.verify(tuple(targets.values()))
        target.verify(self.engine.inspect_network(target.name))
        actual = self.engine.inspect(row["container_ref"])
        if (
            actual is None
            or actual.get("Id") != row["container_ref"]
            or actual.get("State", {}).get("Running") is not True
            or actual.get("Config", {}).get("Image") != "sha256:" + row["image_digest"]
            or actual.get("HostConfig", {}).get("PortBindings")
            or actual.get("HostConfig", {}).get("PublishAllPorts")
        ):
            raise HostAgentDenied()
        OperatorNetworks.verify_container(target, actual)
        return registration, target


def _verify_workspace_protection(pin, now):
    from app.modules.hosted_admin.infrastructure.recovery_status_ingest import (
        MAX_SUMMARY_TOKEN_CHARS,
        RecoverySummaryDenied,
        verify_protection_summary,
    )

    def resolve(operator_id, workspace_id, key_id):
        if (operator_id, workspace_id, key_id) != (pin.operator_id, pin.workspace_id, pin.key_id):
            return None
        return Ed25519PublicKey.from_public_bytes(bytes.fromhex(pin.public_key_hex))

    try:
        token = protected_bytes(Path(pin.summary_path), limit=MAX_SUMMARY_TOKEN_CHARS)
        summary = verify_protection_summary(
            token.decode("ascii"), resolve_public_key=resolve, now=now
        )
    except (RecoverySummaryDenied, UnicodeError, OSError) as error:
        raise HostAgentDenied() from error
    if (
        summary.source_epoch != pin.access_epoch
        or summary.protection_state not in {"healthy", "unchanged"}
        or summary.latest_point_ref != pin.manifest.recovery_proof_ref
        or summary.verified_at is None
        or summary.dirty_since is not None
        or summary.active_operation_ref is not None
    ):
        raise HostAgentDenied()


def _same_endpoint(held, workspace):
    return (
        held.private_endpoint_id == workspace.private_endpoint_id
        and held.component_id == workspace.component_id
        and held.artifact_sha256 == workspace.artifact_sha256
    )
